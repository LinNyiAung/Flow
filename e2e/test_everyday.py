"""The everyday features, server side (docs/superpowers/specs/2026-12-27-everyday-features-design.md). One function per
section, called from main() (or only the sections named on the command line).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  search -- GET /api/transactions?search=: the description, the category's names in both languages, the account's name in a
    personal book only, an amount; % _ and \\ are ordinary characters; together with the other filters and paging.
  split -- POST /api/transactions/{id}/split: the parts, what each keeps, the refusals (total, count, moves, bills paid
    from a member's own account, rights, a read-only family), the key, two at once, changed meanwhile.
  split_order -- the parts in the list, when they count as added, and a split that breaks off in the middle.
  alerts -- a split that puts money on a budgeted category sends the budget's alert.
  welcome -- welcome_done in the answers about the person, and POST /api/auth/welcome-done.
  reminder_setting -- daily_reminder_time in the notification preferences; turned on, it starts today or tomorrow.
  reminder -- the daily reminder on each person's clock: once a day, zones, who added something today, suspended people,
    a failed run, people asked for in batches.
  reminder_today -- on the real clock: never two notices for one day, and a split isn't something added.
  export -- GET /api/reports/export.xlsx: the rows, the language, text that looks like a formula, a family's book, the
    plan, 10,000 entries and one more.
  screens -- a payment screenshot through the photo route: the account of the app, money in, a failed payment, the prompt.
  several -- batch-create with 50 entries and one save key, and a new entry's split through it.
  migration -- down and up. Downgrades the SHARED e2e database and leaves it at head. Runs last.
"""
import io
import os
import sys
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_family_deletions as fd  # noqa: E402  (_setup, _account, _fam, _entry, _wallet, _race; runs stubenv)
from test_accounts import GROC, SALARY, _cat  # noqa: E402
from app_clock import app_today  # noqa: E402
from plan_fixture import set_plan_sql  # noqa: E402
import test_calendar_dates as tc  # noqa: E402  (_ticks, _runs, _at)

import httpx  # noqa: E402

EATING = "outflow:food_daily_living/restaurants"
REV_BEFORE = "a7d4f2c9e6b1"  # the migration before the everyday features
NEW_USER_COLUMNS = {"welcome_done_at", "daily_reminder_time", "daily_reminder_set_at"}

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
def _search_sql(book, text):
    """The statements a search with account names sends, as (SQL, its values)."""
    async def go():
        from sql import transactions as transactions_db
        real, seen = transactions_db.fetch_all, []

        async def fetch_all(stmt, *args, **kwargs):
            compiled = stmt.compile()
            seen.append((" ".join(str(compiled).split()), list(compiled.params.values())))
            return await real(stmt, *args, **kwargs)
        transactions_db.fetch_all = fetch_all
        try:
            await transactions_db.find_transactions(book, search=text, search_accounts=True)
        finally:
            transactions_db.fetch_all = real
        return seen
    return tf._backend_async(go)


def section_search():
    def body(c, tag, made):
        w = fd._setup(c, tag, made)
        mum, dad = w["mum"], w["dad"]
        h = mum["h"]
        # No random code in these names: it can hold the digits searched for.
        bank = fd._account(c, mum, "Blue Bank")["id"]
        cash = fd._account(c, mum, "Purse")["id"]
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
        seen = _search_sql(mum["book"], "blue bank")
        check(any("accounts.book_id = " in q and mum["book"] in values for q, values in seen),
              "search: only the book's own accounts are looked at", seen)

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
                for _ in range(300):  # until the split waits for the book, however slow the computer is
                    if _one("SELECT 1 AS x FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                            conn.info.backend_pid):
                        break
                    time.sleep(0.1)
                conn.execute("UPDATE transactions SET amount = 900, updated_at = now() WHERE id = %s", (tid,))
            r = fut.result(timeout=60)
        check(_code_of(r) == (409, "entry_changed") and float(_rows(mum["book"])[tid]["amount"]) == 900,
              "split: an entry changed meanwhile is 409 entry_changed, nothing written", _show(r))
    _run(body)


def section_split_order():
    """What the added parts are in the list, and a split that breaks off in the middle of its write."""
    def body(c, tag, made):
        w = fd._setup(c, tag, made)
        mum, h = w["mum"], w["mum"]["h"]
        old = _post(c, h, 6000, "old")
        added = datetime.now(UTC) - timedelta(days=9)
        db.sql("UPDATE transactions SET created_at = %s, updated_at = %s WHERE id = %s", added, added, old)
        r = c.post(f"/api/transactions/{old}/split", headers=h, json=_parts(*((1000, GROC, f"part {n}") for n in range(6))))
        sent = [x["id"] for x in r.json().get("transactions", [])]
        listed = [x["id"] for x in c.get("/api/transactions", headers=h).json()]
        check(len(sent) == 6 and listed == sent, "split: the list has the parts in the order they were sent",
              ([sent.index(i) if i in sent else i for i in listed]))
        rows = _rows(mum["book"])
        check(all(timedelta(0) <= added - rows[i]["created_at"] < timedelta(seconds=1)
                  and rows[i]["updated_at"] > added + timedelta(days=8) for i in sent),
              "split: the parts were added when the entry was, and changed now",
              [(rows[i]["created_at"], rows[i]["updated_at"]) for i in sent])

        # ---- the last step of the write fails: nothing of it stays, not even the key
        entry = _post(c, h, 900, "whole")
        before, key = _rows(mum["book"]), str(uuid.uuid4())
        parts = _parts((500, GROC, "a"), (400, EATING, "b"))

        async def breaks_off():
            import main
            from sql import books as books_db
            real, calls = books_db.mark_ai_data_stale, []

            async def fails(*args, **kwargs):
                calls.append(args)
                raise RuntimeError("the last step fails")
            books_db.mark_ai_data_stale = fails
            try:
                async with httpx.AsyncClient(base_url="http://e2e", transport=httpx.ASGITransport(
                        app=main.app, raise_app_exceptions=False)) as inside:
                    return [(await inside.post(f"/api/transactions/{entry}/split", json=parts, headers={**h, **more})).status_code
                            for more in ({}, {"Idempotency-Key": key})], len(calls)
            finally:
                books_db.mark_ai_data_stale = real
        got = tf._backend_async(breaks_off)
        check(got == ([500, 500], 2) and _rows(mum["book"]) == before,
              "split: a failure after the parts are written leaves the entry whole", got)
        r = c.post(f"/api/transactions/{entry}/split", headers={**h, "Idempotency-Key": key}, json=parts)
        check(r.status_code == 200 and len(_rows(mum["book"])) == len(before) + 1, "split: and the same key then works", _show(r))
    _run(body)


def section_split_alerts():
    """A budget the split fills sends its alert."""
    def body(c, tag, made):
        u = tf._registrar(c, tag, made)("Bud", "plus")
        h = u["h"]
        today = app_today()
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


# ----------------------------------------------------------------------------------------------------- reminder
JOB = "daily_reminder"
YANGON, NEW_YORK, KATHMANDU = "Asia/Yangon", "America/New_York", "Asia/Kathmandu"  # Kathmandu: +5:45


def _set_reminder(uid, at, since, zone=YANGON):
    """The person's reminder as it is stored, set at the instant `since`."""
    db.sql("UPDATE users SET daily_reminder_time = %s, daily_reminder_set_at = %s, timezone = %s WHERE id = %s",
           at, since if at else None, zone, uid)


def _reminded(uid):
    return db.sql("SELECT title, message, book_id FROM notifications WHERE user_id = %s AND type = %s", uid, JOB)


def _added(tid, when):
    """The entry was added at the instant `when`."""
    db.sql("UPDATE transactions SET created_at = %s WHERE id = %s", when, tid)


def section_reminder_setting():
    def body(c, tag, made):
        u = tf._registrar(c, tag, made)("Set", "free")
        h, url = u["h"], "/api/notifications/preferences"

        def stored():
            return _one("SELECT daily_reminder_time AS at, daily_reminder_set_at AS since FROM users WHERE id = %s", u["id"])
        r = c.get(url, headers=h)
        check(r.status_code == 200 and "daily_reminder_time" in r.json() and r.json()["daily_reminder_time"] is None,
              "reminder: off for a new person", _show(r))
        r = c.put(url, headers=h, json={"preferences": {"goal_progress": False}, "daily_reminder_time": "20:05"})
        check(r.status_code == 200 and r.json()["daily_reminder_time"] == "20:05"
              and r.json()["preferences"]["goal_progress"] is False
              and c.get(url, headers=h).json()["daily_reminder_time"] == "20:05",
              "reminder: turned on together with another preference", _show(r))
        first = stored()
        r = c.put(url, headers=h, json={"preferences": {"goal_progress": True}})
        check(r.json().get("daily_reminder_time") == "20:05" and stored() == first,
              "reminder: an older app's save, without the field, leaves it", _show(r))
        r = c.put(url, headers=h, json={"daily_reminder_time": "20:05"})
        check(r.status_code == 200 and stored() == first and r.json()["preferences"]["goal_progress"] is True,
              "reminder: the field alone is enough, and the same time again is no change", _show(r))
        for bad in ("24:00", "7:30", "20:60", "", "20:05:00", "20.05", 5, True, "၂၀:၀၅", "20:05\n"):
            r = c.put(url, headers=h, json={"preferences": {"goal_progress": False}, "daily_reminder_time": bad})
            check(r.status_code == 422 and stored() == first
                  and c.get(url, headers=h).json()["preferences"]["goal_progress"] is True,
                  f"reminder: the time {bad!r} is refused (422), nothing saved", _show(r))
        r = c.put(url, headers=h, json={"daily_reminder_time": "07:30"})
        check(r.json().get("daily_reminder_time") == "07:30" and stored()["since"] > first["since"],
              "reminder: moved to another time", _show(r))
        r = c.put(url, headers=h, json={"daily_reminder_time": None})
        check(r.status_code == 200 and r.json()["daily_reminder_time"] is None and stored() == {"at": None, "since": None},
              "reminder: null turns it off", _show(r))
        c.put(url, headers=h, json={"daily_reminder_time": "20:00"})
        r = c.post(f"{url}/reset", headers=h)
        check(r.status_code == 200 and stored() == {"at": None, "since": None},
              "reminder: the default is off, so a reset turns it off", _show(r))
        check(tf._violates("UPDATE users SET daily_reminder_time = '20:00' WHERE id = %s", u["id"]) == "CheckViolation",
              "reminder: a time without when it was set can't be stored")

        # ---- turned on now: today only when the time is still to come. A zone where it is the middle of the day.
        zone = next(z for z in (YANGON, "UTC", NEW_YORK) if 1 <= datetime.now(ZoneInfo(z)).hour <= 22)
        db.sql("UPDATE users SET timezone = %s, timezone_changed_at = now() WHERE id = %s", zone, u["id"])
        today = datetime.now(ZoneInfo(zone)).date()
        due = [tc._at(d, hh, mm, ZoneInfo(zone)) for d, hh, mm in
               ((today, 23, 45), (today + timedelta(days=1), 0, 0), (today + timedelta(days=1), 23, 45))]

        def runs(at):
            db.sql("DELETE FROM local_job_runs WHERE subject_id = %s AND job = %s", u["id"], JOB)
            c.put(url, headers=h, json={"daily_reminder_time": None})
            r = c.put(url, headers=h, json={"daily_reminder_time": at})
            return r.status_code, tc._runs(tc._ticks(due, people=(u["id"],)), JOB)
        got = runs("00:00")
        check(got == (200, [0, 1, 0]), "reminder: a time that has passed already today starts tomorrow", got)
        got = runs("23:45")
        check(got == (200, [1, 0, 1]), "reminder: a time still to come starts today", got)
    _run(body)


def section_reminder():
    def body(c, tag, made):
        from notification_service import NOTIFICATION_TRANSLATIONS as texts
        w = fd._setup(c, tag, made)
        mum, aunt, dad, loner, oscar = (w[k] for k in ("mum", "aunt", "dad", "loner", "oscar"))
        everybody = (mum, aunt, dad, loner, oscar)
        ids = tuple(p["id"] for p in everybody)
        yangon = ZoneInfo(YANGON)
        # Days still to come: the stub server's own ticks run on the real clock and don't touch them.
        day = datetime.now(yangon).date() + timedelta(days=2)
        before = tc._at(day - timedelta(days=1), 12, 0, yangon)

        def reset(at="20:00", zone=YANGON, since=None):
            for i in ids:
                _set_reminder(i, at, since or before, zone)
            db.sql("DELETE FROM notifications WHERE user_id = ANY(%s) AND type = %s", list(ids), JOB)
            db.sql("DELETE FROM local_job_runs WHERE subject_id = ANY(%s) AND job = %s", list(ids), JOB)

        def tick(*clock, people=ids, zone=yangon):
            """The runs of the job at each (days from `day`, hours, minutes) on the clock of `zone`."""
            return tc._runs(tc._ticks([tc._at(day + timedelta(days=d), hh, mm, zone) for d, hh, mm in clock],
                                      people=people), JOB)

        def told(*people):
            return [len(_reminded(p["id"])) for p in people or everybody]

        # ---- once a day, from the time on
        reset()
        _set_reminder(oscar["id"], None, None)
        db.sql("UPDATE users SET language = 'my' WHERE id = %s", dad["id"])
        got = tick((0, 19, 45), (0, 20, 0), (0, 20, 15), (0, 23, 45), (1, 19, 45), (1, 20, 0))
        check(got == [0, 4, 0, 0, 0, 4] and told() == [2, 2, 2, 2, 0], "reminder: once a day from the person's time on; "
              "nobody who has it off", (got, told()))
        en, my = (_reminded(p["id"])[0] for p in (mum, dad))
        check(en == {"title": texts["en"].get("daily_reminder_title"), "message": texts["en"].get("daily_reminder_msg"),
                     "book_id": None}
              and my == {"title": texts["my"].get("daily_reminder_title"), "message": texts["my"].get("daily_reminder_msg"),
                         "book_id": None} and en["title"] == "Did you spend anything today?" and my["title"] != en["title"],
              "reminder: the text in the person's language", (en, my))
        shown = c.get("/api/notifications", headers=mum["h"]).json()
        check([n["type"] for n in shown if n["title"] == en["title"]] == [JOB] * 2, "reminder: the bell lists it as its type",
              shown[:2])

        # ---- a late tick, a server that was down over midnight
        reset()
        got = tick((0, 22, 30), (1, 0, 15), (1, 20, 0), people=(mum["id"],))
        check(got == [1, 0, 1], "reminder: a late tick still sends that day's, never yesterday's", got)
        reset(at="23:50")
        got = tick((0, 23, 30), (0, 23, 45), (1, 0, 0), (1, 23, 45), people=(mum["id"],))
        check(got == [0, 1, 0, 1], "reminder: a time after the day's last tick goes with that tick", got)
        reset(at="20:07")
        got = tick((0, 20, 0), (0, 20, 15), people=(mum["id"],))
        check(got == [0, 1], "reminder: a time between two ticks goes with the next one", got)

        # ---- each on their own clock
        reset()
        _set_reminder(aunt["id"], "20:00", before, NEW_YORK)
        _set_reminder(dad["id"], "20:00", before, KATHMANDU)
        three = (mum["id"], aunt["id"], dad["id"])
        at_home = [tick((0, 20, 0), people=three, zone=ZoneInfo(z)) for z in (YANGON, KATHMANDU, NEW_YORK)]
        check(at_home == [[1], [1], [1]] and told(mum, aunt, dad) == [1, 1, 1],
              "reminder: 20:00 is 20:00 on each person's own clock", (at_home, told(mum, aunt, dad)))
        # the same date begins again further west: still once
        db.sql("UPDATE users SET timezone = %s WHERE id = %s", NEW_YORK, mum["id"])
        got = tick((0, 20, 0), (1, 20, 0), people=(mum["id"],), zone=ZoneInfo(NEW_YORK))
        check(got == [0, 1], "reminder: a changed zone sends no second one for the same date, and goes on in the new zone", got)

        # ---- moved on a day it was sent already, or turned off and on
        reset()
        got = tick((0, 20, 0), people=(mum["id"],))
        _set_reminder(mum["id"], "21:00", tc._at(day, 20, 30, yangon))
        got += tick((0, 21, 0), (1, 20, 0), (1, 21, 0), people=(mum["id"],))
        check(got == [1, 0, 0, 1], "reminder: moved to later on a day it was sent, the next is tomorrow", got)
        reset()
        _set_reminder(mum["id"], "19:00", tc._at(day, 19, 30, yangon))
        got = tick((0, 19, 45), (0, 20, 0), (0, 23, 45), (1, 19, 0), people=(mum["id"],))
        check(got == [0, 0, 0, 1], "reminder: moved to a time that has passed today, it starts tomorrow", got)

        # ---- who added something today
        def only_told(why, *people, at=(0, 20, 0)):
            tick(at)
            want = [int(p in people) for p in everybody]
            check(told() == want, f"reminder: {why}", (told(), want))

        noon = tc._at(day, 12, 0, yangon)
        reset()
        for who, when in ((mum, tc._at(day - timedelta(days=1), 23, 50, yangon)), (aunt, tc._at(day, 0, 10, yangon)),
                          (dad, noon)):
            _added(_post(c, who["h"], 100, date="2026-01-05T10:00:00"), when)
        only_told("an entry added late last night doesn't count, one after midnight does, whatever date it is for",
                  mum, loner, oscar)
        reset(zone=NEW_YORK)
        db.sql("DELETE FROM transactions WHERE book_id = ANY(%s)", [p["book"] for p in everybody])
        _added(_post(c, mum["h"], 100), tc._at(day, 0, 10, ZoneInfo(NEW_YORK)))
        _added(_post(c, aunt["h"], 100), tc._at(day - timedelta(days=1), 23, 50, ZoneInfo(NEW_YORK)))
        tick((0, 20, 0), zone=ZoneInfo(NEW_YORK))
        check(told(mum, aunt) == [0, 1], "reminder: midnight is the person's own", told(mum, aunt))

        reset()
        db.sql("DELETE FROM transactions WHERE book_id = ANY(%s)", [p["book"] for p in everybody])
        _added(_post(c, fd._fam(dad), 100, "bus"), noon)
        only_told("an entry in the family's book counts for the member who added it, not for the others", mum, aunt, loner,
                  oscar)

        reset()
        db.sql("DELETE FROM transactions WHERE book_id = ANY(%s)", [p["book"] for p in everybody] + [w["fbook"]])
        # a copy a repeat made is nobody's entry; the entry that starts a repeat is; so is a move of one's own
        first = _post(c, mum["h"], 100, "rent", recurrence={"enabled": True, "config": {"frequency": "daily"}})
        repeat = _one("SELECT repeat_id FROM transactions WHERE id = %s", first)["repeat_id"]
        _added(first, before)
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id, repeat_id, "
               "created_at) SELECT %s, book_id, type, category_id, amount, currency, date, account_id, repeat_id, %s FROM "
               "transactions WHERE id = %s", f"{repeat}:20270101", noon, first)
        _added(_post(c, aunt["h"], 100, "rent", recurrence={"enabled": True, "config": {"frequency": "daily"}}), noon)
        a, b = (fd._account(c, dad, f"{n} {tag}", opening=1000)["id"] for n in ("Da", "Db"))
        c.post("/api/moves", headers=dad["h"], json={"from_account_id": a, "to_account_id": b, "amount": 5,
                                                     "date": "2027-01-10T09:30:00"})
        db.sql("UPDATE transactions SET created_at = %s WHERE book_id = %s", noon, dad["book"])
        only_told("a copy made by a repeat doesn't count, the entry that starts one does, and so does a move", mum, loner,
                  oscar)
        db.sql("DELETE FROM repeats WHERE book_id = ANY(%s)", [p["book"] for p in everybody])

        reset()
        db.sql("DELETE FROM transactions WHERE book_id = ANY(%s)", [p["book"] for p in everybody] + [w["fbook"]])
        bill = _post(c, fd._fam(dad), 100, "paid", account_id=a)
        db.sql("UPDATE transactions SET created_at = %s WHERE book_id = ANY(%s)", noon, [dad["book"], w["fbook"]])
        db.sql("UPDATE transactions SET id = id || ':20270101' WHERE id = %s", bill)
        only_told("nor does the payment of a family bill a repeat made", *everybody)

        # ---- nobody who is suspended or deleted
        reset()
        db.sql("DELETE FROM transactions WHERE book_id = ANY(%s)", [p["book"] for p in everybody] + [w["fbook"]])
        db.sql("UPDATE users SET suspended_at = now() WHERE id = %s", mum["id"])
        db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", loner["id"])
        try:
            only_told("a suspended or deleted person is told nothing", aunt, dad, oscar)
        finally:
            db.sql("UPDATE users SET suspended_at = NULL, deleted_at = NULL WHERE id = ANY(%s)", list(ids))

        # ---- the other jobs are as they were
        reset()
        broken = tc._ticks([tc._at(day, 20, 0, yangon)], people=(mum["id"],), flaky=JOB)
        again = tick((0, 20, 15), people=(mum["id"],))
        check(isinstance(broken, list) and broken[0][0].failed.get(JOB) == 1 and again == [1] and told(mum) == [1],
              "reminder: one that failed before anything was stored is sent by the next tick", (broken, again))

        async def times_fail():
            import local_jobs
            from sql import local_job_runs as runs_db
            real, people = runs_db.daily_reminder_times, runs_db.person_subjects

            async def fails():
                raise RuntimeError("database down")

            async def only_mum():
                return [(mum["id"], YANGON)]
            runs_db.daily_reminder_times, runs_db.person_subjects = fails, only_mum
            try:
                return await local_jobs.run_due_local_jobs(now=tc._at(day, 20, 0, yangon), jobs=[
                    j for j in local_jobs.LOCAL_JOBS if j.id in (JOB, "goal_deadline_reminders")])
            finally:
                runs_db.daily_reminder_times, runs_db.person_subjects = real, people
        db.sql("DELETE FROM local_job_runs WHERE subject_id = %s", mum["id"])
        got = tf._backend_async(times_fail)
        check(got == {JOB: 0, "goal_deadline_reminders": 1} and got.failed == {JOB: 1, "goal_deadline_reminders": 0},
              "reminder: when the times can't be read the other jobs still run, and it is counted as failed",
              (got, got.failed))

        # ---- who added something is asked for many people at once
        reset()
        db.sql("DELETE FROM transactions WHERE book_id = ANY(%s)", [p["book"] for p in everybody] + [w["fbook"]])
        _added(_post(c, aunt["h"], 100), noon)
        _added(_post(c, fd._fam(dad), 100), noon)

        async def batches(fails=None):
            import local_jobs
            from sql import local_job_runs as runs_db, transactions as transactions_db
            people, real, size, asked = runs_db.person_subjects, transactions_db.added_since, local_jobs.BATCH, []

            async def ours():
                return [s for s in await people() if s[0] in ids]

            async def asks(pairs):
                asked.append(len(pairs))
                if fails == "all" or fails == "first" and len(asked) == 1:
                    raise RuntimeError("database down")
                return await real(pairs)
            runs_db.person_subjects, transactions_db.added_since, local_jobs.BATCH = ours, asks, 2
            try:
                got = await local_jobs.run_due_local_jobs(now=tc._at(day, 20, 0, yangon), jobs=[
                    j for j in local_jobs.LOCAL_JOBS if j.id == JOB])
                return asked, got[JOB], got.failed[JOB]
            finally:
                runs_db.person_subjects, transactions_db.added_since, local_jobs.BATCH = people, real, size
        none = tf._backend_async(lambda: batches(fails="all"))
        check(none[1:] == (0, 5) and told() == [0] * 5,
              "reminder: while nobody can be asked about, nobody is reminded and nobody's day is done", (none, told()))
        first = tf._backend_async(lambda: batches(fails="first"))
        second = tf._backend_async(batches)
        check(first[1:] == (5, 0) and second == ([], 0, 0) and told() == [1, 0, 0, 1, 1],
              "reminder: the people of a batch that can't be read are asked about one by one; those who added something "
              "aren't reminded, and everybody is done for the day", (first, second, told()))
    _run(body)


def section_reminder_today():
    """The reminder on the real clock (a notice's and an entry's created_at are the real time): never two for one day,
    and a split is not something added."""
    def body(c, tag, made):
        u = tf._registrar(c, tag, made)("Now", "free")
        h = u["h"]
        # a zone where it is neither just after midnight nor just before
        zone = next(z for z in (YANGON, "UTC", NEW_YORK) if 1 <= datetime.now(ZoneInfo(z)).hour <= 22)
        today = datetime.now(ZoneInfo(zone)).date()

        def tick(run=lambda ticks: ticks()):
            """The reminder's runs and failures in a tick now, for the person whose reminder is due since midnight."""
            got = run(lambda: tc._ticks([datetime.now(UTC)], people=(u["id"],)))
            return (got[0][0].get(JOB), got[0][0].failed.get(JOB)) if isinstance(got, list) else got

        def fresh():
            _set_reminder(u["id"], "00:00", datetime.now(UTC) - timedelta(days=2), zone)
            db.sql("DELETE FROM notifications WHERE user_id = %s", u["id"])
            db.sql("DELETE FROM local_job_runs WHERE subject_id = %s", u["id"])

        def push_fails(ticks):
            """The notice is stored, then what comes after it (the push) raises."""
            from sql import devices as devices_db
            real = devices_db.active_tokens

            async def fails(*args, **kwargs):
                raise RuntimeError("database down after the notice")
            devices_db.active_tokens = fails
            try:
                return ticks()
            finally:
                devices_db.active_tokens = real
        fresh()
        first = tick(run=push_fails)
        stored = len(_reminded(u["id"]))
        second = tick()
        check((first, stored) == ((0, 1), 1) and second == (1, 0) and len(_reminded(u["id"])) == 1,
              "reminder: an error after the notice is stored doesn't store a second one", (first, stored, second,
                                                                                          len(_reminded(u["id"]))))
        fresh()
        first = tick()
        db.sql("UPDATE local_job_runs SET done_at = NULL, claimed_at = now() - interval '31 minutes' WHERE subject_id = %s "
               "AND job = %s", u["id"], JOB)
        second = tick()
        check(first == second == (1, 0) and len(_reminded(u["id"])) == 1,
              "reminder: nor does a process that died before the run was recorded", (first, second, len(_reminded(u["id"]))))
        fresh()
        tick()
        db.sql("UPDATE notifications SET created_at = %s WHERE user_id = %s", tc._at(today, 0, 0, ZoneInfo(zone))
               - timedelta(minutes=1), u["id"])
        db.sql("DELETE FROM local_job_runs WHERE subject_id = %s", u["id"])
        check(tick() == (1, 0) and len(_reminded(u["id"])) == 2, "reminder: yesterday's doesn't stop today's")

        # ---- a split adds nothing
        def split_told(entry_id, created):
            fresh()
            db.sql("UPDATE transactions SET created_at = %s WHERE id = %s", created, entry_id)
            r = c.post(f"/api/transactions/{entry_id}/split", headers=h, json=_parts((60, GROC, "a"), (40, EATING, "b")))
            got = tick(), len(_reminded(u["id"]))
            db.sql("DELETE FROM transactions WHERE book_id = %s", u["book"])
            return r.status_code, got
        now = datetime.now(UTC)
        got = split_told(_post(c, h, 100, "old"), now - timedelta(days=9))
        check(got == (200, ((1, 0), 1)), "reminder: an old entry split today isn't something added today", got)
        got = split_told(_post(c, h, 100, "new"), now)
        check(got == (200, ((1, 0), 0)), "reminder: an entry added today and then split is", got)
        copy = _post(c, h, 100, "a repeat's copy")
        db.sql("UPDATE transactions SET id = %s WHERE id = %s", f"{copy}:{today:%Y%m%d}", copy)
        got = split_told(f"{copy}:{today:%Y%m%d}", now)
        check(got == (200, ((1, 0), 1)), "reminder: a copy a repeat made today, split today, still isn't", got)
    _run(body)


# -------------------------------------------------------------------------------------------------------- export
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _export(c, headers, start="2027-01-01", end="2027-01-31", **params):
    return c.get("/api/reports/export.xlsx", headers=headers, params={"start_date": start, "end_date": end, **params})


def _sheet(r):
    """The only sheet of an answer that is a workbook (None: it isn't)."""
    from openpyxl import load_workbook
    if r.status_code != 200 or r.headers.get("content-type") != XLSX:
        return None
    wb = load_workbook(io.BytesIO(r.content))
    return wb.worksheets[0] if len(wb.worksheets) == 1 else None


def _table(r):
    """The cells' values, row by row, the titles first."""
    ws = _sheet(r)
    return [list(row) for row in ws.iter_rows(values_only=True)] if ws else _show(r)


def section_export():
    def body(c, tag, made):
        from notification_service import NOTIFICATION_TRANSLATIONS as texts
        w = fd._setup(c, tag, made)
        mum, aunt, dad, loner, oscar, mid = (w[k] for k in ("mum", "aunt", "dad", "loner", "oscar", "mid"))
        h, day = mum["h"], datetime(2027, 1, 10)
        db.sql("UPDATE users SET default_currency = 'mmk' WHERE id = ANY(%s)", [mum["id"], loner["id"], oscar["id"]])
        groc, salary = _cat(GROC), _cat(SALARY)
        main = {k["id"]: _one("SELECT name, name_my FROM categories WHERE id = %s", k["parent_id"]) for k in (groc, salary)}
        purse, bank = (fd._account(c, mum, f"{n} {tag}", opening=5000) for n in ("Purse", "=Bank"))

        # ---- a personal book: oldest first, both ends of the period, the last minute of its last day
        _post(c, h, 4500.5, "Tea", account_id=purse["id"])
        _post(c, h, 700, "last", account_id=purse["id"], date="2027-01-31T23:59:59")
        _post(c, h, 1200000, None, SALARY, account_id=bank["id"], date="2027-01-01T00:00:00")
        _post(c, h, 1, "before", account_id=purse["id"], date="2026-12-31T23:59:59")
        _post(c, h, 1, "after", account_id=purse["id"], date="2027-02-01T00:00:00")
        _post(c, h, 12.5, "other money", currency="usd")
        r = c.post("/api/moves", headers=h, json={"from_account_id": purse["id"], "to_account_id": bank["id"], "amount": 50,
                                                  "date": "2027-01-20T08:00:00"})
        r = _export(c, h, currency="mmk")
        table = _table(r)
        head = ["Date", "Type", "Main category", "Category", "Description", "Amount", "Currency", "Account"]
        moves = [x for x in table if x[1].startswith("Move")]
        check([x for x in table if not x[1].startswith("Move")] == [
                  head,
                  [datetime(2027, 1, 1), "Inflow", main[salary["id"]]["name"], salary["name"], None, 1200000, "MMK",
                   bank["name"]],
                  [day, "Outflow", main[groc["id"]]["name"], groc["name"], "Tea", 4500.5, "MMK", purse["name"]],
                  [datetime(2027, 1, 31), "Outflow", main[groc["id"]]["name"], groc["name"], "last", 700, "MMK",
                   purse["name"]]]
              and sorted((x[0], x[1], x[5], x[7]) for x in moves) == [
                  (datetime(2027, 1, 20), "Move in", 50, bank["name"]), (datetime(2027, 1, 20), "Move out", 50, purse["name"])]
              and [x[0] for x in table[1:]] == sorted(x[0] for x in table[1:]),
              "export: a personal book's entries, oldest first, with the accounts and the moves", table)
        named = r.headers.get("content-disposition", "")
        check("attachment" in named and ".xlsx" in named and "20270101" in named and "20270131" in named,
              "export: the file's name", named)
        ws = _sheet(r)
        check(ws is not None and all(x.font.bold for x in ws[1]) and not ws["A2"].font.bold and ws.freeze_panes == "A2"
              and ws.auto_filter.ref == f"A1:H{ws.max_row}", "export: the titles are bold and frozen, with filters",
              ws and (ws.freeze_panes, ws.auto_filter.ref))
        check(ws is not None and ws["A2"].is_date and ws["F2"].data_type == "n", "export: real dates and numbers")
        check(_table(_export(c, h)) == table, "export: without a currency it is the book's own, as for the PDF")
        check([x[4:7] for x in _table(_export(c, h, currency="usd"))[1:]] == [["other money", 12.5, "USD"]],
              "export: another currency")
        r = _export(c, h, start="2025-01-01", end="2025-01-31", currency="mmk")
        ws = _sheet(r)
        check(_table(r) == [head] and ws.auto_filter.ref == "A1:H1", "export: a period with no entries has the titles only",
              _show(r) if ws is None else _table(r))

        # ---- text is text
        nasty = ["=1+1", "=HYPERLINK(\"http://x\",\"y\")", "+959123", "-5", "@SUM(A1)", "#N/A", "'quoted", "=", " two  spaces ",
                 "line\nbreak", "tab\there", "<b>&amp;</b>", "100", "2027-01-01", "TRUE", "လက်ဖက်ရည် ၂ ခွက်", "🍜"]
        for i, text in enumerate(nasty):
            _post(c, loner["h"], 10 + i, "x", date=f"2027-01-10T10:{i:02d}:00")
        db.sql("UPDATE transactions SET description = v.d FROM (SELECT * FROM unnest(%s::int[], %s::text[]) AS u(a, d)) v "
               "WHERE book_id = %s AND amount = v.a", [10 + i for i in range(len(nasty))], nasty, loner["book"])
        r = _export(c, loner["h"])
        ws = _sheet(r)
        cells = [ws.cell(i + 2, 5) for i in range(len(nasty))] if ws else []
        check([x.value for x in cells] == nasty and {x.data_type for x in cells} == {"s"},
              "export: a description is always text, whatever it starts with", [(x.value, x.data_type) for x in cells])
        xml = zipfile.ZipFile(io.BytesIO(r.content)).read("xl/worksheets/sheet1.xml").decode() if ws else ""
        check(xml and "<f>" not in xml and "<f " not in xml, "export: there is no formula in the file")
        db.sql("UPDATE transactions SET description = %s WHERE book_id = %s AND amount = 10", "a\x01b\x1fc\x0bd\ufffee\uffff", loner["book"])
        got = _table(_export(c, loner["h"]))
        check(got[1][4] == "abcde", "export: characters a file can't hold are left out", got[1])

        # ---- in Myanmar
        db.sql("UPDATE users SET language = 'my' WHERE id = %s", loner["id"])
        got = _table(_export(c, loner["h"]))
        my = texts["my"]
        check(got[0] == [my.get(f"export_{k}") for k in ("date", "type", "main_category", "category", "description", "amount",
                                                         "currency", "account")] and None not in got[0]
              and got[1][1:4] == [my.get("export_outflow"), main[groc["id"]]["name_my"], groc["name_my"]],
              "export: the titles, types and categories in the person's language", got[:2])
        check(len({my.get(f"export_{k}") for k in ("inflow", "outflow", "move_in", "move_out")} - {None}) == 4
              and "export_move" not in my, "export: four different words for the types in Myanmar too")

        # ---- a family's book: who added it and who it is for, never an account
        fam = fd._fam(mum)
        _post(c, fam, 900, "school bus", account_id=bank["id"], for_whom=[mid["kid"], mid["dad"]])
        _post(c, fd._fam(dad), 901, "rice", date="2027-01-11T10:00:00")
        want = [["Date", "Type", "Main category", "Category", "Description", "Amount", "Currency", "Added by", "For"],
                [day, "Outflow", main[groc["id"]]["name"], groc["name"], "school bus", 900, "MMK", "Mum", "Kid, Dad"],
                [datetime(2027, 1, 11), "Outflow", main[groc["id"]]["name"], groc["name"], "rice", 901, "MMK", "Dad",
                 "Whole family"]]
        r = _export(c, fam)
        got = _table(r)
        ordered = [x[:8] + [", ".join(sorted(x[8].split(", "), reverse=True))] for x in got[1:]]
        check([got[0]] + ordered == want, "export: a family's book, without the payment's leg", got)
        everything = "".join(zipfile.ZipFile(io.BytesIO(r.content)).read(n).decode("utf-8", "replace")
                             for n in zipfile.ZipFile(io.BytesIO(r.content)).namelist()) if r.status_code == 200 else ""
        check(everything and bank["name"] not in everything and bank["id"] not in everything
              and fd._wallet(c, mum)[1] not in everything,
              "export: no account in a family's file, not even the payer's own to the payer")
        paid = [x for x in _table(_export(c, h, currency="mmk")) if x[5] == 900]
        check([(x[1], x[7]) for x in paid] == [("Move out", bank["name"])], "export: the payer's own book has the money that "
              "left their account", paid)

        # ---- money into the family's wallet and back, and the file adds up to what the app says
        wallet = fd._wallet(c, mum)[0]
        for from_, to, amount in ((bank["id"], wallet, 3000), (wallet, bank["id"], 1000)):
            r = c.post("/api/moves", headers=h, json={"from_account_id": from_, "to_account_id": to, "amount": amount,
                                                      "date": "2027-01-21T08:00:00"})
            check(r.status_code in (200, 201), "export: setup, a move with the family's wallet", _show(r))
        mine, theirs = (_table(_export(c, x, start="2020-01-01", end="2030-01-01", currency="mmk"))[1:] for x in (h, fam))
        for who, table, want in (("mum", mine, [("Move in", 1000), ("Move out", 3000)]),
                                 ("family", theirs, [("Move in", 3000), ("Move out", 1000)])):
            got = sorted((x[1], x[5]) for x in table if x[5] in (1000, 3000) and x[1].startswith("Move"))
            check(got == want, f"export: a move says which way the money went ({who})", got)

        def total(table, *types):
            return round(sum(x[5] for x in table if x[1] in types), 2)
        for who, headers, table in (("a personal", h, mine), ("a family's", fam, theirs)):
            r = c.post("/api/reports/generate", headers=headers, json={
                "period": "custom", "start_date": "2020-01-01", "end_date": "2030-01-01", "currency": "mmk"}).json()
            got = (total(table, "Inflow"), total(table, "Outflow"), sum(x[1] in ("Inflow", "Outflow") for x in table))
            want = (r.get("total_inflow"), r.get("total_outflow"), r.get("total_transactions"))
            check(got == want and got[1] > 0, f"export: {who} file adds up to the report's money in and out", (got, want))
        held = {a["name"]: a["balance"] for a in c.get("/api/accounts", headers=h).json()["accounts"]}
        for a in (purse, bank):
            rows = [x for x in mine if x[7] == a["name"]]
            got = round(5000 + total(rows, "Inflow", "Move in") - total(rows, "Outflow", "Move out"), 2)
            check(got == held[a["name"]], "export: an account's balance can be worked out from the file", (got, held))
        got = _code_of(_export(c, fd._fam(dad)))
        pdf = _code_of(c.post("/api/reports/download", headers=fd._fam(dad), json={"period": "month"}))
        check(got == pdf, "export: a member on the Free plan gets the same answer as for the PDF", (got, pdf))
        set_plan_sql(dad["id"], "plus", None)
        dads = _table(_export(c, fd._fam(dad)))
        check(dads == _table(_export(c, fam)), "export: every member gets the same file", dads)

        # ---- who may, and what is refused
        free = tf._registrar(c, tag, made)("Free", "free")
        r = _export(c, free["h"])
        pdf = c.post("/api/reports/download", headers=free["h"], json={"period": "month"})
        check(_code_of(r) == (403, "plan_feature_locked") and r.json() == pdf.json(),
              "export: locked on the Free plan, as the PDF is", _show(r, pdf))
        check(_export(c, {}).status_code in (401, 403), "export: needs a sign-in")
        for params, why in (({"start": "2027-01-31", "end": "2027-01-01"}, "an end before the start"),):
            check(_export(c, h, **params).status_code == 400, f"export: {why} is refused (400)")
        for query in ({"end_date": "2027-01-31"}, {"start_date": "2027-01-01"}, {"start_date": "x", "end_date": "2027-01-31"},
                      {"start_date": "2027-01-01", "end_date": "2027-01-31", "currency": "zzz"}):
            r = c.get("/api/reports/export.xlsx", headers=h, params=query)
            check(r.status_code == 422, f"export: {query} is refused (422)", _show(r))

        # ---- 10,000 entries and one more
        seed = _post(c, oscar["h"], 1, "many")
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id, description) "
               "SELECT 'evx-' || %s || n, book_id, type, category_id, n, currency, date + n * interval '1 second', account_id, "
               "description FROM transactions, generate_series(2, 10000) n WHERE id = %s", f"{tag}-", seed)
        began = time.monotonic()
        got = _table(_export(c, oscar["h"]))
        check(len(got) == 10001 and [x[5] for x in got[1:]] == list(range(1, 10001)), "export: 10,000 entries, all of them",
              (len(got), got[:2]))
        print(f"  (10,000 rows made and read in {time.monotonic() - began:.1f} s)")
        _post(c, oscar["h"], 1, "one more", date="2027-01-31T10:00:00")
        r = _export(c, oscar["h"])
        detail = r.json().get("detail", {}) if r.status_code != 200 else {}
        check(_code_of(r) == (422, "export_too_long") and "10,000" in detail.get("message", ""),
              "export: 10,001 are refused with what to do, never cut", _show(r))
        check(_sheet(_export(c, oscar["h"], end="2027-01-30")) is not None, "export: a shorter period then goes")
    _run(body)


# -------------------------------------------------------------------------------------------------- screenshots
def section_screens():
    """The photo route with a payment screenshot. The model is a stub, so this shows what it is asked and what is made of
    its answers, not that a real model reads a screenshot well."""
    def body(c, tag, made):
        import transaction_routes as tr
        from families.book import Book
        from PIL import Image
        from sql import accounts as accounts_db, users as users_db
        from starlette.datastructures import Headers, UploadFile
        w = fd._setup(c, tag, made)
        mum = w["mum"]
        ids = {n: fd._account(c, mum, n, kind=k)["id"] for n, k in (
            ("KBZPay", "mobile_wallet"), ("Wave Money", "mobile_wallet"), ("AYA Bank", "bank"), ("Purse", "cash"))}
        ids["CB dollars"] = fd._account(c, mum, "CB Pay", currency="usd", kind="mobile_wallet")["id"]
        gone = fd._account(c, mum, "UAB Pay", kind="mobile_wallet")["id"]
        c.post(f"/api/accounts/{gone}/archive", headers=mum["h"])
        picture = io.BytesIO()
        Image.new("RGB", (540, 1200), "white").save(picture, "JPEG")
        base = {"kind": "entry", "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries",
                "date": "2026-12-20", "description": "U Aung Aung, lunch", "amount": 5050, "currency": "mmk",
                "account": "KBZPay", "to_account": "", "confidence": 0.9, "reasoning": "a finished KBZPay transfer"}
        asked = {}

        def reads(family=False, whole=None, **answer):
            """What the photo route makes of the model's `answer`; what the model was asked goes into `asked`.
            whole: the whole answer of a photo that may hold several."""
            async def go():
                person = await users_db.get_user(mum["id"])
                book = Book(id=w["fbook"] if family else mum["book"], kind="family" if family else "personal",
                            person=person, family=None, member=None, read_only=False)
                real_run, real_call = tr._run_ai, tr._tx_call

                def call(feature, system, user, *a, **k):
                    asked.update(feature=feature, system=system, user=user)

                async def run(feature, user_id, call, parse=lambda x: x, allow_empty=False):
                    return SimpleNamespace(value=whole if whole is not None else {**base, **answer})
                tr._run_ai, tr._tx_call, log, tr._log_ai_usage = run, call, tr._log_ai_usage, lambda *a: None
                try:
                    picture.seek(0)
                    return await tr._extract_transaction_from_image(
                        UploadFile(file=picture, filename="s.jpg", headers=Headers({"content-type": "image/jpeg"})),
                        person, "mmk", await tr._extraction_accounts(book), several=whole is not None)
                finally:
                    tr._run_ai, tr._tx_call, tr._log_ai_usage = real_run, real_call, log
            return tf._backend_async(go)

        for said, want in (("KBZPay", "KBZPay"), ("KPay", "KBZPay"), ("kbz pay", "KBZPay"), ("WavePay", "Wave Money"),
                           ("Wave Money", "Wave Money"), ("AYA Bank", "AYA Bank"), ("CB Pay", None), ("UAB Pay", None),
                           ("KBZ Bank", None), ("", None)):
            x = reads(account=said)
            check(x.account_id == ids.get(want) and x.amount == 5050 and x.type == "outflow" and x.kind == "entry",
                  f"screens: the app {said!r} is the account {want!r}", (x, ids))
        x = reads(account="CB Pay", currency="usd", amount=5)
        check(x.account_id == ids["CB dollars"], "screens: an account counts only in the payment's currency", x)
        x = reads(type="inflow", main_category="", sub_category="", account="WavePay", amount=30000,
                  description="From Ma Hla")
        check((x.type, x.amount, x.account_id, x.description) == ("inflow", 30000, ids["Wave Money"], "From Ma Hla")
              and x.main_category and x.sub_category, "screens: money received is an inflow on the app's account", x)
        x = reads(amount=0, confidence=0, reasoning="The transfer failed, so no money moved.")
        check(x.amount == 0 and x.confidence == 0 and x.reasoning == "The transfer failed, so no money moved.",
              "screens: a failed payment has no amount and says why, without asking for one", x)
        asks = "Amount could not be determined; please enter it."
        got = [reads(**answer).reasoning for answer in (
            {"amount": 0, "reasoning": ""}, {"amount": 0, "reasoning": "  "}, {"amount": None, "reasoning": "City Mart"},
            {"amount": "smudged", "reasoning": "City Mart"})]
        check(all(asks in x for x in got), "screens: with no reason, or an amount that isn't a number, the person is still "
              "asked for it", got)
        x = reads(amount=-5050)
        check(x.amount == 5050 and x.type == "outflow", "screens: an amount shown with a minus is that amount", x)
        x = reads(kind="move", to_account="Purse")
        check(x.kind == "entry" and x.to_account_id is None and x.account_id == ids["KBZPay"],
              "screens: always an entry, never a move", x)
        x = reads(family=True)
        check(x.account_id is None and "YOUR ACCOUNTS" not in asked["system"], "screens: a family's book names no account", x)

        # ---- what the model is asked
        reads()
        prompt = " ".join(asked["system"].split())
        check(asked["feature"] == "transaction_image" and "screenshot" in asked["user"] and "receipt" in asked["user"],
              "screens: the photo route reads both kinds", asked.get("user"))
        for why, words in (
                ("names the apps", ("KBZPay", "WavePay", "AYA Pay", "CB Pay", "UAB Pay")),
                ("sent is an outflow, received an inflow", ("sent or paid is \"outflow\"", "received is \"inflow\"")),
                ("the total with the fee, never the balance", ("with the fee", "never the balance")),
                ("the transaction's own date", ("transaction's own date",)),
                ("no phone number, account number or transaction id",
                 ("Never put a phone number, an account number or a transaction id",)),
                ("only a finished payment has an amount", ("failed", "pending", "cancelled", "requested", "list of")),
                ("the account is the app's", ("the account of the app",)),
                ("Paid is cash on a receipt, but the payment in an app", ("What rule 3 says about \"Paid\" is for receipts",))):
            check(all(x in prompt for x in words), f"screens: the prompt has the words for: {why}",
                  [x for x in words if x not in prompt])
        # The rules for a receipt, as they were before payment screenshots (rule 3 names both kinds since).
        for rule in (
                "A receipt is almost always \"outflow\".",
                "2. Select the most appropriate category from the list above, from the merchant and the items.",
                "3. TOTAL: use the final amount payable, the grand total after tax, service charge and discounts. Never use the "
                "cash handed over (\"Cash\", \"Paid\", \"Tendered\"), the change given back, a subtotal, or a single line item. "
                "If the photo isn't a receipt",
                "or the total can't be read, set \"amount\": 0 and \"confidence\": 0",
                "Use the date printed on the receipt when there is one. 6. Put the merchant name and a brief description in "
                "\"description\". 7. CURRENCY:",
                "Clues: Myanmar text or Ks prices suggest \"mmk\", Thai text suggests \"thb\". 8. Give a confidence score "
                "(0.0-1.0) for how clearly you could read the total, the date and the merchant. 9. In \"reasoning\", say what "
                "you saw on the receipt.",
                "Put in \"account\" the account the receipt was paid with (a card, KBZPay...) as it is named in YOUR ACCOUNTS "
                "above, or \"\" when the receipt doesn't say.",
                " ".join(tr._amount_rules().split()), " ".join(tr._type_rule().split())):
            check(rule in prompt, f"screens: a receipt's rule is as it was: {rule[:60]}")
        rules = prompt[:prompt.index("Respond in JSON format")]
        check(rules.index("12. PAYMENT SCREENSHOTS") > rules.index("11. KIND") and "For these:" in rules,
              "screens: what is said about screenshots stands apart, after the receipt's rules")
        check("multiple" not in prompt.lower() and "HOW MANY ITEMS" not in prompt,
              "screens: for the older app one photo is still one entry")

        # ---- a photo of a list of past payments: an entry for each
        def several(answer, family=False):
            return reads(family, whole=answer)

        rows = [{**base, "amount": 4500, "description": "Shwe Taxi"},
                {**base, "amount": 9000, "account": "WavePay", "date": "2026-12-19"},
                {**base, "type": "inflow", "main_category": "", "sub_category": "", "amount": "30000"},
                {**base, "amount": 25, "currency": "sgd"},
                {**base, "amount": 4500, "description": "Shwe Taxi"}]
        x = several({"transactions": rows, "total_count": 9, "overall_confidence": 0.8, "analysis": "a KBZPay history"})
        check([t.amount for t in x.transactions] == [4500, 9000, 30000, 0, 4500] and x.total_count == 5
              and [t.type for t in x.transactions] == ["outflow", "outflow", "inflow", "outflow", "outflow"]
              and [t.account_id for t in x.transactions][:3] == [ids["KBZPay"], ids["Wave Money"], ids["KBZPay"]]
              and x.transactions[1].date.date().isoformat() == "2026-12-19",
              "history: an entry for each payment, in its order, two alike too, each with its own date and account", x)
        check(x.transactions[3].confidence == 0 and "SGD" in x.transactions[3].reasoning,
              "history: one in a currency the app doesn't have stays, without an amount, and says so", x.transactions[3])
        x = several({"transactions": [{**base, "kind": "move", "to_account": "Purse"}]})
        check(len(x.transactions) == 1 and x.transactions[0].kind == "entry" and x.transactions[0].to_account_id is None,
              "history: never a move", x)
        x = several({"transactions": rows}, family=True)
        check(all(t.account_id is None for t in x.transactions) and "YOUR ACCOUNTS" not in asked["system"],
              "history: a family's book names no account", x)
        for answer in ({"transactions": [], "analysis": "A photo of a cat."}, {"analysis": "A photo of a cat."},
                       {"transactions": "none", "analysis": "A photo of a cat."}, {"transactions": [None, 3], "analysis": "A photo of a cat."}):
            x = several(answer)
            check(len(x.transactions) == 1 and x.transactions[0].amount == 0 and x.transactions[0].confidence == 0
                  and x.transactions[0].reasoning == "A photo of a cat.",
                  f"history: nothing read ({answer.get('transactions', 'no list')!r}): one entry without an amount that says why", x)
            check(x.nothing_found, "history: ... and the answer says that there was nothing to record", x)
        for what, answer in (("a receipt whose total can't be read", {"transactions": [{**base, "amount": 0, "reasoning": "blurred"}]}),
                             ("one in a currency the app doesn't have", {"transactions": [{**base, "currency": "sgd"}]}),
                             ("a payment that was read", {"transactions": [base]})):
            x = several(answer)
            check(len(x.transactions) == 1 and x.nothing_found is False,
                  f"history: {what} is there to be recorded, so it is not nothing", x)
        x = several({"transactions": []})
        check(asks in x.transactions[0].reasoning, "history: nothing read and no reason: the person is asked for the amount", x)
        for shape, answer in (("an object for the list", {"transactions": {**base, "amount": 4500}}),
                              ("no list around it", {**base, "amount": 4500})):
            x = several(answer)
            check([t.amount for t in x.transactions] == [4500], f"history: one payment that came with {shape} is kept", x)
        x = several({"transactions": [{**base, "amount": 4500},
                                      {**base, "amount": 9000, "description": ["a"], "main_category": 5, "sub_category": {},
                                       "reasoning": ["b"], "date": [], "currency": None, "account": 3, "type": 7}],
                     "analysis": 5})
        check([t.amount for t in x.transactions] == [4500, 9000] and x.analysis is None and x.transactions[1].confidence == 0.4,
              "history: odd words in one row lose nothing; one that may be in or out is not sure", x)
        x = several({"transactions": [], "analysis": 5})
        check(len(x.transactions) == 1 and x.transactions[0].amount == 0, "history: an odd analysis is no error", x)
        x = several({"transactions": [base] * 40})
        check(len(x.transactions) == tr.MAX_PHOTO_ITEMS == 30, "history: at most 30 from one photo", len(x.transactions))
        prompt = " ".join(asked["system"].split())
        for why, words in (
                ("a receipt is one", ("is exactly one item", "Never split a receipt into its lines")),
                ("one for each past payment", ("one item for each finished payment", "also when two look the same")),
                ("its own date", ("the date heading above it", "isn't after today")),
                ("what is left out", ("what failed, is pending or was cancelled", "the totals of a day or a month")),
                ("own money is unsure", ("between the user's own accounts", "confidence of 0.4", "is spending")),
                ("the rules for one payment hold", ("Only a finished payment has an amount", "the total with the fee")),
                ("a list is not refused", ("isn't a receipt, a finished payment or a list of past payments, it has nothing "
                                           "to record",)),
                ("a failed row is left out, not a zero", ("such rows are not given with the amount 0",)),
                ("nothing to record is an empty list", ("When the whole photo has nothing to record",
                                                        "answer with an empty \"transactions\" list",
                                                        "or a balance screen, give no item")),
                ("a total that can't be read is still an item", ("If the total can't be read, set \"amount\": 0",
                                                                 "whose amount can't be read is not that"))):
            check(all(x in prompt for x in words), f"history: the prompt has the words for: {why}",
                  [x for x in words if x not in prompt])
        check("or a list of past payments, set" not in prompt, "history: the prompt doesn't also refuse a list")
    _run(body)


# ------------------------------------------------------------------------------------------------------- several
def section_several():
    """Several at once: batch-create, with one save key, as the app's screens for several entries and a new entry's split
    use it."""
    def body(c, tag, made):
        w = fd._setup(c, tag, made)
        mum, dad, mid = w["mum"], w["dad"], w["mid"]
        free = tf._registrar(c, tag, made)("Free", "free")
        cash = fd._account(c, free, f"Purse {tag}", opening=100000)["id"]

        def item(amount, key=GROC, note=None, **more):
            cat = _cat(key)
            return {"type": cat["type"], "category_id": cat["id"], "date": "2027-01-10T09:30:00", "amount": amount,
                    "currency": "mmk", "description": note, **more}

        def save(headers, items, key):
            return c.post("/api/transactions/batch-create", headers={**headers, "Idempotency-Key": key},
                          json={"transactions": items})

        fifty = [item(n, SALARY if n % 10 == 0 else GROC, f"line {n}", date=f"2027-01-{n % 28 + 1:02d}T08:00:00",
                      account_id=cash) for n in range(1, 51)]
        key = str(uuid.uuid4())
        first, again = (save(free["h"], fifty, key) for _ in range(2))
        rows = _rows(free["book"])
        check(first.status_code == 200 and again.status_code == 200 and len(rows) == 50
              and [sorted(x["id"] for x in r.json()["transactions"]) for r in (first, again)] == [sorted(rows)] * 2,
              "several: 50 entries with one key, sent twice, are stored once (Free plan, no AI)", _show(first, again))
        check(sorted((float(x["amount"]), x["description"], x["account_id"]) for x in rows.values())
              == [(float(n), f"line {n}", cash) for n in range(1, 51)], "several: each line as it was written")
        want = 100000 + sum(n if n % 10 == 0 else -n for n in range(1, 51))
        got = next(a["balance"] for a in c.get("/api/accounts", headers=free["h"]).json()["accounts"] if a["id"] == cash)
        check(got == want, "several: the account's balance counts them once", (got, want))
        r = save(free["h"], fifty[:3] + [item(-5, account_id=cash)], str(uuid.uuid4()))
        check(r.status_code == 422 and len(_rows(free["book"])) == 50, "several: one bad line refuses all of them", _show(r))

        # ---- a new entry split in the form: one date, one account, one save
        for who, headers, book, more in (("personal", free["h"], free["book"], {"account_id": cash}),
                                         ("family", fd._fam(dad), w["fbook"], {"for_whom": [mid["kid"]]})):
            before = set(_rows(book))
            parts = [item(6000, GROC, "vegetables", **more), item(3000.5, EATING, "lunch", **more),
                     item(999.5, GROC, "soap", **more)]
            key = str(uuid.uuid4())
            answers = [save(headers, parts, key) for _ in range(2)]
            new = {i: x for i, x in _rows(book).items() if i not in before}
            check([r.status_code for r in answers] == [200, 200] and len(new) == 3
                  and sum(x["amount"] for x in new.values()) == 10000 and len({x["account_id"] for x in new.values()}) == 1
                  and len({x["date"] for x in new.values()}) == 1,
                  f"several: a new entry split into three, stored once in a {who} book", _show(*answers))
            if who == "family":
                check({x["added_by_member_id"] for x in new.values()} == {mid["dad"]}
                      and all(x.get("for_whom") == [mid["kid"]] for x in answers[0].json()["transactions"]),
                      "several: in the family book each part is the member's, for whom they said", answers[0].json())

        # ---- the list, newest first, has them in the order they were typed, also when each one is split afterwards
        def notes():
            r = c.get("/api/transactions", headers=mum["h"])
            return [x["description"] for x in r.json()] if r.status_code == 200 else _show(r)
        typed = [f"typed {n}" for n in range(8)]
        r = save(mum["h"], [item(3000, note=note) for note in typed], str(uuid.uuid4()))
        check(r.status_code == 200 and notes()[:8] == typed, "several: the list has them in the order they were typed", notes())
        ids = {x["description"]: x["id"] for x in r.json().get("transactions", [])}
        want = [f"{note} {part}" for note in typed for part in "abc"]
        split = [c.post(f"/api/transactions/{ids.get(note)}/split", headers=mum["h"],
                        json=_parts(*((1000, GROC, f"{note} {part}") for part in "abc"))).status_code for note in typed]
        check(split == [200] * 8 and notes()[:24] == want, "several: split afterwards, each one's parts stay together",
              (split, notes()))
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
    check(row.get("daily_reminder_time", 0) is None, "migration: nobody's daily reminder is on", row)
    db.sql("DELETE FROM users WHERE id = %s", uid)


SECTIONS = {"search": section_search, "split": section_split, "split_order": section_split_order,
            "alerts": section_split_alerts, "welcome": section_welcome, "reminder_setting": section_reminder_setting,
            "reminder": section_reminder, "reminder_today": section_reminder_today, "export": section_export,
            "screens": section_screens, "several": section_several, "migration": section_migration}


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
