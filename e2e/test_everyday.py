"""The everyday features, server side (docs/superpowers/specs/2026-12-27-everyday-features-design.md). One function per
section, called from main() (or only the sections named on the command line).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  search -- GET /api/transactions?search=: the description, the category's names in both languages, the account's name in a
    personal book only, an amount; % _ and \\ are ordinary characters; together with the other filters and paging.
  split -- POST /api/transactions/{id}/split: the parts, what each keeps, the refusals (total, count, moves, bills paid
    from a member's own account, rights, a read-only family), the key, two at once, changed meanwhile.
  alerts -- a split that puts money on a budgeted category sends the budget's alert.
  welcome -- welcome_done in the answers about the person, and POST /api/auth/welcome-done.
  migration -- down and up. Downgrades the SHARED e2e database and leaves it at head. Runs last.
"""
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_family_deletions as fd  # noqa: E402  (_setup, _account, _fam, _entry, _wallet, _race; runs stubenv)
from test_accounts import GROC, SALARY, _cat  # noqa: E402
from plan_fixture import set_plan_sql  # noqa: E402

import httpx  # noqa: E402

EATING = "outflow:food_daily_living/restaurants"
REV_BEFORE = "a7d4f2c9e6b1"  # the migration before the everyday features
NEW_USER_COLUMNS = {"welcome_done_at"}

tf, t = fd.tf, fd.t
db = tf.db
failures = 0


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _show(*responses):
    return [(r.status_code, r.text[:300]) for r in responses]


def _one(query, *params):
    rows = db.sql(query, *params)
    return rows[0] if rows else {}


def _run(body):
    """`body(c, tag, made, register)`, and the people (and families) it made are gone afterwards."""
    c = httpx.Client(base_url=tf.BASE, timeout=120)
    made, tag = [], uuid.uuid4().hex[:6]
    try:
        body(c, tag, made)
    finally:
        tf._cleanup_people(made)
        c.close()


def _post(c, headers, amount, description=None, category=GROC, **more):
    """A new entry; its id (None when it was refused)."""
    cat = _cat(category)
    r = c.post("/api/transactions", headers=headers, json={
        "type": cat["type"], "category_id": cat["id"], "date": "2027-01-10T09:30:00", "amount": amount, "currency": "mmk",
        "description": description, **more})
    if r.status_code != 200:
        print("  (an entry was refused)", _show(r))
    return r.json().get("id") if r.status_code == 200 else None


# --------------------------------------------------------------------------------------------------------- search
def section_search():
    def body(c, tag, made):
        w = fd._setup(c, tag, made)
        mum, dad = w["mum"], w["dad"]
        h = mum["h"]
        bank = fd._account(c, mum, f"Blue Bank {tag}")["id"]
        cash = fd._account(c, mum, f"Purse {tag}")["id"]
        ids = {
            "tea": _post(c, h, 4500, "Tea at Shwe Pu Zun", account_id=cash),
            "pct": _post(c, h, 700, "100% juice", account_id=cash),
            "under": _post(c, h, 701, "a_b", account_id=cash),
            "axb": _post(c, h, 702, "axb and 1000 juice", account_id=cash),
            "slash": _post(c, h, 703, "a\\b", account_id=cash),
            "my": _post(c, h, 704, "လက်ဖက်ရည် ၂ ခွက်", account_id=cash),
            "pay": _post(c, h, 1200000, None, SALARY, account_id=bank),
            "usd": _post(c, h, 12.5, "book", currency="usd"),
        }
        check(all(ids.values()), "search: setup", ids)
        names = {v: k for k, v in ids.items()}

        def found(text, headers=h, **params):
            r = c.get("/api/transactions", headers=headers, params={"search": text, "limit": 100, **params})
            return sorted(names.get(x["id"], x["id"]) for x in r.json()) if r.status_code == 200 else _show(r)

        def finds(text, want, why, **params):
            got = found(text, **params)
            check(got == sorted(want), f"search: {why}", got)

        everything = list(ids)
        finds("shwe pu", ["tea"], "part of a description, ignoring case")
        finds("  TEA at  ", ["tea"], "the text is trimmed")
        finds("tea zun", [], "the whole text is one phrase, not words")
        finds("%", ["pct"], "a percent sign is only itself")
        finds("a_b", ["under"], "an underscore is only itself")
        finds("a\\b", ["slash"], "a backslash is only itself")
        finds("\\", ["slash"], "a lone backslash is only itself")
        finds("လက်ဖက်", ["my"], "a Myanmar description")
        salary = _cat(SALARY)
        main = _one("SELECT name, name_my FROM categories WHERE id = %s", salary["parent_id"])
        for text, what in ((salary["name"].lower(), "the category's English name"), (salary["name_my"], "its Myanmar name"),
                           (main["name"].upper(), "the main category's English name"),
                           (main["name_my"], "the main category's Myanmar name")):
            finds(text, ["pay"], f"{what}")
        finds("blue bank", ["pay"], "the account's name in a personal book")

        for text in ("4500", "4,500", " 4 500 ", "4500.00", "Ks4,500", "4500 MMK", "4,500ကျပ်", "၄၅၀၀", "၄,၅၀၀ Ks"):
            finds(text, ["tea"], f"the amount written {text!r}")
        finds("12.5", ["usd"], "an amount with cents")
        finds("$12.50", ["usd"], "an amount with its sign")
        finds("450", [], "an amount is compared as a whole")
        finds("4,50", [], "a comma that is no thousands comma makes no amount")
        finds("5k", [], "k after a number is not taken for the kyat sign")
        finds("9" * 60, [], "a number too long for an amount finds nothing")
        finds("", everything, "an empty search is no search")
        finds("   ", everything, "a blank search is no search")
        r = c.get("/api/transactions", headers=h, params={"search": "tea\x00"})
        check(r.status_code == 400, "search: a zero byte is refused as everywhere (400)", _show(r))

        finds("juice", ["axb", "pct"], "together with the other filters", transaction_type="outflow",
              start_date="2027-01-01", end_date="2027-01-31", currency="mmk")
        finds("juice", [], "the other filters still leave out", currency="usd")
        first, second = (found("juice", limit=1, skip=n) for n in (0, 1))
        check(sorted(first + second) == ["axb", "pct"] and len(first) == 1, "search: paging runs over what was found",
              (first, second))
        r100, r101 = (c.get("/api/transactions", headers=h, params={"search": "x" * n + "  "}) for n in (100, 101))
        check(r100.status_code == 200 and r101.status_code == 422, "search: 100 characters are taken, 101 refused (422)",
              _show(r100, r101))

        # ---- the family's book: never by the name of anybody's own account, not even the payer's
        fam = fd._fam(mum)
        paid = _post(c, fam, 900, "school bus", account_id=bank)
        plain = _post(c, fd._fam(dad), 901, "rice")
        names.update({paid: "paid", plain: "plain"})
        r = c.get(f"/api/transactions/{paid}", headers=fam)
        check(paid and plain and r.json().get("paid_from_account_id") == bank, "search: setup, a bill Mum paid from her "
              "own account", _show(r))
        for who, headers in (("another member", fd._fam(dad)), ("the payer", fam)):
            got = found("blue bank", headers=headers)
            check(got == [], f"search: a family bill isn't found by the account it was paid from ({who})", got)
        wallet = fd._wallet(c, mum)[1]
        got = found(wallet, headers=fam)
        check(got == [], "search: nor by the family wallet's own name", got)
        check(found("school", headers=fam) == ["paid"] and found("901", headers=fam) == ["plain"],
              "search: the family book is searched by description and amount",
              (found("school", headers=fam), found("901", headers=fam)))
        check(found("rice") == [] and found("tea", headers=fam) == [], "search: only the request's own book",
              (found("rice"), found("tea", headers=fam)))
    _run(body)


# ---------------------------------------------------------------------------------------------------------- split
def _parts(*parts):
    """The body of a split from (amount, category key, note) tuples."""
    return {"parts": [{"amount": a, "category_id": _cat(key)["id"], "description": d} for a, key, d in parts]}


def _rows(book, *columns):
    """Every entry of the book as {id: row}."""
    return {r["id"]: r for r in db.sql("SELECT * FROM transactions WHERE book_id = %s", book)}


def _figures(c, headers, currency="mmk"):
    """The money figures an entry counts in, to compare before and after."""
    b = c.get("/api/dashboard/balance", headers=headers, params={"currency": currency}).json()
    return {k: v for k, v in b.items() if isinstance(v, (int, float))} | {
        "accounts": sorted((a["id"], a["balance"]) for a in c.get("/api/accounts", headers=headers).json().get("accounts", []))}


def _code_of(r):
    detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None
    return r.status_code, detail.get("code") if isinstance(detail, dict) else None


def section_split():
    def body(c, tag, made):
        from notification_service import NOTIFICATION_TRANSLATIONS as texts
        w = fd._setup(c, tag, made)
        mum, aunt, dad, mid = w["mum"], w["aunt"], w["dad"], w["mid"]
        h = mum["h"]
        cash = fd._account(c, mum, f"Purse {tag}")["id"]

        def split(entry, parts, headers=h, key=None):
            return c.post(f"/api/transactions/{entry}/split", json=parts,
                          headers={**headers, **({"Idempotency-Key": key} if key else {})})

        def unchanged(before, book, why, r, want):
            check(_code_of(r) == want and _rows(book) == before, f"split: {why} is refused {want}, nothing changed", _show(r))

        # ---- a plain split of a repeat's first entry
        tea = _post(c, h, 10000, "supermarket", account_id=cash,
                    recurrence={"enabled": True, "config": {"frequency": "monthly", "day_of_month": 10}})
        old = _rows(mum["book"])[tea]
        repeat = db.sql("SELECT * FROM repeats WHERE id = %s", old["repeat_id"])
        figures = _figures(c, h)
        db.sql("UPDATE books SET ai_data_stale = false WHERE id = %s", mum["book"])
        r = split(tea, _parts((6000, GROC, "rice"), (3000.5, EATING, "  "), (999.5, GROC, None)))
        parts = r.json().get("transactions", []) if r.status_code == 200 else []
        rows = _rows(mum["book"])
        check(r.status_code == 200 and [p["amount"] for p in parts] == [6000, 3000.5, 999.5] and parts[0]["id"] == tea
              and len({p["id"] for p in parts} & set(rows)) == 3 and len(rows) == 3,
              "split: the parts are answered in order, the entry itself first, the others added", _show(r))
        if len(parts) != 3:
            return
        check([p["description"] for p in parts] == ["rice", None, None]
              and [p["category_id"] for p in parts] == [_cat(k)["id"] for k in (GROC, EATING, GROC)],
              "split: each part has its own category and note (a blank note is none)", parts)
        same = ("book_id", "type", "date", "currency", "account_id", "added_by_member_id")
        check(all({k: rows[p["id"]][k] for k in same} == {k: old[k] for k in same} for p in parts),
              "split: every part has the entry's date, account, currency and type", parts)
        check(old["repeat_id"] and [rows[p["id"]]["repeat_id"] for p in parts] == [old["repeat_id"], None, None]
              and db.sql("SELECT * FROM repeats WHERE id = %s", old["repeat_id"]) == repeat,
              "split: only the first part keeps the repeat, and the repeat itself is as it was", parts)
        check(_figures(c, h) == figures, "split: no figure changes", (figures, _figures(c, h)))
        check(_one("SELECT ai_data_stale AS s FROM books WHERE id = %s", mum["book"]).get("s") is True,
              "split: the AI data is marked stale")
        single = c.get(f"/api/transactions/{parts[1]['id']}", headers=h)
        r = c.put(f"/api/transactions/{parts[1]['id']}", headers=h, json={"amount": 3000})
        check(single.json() == parts[1] and r.status_code == 200, "split: an added part is an entry like any other",
              _show(single, r))

        # ---- what is refused
        before = _rows(mum["book"])
        ok = _parts((4000, GROC, "a"), (2000, GROC, "b"))
        for amounts in ((4000, 1999.99), (4000, 2000.01), (4000, 1999.999, 0.001)):
            unchanged(before, mum["book"], f"parts of {amounts} for 6000",
                      split(tea, _parts(*((a, GROC, None) for a in amounts))), (422, "split_total"))
        r = split(tea, _parts((1, GROC, None), (2, GROC, None)))
        check(r.json()["detail"].get("message") == texts["en"].get("family_split_total_msg"), "split: with a message", _show(r))
        db.sql("UPDATE users SET language = 'my' WHERE id = %s", mum["id"])
        r = split(tea, _parts((1, GROC, None), (2, GROC, None)))
        db.sql("UPDATE users SET language = 'en' WHERE id = %s", mum["id"])
        check(r.json()["detail"].get("message") == texts["my"].get("family_split_total_msg", "none")
              != texts["en"].get("family_split_total_msg"), "split: in Myanmar for a Myanmar user", _show(r))
        for body_, why in ((_parts((6000, GROC, None)), "one part"),
                           (_parts(*[(500, GROC, None)] * 12), "twelve parts"), ({"parts": []}, "no part"), ({}, "no body"),
                           (_parts((7000, GROC, None), (-1000, GROC, None)), "a negative part"),
                           (_parts((6000, GROC, None), (0, GROC, None)), "a part of 0"),
                           (_parts((3000, GROC, None), (3000, SALARY, None)), "a category of the other type")):
            r = split(tea, body_)
            check(r.status_code == 422 and _rows(mum["book"]) == before, f"split: {why} is refused (422)", _show(r))
        r = split(tea, _parts(*[(600, GROC, None)] * 10))
        check(r.status_code == 200 and len(r.json()["transactions"]) == 10, "split: ten parts are taken", _show(r))
        r = split(str(uuid.uuid4()), ok)
        r2 = split(tea, _parts((500, GROC, None), (100, GROC, None)), headers=w["loner"]["h"])
        r3 = split(tea, _parts((500, GROC, None), (100, GROC, None)), headers=fd._fam(mum))
        check([x.status_code for x in (r, r2, r3)] == [404] * 3, "split: an entry that isn't in the request's book is 404",
              _show(r, r2, r3))

        # ---- a hidden category the entry already has may stay, another may not
        hidden = _cat(EATING)["id"]
        own = _post(c, h, 1000, "own", EATING, account_id=cash)
        other = _post(c, h, 1000, "other", account_id=cash)
        db.sql("UPDATE categories SET hidden = true WHERE id = %s", hidden)
        try:
            r = split(own, _parts((400, EATING, None), (600, GROC, None)))
            r2 = split(other, _parts((400, GROC, None), (600, EATING, None)))
        finally:
            db.sql("UPDATE categories SET hidden = false WHERE id = %s", hidden)
        check(r.status_code == 200 and _code_of(r2) == (422, "category_hidden"),
              "split: the entry's own category may stay though it is hidden now, another hidden one is refused", _show(r, r2))

        # ---- an inflow whose money goals hold
        pay = _post(c, h, 500000, "pay", SALARY, account_id=cash)
        g = c.post("/api/goals", headers=h, json={"name": f"G {tag}", "target_amount": 900000, "goal_type": "savings",
                                                  "currency": "mmk", "initial_contribution": 480000})
        less = c.put(f"/api/transactions/{pay}", headers=h, json={"amount": 200000})
        check(g.status_code in (200, 201) and less.status_code == 400, "split: setup, a goal holds nearly all of the inflow",
              _show(g, less))
        figures = _figures(c, h)
        r = split(pay, _parts((200000, SALARY, "salary"), (300000, SALARY, "bonus")))
        check(r.status_code == 200 and _figures(c, h) == figures, "split: an inflow whose money goals hold can be split, the "
              "available balance stays", (_show(r), figures, _figures(c, h)))

        # ---- money moves
        bank = fd._account(c, mum, f"Bank {tag}")["id"]
        mv = c.post("/api/moves", headers=h, json={"from_account_id": cash, "to_account_id": bank, "amount": 700,
                                                   "date": "2027-01-10T09:30:00"})
        before = _rows(mum["book"])
        legs = [i for i, x in before.items() if x["move_id"]]
        check(mv.status_code == 200 and len(legs) == 2, "split: setup, a money move", _show(mv))
        for leg in legs:
            cat = _one("SELECT key FROM categories WHERE id = %s", before[leg]["category_id"])["key"]
            key = GROC if before[leg]["type"] == "outflow" else SALARY
            unchanged(before, mum["book"], f"a leg of a move ({cat})", split(leg, _parts((400, key, None), (300, key, None))),
                      (422, "split_not_possible"))

        # ---- the family book
        fam, dfam, afam = fd._fam(mum), fd._fam(dad), fd._fam(aunt)
        bill = _post(c, dfam, 9000, "market", for_whom=[mid["kid"], mid["mum"]])
        before = _rows(w["fbook"])
        halves = _parts((4000, GROC, "x"), (5000, GROC, "y"))
        for who, headers in (("the owner", fam), ("an admin", afam)):
            unchanged(before, w["fbook"], f"an entry Dad added, by {who}", split(bill, halves, headers=headers),
                      (403, "not_allowed"))
        r = split(bill, halves, headers=dfam)
        got = r.json().get("transactions", []) if r.status_code == 200 else []
        check(len(got) == 2 and all(p["added_by"] == {"member_id": mid["dad"], "display_name": "Dad"}
                                    and sorted(p["for_whom"]) == sorted([mid["kid"], mid["mum"]])
                                    and p["account_id"] == before[bill]["account_id"] for p in got),
              "split: Dad splits his own; both parts are his and for the same people", _show(r))

        dcash = fd._account(c, dad, f"Dad purse {tag}")["id"]
        own_bill = _post(c, dfam, 8000, "fees", account_id=dcash)
        before, private = _rows(w["fbook"]), _rows(dad["book"])
        r = split(own_bill, _parts((3000, GROC, None), (5000, GROC, None)), headers=dfam)
        unchanged(before, w["fbook"], "a bill paid from the payer's own account", r, (422, "split_not_possible"))
        check(_rows(dad["book"]) == private, "split: and the payment in the payer's book is as it was")
        r = split(own_bill, _parts((3000, GROC, None), (5000, GROC, None)), headers=fam)
        check(_code_of(r) == (403, "not_allowed"), "split: somebody else is told only that they may not change it", _show(r))

        # who left: an admin may split it, and it stays theirs
        gone = _post(c, dfam, 700, "old", for_whom=[mid["dad"]])
        c.delete(f"/api/family/members/{mid['dad']}", headers=h)
        r = split(gone, _parts((300, GROC, None), (400, GROC, None)), headers=fam)
        got = r.json().get("transactions", []) if r.status_code == 200 else []
        check(len(got) == 2 and all((p["added_by"] or {}).get("member_id") == mid["dad"] and p["for_whom"] == [mid["dad"]]
                                    for p in got), "split: an entry of a member who left, by the owner: it stays theirs",
              _show(r))
        mine = _post(c, fam, 700, "ro")
        set_plan_sql(mum["id"], "free", None)
        before = _rows(w["fbook"])
        r = split(mine, _parts((300, GROC, None), (400, GROC, None)), headers=fam)
        unchanged(before, w["fbook"], "an entry of a read-only family", r, (403, "family_read_only"))

        # ---- the same key again, and two at once
        one = _post(c, h, 1000, "once", account_id=cash)
        key, content = uuid.uuid4().hex, _parts((400, GROC, "p"), (600, GROC, "q"))
        first, again = split(one, content, key=key), split(one, content, key=key)
        n = len(_rows(mum["book"]))
        other = split(one, _parts((100, GROC, "p"), (300, GROC, "q")), key=key)
        check(first.status_code == 200 and again.status_code == 200 and first.json() == again.json()
              and _code_of(other) == (409, "already_saved") and len(_rows(mum["book"])) == n,
              "split: the same key again gives the first answer; with other parts 409 already_saved", _show(first, again, other))
        c.delete(f"/api/transactions/{first.json()['transactions'][1]['id']}", headers=h)
        r = split(one, content, key=key)
        check(_code_of(r) == (409, "already_saved"), "split: a part deleted since: 409 already_saved", _show(r))
        bad = _post(c, h, 1000, "bad", account_id=cash)
        key = uuid.uuid4().hex
        r, r2 = split(bad, _parts((1, GROC, None), (2, GROC, None)), key=key), split(bad, content, key=key)
        check((r.status_code, r2.status_code) == (422, 200), "split: a refused split leaves no key", _show(r, r2))

        for same_key in (True, False):
            for _ in range(4):
                tid = _post(c, h, 1000, "race", account_id=cash)
                n = len(_rows(mum["book"]))
                keys = [uuid.uuid4().hex] * 2 if same_key else [uuid.uuid4().hex, uuid.uuid4().hex]
                a, b = fd._race(*(("POST", f"/api/transactions/{tid}/split", {**h, "Idempotency-Key": k}, content)
                                  for k in keys))
                added = len(_rows(mum["book"])) - n
                total = sum(x["amount"] for x in _rows(mum["book"]).values() if x["description"] in ("p", "q", "race"))
                if same_key:
                    good = a.status_code == b.status_code == 200 and a.json() == b.json()
                else:
                    good = sorted(x.status_code for x in (a, b)) in ([200, 409], [200, 422]) and (
                        {_code_of(x)[1] for x in (a, b)} <= {None, "entry_changed", "split_total"})
                if not (good and added == 1):
                    break
            check(good and added == 1, "split: two at once, " + ("the same save: one split, the same answer twice" if same_key
                  else "two devices: one split, the other refused"), (_show(a, b), added, total))
        check(_one("SELECT sum(amount) AS s FROM transactions WHERE book_id = %s AND description IN ('p', 'q', 'race')",
                   mum["book"])["s"] is not None and not _one(
            "SELECT 1 AS x FROM transactions WHERE book_id = %s AND description = 'race'", mum["book"]),
              "split: every raced entry was split")

        # changed while the split waited: the amount it was made for is no longer the entry's
        tid = _post(c, h, 1000, "held", account_id=cash)
        with t.connect() as conn, ThreadPoolExecutor(1) as ex:
            with conn.transaction():
                conn.execute("SELECT 1 FROM books WHERE id = %s FOR UPDATE", (mum["book"],))
                fut = ex.submit(lambda: httpx.post(f"{tf.BASE}/api/transactions/{tid}/split", headers=h, json=content,
                                                   timeout=60))
                time.sleep(3)
                conn.execute("UPDATE transactions SET amount = 900, updated_at = now() WHERE id = %s", (tid,))
            r = fut.result(timeout=60)
        check(_code_of(r) == (409, "entry_changed") and float(_rows(mum["book"])[tid]["amount"]) == 900,
              "split: an entry changed meanwhile is 409 entry_changed, nothing written", _show(r))
    _run(body)


def section_split_alerts():
    """A budget the split fills sends its alert."""
    def body(c, tag, made):
        u = tf._registrar(c, tag, made)("Bud", "plus")
        h = u["h"]
        today = datetime.now(UTC).date()
        r = c.post("/api/budgets", headers=h, json={
            "name": f"B {tag}", "period": "monthly", "start_date": today.isoformat(), "currency": "mmk", "total_budget": 1000,
            "category_budgets": [{"category_id": _cat(EATING)["id"], "allocated_amount": 1000}]})
        tid = _post(c, h, 5000, "all", date=f"{today}T09:30:00")
        alerts = "SELECT count(*) AS n FROM notifications WHERE user_id = %s AND type = 'budget_exceeded'"
        check(r.status_code in (200, 201) and tid and _one(alerts, u["id"])["n"] == 0, "alerts: setup", _show(r))
        r = c.post(f"/api/transactions/{tid}/split", headers=h, json=_parts((3000, GROC, None), (2000, EATING, None)))
        n = 0
        for _ in range(40):
            n = _one(alerts, u["id"])["n"]
            if n:
                break
            time.sleep(0.25)
        check(r.status_code == 200 and n >= 1, "alerts: a part that goes over its budget sends the alert", (_show(r), n))
    _run(body)


# -------------------------------------------------------------------------------------------------------- welcome
def section_welcome():
    def body(c, tag, made):
        email = f"welcome-{tag}@example.com"
        r = c.post("/api/auth/register", json={"name": "Wel", "email": email, "password": "secret123"})
        uid = _one("SELECT id FROM users WHERE email = %s", email).get("id")
        made.append(uid)
        check(r.json().get("user", {}).get("welcome_done") is False, "welcome: a new person's register answer says false",
              _show(r))
        db.sql("UPDATE users SET is_verified = true WHERE id = %s", uid)

        def sign_in():
            return c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()
        first = sign_in()
        h = {"Authorization": f"Bearer {first['access_token']}"}

        def me():
            return c.get("/api/auth/me", headers=h).json().get("welcome_done")
        check(first["user"].get("welcome_done") is False and me() is False, "welcome: and so do sign-in and /me", first)
        r = c.post("/api/auth/welcome-done")
        check(r.status_code in (401, 403) and me() is False, "welcome: marking it needs a sign-in", _show(r))
        r = c.post("/api/auth/welcome-done", headers=h)
        at = _one("SELECT welcome_done_at AS a FROM users WHERE id = %s", uid)["a"]
        check(r.status_code == 200 and r.json().get("welcome_done") is True and me() is True
              and sign_in()["user"].get("welcome_done") is True and at is not None,
              "welcome: marked done, everywhere the person is answered", _show(r))
        r = c.post("/api/auth/welcome-done", headers=h)
        check(r.status_code == 200 and r.json().get("welcome_done") is True
              and _one("SELECT welcome_done_at AS a FROM users WHERE id = %s", uid)["a"] == at,
              "welcome: marking it again is fine and changes nothing", _show(r))
        r = c.put("/api/auth/currency", headers=h, json={"default_currency": "usd"})
        check(r.json().get("welcome_done") is True, "welcome: another change answers it too", _show(r))
    _run(body)


# ------------------------------------------------------------------------------------------------------ migration
def section_migration():
    """The migrations down and up again. Downgrades the SHARED e2e database and leaves it at head."""
    from plans_subscription_checks import head_revision
    head = head_revision()
    uid = f"ev-{uuid.uuid4().hex[:8]}"

    def at():
        with t.connect() as conn:
            return t.current_revision(conn), sorted(t.column_names(conn, "users") & NEW_USER_COLUMNS)
    check(at() == (head, sorted(NEW_USER_COLUMNS)), "migration: the e2e database starts at head, with the columns", at())
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok and at() == (REV_BEFORE, []), "migration: downgrade drops the columns", (out, at()))
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'Old', %s, 'x')", uid, f"{uid}@example.com")
    finally:
        ok, out = t.alembic("upgrade", "head")
        check(ok and at() == (head, sorted(NEW_USER_COLUMNS)), "migration: upgrade brings them back", (out, at()))
    row = _one("SELECT * FROM users WHERE id = %s", uid)
    check(row.get("welcome_done_at") is not None, "migration: everybody who exists has seen the welcome guide", row)
    db.sql("DELETE FROM users WHERE id = %s", uid)


SECTIONS = {"search": section_search, "split": section_split, "alerts": section_split_alerts, "welcome": section_welcome,
            "migration": section_migration}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        try:
            SECTIONS[name]()
        except Exception as e:  # noqa: BLE001  (one broken section must not hide the others)
            import traceback
            traceback.print_exc()
            check(False, f"{name}: the section ran to the end", repr(e))
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
