"""A save sent twice with one Idempotency-Key is stored once (docs/superpowers/plans/2026-12-26-save-once.md, Part S). One
function per section, called from main() (or only the sections named on the command line).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

The first sections run every way of saving that takes the key (CASES: an entry, an entry that starts a repeat, a family
bill paid from the payer's own account, a batch, a money move, a goal, a contribution, a budget, an account, a name-only
family member, feedback). What is stored is compared as a whole (_state): the rows of every table a save writes, and the
balance of every account.

Sections:
  twice -- the same save again: the first answer, nothing more stored, no second notification, the AI data not marked
    stale again. Without a key: stored twice.
  conflict -- the key with other content, in another book, on another route: 409 already_saved (English and Myanmar).
  refused -- a refused save leaves no key: corrected, it is stored with the same key.
  deleted -- what was stored is deleted since: 409 already_saved, nothing stored.
  race -- three at the same moment: one stored, three times the same answer. Many saves of one person at once all work.
  waiting -- a save that arrives while the first is still being written waits: it answers from the first when that
    commits, and is stored when that is rolled back.
  overtaken -- a save refused for what its first copy has just stored gets the first one's answer; a save refused for
    itself stays refused.
  failure -- the write fails after the key was taken: no key is left and the same key works afterwards.
  locks -- a save waiting for its person's row (an account being deleted holds it) holds no lock on the book.
  people -- another person's equal key is their own; who left the family can't read from it; a read-only family still
    answers a repeat; a contribution that reached the target.
  key -- a malformed key is 400 and nothing is stored; a browser may send the header.
  tidy -- keys go after 7 days, and with their person.
  migration -- down and up. Downgrades the SHARED e2e database and leaves it at head. Runs last.
"""
import os
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_family_deletions as fd  # noqa: E402  (_setup, _account, _fam; runs stubenv)
from test_accounts import GROC, SALARY, _cat  # noqa: E402
from app_clock import app_today  # noqa: E402
from plan_fixture import set_plan_sql  # noqa: E402

import httpx  # noqa: E402

tf, t = fd.tf, fd.t
db = tf.db
failures = 0
REV_BEFORE = "f1a6d3c8e5b2"
DAY = "2027-02-23T09:30:00"
TABLES = {  # table -> the condition that keeps only the rows of the people in the section (%(people)s, %(books)s)
    "transactions": "book_id = ANY(%s)", "repeats": "book_id = ANY(%s)", "goals": "book_id = ANY(%s)",
    "goal_entries": "goal_id IN (SELECT id FROM goals WHERE book_id = ANY(%s))", "budgets": "book_id = ANY(%s)",
    "accounts": "book_id = ANY(%s)", "transaction_beneficiaries":
        "transaction_id IN (SELECT id FROM transactions WHERE book_id = ANY(%s))",
    "money_moves": "created_by IN (SELECT person_id FROM books WHERE id = ANY(%s))",
    "feedback": "user_id IN (SELECT person_id FROM books WHERE id = ANY(%s))",
    "family_members": "family_id IN (SELECT family_id FROM books WHERE id = ANY(%s))"}


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _show(*responses):
    return [(r.status_code, r.text[:250]) for r in responses]


def _saved(r):
    return r.status_code in (200, 201)


def _already(r, lang="en"):
    """409 already_saved, with the message in `lang`."""
    from notification_service import NOTIFICATION_TRANSLATIONS as texts
    return r.status_code == 409 and r.json().get("detail") == {
        "code": "already_saved", "message": texts[lang].get("already_saved_msg", "(no such text)")}


# ------------------------------------------------------------------------------------------------ the ways of saving
class Case:
    """One save: `method` is always POST. `body(n)` is its content (n: the amount, or what makes it another content);
    `bad` a content that is refused, `spoil` / `mend` run around it; `gone` deletes what was stored (its answer given)."""

    def __init__(self, name, person, path, body, bad, gone, *, family=False, spoil=None, mend=None, again=None,
                 mark=None):
        self.name, self.person, self.path, self.body, self.bad, self.gone = name, person, path, body, bad, gone
        self.headers = fd._fam(person) if family else person["h"]
        self.spoil, self.mend = spoil, mend
        self.again = again  # the content of a second real save, when the same one twice is refused (an account's name)
        self.mark = mark  # what a forced failure looks for in the rows (section_failure)

    def send(self, c, key=None, body=None):
        headers = {**self.headers, **({"Idempotency-Key": key} if key else {})}
        return c.post(self.path, headers=headers, json=body if body is not None else self.body(1000))


def _key():
    return uuid.uuid4().hex


def _world(c, made):
    """The people of a section: fd._setup's family (Mum owner, Dad member...), Mum's accounts A and B and Dad's P, each
    with money in it, one archived account of each, and everybody's books."""
    tag = uuid.uuid4().hex[:6]
    w = fd._setup(c, tag, made)
    mum, dad = w["mum"], w["dad"]
    w["tag"] = tag
    for key, who, name in (("A", mum, "A"), ("B", mum, "B"), ("Z", mum, "Z"), ("P", dad, "P"), ("PZ", dad, "PZ")):
        w[key] = fd._account(c, who, f"{name} {tag}", opening=900_000_000).get("id")
    for key, who in (("Z", mum), ("PZ", dad)):
        c.post(f"/api/accounts/{w[key]}/archive", headers=who["h"])
    fd._entry(c, mum, amount=1)  # the family's wallet exists
    w["wallet"] = fd._wallet(c, mum)[0]
    w["books"] = [mum["book"], dad["book"], w["fbook"]]
    ok = all(w[k] for k in ("A", "B", "Z", "P", "PZ", "wallet", "fbook"))
    check(ok, "setup: a family, accounts with money, archived accounts", {k: w[k] for k in ("A", "B", "Z", "P", "PZ")})
    return w if ok else None


def _state(w):
    """({table: rows}, {account: balance}) of everything the people of the section have."""
    rows = {table: db.sql(f"SELECT count(*) AS n FROM {table} WHERE {where}", w["books"])[0]["n"]
            for table, where in TABLES.items()}
    money = {r["id"]: r["b"] for r in db.sql(
        "SELECT a.id, a.opening_balance + COALESCE(SUM(CASE WHEN t.type = 'inflow' THEN t.amount ELSE -t.amount END), 0) "
        "AS b FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id WHERE a.book_id = ANY(%s) GROUP BY a.id",
        w["books"])}
    money["goals"] = db.sql("SELECT COALESCE(SUM(amount), 0) AS b FROM goal_entries WHERE goal_id IN "
                            "(SELECT id FROM goals WHERE book_id = ANY(%s))", w["books"])[0]["b"]
    return rows, money


def _delta(before, after):
    """What was added: only the tables and accounts that changed (a new account's own balance is left out)."""
    return ({k: n - before[0][k] for k, n in after[0].items() if n != before[0][k]},
            {k: b - before[1][k] for k, b in after[1].items() if k in before[1] and b != before[1][k]})


def _twice(delta):
    return tuple({k: 2 * v for k, v in part.items()} for part in delta)


def _keys_of(person):
    return {r["key"] for r in db.sql("SELECT key FROM saved_requests WHERE user_id = %s", person["id"])}


def _kids(mark):
    db.sql("DELETE FROM family_members WHERE kind = 'placeholder' AND display_name LIKE %s", f"{mark}%")


def _cases(c, w):
    """A fresh save of every kind, ready to send (a contribution has its goal)."""
    mum, dad, A, B = w["mum"], w["dad"], w["A"], w["B"]
    groc, salary = _cat(GROC)["id"], _cat(SALARY)["id"]
    n_ = uuid.uuid4().hex[:8]

    def delete_entry(who, headers=None):
        return lambda r: c.delete(f"/api/transactions/{r['id']}", headers=headers or who["h"])

    def entry(mark, account, **extra):
        return lambda n: {"type": "outflow", "category_id": groc, "date": DAY, "amount": n, "currency": "mmk",
                          "description": mark, "account_id": account, **extra}
    monthly = {"recurrence": {"enabled": True, "config": {"frequency": "monthly", "day_of_month": 23}}}
    cases = [
        Case("entry", mum, "/api/transactions", entry(f"e {n_}", A), entry(f"e {n_}", w["Z"])(1000), delete_entry(mum),
             mark=("transactions", "description", f"e {n_}")),
        Case("repeat", mum, "/api/transactions", entry(f"r {n_}", A, **monthly),
             entry(f"r {n_}", w["Z"], **monthly)(1000), delete_entry(mum),
             mark=("transactions", "description", f"r {n_}")),
        Case("family bill", dad, "/api/transactions", entry(f"f {n_}", w["P"], for_whom=[w["mid"]["mum"]]),
             entry(f"f {n_}", w["PZ"])(1000), delete_entry(dad, fd._fam(dad)), family=True,
             mark=("transactions", "description", f"f {n_}")),
    ]

    def batch(account):
        return lambda n: {"transactions": [
            {"type": "outflow", "category_id": groc, "date": DAY, "amount": n, "currency": "mmk", "account_id": A,
             "description": f"b1 {n_}"},
            {"type": "inflow", "category_id": salary, "date": DAY, "amount": 77, "currency": "mmk", "account_id": B,
             "description": f"b2 {n_}", **monthly}],
            "moves": [{"from_account_id": A, "to_account_id": account, "amount": 300, "date": DAY,
                       "description": f"bm {n_}"}]}
    cases.append(Case("batch", mum, "/api/transactions/batch-create", batch(B), batch(w["Z"])(1000),
                      lambda r: c.delete(f"/api/transactions/{r['transactions'][0]['id']}", headers=mum["h"]),
                      mark=("transactions", "description", f"bm {n_}")))

    def move(to):
        return lambda n: {"from_account_id": A, "to_account_id": to, "amount": n, "date": DAY, "description": f"m {n_}"}
    for name, to in (("move", B), ("family move", w["wallet"])):
        cases.append(Case(name, mum, "/api/moves", move(to), move(w["Z"])(1000),
                          lambda r: c.delete(f"/api/moves/{r['move_id']}", headers=mum["h"]),
                          mark=("transactions", "description", f"m {n_}")))

    def goal(n, name=f"g {n_}"):
        return {"name": name, "target_amount": 50_000, "goal_type": "savings", "currency": "mmk",
                "initial_contribution": n}
    # More than there is: refused under the money lock, after the key was taken.
    cases.append(Case("goal", mum, "/api/goals", goal, {**goal(8_000_000_000), "target_amount": 9_000_000_000},
                      lambda r: c.delete(f"/api/goals/{r['id']}", headers=mum["h"]), mark=("goals", "name", f"g {n_}")))
    gid = c.post("/api/goals", headers=mum["h"], json=goal(0, f"gc {n_}")).json().get("id")
    cases.append(Case("contribution", mum, f"/api/goals/{gid}/contribute", lambda n: {"amount": n}, {"amount": 60_000},
                      lambda r: c.delete(f"/api/goals/{gid}", headers=mum["h"]), mark=("goal_entries", "goal_id", gid)))

    def budget(category):
        return lambda n: {"name": f"bg {n_}", "period": "monthly", "start_date": app_today().isoformat(),
                          "currency": "mmk", "total_budget": n,
                          "category_budgets": [{"category_id": category, "allocated_amount": n}]}
    cases.append(Case("budget", mum, "/api/budgets", budget(groc), budget("nope")(1000),
                      lambda r: c.delete(f"/api/budgets/{r['id']}", headers=mum["h"]), mark=("budgets", "name", f"bg {n_}")))

    def account(name):
        return lambda n: {"name": name, "kind": "bank", "currency": "mmk", "opening_balance": n}
    # A taken name: refused by the insert, after the key was taken.
    cases.append(Case("account", mum, "/api/accounts", account(f"ac {n_}"), account(f"A {w['tag']}")(1000),
                      lambda r: c.delete(f"/api/accounts/{r['id']}", headers=mum["h"]),
                      again=account(f"ad {n_}")(1000), mark=("accounts", "name", f"ac {n_}")))

    fid = db.sql("SELECT family_id FROM books WHERE id = %s", w["fbook"])[0]["family_id"]

    def full():  # no room for one more: refused under the family's lock, after the key was taken
        for i in range(40):
            db.sql("INSERT INTO family_members (id, family_id, display_name, kind) VALUES (%s, %s, %s, 'placeholder')",
                   str(uuid.uuid4()), fid, f"full {n_} {i}")
    _kids("k ")
    kid = Case("member", mum, "/api/family/placeholders", lambda n: {"display_name": f"k {n_} {n}"},
               {"display_name": f"k {n_} 1000"},
               lambda r: c.delete("/api/family/members/" + next(
                   m["id"] for m in r["members"] if m["display_name"] == f"k {n_} 1000"), headers=mum["h"]),
               spoil=full, mend=lambda: _kids(f"full {n_}"), mark=("family_members", "display_name", f"k {n_} 1000"))
    cases.append(kid)
    cases.append(Case("feedback", mum, "/api/feedback", lambda n: {"category": "bug", "message": f"fb {n_} {n}"},
                      {"category": "bug", "message": f"fb {n_} 1000", "rating": 9},
                      lambda r: db.sql("DELETE FROM feedback WHERE id = %s", r["id"]),
                      mark=("feedback", "message", f"fb {n_} 1000")))
    return cases


def _client():
    return httpx.Client(base_url=tf.BASE, timeout=60, verify=False)  # plain http: no certificates to load (seconds)


_shared = {}  # the people most sections share: {"c", "made", "w"}


def _drop_shared():
    if _shared:
        tf._cleanup_people(_shared["made"])
        _shared.clear()


def _run(body, own=False):
    """body(client, world), with people of its own when it changes who they are (`own`), else with the shared ones."""
    if not own:
        if not _shared:
            _shared.update(c=_client(), made=[])
            _shared["w"] = _world(_shared["c"], _shared["made"])
        if _shared["w"]:
            try:
                body(_shared["c"], _shared["w"])
            except Exception:
                _drop_shared()  # the next section starts from fresh ones
                raise
        return
    c, made = _client(), []
    try:
        w = _world(c, made)
        if w:
            body(c, w)
    finally:
        tf._cleanup_people(made)


def _in_thread(fn):
    """Runs fn(client) on its own thread; its Future."""
    def go():
        with _client() as cc:
            return fn(cc)
    ex = ThreadPoolExecutor(1)
    fut = ex.submit(go)
    ex.shutdown(wait=False)
    return fut


# ---------------------------------------------------------------------------------------------------------- twice
def section_twice():
    def body(c, w):
        def notices():
            return db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = ANY(%s)",
                          [w["mum"]["id"], w["dad"]["id"]])[0]["n"]
        firsts = []
        quiet = notices()
        for case in _cases(c, w):
            key, before = _key(), _state(w)
            r = case.send(c, key)
            after = _state(w)
            check(_saved(r) and any(_delta(before, after)), f"twice, {case.name}: a save with a key is stored",
                  (_show(r), _delta(before, after)))
            check(_keys_of(case.person) >= {key}, f"twice, {case.name}: the key is kept with it")
            firsts.append((case, key, r, before, after))
            if case.name == "member":
                continue  # its rows are counted below: a second member would change the first's answer
        time.sleep(1.0)  # what runs after an answer
        told = notices()
        check(told > quiet, "twice: the saves made notifications", (quiet, told))
        db.sql("UPDATE books SET ai_data_stale = false WHERE id = ANY(%s)", w["books"])
        for case, key, first, before, _ in firsts:
            now = _state(w)
            r = case.send(c, key)
            check(r.status_code == first.status_code, f"twice, {case.name}: the same save again is answered as saved",
                  _show(first, r))
            check(_saved(r) and r.json() == first.json(), f"twice, {case.name}: the answer is what the first one stored",
                  _show(first, r))
            check(_state(w) == now, f"twice, {case.name}: nothing more is stored, no balance moves",
                  _delta(now, _state(w)))
        time.sleep(1.0)
        check(notices() == told, "twice: a repeated save makes no notification", (told, notices()))
        stale = db.sql("SELECT id FROM books WHERE id = ANY(%s) AND ai_data_stale", w["books"])
        check(not stale, "twice: a repeated save doesn't mark the AI data stale", stale)

        entry, key, first, *_ = firsts[0]
        c.put(f"/api/transactions/{first.json()['id']}", headers=w["mum"]["h"], json={"amount": 1234})
        r = entry.send(c, key)
        check(_saved(r) and r.json()["amount"] == 1234 and r.json()["id"] == first.json()["id"],
              "twice, entry: edited since, the answer is the entry as it is now", _show(r))

        for case in _cases(c, w):
            base = _state(w)
            r1 = case.send(c)
            one = _delta(base, _state(w))
            r2 = case.send(c, body=case.again)
            two = _delta(base, _state(w))
            check(_saved(r1) and _saved(r2) and any(one) and two == _twice(one),
                  f"twice, {case.name}: without a key both are stored", (_show(r1, r2), one, two))
    _run(body)


# ------------------------------------------------------------------------------------------------------- conflict
def section_conflict():
    def body(c, w):
        cases = _cases(c, w)
        keys = {}
        for case in cases:
            keys[case.name] = key = _key()
            r = case.send(c, key)
            now = _state(w)
            other = case.send(c, key, case.body(2000))
            check(_saved(r) and _already(other), f"conflict, {case.name}: the key with other content is 409 already_saved",
                  _show(r, other))
            check(_state(w) == now, f"conflict, {case.name}: nothing is stored", _delta(now, _state(w)))
        by = {case.name: case for case in cases}
        now = _state(w)
        r = by["goal"].send(c, keys["entry"])
        check(_already(r) and _state(w) == now, "conflict: an entry's key on a goal is 409, nothing is stored", _show(r))
        plain = {"type": "outflow", "category_id": _cat(GROC)["id"], "date": DAY, "amount": 5, "currency": "mmk"}
        key = _key()
        r1 = c.post("/api/transactions", headers={**w["mum"]["h"], "Idempotency-Key": key}, json=plain)
        now = _state(w)
        r2 = c.post("/api/transactions", headers={**fd._fam(w["mum"]), "Idempotency-Key": key}, json=plain)
        check(_saved(r1) and _already(r2) and _state(w) == now,
              "conflict: the same entry with the same key in the family book is 409, nothing is stored", _show(r1, r2))
        r3 = c.post("/api/transactions", headers={**w["mum"]["h"], "Idempotency-Key": key},
                    json={**plain, "amount": 5.0, "description": None, "for_whom": None})
        check(_saved(r3) and r3.json()["id"] == r1.json()["id"],
              "conflict: the same content written another way (5.0, empty fields spelled out) is the same save", _show(r3))

        c.put("/api/auth/language", headers=w["mum"]["h"], json={"language": "my"})
        r = by["entry"].send(c, keys["entry"], by["entry"].body(3))
        text = r.json().get("detail", {}).get("message", "") if r.status_code == 409 else ""
        check(_already(r, "my") and any("က" <= ch <= "႟" for ch in text),
              "conflict: the message is in Myanmar for a person using Myanmar", _show(r))
        c.put("/api/auth/language", headers=w["mum"]["h"], json={"language": "en"})
    _run(body)


# -------------------------------------------------------------------------------------------------------- refused
def section_refused():
    def body(c, w):
        for case in _cases(c, w):
            key = _key()
            if case.spoil:
                case.spoil()
            now = _state(w)
            r = case.send(c, key, case.bad)
            check(400 <= r.status_code < 500 and not _already(r) and _state(w) == now,
                  f"refused, {case.name}: a wrong save is refused and stores nothing", (_show(r), _delta(now, _state(w))))
            check(key not in _keys_of(case.person), f"refused, {case.name}: it leaves no key")
            if case.mend:
                case.mend()
            now = _state(w)
            r = case.send(c, key)
            one = _delta(now, _state(w))
            check(_saved(r) and any(one) and key in _keys_of(case.person),
                  f"refused, {case.name}: corrected, it is stored with the same key", (_show(r), one))
    _run(body)


# -------------------------------------------------------------------------------------------------------- deleted
def section_deleted():
    def body(c, w):
        for case in _cases(c, w):
            key = _key()
            first = case.send(c, key)
            case.gone(first.json())
            now = _state(w)
            r = case.send(c, key)
            check(_saved(first) and _already(r) and _state(w) == now,
                  f"deleted, {case.name}: what was stored is gone, so the save again is 409 and stores nothing",
                  (_show(first, r), _delta(now, _state(w))))
        # one leg of a move with the family's wallet is gone (as when the family is deleted)
        move = next(x for x in _cases(c, w) if x.name == "family move")
        key = _key()
        first = move.send(c, key)
        db.sql("DELETE FROM transactions WHERE id = %s", first.json()["in_transaction_id"])
        r = move.send(c, key)
        check(_already(r), "deleted, family move: one side of it is gone: 409", _show(first, r))
    _run(body)


# ----------------------------------------------------------------------------------------------------------- race
def _together(calls):
    gate = threading.Barrier(len(calls))

    def go(call):
        with _client() as cc:
            cc.get("/api/app/config")  # connected before the start
            gate.wait(60)
            return call(cc)
    with ThreadPoolExecutor(len(calls)) as ex:
        return list(ex.map(go, calls))


def section_race():
    def body(c, w):
        for case in _cases(c, w):
            base = _state(w)
            case.send(c, body=case.again)
            one = _delta(base, _state(w))
            if case.name == "member":
                _kids("k ")
            now, key = _state(w), _key()
            answers = _together([lambda cc: case.send(cc, key)] * 3)
            check(all(_saved(r) and r.json() == answers[0].json() for r in answers),
                  f"race, {case.name}: three at once get the same answer", _show(*answers))
            check(_delta(now, _state(w)) == one, f"race, {case.name}: one is stored", (_delta(now, _state(w)), one))
        # many of one person's saves queue for the book without using up the database connections
        entry = _cases(c, w)[0]
        now, started = _state(w), time.time()
        answers = _together([lambda cc: entry.send(cc, _key())] * 30)
        rows = _delta(now, _state(w))[0]
        check(all(map(_saved, answers)) and rows == {"transactions": 30} and time.time() - started < 20,
              "race: 30 different saves of one person at once are all stored", (rows, time.time() - started))
    _run(body)


# -------------------------------------------------------------------------------------------------------- waiting
def _until_blocked(fut, by):
    """True once a request waits for the transaction of the connection `by`; False if it ended without."""
    for _ in range(750):
        if db.sql("SELECT 1 FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", by.info.backend_pid):
            return True
        if fut.done():
            return False
        time.sleep(0.02)
    return False


_INSERT_KEY = ("INSERT INTO saved_requests (user_id, key, request_hash, result, created_at) "
               "SELECT user_id, key, request_hash, result, created_at FROM jsonb_populate_record(NULL::saved_requests, %s)")


def section_waiting():
    from psycopg.types.json import Jsonb

    def body(c, w):
        with t.connect() as other:
            for case in _cases(c, w):
                # ---- the first one stored it but has not committed: its key is taken out and put back, uncommitted
                key = _key()
                first = case.send(c, key)
                row = db.sql("SELECT to_jsonb(s) AS row FROM saved_requests s WHERE user_id = %s AND key = %s",
                             case.person["id"], key)
                if not row:
                    check(False, f"waiting, {case.name}: setup, a stored key", _show(first))
                    continue
                db.sql("DELETE FROM saved_requests WHERE user_id = %s AND key = %s", case.person["id"], key)
                now = _state(w)
                other.execute("BEGIN")
                other.execute(_INSERT_KEY, (Jsonb(row[0]["row"]),))
                fut = _in_thread(lambda cc: case.send(cc, key))
                waited = _until_blocked(fut, other)
                during = _state(w)
                other.execute("COMMIT")
                r = fut.result(timeout=60)
                check(waited and during == now, f"waiting, {case.name}: the second save waits for the first", _show(r))
                check(_saved(r) and r.json() == first.json() and _state(w) == now,
                      f"waiting, {case.name}: the first commits: the second answers from it and stores nothing",
                      (_show(first, r), _delta(now, _state(w))))
            for case in _cases(c, w):
                # ---- the first one fails: the second is stored
                key, now = _key(), _state(w)
                other.execute("BEGIN")
                other.execute("INSERT INTO saved_requests (user_id, key, request_hash, result) VALUES (%s, %s, 'x', '{}')",
                              (case.person["id"], key))
                fut = _in_thread(lambda cc: case.send(cc, key))
                waited = _until_blocked(fut, other)
                other.execute("ROLLBACK")
                r = fut.result(timeout=60)
                check(waited and _saved(r) and any(_delta(now, _state(w))),
                      f"waiting, {case.name}: the first is rolled back: the second is stored", (waited, _show(r)))
    _run(body)


# -------------------------------------------------------------------------------------------------------- failure
def section_overtaken():
    """The first copy commits between the second's look for the key and its own checks."""
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    import save_once as so
    body = SimpleNamespace(model_dump=lambda **_: {"n": 1})

    def answer(stored_meanwhile):
        once, looks = so.SaveOnce({"_id": "p", "language": "en"}, _key(), "POST /x"), []

        async def get_saved(person, key):
            looks.append(key)
            return {"request_hash": once._hash, "result": {"id": "first"}} if stored_meanwhile and len(looks) > 1 else None

        async def write():
            raise HTTPException(422, "split_total")

        async def again(ids):
            return ids["id"]

        async def go():
            real, so.saved_requests_db = so.saved_requests_db, SimpleNamespace(get_saved=get_saved)
            try:
                return await once.answer(body, "b", write, again)
            except HTTPException as e:
                return e.status_code
            finally:
                so.saved_requests_db = real
        return asyncio.run(go())
    got = answer(True)
    check(got == "first", "overtaken: refused for what the same save has just stored: the first one's answer", got)
    got = answer(False)
    check(got == 422, "overtaken: a save refused for itself stays refused", got)


def section_failure():
    def body(c, w):
        tables = ("transactions", "goals", "goal_entries", "budgets", "accounts", "family_members", "feedback")
        db.sql("CREATE TABLE IF NOT EXISTS e2e_fail_save (mark text PRIMARY KEY)")
        db.sql("CREATE OR REPLACE FUNCTION e2e_fail_save_fn() RETURNS trigger AS $$ BEGIN "
               "IF EXISTS (SELECT 1 FROM e2e_fail_save f WHERE f.mark = to_jsonb(NEW) ->> TG_ARGV[0]) THEN "
               "RAISE EXCEPTION 'forced failure of a save'; END IF; RETURN NEW; END $$ LANGUAGE plpgsql")
        cases = _cases(c, w)
        columns = {case.mark[0]: case.mark[1] for case in cases}
        try:
            for table, column in columns.items():
                db.sql(f"CREATE TRIGGER e2e_fail_save_trg AFTER INSERT ON {table} FOR EACH ROW "
                       f"EXECUTE FUNCTION e2e_fail_save_fn('{column}')")
            for case in cases:
                key, now = _key(), _state(w)
                db.sql("INSERT INTO e2e_fail_save VALUES (%s)", case.mark[2])
                r = case.send(c, key)
                check(r.status_code == 500 and _state(w) == now and key not in _keys_of(case.person),
                      f"failure, {case.name}: the write fails after the key was taken: nothing is stored, no key is left",
                      (_show(r), _delta(now, _state(w))))
                db.sql("DELETE FROM e2e_fail_save")
                r = case.send(c, key)
                check(_saved(r) and any(_delta(now, _state(w))),
                      f"failure, {case.name}: the same key works afterwards", _show(r))
        finally:
            for table in tables:
                db.sql(f"DROP TRIGGER IF EXISTS e2e_fail_save_trg ON {table}")
            db.sql("DROP FUNCTION IF EXISTS e2e_fail_save_fn()")
            db.sql("DROP TABLE IF EXISTS e2e_fail_save")
    _run(body)


# ---------------------------------------------------------------------------------------------------------- locks
def section_locks():
    """Deleting an account locks the person's row, then their book: a save holding the book while it waits for the person
    would deadlock with it."""
    def body(c, w):
        with t.connect() as other:
            for case in _cases(c, w):
                key = _key()
                other.execute("BEGIN")
                other.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (case.person["id"],))
                fut = _in_thread(lambda cc: case.send(cc, key))
                waited = _until_blocked(fut, other)
                other.execute("SET LOCAL lock_timeout = '2s'")
                try:
                    other.execute("SELECT 1 FROM books WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (w["books"],))
                    other.execute("SELECT 1 FROM families WHERE id IN (SELECT family_id FROM books WHERE id = ANY(%s)) "
                                  "FOR UPDATE", (w["books"],))
                    free = True
                except Exception as e:  # noqa: BLE001  (lock_timeout, or the deadlock itself)
                    free = repr(e)[:200]
                other.execute("ROLLBACK")
                r = fut.result(timeout=60)
                check(waited and free is True and _saved(r), f"locks, {case.name}: while it waits for the person it holds "
                      "neither the book nor the family; then it is stored", (waited, free, _show(r)))
    _run(body)


# --------------------------------------------------------------------------------------------------------- people
def section_people():
    def body(c, w):
        mum, dad, loner = w["mum"], w["dad"], w["loner"]
        cases = {case.name: case for case in _cases(c, w)}

        # ---- another person's equal key
        key = _key()
        mine = cases["feedback"].send(c, key)
        theirs = c.post("/api/feedback", headers={**loner["h"], "Idempotency-Key": key}, json=cases["feedback"].body(1000))
        check(_saved(mine) and _saved(theirs) and theirs.json()["id"] != mine.json()["id"]
              and theirs.json()["user_id"] == loner["id"],
              "people: another person's save with the same key and content is stored as theirs", _show(mine, theirs))
        plain = {"type": "outflow", "category_id": _cat(GROC)["id"], "date": DAY, "amount": 5, "currency": "mmk"}
        key = _key()
        both = [c.post("/api/transactions", headers={**fd._fam(who), "Idempotency-Key": key}, json=plain)
                for who in (mum, dad, dad)]
        check(all(map(_saved, both)) and both[0].json()["id"] != both[1].json()["id"] == both[2].json()["id"],
              "people: two members with the same key in one family book each store their own", _show(*both))

        # ---- a contribution that reached the target
        gid = c.post("/api/goals", headers=mum["h"], json={"name": f"T {w['tag']}", "target_amount": 5000, "currency": "mmk",
                                                            "goal_type": "savings"}).json()["id"]
        key = _key()
        answers = [c.post(f"/api/goals/{gid}/contribute", headers={**mum["h"], "Idempotency-Key": key},
                          json={"amount": 5000}) for _ in range(2)]
        n = db.sql("SELECT count(*) AS n FROM goal_entries WHERE goal_id = %s", gid)[0]["n"]
        check(all(map(_saved, answers)) and answers[0].json() == answers[1].json() and n == 1
              and answers[1].json()["status"] == "achieved",
              "people: a repeated contribution that reached the target is answered as saved, once stored", _show(*answers))

        # ---- what takes no key: setting a balance and an edit write values, not additions
        before = _state(w)
        sets = [c.post(f"/api/accounts/{w['B']}/set-balance", headers=mum["h"], json={"balance": 123}) for _ in range(2)]
        rows, _ = _delta(before, _state(w))
        balance = _state(w)[1][w["B"]]
        check(all(map(_saved, sets)) and rows == {"transactions": 1} and balance == 123,
              "people: the same balance set twice makes one correction", (_show(*sets), rows, balance))
        eid = cases["entry"].send(c).json()["id"]
        edits = [c.put(f"/api/transactions/{eid}", headers=mum["h"], json={"amount": 444}) for _ in range(2)]
        before = _state(w)
        edits.append(c.put(f"/api/transactions/{eid}", headers=mum["h"], json={"amount": 444}))
        check(all(map(_saved, edits)) and _state(w) == before and edits[2].json()["amount"] == 444,
              "people: the same edit again changes nothing more", _show(*edits))

        # ---- the family is read-only since
        saves = {name: (_key(), cases[name]) for name in ("family bill", "family move", "member")}
        first = {name: case.send(c, key) for name, (key, case) in saves.items()}
        set_plan_sql(mum["id"], "free")
        now = _state(w)
        for name, (key, case) in saves.items():
            r = case.send(c, key)
            check(_saved(first[name]) and _saved(r), f"people, {name}: a read-only family still answers a save it has",
                  _show(first[name], r))
        r = cases["family bill"].send(c, _key())
        check(tf._code(r, 403, "family_read_only") and _state(w) == now,
              "people: it refuses a new one, and nothing was stored", _show(r))
        set_plan_sql(mum["id"], "plus", datetime.now(UTC) + timedelta(days=30))

        # ---- who left reads nothing from the family
        r = c.post("/api/moves", headers={**dad["h"], "Idempotency-Key": (mkey := _key())},
                   json=(mbody := {"from_account_id": w["P"], "to_account_id": w["wallet"], "amount": 9, "date": DAY}))
        left = c.post("/api/family/leave", headers=dad["h"])
        now = _state(w)
        bill = cases["family bill"].send(c, saves["family bill"][0])
        moved = c.post("/api/moves", headers={**dad["h"], "Idempotency-Key": mkey}, json=mbody)
        check(_saved(r) and _saved(left) and tf._code(bill, 409, "no_family") and _state(w) == now,
              "people: who left the family gets no_family for a save in its book", _show(r, left, bill))
        check(_already(moved), "people: ... and already_saved for a move with its wallet, without its ids", _show(moved))
    _run(body, own=True)


# ------------------------------------------------------------------------------------------------------------ key
def section_key():
    def body(c, w):
        cases = _cases(c, w)
        now = _state(w)
        for bad in ("a" * 15, "a" * 65, "a" * 16 + "!", "a" * 10 + " " + "a" * 10, "a" * 16 + "é", "a" * 8 + "." + "a" * 8, ""):
            r = c.post("/api/transactions", headers={**w["mum"]["h"], "Idempotency-Key": bad.encode("utf-8")},
                       json=cases[0].body(1000))
            check(r.status_code == 400, f"key: {bad!r} is 400", _show(r))
        for case in cases:
            r = case.send(c, "too short")
            check(r.status_code == 400, f"key, {case.name}: a malformed key is 400", _show(r))
        check(_state(w) == now, "key: a malformed key stores nothing", _delta(now, _state(w)))
        for good in ("aZ09-_" + "x" * 10, "b" * 64):
            r = cases[0].send(c, good)
            check(_saved(r) and good in _keys_of(w["mum"]), f"key: {len(good)} characters are accepted", _show(r))
        r = c.post("/api/transactions", headers={"Idempotency-Key": "short"}, json={})
        check(r.status_code in (401, 403), "key: a signed-out request is refused as such", _show(r))
        r = c.options("/api/transactions", headers={"Origin": "https://app.example.com",
                                                    "Access-Control-Request-Method": "POST",
                                                    "Access-Control-Request-Headers": "authorization,idempotency-key,x-book"})
        check(r.status_code == 200 and "idempotency-key" in r.headers.get("access-control-allow-headers", "").lower(),
              "key: a browser may send the header", (r.status_code, dict(r.headers)))
    _run(body)


# ----------------------------------------------------------------------------------------------------------- tidy
def section_tidy():
    def body(c, w):
        entry = _cases(c, w)[0]
        old, young = _key(), _key()
        for key, days in ((old, 7.1), (young, 6.9)):
            entry.send(c, key)
            db.sql("UPDATE saved_requests SET created_at = %s WHERE user_id = %s AND key = %s",
                   datetime.now(UTC) - timedelta(days=days), w["mum"]["id"], key)
        had = _keys_of(w["mum"])

        async def tidy_now():
            import tidy
            return await tidy.tidy_records(datetime.now(UTC))
        deleted = tf._backend_async(tidy_now)
        check({old, young} <= had and old not in _keys_of(w["mum"]) and young in _keys_of(w["mum"]) and deleted >= 1,
              "tidy: a key goes after 7 days, a younger one stays", (len(had), deleted))
        r = c.request("DELETE", "/api/auth/delete-account", headers=w["mum"]["h"], json={"password": "secret123"})
        check(r.status_code == 200 and not _keys_of(w["mum"]), "tidy: a person's keys go with their account", _show(r))
    _run(body, own=True)


# ------------------------------------------------------------------------------------------------------ migration
def section_migration():
    from plans_subscription_checks import head_revision
    head = head_revision()

    def there():
        with t.connect() as conn:
            return "saved_requests" in t.table_names(conn), t.current_revision(conn)
    check(there() == (True, head), "migration: the e2e database starts at head, with the table", there())
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok and there() == (False, REV_BEFORE), "migration: downgrade drops the table", (out, there()))
    finally:
        ok, out = t.alembic("upgrade", "head")
        check(ok and there() == (True, head), "migration: upgrade makes it again", (out, there()))
    columns = {r["column_name"]: (r["data_type"], r["is_nullable"]) for r in db.sql(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_name = 'saved_requests'")}
    check(columns == {"user_id": ("text", "NO"), "key": ("text", "NO"), "request_hash": ("text", "NO"),
                      "result": ("jsonb", "NO"), "created_at": ("timestamp with time zone", "NO")},
          "migration: the table's columns", columns)


SECTIONS = {"twice": section_twice, "conflict": section_conflict, "refused": section_refused, "deleted": section_deleted,
            "race": section_race, "waiting": section_waiting, "overtaken": section_overtaken,
            "failure": section_failure, "locks": section_locks,
            "people": section_people, "key": section_key, "tidy": section_tidy, "migration": section_migration}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        started = time.time()
        try:
            SECTIONS[name]()
        except Exception as e:  # noqa: BLE001  (one broken section must not hide the others)
            import traceback
            traceback.print_exc()
            check(False, f"{name}: the section ran to the end", repr(e))
        print(f"[INFO] {name}: {time.time() - started:.1f}s", flush=True)
    _drop_shared()
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
