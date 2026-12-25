"""The rules and tidy-ups of the second schema review (migration f1a6d3c8e5b2). One function per section, called from
main() (or only the sections named on the command line).

Sections:
  rules -- what the database itself refuses: an entry on an account of another book or in another currency (new or
    changed), an account's currency changed under its entries, a currency with 3 decimals, a repeat without the day its
    schedule needs. Deleting a person still deletes their entries and accounts.
  moves -- deleting a person leaves their money_moves rows; the daily tidy deletes those with no entry left and keeps a
    move with one leg left or a bill it paid.
  repeats -- a new entry that starts a weekly, monthly or yearly repeat without its day gets it from the entry's date
    (single and batch create); a repeat whose account is in another book makes its copy on the book's own account.
  rollover -- a finished auto-create budget is picked once, not again once it has its next budget, and again when that
    one is deleted.
  feedback -- the admin list shows the person's present name and email.
  migration -- the old shape with every fault in it: upgrade refuses, changing nothing, while an entry is on a wrong
    account; then it repairs the rest. Downgrade brings the old columns back, and upgrade runs again.
"""
import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402

import httpx  # noqa: E402

from test_accounts import BASE, GROC, SALARY, _acct, _backend_async, _cat, _columns, _move, _person, db  # noqa: E402
from test_family import _violates  # noqa: E402
from test_repeats import _hold_jobs  # noqa: E402

REV_BEFORE = "e4a7c1b9d3f6"
failures = 0
ENTRY = ("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
         "VALUES (%s, %s, 'outflow', %s, 10, %s, '2026-12-01 10:00:00', %s)")


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _insert(table, **cols):
    db.sql(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", *cols.values())


def _one(query, *params):
    rows = db.sql(query, *params)
    return rows[0] if rows else {}


def _raw_person(made, label):
    """A person with a personal book, straight into the tables: (person id, book id)."""
    uid, book = f"sf-{label}-{uuid.uuid4().hex[:8]}", str(uuid.uuid4())
    _insert("users", id=uid, name="Sf", email=f"{uid}@example.com", password="x")
    _insert("books", id=book, kind="personal", person_id=uid)
    made.append(uid)
    return uid, book


def _raw_account(book, currency="usd", name="Cash"):
    acc = str(uuid.uuid4())
    _insert("accounts", id=acc, book_id=book, kind="cash", name=name, currency=currency)
    return acc


def _run(body):
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        body(c, uuid.uuid4().hex[:6], made)
    finally:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


# ---------------------------------------------------------------------------------------------------------- rules
def section_rules():
    def body(c, tag, made):
        a, book_a = _raw_person(made, "a")
        _, book_b = _raw_person(made, "b")
        groc = _cat(GROC)["id"]
        usd, thb, other = _raw_account(book_a), _raw_account(book_a, "thb"), _raw_account(book_b)
        entry = str(uuid.uuid4())
        check(_violates(ENTRY, entry, book_a, groc, "usd", usd) is None, "rules: an entry on its own book's account in "
              "its currency is accepted")
        check(_violates(ENTRY, str(uuid.uuid4()), book_a, groc, "usd", other) == "ForeignKeyViolation",
              "rules: an entry on another book's account is refused")
        check(_violates(ENTRY, str(uuid.uuid4()), book_a, groc, "usd", thb) == "ForeignKeyViolation",
              "rules: an entry on an account in another currency is refused")
        for change, value in (("account_id", other), ("account_id", thb), ("currency", "thb"), ("book_id", book_b)):
            check(_violates(f"UPDATE transactions SET {change} = %s WHERE id = %s", value, entry) == "ForeignKeyViolation",
                  f"rules: changing only an entry's {change} so that its account no longer fits is refused")
        check(_violates("UPDATE transactions SET account_id = %s, currency = 'thb' WHERE id = %s", thb, entry) is None,
              "rules: moving an entry to an account in its new currency is accepted")
        check(_violates("UPDATE accounts SET currency = 'mmk' WHERE id = %s", thb) == "ForeignKeyViolation",
              "rules: an account's currency can't change under its entries")
        check(_violates("DELETE FROM accounts WHERE id = %s", thb) == "ForeignKeyViolation",
              "rules: an account with entries can't be deleted")

        # the same refusal reaching the API reads as "has entries", not as a taken name
        async def forced():
            from accounts import service
            from fastapi import HTTPException
            real = service.accounts_db.has_entries

            async def none(_):
                return False
            service.accounts_db.has_entries = none  # as if an entry landed after the check
            try:
                await service.update({"_id": a, "personal_book_id": book_a, "language": "en"}, thb, None, None, None, "mmk")
            except HTTPException as e:
                return e.status_code, e.detail.get("code")
            finally:
                service.accounts_db.has_entries = real
        got = _backend_async(forced)
        check(got == (409, "account_has_entries"), "rules: a currency change the database refuses answers 409 "
              "account_has_entries", got)

        cur = "INSERT INTO currencies (code, symbol, name, decimals, position, active) VALUES ('xsf', 'X', 'X', %s, 99, false)"
        try:
            check(_violates(cur, 3) == "CheckViolation", "rules: a currency with 3 decimals is refused")
            check(_violates(cur, 2) is None, "rules: a currency with 2 decimals is accepted")
        finally:
            db.sql("DELETE FROM currencies WHERE code = 'xsf'")

        rep = ("INSERT INTO repeats (id, book_id, type, category_id, amount, currency, frequency, day_of_week, "
               "day_of_month, month, day_of_year, starts_at, last_created_date, status) VALUES (%s, %s, 'outflow', %s, 5, "
               "'usd', %s, %s, %s, %s, %s, '2026-12-01 10:00:00', '2026-12-01', 'stopped')")
        for frequency, bad, good in (("weekly", (None, 3, 3, 3), (0, None, None, None)),
                                     ("monthly", (3, None, 3, 3), (None, 1, None, None)),
                                     ("annually", (3, 3, None, 3), (None, None, 1, 1)),
                                     ("annually", (3, 3, 3, None), (None, None, 12, 31))):
            check(_violates(rep, str(uuid.uuid4()), book_a, groc, frequency, *bad) == "CheckViolation",
                  f"rules: a {frequency} repeat with day fields {bad} is refused")
            check(_violates(rep, str(uuid.uuid4()), book_a, groc, frequency, *good) is None,
                  f"rules: a {frequency} repeat with day fields {good} is accepted")
        check(_violates(rep, str(uuid.uuid4()), book_a, groc, "daily", None, None, None, None) is None,
              "rules: a daily repeat needs no day")

        db.sql("DELETE FROM users WHERE id = %s", a)
        check(not db.sql("SELECT 1 FROM transactions WHERE book_id = %s", book_a)
              and not db.sql("SELECT 1 FROM accounts WHERE book_id = %s", book_a),
              "rules: deleting a person still deletes their entries and accounts")
    _run(body)


# ---------------------------------------------------------------------------------------------------------- moves
def section_moves():
    def body(c, tag, made):
        a, b = _person(c, tag, made, "Sfa"), _person(c, tag, made, "Sfb")
        ids = [_acct(c, a, n, "cash", "mmk", 0).json()["id"] for n in ("One", "Two")]
        r = _move(c, a, ids[0], ids[1], 500)
        whole = _one("SELECT id FROM money_moves WHERE created_by = %s", a["id"]).get("id")
        check(r.status_code == 200 and whole, "moves: setup, a move between two own accounts", (r.status_code, r.text[:200]))
        acc_b = _raw_account(b["book"], "mmk", "B")
        half, bill, empty = (f"sf-{tag}-{n}" for n in ("half", "bill", "empty"))
        try:
            for m in (half, bill, empty):
                _insert("money_moves", id=m, kind="family_payment")
            for m, column in ((half, "move_id"), (bill, "paid_by_move_id")):
                _insert("transactions", id=str(uuid.uuid4()), book_id=b["book"], type="outflow", category_id=_cat(GROC)["id"],
                        amount=Decimal(5), currency="mmk", date=datetime(2026, 12, 1, 10), account_id=acc_b, **{column: m})

            async def tidy_now():
                import tidy
                from sql import transactions as tdb
                before = await tdb.prune_empty_moves()
                return before, await tidy.tidy_records(datetime.now(UTC))

            def left():
                return {r["id"] for r in db.sql("SELECT id FROM money_moves WHERE id = ANY(%s)", [whole, half, bill, empty])}
            _backend_async(tidy_now)
            check(left() == {whole, half, bill}, "moves: a move with both legs, one leg or only the bill it paid stays; "
                  "one with nothing left goes", left())
            db.sql("DELETE FROM users WHERE id = %s", a["id"])
            check(whole in left(), "moves: deleting the person leaves the move's row for the tidy")

            async def only_tidy():
                import tidy
                return await tidy.tidy_records(datetime.now(UTC))
            deleted = _backend_async(only_tidy)
            check(left() == {half, bill} and deleted >= 1, "moves: the daily tidy deletes it, and counts it",
                  (left(), deleted))
        finally:
            db.sql("DELETE FROM money_moves WHERE id = ANY(%s)", [half, bill, empty])
    _run(body)


# -------------------------------------------------------------------------------------------------------- repeats
def section_repeats():
    def body(c, tag, made):
        u = _person(c, tag, made, "Sfr")
        _hold_jobs(u["id"], u["book"])
        groc = _cat(GROC)["id"]
        when = "2027-02-23T09:30:00"  # a Tuesday, so no copy is due yet

        def item(config, **extra):
            return {"type": "outflow", "category_id": groc, "date": when, "amount": 9, "currency": "usd",
                    "recurrence": {"enabled": True, "config": config}, **extra}

        def days(rid):
            row = _one("SELECT day_of_week, day_of_month, month, day_of_year FROM repeats WHERE id = %s", rid)
            return tuple(row.values())
        for config, want in (({"frequency": "weekly"}, (1, None, None, None)),
                             ({"frequency": "monthly"}, (None, 23, None, None)),
                             ({"frequency": "annually"}, (None, None, 2, 23)),
                             ({"frequency": "annually", "month": 5}, (None, None, 5, 23)),
                             ({"frequency": "weekly", "day_of_week": 4}, (4, None, None, None)),
                             ({"frequency": "daily"}, (None, None, None, None))):
            r = c.post("/api/transactions", headers=u["h"], json=item(config))
            got = days(r.json().get("id")) if r.status_code == 200 else (r.status_code, r.text[:200])
            check(got == want, f"repeats: a new repeat {config} dated Tuesday 23 February is stored with its day", got)
        r = c.post("/api/transactions/preview-recurrence", headers=u["h"], params={"count": 2},
                   json={"start_date": when, "frequency": "weekly"})
        check(r.status_code == 200 and [d[:10] for d in r.json()["occurrences"]] == ["2027-03-02", "2027-03-09"],
              "repeats: the preview of a repeat without its day shows the dates it would get", r.text[:200])
        r = c.post("/api/transactions/batch-create", headers=u["h"],
                   json={"transactions": [item({"frequency": "weekly"}, description=f"sf {tag}")], "moves": []})
        rid = _one("SELECT id FROM repeats WHERE book_id = %s AND description = %s", u["book"], f"sf {tag}").get("id")
        check(r.status_code == 200 and rid and days(rid) == (1, None, None, None),
              "repeats: the same in a batch create", (r.status_code, r.text[:200], rid))

        # a repeat pointing at another book's account (the database allows it): the copy goes on the book's own account
        _, book_b = _raw_person(made, "rb")
        stray = _raw_account(book_b)
        rid = str(uuid.uuid4())
        today = date(2026, 12, 20)
        _insert("repeats", id=rid, book_id=u["book"], type="outflow", category_id=groc, amount=Decimal(3), currency="usd",
                account_id=stray, frequency="daily", starts_at=datetime(2026, 12, 18, 8), last_created_date=date(2026, 12, 19))

        async def job():
            import recurring_transaction_service as rts
            stubenv.patch_loaded_modules()
            return await rts.recurring_for_book(u["book"], today, UTC)
        made_n = _backend_async(job)
        copy = _one("SELECT a.book_id FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.repeat_id = %s", rid)
        check(made_n == 1 and copy.get("book_id") == u["book"], "repeats: a repeat whose account is in another book makes "
              "its copy on an account of its own book", (made_n, copy))
    _run(body)


# ------------------------------------------------------------------------------------------------------- rollover
def section_rollover():
    def body(c, tag, made):
        u = _person(c, tag, made, "Sfo")
        _hold_jobs(u["id"], u["book"])
        today = datetime.now(UTC).date()
        parent = str(uuid.uuid4())
        _insert("budgets", id=parent, book_id=u["book"], name="Sf", period="custom", currency="usd",
                start_date=today - timedelta(days=12), end_date=today - timedelta(days=3), total_budget=Decimal(100),
                auto_create_enabled=True, started_notified=True)
        _insert("budget_allocations", budget_id=parent, position=0, category_id=_cat(GROC)["id"],
                allocated_amount=Decimal(100))

        async def rollover():
            import budget_service
            from user_zones import book_zone
            stubenv.patch_loaded_modules()
            return await budget_service.budget_rollovers_for_book(u["book"], today, await book_zone(u["book"]))

        def children():
            return [r["id"] for r in db.sql("SELECT id FROM budgets WHERE parent_budget_id = %s", parent)]
        first = _backend_async(rollover)
        kids = children()
        check(first["candidates"] == first["created"] == 1 and len(kids) == 1,
              "rollover: a finished auto-create budget gets its next one", (first, kids))
        again = _backend_async(rollover)
        check(again["candidates"] == 0 and children() == kids, "rollover: it is not picked again while it has one", again)
        r = c.delete(f"/api/budgets/{kids[0]}", headers=u["h"]) if kids else None
        check(r is not None and r.status_code == 200 and not children(), "rollover: setup, the next budget is deleted",
              r is not None and (r.status_code, r.text[:200]))
        db.sql("UPDATE budgets SET auto_create_claimed_at = NULL WHERE id = %s", parent)
        third = _backend_async(rollover)
        check(third["created"] == 1 and len(children()) == 1, "rollover: with the next one deleted it is picked again", third)

        async def claim():
            from sql import budgets as bdb
            db.sql("UPDATE budgets SET started_notified = false WHERE id = %s", parent)
            return await bdb.claim_started_notice(parent), await bdb.claim_started_notice(parent)
        got = _backend_async(claim)
        check(got == (True, False), "rollover: the 'now active' notice can be claimed once", got)
    _run(body)


# ------------------------------------------------------------------------------------------------------- feedback
def section_feedback():
    def body(c, tag, made):
        u = _person(c, tag, made, "Sff")
        r = c.post("/api/feedback", headers=u["h"], json={"category": "bug", "message": f"sf {tag}"})
        fid = r.json().get("id") if r.status_code == 200 else None
        check(bool(fid), "feedback: a person sends feedback", (r.status_code, r.text[:200]))
        db.sql("UPDATE users SET email = %s, name = 'New Name' WHERE id = %s", f"sf-new-{tag}@example.com", u["id"])

        async def read():
            from sql import feedback as fdb
            listed = [f for f in await fdb.list_feedback(None, None, 0, 100) if f["_id"] == fid]
            return listed, await fdb.get_listed(fid), await fdb.get_feedback(fid), await fdb.get_feedback("none")
        listed, one, plain, none = _backend_async(read)
        check(len(listed) == 1 and none is None and all(
            (f["user_email"], f["user_name"], f["message"]) == (f"sf-new-{tag}@example.com", "New Name", f"sf {tag}")
            for f in (*listed, one, plain)), "feedback: it shows the person's present name and email", (listed, one, plain))
        check(not {"user_email", "user_name"} & _columns("feedback"), "feedback: no copy of them is stored")
    _run(body)


# ------------------------------------------------------------------------------------------------------ migration
def _head_is(t, rev):
    with t.connect() as conn:
        return t.current_revision(conn) == rev


def section_migration():
    import test_plans as t  # the alembic helper
    from plans_subscription_checks import head_revision
    head = head_revision()
    tag = uuid.uuid4().hex[:8]
    made = []
    move_empty, move_kept = f"sf-{tag}-m0", f"sf-{tag}-m1"
    check(_head_is(t, head), "migration: the e2e database starts at head")
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok, f"migration: downgrade to {REV_BEFORE} runs", out)
        if not ok:
            return
        check({"rolled_over_to", "started_notified_at"} <= _columns("budgets") and "verified_via" in _columns("users")
              and {"user_email", "user_name"} <= _columns("feedback"), "migration: the downgrade brings the columns back")

        uid, book = _raw_person(made, "mig")
        acc, thb = _raw_account(book), _raw_account(book, "thb")
        groc, salary = _cat(GROC)["id"], _cat(SALARY)["id"]
        good, wrong = str(uuid.uuid4()), str(uuid.uuid4())
        db.sql(ENTRY, good, book, groc, "usd", acc)
        db.sql(ENTRY, wrong, book, groc, "usd", thb)
        _insert("money_moves", id=move_empty, kind="own_accounts")
        _insert("money_moves", id=move_kept, kind="own_accounts", created_by=uid)
        db.sql("UPDATE transactions SET move_id = %s WHERE id = %s", move_kept, good)
        _insert("currencies", code="xsf", symbol="X", name="X", decimals=4, position=99, active=False)
        budgets = {}
        for key, start, parent in (("p1", 1, None), ("c1", 11, "p1"), ("p2", 1, None), ("c2", 11, None)):
            budgets[key] = f"sf-{tag}-{key}"
            _insert("budgets", id=budgets[key], book_id=book, name=key, period="custom", currency="usd",
                    start_date=date(2026, 11, start), end_date=date(2026, 11, start + 9), total_budget=Decimal(10),
                    parent_budget_id=budgets.get(parent), started_notified=True, started_notified_at=datetime.now(UTC))
        for parent, child in (("p1", "c1"), ("p2", "c2")):  # c2 doesn't name its parent
            db.sql("UPDATE budgets SET rolled_over_to = %s WHERE id = %s", budgets[child], budgets[parent])
        repeats = {}
        for key, frequency, status, cols in (("week", "weekly", "active", {}), ("month", "monthly", "stopped", {}),
                                             ("year", "annually", "active", {"month": 5}),
                                             ("fine", "weekly", "active", {"day_of_week": 6})):
            repeats[key] = f"sf-{tag}-{key}"
            _insert("repeats", id=repeats[key], book_id=book, type="inflow", category_id=salary, amount=Decimal(1),
                    currency="usd", account_id=acc, frequency=frequency, starts_at=datetime(2026, 12, 6, 10),  # a Sunday
                    last_created_date=date(2026, 12, 6), status=status, **cols)
        _insert("feedback", id=f"sf-{tag}-f", user_id=uid, category="bug", message="m", user_email="old@example.com",
                user_name="Old")

        # ---- an entry on a wrong account stops it, and nothing is changed
        ok, out = t.alembic("upgrade", "head")
        check(not ok and "are on an account of another book or currency" in out, "migration: upgrade refuses while an entry is on a "
              "wrong account, and says so", out)
        check(_head_is(t, REV_BEFORE) and "rolled_over_to" in _columns("budgets")
              and _one("SELECT decimals FROM currencies WHERE code = 'xsf'").get("decimals") == 4
              and db.sql("SELECT 1 FROM money_moves WHERE id = %s", move_empty),
              "migration: the refused upgrade changed nothing")
        db.sql("DELETE FROM transactions WHERE id = %s", wrong)

        for label in ("upgrade", "upgrade again"):
            ok, out = t.alembic("upgrade", "head")
            check(ok, f"migration ({label}): it runs on the old shape", out)
            if not ok:
                return
            moves = {r["id"] for r in db.sql("SELECT id FROM money_moves WHERE id = ANY(%s)", [move_empty, move_kept])}
            check(moves == {move_kept}, f"migration ({label}): the empty move is gone, the one with an entry stays", moves)
            check(_one("SELECT decimals FROM currencies WHERE code = 'xsf'").get("decimals") == 2,
                  f"migration ({label}): a currency with 4 decimals has 2")
            got = {k: tuple(_one("SELECT status, day_of_week, day_of_month, month, day_of_year, stopped_on IS NOT NULL AS s "
                                 "FROM repeats WHERE id = %s", rid).values()) for k, rid in repeats.items()}
            check(got == {"week": ("stopped", 6, None, None, None, True), "month": ("stopped", None, 6, None, None, False),
                          "year": ("stopped", None, None, 5, 6, True), "fine": ("active", 6, None, None, None, False)},
                  f"migration ({label}): repeats get the day they lacked, and an active one of those is stopped", got)
            parents = {r["name"]: r["parent_budget_id"] for r in db.sql(
                "SELECT name, parent_budget_id FROM budgets WHERE id = ANY(%s)", list(budgets.values()))}
            check(parents == {"p1": None, "p2": None, "c1": budgets["p1"], "c2": budgets["p2"]},
                  f"migration ({label}): each next budget names its parent", parents)
            check(not ({"rolled_over_to", "started_notified_at"} & _columns("budgets")
                       | {"verified_via"} & _columns("users") | {"user_email", "user_name"} & _columns("feedback")),
                  f"migration ({label}): the columns are gone")
            check(_one("SELECT account_id FROM transactions WHERE id = %s", good).get("account_id") == acc,
                  f"migration ({label}): the entry is unchanged")
            if label == "upgrade":
                ok, out = t.alembic("downgrade", REV_BEFORE)
                check(ok, "migration: downgrade runs on the new shape", out)
                if not ok:
                    return
                rolled = {r["name"]: r["rolled_over_to"] for r in db.sql(
                    "SELECT name, rolled_over_to FROM budgets WHERE id = ANY(%s)", list(budgets.values()))}
                fb = _one("SELECT user_email, user_name FROM feedback WHERE id = %s", f"sf-{tag}-f")
                check(rolled == {"p1": budgets["c1"], "p2": budgets["c2"], "c1": None, "c2": None}
                      and fb == {"user_email": f"{uid}@example.com", "user_name": "Sf"},
                      "migration: downgrade fills in rolled_over_to and the feedback's name and email", (rolled, fb))
    finally:
        # the refused entry, should a failure above have left it, or the upgrade below can't run
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made)
        db.sql("DELETE FROM money_moves WHERE id = ANY(%s)", [move_empty, move_kept])
        db.sql("DELETE FROM currencies WHERE code = 'xsf'")
        ok, out = t.alembic("upgrade", "head")
        check(ok and _head_is(t, head), "migration: the e2e database is left at head", out)


SECTIONS = {"rules": section_rules, "moves": section_moves, "repeats": section_repeats, "rollover": section_rollover,
            "feedback": section_feedback, "migration": section_migration}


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
