"""Category ids e2e. One function per section, called from main() (or only the sections named on the command line).

Sections:
  migration -- the category-ids migration on a database in the old shape (categories keyed by names, entries and budget
    lines holding names): upgrade gives every entry and budget line a category_id with unchanged totals, family transfer
    legs point at the built-in transfer category of their type, an unknown name becomes a hidden category with that name,
    the seeded categories keep today's order and get keys and icons; downgrade restores the name columns and the old
    list with the same values (Task 1).
  family_pets -- the family-pets migration: Family & Pets added after Education with its three subs, Cash Withdrawal
    deleted with everything on it moved to Other Expenses and the totals unchanged, down and up again, and a Family &
    Pets an admin made by hand before the deploy is kept.
  seed -- seeding an empty categories table gives the default tree plus the transfer categories, and a restart never
    overwrites what is already there (Task 1).
  index -- CategoryIndex on rows in memory, no database: resolve, selectable, visible_tree, label (Task 2).
  entries -- entries are stored by category id: create/update/batch by names (old app) or by id, the errors, renames,
    hidden categories, the category list, family transfers, recurring children (Task 2).
  extraction -- AI extraction snaps names onto pickable categories and returns the category_id (Task 2).
  budgets -- budget lines are stored and matched by category id: create by names or ids, spent for main-only and sub
    lines, renames, hidden categories, the AI suggestion and the defaults mapped to ids, rollover (Task 3).
  readers -- notices, reports, family spending, insights and the chatbot group by id and show the current names
    (Task 4).
"""
import os
import sys
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from app_clock import app_now, app_today  # noqa: E402
from plan_fixture import set_plan_sql, in_days  # noqa: E402

import httpx  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"

BEFORE_IDS = "a6c2e8f4b1d9"  # the revision the category-ids migration revises
REV_IDS = "c3d9e1b7a5f2"  # the category-ids migration
REV_FINISH = "d8a4f6c2b9e3"  # the migration that drops the copied names
REV_NAMES_MY = "e7c1a9d3b5f8"  # the data migration that fills the draft Myanmar names (Task 7)
REV_BEFORE_FAMILY = "e4b9c2d7a6f1"  # the revision the family-pets migration revises
REV_ACCOUNTS = "f2b8d4a6c1e3"  # accounts: hides Cash Withdrawal, adds the own-move and inflow correction subs

MAIN1, SUB1 = "Food & Daily Living", "Groceries"
MAIN2, SUB2 = "Transportation", "Fuel"
UNKNOWN_MAIN, UNKNOWN_SUB = "Old Main", "Old Sub"
KNOWN_MAIN_UNKNOWN_SUB = "Mystery Sub"
FAMILY_PETS = [("Family & Pets", "Kids & Baby"), ("Family & Pets", "Elderly Care"), ("Family & Pets", "Pets")]


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _columns(table):
    rows = db.sql("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                  table)
    return {r["column_name"] for r in rows}


def _backend_async(coro_fn):
    """Run backend async code (its DB engine binds to the loop, so one asyncio.run per call and a fresh engine)."""
    import asyncio

    async def go():
        from sql import db as sqldb
        try:
            return await coro_fn()
        finally:
            await sqldb.dispose_engine()
    return asyncio.run(go())


# ------------------------------------------------------------------------------------------------------- migration
def _seed_person(tag):
    uid, book = f"ci-{tag}", str(uuid.uuid4())
    db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'CI', %s, 'x')", uid, f"ci-{tag}@example.com")
    db.sql("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s)", book, uid)
    return uid, book


def _entry(book, type_, main, sub, amount, **extra):
    tid = extra.pop("id", str(uuid.uuid4()))
    names = {"main_category": main, "sub_category": sub}
    if "main_category" not in _columns("transactions"):  # at head an entry stores only the id
        names = {} if extra.get("category_id") else {"category_id": db.category_id(type_, main, sub)}
    if "account_id" in _columns("transactions") and not extra.get("account_id"):  # and is on an account
        names["account_id"] = db.account_id(book, extra.get("currency", "usd"))
    cols = {"id": tid, "book_id": book, "type": type_, **names, "amount": amount, "date": "2026-11-15 10:00:00", **extra}
    db.sql(f"INSERT INTO transactions ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", *cols.values())
    return tid


def _old_list():
    """The old categories table as ordered (type, main, sub) tuples."""
    return [(r["type"], r["main_category"], r["sub_category"]) for r in db.sql(
        "SELECT type, main_category, sub_category FROM categories ORDER BY type, main_position, sub_position")]


def _entry_names(books):
    return sorted((r["book_id"], r["id"], r["type"], r["main_category"], r["sub_category"], r["amount"])
                  for r in db.sql("SELECT * FROM transactions WHERE book_id = ANY(%s)", books))


def _line_names(budget_ids):
    return sorted((r["budget_id"], r["position"], r["main_category"], r["sub_category"], r["allocated_amount"])
                  for r in db.sql(
        "SELECT * FROM budget_allocations WHERE budget_id = ANY(%s)", budget_ids))


def _totals_by_joined_names(books):
    rows = db.sql(
        "SELECT t.book_id, t.type, m.name AS main, s.name AS sub, COUNT(*) AS n, SUM(t.amount) AS total "
        "FROM transactions t JOIN categories s ON s.id = t.category_id JOIN categories m ON m.id = s.parent_id "
        "WHERE t.book_id = ANY(%s) GROUP BY 1, 2, 3, 4", books)
    return {(r["book_id"], r["type"], r["main"], r["sub"]): (r["n"], r["total"]) for r in rows}


def _totals_by_stored_names(books):
    rows = db.sql("SELECT book_id, type, main_category AS main, sub_category AS sub, COUNT(*) AS n, SUM(amount) AS total "
                  "FROM transactions WHERE book_id = ANY(%s) GROUP BY 1, 2, 3, 4", books)
    return {(r["book_id"], r["type"], r["main"], r["sub"]): (r["n"], r["total"]) for r in rows}


def _lines_by_joined_names(budget_ids):
    rows = db.sql(
        "SELECT a.budget_id, a.position, c.name AS name, p.name AS parent, a.allocated_amount "
        "FROM budget_allocations a JOIN categories c ON c.id = a.category_id "
        "LEFT JOIN categories p ON p.id = c.parent_id WHERE a.budget_id = ANY(%s)", budget_ids)
    # a main-only line points at a main (no parent): (name, None); a sub line at a sub: (parent, name)
    return sorted((r["budget_id"], r["position"], r["parent"] or r["name"], r["name"] if r["parent"] else None,
                   r["allocated_amount"]) for r in rows)


def section_migration():
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402

    head = head_revision()
    tag = uuid.uuid4().hex[:8]
    uids = []
    keyless_before = _keyless_categories()
    with t.connect() as conn:
        check(t.current_revision(conn) == head, "migration: the e2e database starts at head", t.current_revision(conn))
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    chain = [r.revision for r in ScriptDirectory.from_config(
        Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).walk_revisions()]  # newest first
    check(REV_ACCOUNTS in chain and REV_FINISH in chain[chain.index(REV_ACCOUNTS):]
          and REV_NAMES_MY in chain[chain.index(REV_ACCOUNTS):],
          f"migration: the chain has the accounts migration {REV_ACCOUNTS} (after {REV_NAMES_MY}, after {REV_FINISH})",
          chain[:4])
    try:
        ok, out = t.alembic("downgrade", BEFORE_IDS)
        check(ok, f"migration: downgrade to {BEFORE_IDS} runs", out)
        if not ok:
            return
        check("category_id" not in _columns("transactions") and "category_id" not in _columns("budget_allocations"),
              "migration: after the downgrade entries and budget lines have no category_id")
        check({"main_position", "sub_position"} <= _columns("categories"),
              "migration: after the downgrade categories is the old leaf table")
        old_list = _old_list()

        # ---- fixtures in the old shape
        uid1, book1 = _seed_person(tag + "a")
        uid2, book2 = _seed_person(tag + "b")
        uids += [uid1, uid2]
        # last created far in the future: a stub tick landing mid-test never finds an occurrence due, whatever today is
        parent = _entry(book1, "outflow", MAIN1, SUB1, 100, recurrence_enabled=True, recurrence_frequency="monthly",
                        recurrence_last_created_date="2099-01-01 00:00:00")
        _entry(book1, "outflow", MAIN1, SUB1, 100, parent_transaction_id=parent)
        _entry(book1, "outflow", MAIN2, SUB2, Decimal("33.33"))
        _entry(book1, "inflow", "Employment Income", "Salary", 5000)
        _entry(book2, "outflow", MAIN1, SUB1, Decimal("12.50"))
        _entry(book2, "outflow", UNKNOWN_MAIN, UNKNOWN_SUB, Decimal("7.25"))
        _entry(book2, "outflow", MAIN1, KNOWN_MAIN_UNKNOWN_SUB, Decimal("3.10"))
        # names that collide with a visible category: a known sub under the wrong main, and a sub differing only in case
        _entry(book2, "outflow", MAIN2, SUB1, Decimal("4.40"))
        _entry(book2, "outflow", MAIN1, SUB1.lower(), Decimal("5.50"))
        tr = str(uuid.uuid4())
        _entry(book1, "outflow", "Transfer", "Family wallet", 40, transfer_id=tr)
        _entry(book2, "inflow", "Transfer", "Family wallet", 40, transfer_id=tr)
        books = [book1, book2]
        budgets = []
        for book, lines in (
                (book1, [(MAIN1, None, 300, 60), (MAIN1, SUB1, 100, 40), ("Made-up Main", None, 20, 5),
                         (MAIN2, "Made-up Sub", 10, 1)]),
                (book2, [(MAIN2, SUB2, 50, 10)])):
            bid = str(uuid.uuid4())
            budgets.append(bid)
            db.sql("INSERT INTO budgets (id, book_id, name, period, currency, start_date, end_date, total_budget, "
                   "status) VALUES (%s, %s, 'CI', 'monthly', 'usd', now(), now() + interval '30 days', 500, 'active')",
                   bid, book)
            for pos, (m, s, alloc, spent) in enumerate(lines):
                db.sql("INSERT INTO budget_allocations (budget_id, position, main_category, sub_category, "
                       "allocated_amount, spent_amount) VALUES (%s, %s, %s, %s, %s, %s)", bid, pos, m, s, alloc, spent)
        names_before = _entry_names(books)
        lines_before = _line_names(budgets)
        totals_before = _totals_by_stored_names(books)

        # ---- up
        ok, out = t.alembic("upgrade", "head")
        check(ok, "migration: upgrade head runs on the seeded old shape", out)
        if not ok:
            return
        nulls = db.sql("SELECT (SELECT COUNT(*) FROM transactions WHERE category_id IS NULL) AS t, "
                       "(SELECT COUNT(*) FROM budget_allocations WHERE category_id IS NULL) AS b")[0]
        check(nulls["t"] == 0 and nulls["b"] == 0, "migration: every entry and budget line has a category_id", nulls)

        after = _totals_by_joined_names(books)
        check(after == totals_before, "migration: totals per (type, main, sub) by joined names are unchanged",
              (after, totals_before))
        check(_lines_by_joined_names(budgets) == lines_before,
              "migration: budget lines keep their (main, sub) and allocated through the joined names",
              (_lines_by_joined_names(budgets), lines_before))

        legs = db.sql("SELECT t.type, c.key FROM transactions t JOIN categories c ON c.id = t.category_id "
                      "WHERE t.move_id = %s ORDER BY t.type", tr)  # transfer_id became move_id (accounts)
        check([(r["type"], r["key"]) for r in legs] == [("inflow", "inflow:transfer/family_wallet"),
                                                        ("outflow", "outflow:transfer/family_wallet")],
              "migration: transfer legs point at the transfer category of their type", legs)

        def category(type_, name, parent=None):
            rows = db.sql("SELECT * FROM categories WHERE type = %s AND name = %s AND parent_id IS NOT DISTINCT FROM %s",
                          type_, name, parent)
            return rows[0] if rows else None
        um, us = category("outflow", UNKNOWN_MAIN), None
        if um:
            us = category("outflow", UNKNOWN_SUB, um["id"])
        m1 = category("outflow", MAIN1)
        ks = category("outflow", KNOWN_MAIN_UNKNOWN_SUB, m1["id"]) if m1 else None
        check(bool(um and us and um["hidden"] and us["hidden"]),
              "migration: an unknown name became a hidden category with the same name (main and sub)", (um, us))
        check(bool(m1 and ks and ks["hidden"] and not m1["hidden"]),
              "migration: a known main with an unknown sub got a hidden sub under the existing visible main", (m1, ks))
        mm = category("outflow", "Made-up Main")
        ms = category("outflow", "Made-up Sub", category("outflow", MAIN2)["id"])
        check(bool(mm and mm["hidden"] and ms and ms["hidden"]),
              "migration: unknown budget-line names became hidden categories too", (mm, ms))

        m2 = category("outflow", MAIN2)
        wrong = category("outflow", SUB1, m2["id"]) if m2 else None
        lower = category("outflow", SUB1.lower(), m1["id"]) if m1 else None
        visible = category("outflow", SUB1, m1["id"]) if m1 else None
        check(bool(wrong and wrong["hidden"] and lower and lower["hidden"] and visible and not visible["hidden"]),
              "migration: names colliding with a visible category (wrong main, other case) keep their exact name "
              "as hidden categories, no suffix", (wrong, lower))

        # order, keys, icons
        new_list = [(r["type"], r["m"], r["s"]) for r in db.sql(
            "SELECT s.type, m.name AS m, s.name AS s FROM categories s JOIN categories m ON m.id = s.parent_id "
            "WHERE NOT s.hidden AND NOT m.hidden AND s.key NOT LIKE %s ORDER BY s.type, m.position, s.position",
            "%:transfer/%")]
        # at head Cash Withdrawal is gone, the accounts migration has added the inflow Correction / Adjustment just
        # before the Other Income catch-all, and the family-pets one its group just after Education
        want_list = [x for x in old_list if x != ("outflow", "Other & Adjustments", "Cash Withdrawal")]
        at = want_list.index(("inflow", "Other Income", "Other Income")) if (
            "inflow", "Other Income", "Other Income") in want_list else len(want_list)
        want_list.insert(at, ("inflow", "Other Income", "Correction / Adjustment"))
        at = max(i for i, x in enumerate(want_list) if x[1] == "Education & Self-Improvement") + 1
        want_list[at:at] = [("outflow", *x) for x in FAMILY_PETS]
        check(new_list == want_list and len(old_list) == 95,
              "migration: categories keep today's order (95 visible subs, mains and subs in the old order; at head "
              "Cash Withdrawal gone, the inflow correction and Family & Pets added)", (len(new_list), len(old_list)))
        groceries = db.sql("SELECT s.key, m.key AS mkey, m.icon FROM categories s JOIN categories m ON m.id = s.parent_id "
                           "WHERE s.key = 'outflow:food_daily_living/groceries'")
        icons = {r["key"]: r["icon"] for r in db.sql("SELECT key, icon FROM categories WHERE parent_id IS NULL "
                                                     "AND key IS NOT NULL")}
        check(bool(groceries) and groceries[0]["mkey"] == "outflow:food_daily_living"
              and icons.get("outflow:food_daily_living") == "restaurant"
              and icons.get("inflow:other_income") == "category"
              and db.sql("SELECT COUNT(*) AS n FROM categories WHERE key IN ('outflow:other_adjustments/other_expenses', "
                         "'inflow:other_income/other_income')")[0]["n"] == 2,
              "migration: categories get keys and icons (outflow:food_daily_living/groceries exists, "
              "outflow:food_daily_living has icon restaurant)", (groceries, icons))
        check(db.sql("SELECT COUNT(*) AS n FROM categories WHERE parent_id IS NOT NULL AND key IS NOT NULL")[0]["n"] == 102
              and db.sql("SELECT COUNT(*) AS n FROM categories WHERE parent_id IS NULL AND key IS NOT NULL")[0]["n"] == 20,
              "migration: 94 seeded subs + 2 transfer subs (+ the accounts migration's 2 own-move subs and inflow "
              "correction, and 3 of Family & Pets) and 18 seeded mains + 2 transfer mains have keys")

        # ---- finish: category_id is required, the copied names are gone
        nullable = {(r["table_name"], r["column_name"]): r["is_nullable"] for r in db.sql(
            "SELECT table_name, column_name, is_nullable FROM information_schema.columns WHERE table_schema = 'public' "
            "AND table_name IN ('transactions', 'budget_allocations') AND column_name = 'category_id'")}
        gone = not ({"main_category", "sub_category"} & (_columns("transactions") | _columns("budget_allocations")))
        check(nullable == {("transactions", "category_id"): "NO", ("budget_allocations", "category_id"): "NO"} and gone,
              "finish: category_id is NOT NULL and the name columns are gone", (nullable, gone))
        check(bool(db.sql("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_budget_allocations_category_id'")),
              "finish: budget_allocations.category_id has an index")
        ok, out = t.alembic("downgrade", REV_IDS)
        check(ok, "finish: downgrade to the category-ids revision runs", out)
        if not ok:
            return
        check(_entry_names(books) == names_before and _line_names(budgets) == lines_before,
              "finish: downgrade to Task 1's revision restores filled name columns")
        ok, out = t.alembic("upgrade", "head")
        check(ok, "finish: upgrade head runs again", out)
        if not ok:
            return

        # ---- down: names and the old list come back
        ok, out = t.alembic("downgrade", BEFORE_IDS)
        check(ok, "migration: downgrade runs on the migrated data", out)
        if not ok:
            return
        check(_entry_names(books) == names_before and _line_names(budgets) == lines_before,
              "migration: downgrade restores the name columns with the same values")
        check(_old_list() == old_list and "category_id" not in _columns("transactions"),
              "migration: downgrade restores the old list (visible, non-transfer leaves only)", len(_old_list()))

        # ---- up again
        ok, out = t.alembic("upgrade", REV_IDS)
        check(ok, f"migration: upgrade to {REV_IDS} runs again", out)
        if ok:
            check(_totals_by_joined_names(books) == totals_before,
                  "migration: upgrade again gives the same totals by joined names")
    finally:
        ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "migration: the e2e database is left at head", out)
        for uid in uids:
            db.sql("DELETE FROM users WHERE id = %s", uid)  # cascades to the book, its entries and budgets
        # the upgrade made hidden categories from the fixtures' unknown and colliding names; left behind they would be
        # found by later sections (a sub under the wrong main would be category_hidden, not unknown_category)
        left = _drop_new_keyless_categories(keyless_before)
        check(not left, "migration: the hidden categories made from the fixtures' names are removed again", left)


def _keyless_categories():
    """(type, main's name or None, name) of every category without a key (hidden ones a migration made from names)."""
    return {(r["type"], r["parent"], r["name"]) for r in db.sql(
        "SELECT c.type, p.name AS parent, c.name FROM categories c LEFT JOIN categories p ON p.id = c.parent_id "
        "WHERE c.key IS NULL")}


def _drop_new_keyless_categories(before):
    """Delete the keyless categories not in `before` (subs, then mains) that nothing points at; return what is left."""
    for subs in (True, False):
        for r in db.sql("SELECT c.id, c.type, p.name AS parent, c.name FROM categories c "
                        "LEFT JOIN categories p ON p.id = c.parent_id "
                        "WHERE c.key IS NULL AND (c.parent_id IS NOT NULL) = %s", subs):
            if (r["type"], r["parent"], r["name"]) not in before:
                db.sql("DELETE FROM categories c WHERE c.id = %s "
                       "AND NOT EXISTS (SELECT 1 FROM categories k WHERE k.parent_id = c.id) "
                       "AND NOT EXISTS (SELECT 1 FROM transactions x WHERE x.category_id = c.id) "
                       "AND NOT EXISTS (SELECT 1 FROM budget_allocations x WHERE x.category_id = c.id) "
                       "AND NOT EXISTS (SELECT 1 FROM repeats x WHERE x.category_id = c.id) "
                       "AND NOT EXISTS (SELECT 1 FROM notifications x WHERE x.category_id = c.id)", r["id"])
    return sorted(_keyless_categories() - before, key=str)


# ----------------------------------------------------------------------------------------------------- family_pets
def section_family_pets():
    import test_plans as t  # noqa: E402  (alembic helper)

    cash, other = "outflow:other_adjustments/cash_withdrawal", "outflow:other_adjustments/other_expenses"
    main_key = "outflow:family_pets"
    uids = []

    def cat(key):
        rows = db.sql("SELECT * FROM categories WHERE key = %s", key)
        return rows[0] if rows else None

    def shown():
        """The visible spending list: [(main, sub)] in order."""
        return [(r["m"], r["s"]) for r in db.sql(
            "SELECT m.name AS m, s.name AS s FROM categories s JOIN categories m ON m.id = s.parent_id "
            "WHERE s.type = 'outflow' AND NOT s.hidden AND NOT m.hidden AND m.key IS DISTINCT FROM 'outflow:transfer' "
            "ORDER BY m.position, s.position")]

    def family_rows():
        return [(r["key"], r["name_my"], r["hidden"]) for r in db.sql(
            "SELECT key, name_my, hidden FROM categories WHERE key LIKE 'outflow:family_pets/%%' ORDER BY position")]

    def make_budget(book, lines):
        bid = str(uuid.uuid4())
        db.sql("INSERT INTO budgets (id, book_id, name, period, currency, start_date, end_date, total_budget) VALUES "
               "(%s, %s, 'FP', 'monthly', 'usd', '2026-11-01', '2026-11-30', %s)", bid, book, sum(x[1] for x in lines))
        for pos, (key, amount) in enumerate(lines):
            db.sql("INSERT INTO budget_allocations (budget_id, position, category_id, allocated_amount) VALUES "
                   "(%s, %s, %s, %s)", bid, pos, cat(key)["id"], amount)
        return bid

    def lines(bid):
        return [(r["key"], r["allocated_amount"]) for r in db.sql(
            "SELECT c.key, a.allocated_amount FROM budget_allocations a JOIN categories c ON c.id = a.category_id "
            "WHERE a.budget_id = %s ORDER BY a.position", bid)]

    def alerts(bid):
        names = {cat(other)["id"]: "other"}
        return sorted((names.get(r["line"], r["line"]), r["level"]) for r in db.sql(
            "SELECT line, level FROM budget_alerts WHERE budget_id = %s", bid))

    at_head = shown()
    want_rows = [("outflow:family_pets/kids_baby", "ကလေးအသုံးစရိတ်", False),
                 ("outflow:family_pets/elderly_care", "သက်ကြီးရွယ်အို စောင့်ရှောက်စရိတ်", False),
                 ("outflow:family_pets/pets", "အိမ်မွေးတိရစ္ဆာန်", False)]
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE_FAMILY)
        check(ok, f"family_pets: downgrade to {REV_BEFORE_FAMILY} runs", out)
        if not ok:
            return
        check(cat(main_key) is None and not family_rows() and cat(cash) and cat(cash)["hidden"]
              and shown() == [x for x in at_head if x not in FAMILY_PETS],
              "family_pets: before the migration the list has no Family & Pets and a hidden Cash Withdrawal")

        # what was left on the hidden Cash Withdrawal
        uid, book = _seed_person(uuid.uuid4().hex[:8])
        uids.append(uid)
        for key, amount in ((cash, 30), (cash, 12), (other, 5)):
            _entry(book, "outflow", None, None, amount, category_id=cat(key)["id"])
        both, only = make_budget(book, [(cash, 40), (other, 60)]), make_budget(book, [(cash, 25)])
        for line, level in ((cat(cash)["id"], 80), (cat(cash)["id"], 100), (cat(other)["id"], 80), ("", 80)):
            db.sql("INSERT INTO budget_alerts (budget_id, line, level) VALUES (%s, %s, %s)", both, line, level)
        rep, notice = str(uuid.uuid4()), str(uuid.uuid4())
        db.sql("INSERT INTO repeats (id, book_id, type, category_id, amount, currency, frequency, starts_at, "
               "last_created_date, status) VALUES (%s, %s, 'outflow', %s, 9, 'usd', 'daily', '2026-11-01', "
               "'2026-11-01', 'stopped')", rep, book, cat(cash)["id"])
        db.sql("INSERT INTO notifications (id, user_id, type, category_id) VALUES (%s, %s, 'unusual_spending', %s)",
               notice, uid, cat(cash)["id"])

        ok, out = t.alembic("upgrade", "head")
        check(ok, "family_pets: the upgrade runs", out)
        if not ok:
            return
        main = cat(main_key)
        order = [m for m, _ in shown()]
        check(shown() == at_head and family_rows() == want_rows and main["name"] == "Family & Pets"
              and main["name_my"] == "မိသားစုနှင့် အိမ်မွေးတိရစ္ဆာန်" and main["icon"] == "family"
              and order[order.index("Family & Pets") - 1] == "Education & Self-Improvement",
              "family_pets: the group and its three subs are added after Education, with their Myanmar names", family_rows())
        sums = {r["key"]: (r["n"], r["total"]) for r in db.sql(
            "SELECT c.key, COUNT(*) AS n, SUM(x.amount) AS total FROM transactions x JOIN categories c "
            "ON c.id = x.category_id WHERE x.book_id = %s GROUP BY c.key", book)}
        on = [db.sql(f"SELECT c.key FROM {table} x JOIN categories c ON c.id = x.category_id WHERE x.id = %s",
                     i)[0]["key"] for table, i in (("repeats", rep), ("notifications", notice))]
        check(cat(cash) is None and sums == {other: (3, 47)} and on == [other, other],
              "family_pets: Cash Withdrawal is gone and its entries, repeat and notice are on Other Expenses", (sums, on))
        check(lines(both) == [(other, 100)] and lines(only) == [(other, 25)],
              "family_pets: its budget lines go to Other Expenses, joined when the budget has that line already",
              (lines(both), lines(only)))
        check(alerts(both) == [("", 80), ("other", 80), ("other", 100)],
              "family_pets: its sent budget alerts stay sent, none twice", alerts(both))

        # ---- down with entries on the new categories, and up again over one an admin made by hand
        _entry(book, "outflow", None, None, 8, category_id=cat("outflow:family_pets/pets")["id"])
        whole = make_budget(book, [(main_key, 70)])
        ok, out = t.alembic("downgrade", REV_BEFORE_FAMILY)
        total = db.sql("SELECT SUM(amount) AS s FROM transactions WHERE book_id = %s AND category_id = %s", book,
                       cat(other)["id"])[0]["s"]
        check(ok and cat(main_key) is None and total == 55 and lines(whole) == [("outflow:other_adjustments", 70)],
              "family_pets: the downgrade keeps the entries and the budget line of the new categories",
              (out[-300:], total, lines(whole)))
        mine, pets = str(uuid.uuid4()), str(uuid.uuid4())
        db.sql("INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, icon) VALUES "
               "(%s, 'outflow', NULL, 'family & pets', 'ကိုယ်ပိုင်', 90, false, 'favorite')", mine)
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', %s, 'Pets', 0, false)", pets, mine)
        ok, out = t.alembic("upgrade", "head")
        main = cat(main_key)
        check(ok and main and (main["id"], main["name_my"], main["icon"]) == (mine, "ကိုယ်ပိုင်", "favorite")
              and cat("outflow:family_pets/pets")["id"] == pets
              and sorted(family_rows()) == sorted(want_rows)
              and len(db.sql("SELECT 1 FROM categories WHERE lower(name) = 'family & pets'")) == 1,
              "family_pets: a Family & Pets made by hand is kept and only gets what is missing", (out[-300:], family_rows()))
    finally:
        # the group made by hand goes with the downgrade; the upgrade makes the usual one
        t.alembic("downgrade", REV_BEFORE_FAMILY)
        for uid in uids:
            db.sql("DELETE FROM users WHERE id = %s", uid)
        ok, out = t.alembic("upgrade", "head")
        check(ok and shown() == at_head, "family_pets: the list is left as it was", out[-300:])


# ------------------------------------------------------------------------------------------------------------ seed
def section_seed():
    import test_plans as t  # noqa: E402  (alembic helper)
    from category_defaults import ALL_TRANSFER_KEYS, DEFAULT_TREE
    from plans_subscription_checks import head_revision  # noqa: E402
    from sql.categories import get_categories_doc, seed_default_categories

    try:
        # Empty the list. Entries and budget lines must point at a category, so they go first: this section clears the
        # throwaway database's entries and budget lines (it runs after every suite that needs them).
        db.sql("DELETE FROM transactions")
        db.sql("DELETE FROM repeats")  # a repeat points at its category too (earlier suites leave some)
        db.sql("DELETE FROM budget_allocations")
        db.sql("DELETE FROM categories WHERE parent_id IS NOT NULL")
        db.sql("DELETE FROM categories")

        seeded = _backend_async(seed_default_categories)
        total = db.sql("SELECT COUNT(*) AS n FROM categories")[0]["n"]
        subs = db.sql("SELECT COUNT(*) AS n FROM categories WHERE parent_id IS NOT NULL")[0]["n"]
        keys = {r["key"] for r in db.sql("SELECT key FROM categories")}
        want_subs = sum(len(m["subs"]) for mains in DEFAULT_TREE.values() for m in mains)
        want_mains = sum(len(mains) for mains in DEFAULT_TREE.values())
        check(seeded is True and subs == want_subs + 4 and total == want_mains + 2 + want_subs + 4 and want_subs == 98,
              "seed: an empty table gets the default tree (98 subs: Cash Withdrawal gone) "
              "plus the transfer categories (two Transfer mains, each with Family wallet and Between my accounts)",
              (seeded, total, subs))
        check(set(ALL_TRANSFER_KEYS) <= keys and "outflow:food_daily_living/groceries" in keys
              and "outflow:other_adjustments/cash_withdrawal" not in keys,
              "seed: the seeded categories have their keys, the transfer categories too")

        doc = _backend_async(lambda: get_categories_doc("outflow"))
        inflow = _backend_async(lambda: get_categories_doc("inflow"))
        want_doc = {"_id": "outflow", "categories": [
            {"main_category": m["name"], "sub_categories": [s["name"] for s in m["subs"]]}
            for m in DEFAULT_TREE["outflow"]]}
        # the document keeps today's fields (Task 2 adds id, name_my, icon and subs next to them)
        got_doc = {"_id": (doc or {}).get("_id"), "categories": [
            {"main_category": c["main_category"], "sub_categories": c["sub_categories"]}
            for c in (doc or {}).get("categories", [])]}
        check(got_doc == want_doc and inflow and len(inflow["categories"]) == 6,
              "seed: get_categories_doc keeps today's shape and leaves the transfer categories out",
              (doc or {}).get("categories", [])[-1:])

        db.sql("UPDATE categories SET name = 'Supermarket' WHERE key = 'outflow:food_daily_living/groceries'")
        again = _backend_async(seed_default_categories)
        name = db.sql("SELECT name FROM categories WHERE key = 'outflow:food_daily_living/groceries'")[0]["name"]
        n2 = db.sql("SELECT COUNT(*) AS n FROM categories")[0]["n"]
        check(again is False and name == "Supermarket" and n2 == total,
              "seed: a changed name is not overwritten on restart, and nothing is added", (again, name, n2))
    finally:
        db.sql("UPDATE categories SET name = 'Groceries' WHERE key = 'outflow:food_daily_living/groceries'")
        with t.connect() as conn:
            check(t.current_revision(conn) == head_revision(), "seed: the e2e database is left at head")


# ----------------------------------------------------------------------------------------------------------- index
def _row(id_, type_, parent_id, name, position, hidden=False, key=None, name_my=None, icon=None):
    return {"id": id_, "type": type_, "parent_id": parent_id, "name": name, "name_my": name_my, "position": position,
            "hidden": hidden, "icon": icon, "key": key}


def section_index():
    from category_index import CategoryIndex
    rows = [
        _row("m-food", "outflow", None, "Food", 0, icon="restaurant", name_my="food-my"),
        _row("s-groc", "outflow", "m-food", "Groceries", 0, key="outflow:food/groceries", name_my="groc-my"),
        _row("s-hid", "outflow", "m-food", "groceries", 1, hidden=True),  # differs from the visible one by case only
        _row("s-cafe", "outflow", "m-food", "Cafe", 2),
        _row("m-old", "outflow", None, "Old", 1, hidden=True),
        _row("s-old", "outflow", "m-old", "Oldie", 0),  # visible itself, but its main is hidden
        _row("m-only-hidden", "outflow", None, "Gone", 2),
        _row("s-gone", "outflow", "m-only-hidden", "Gone sub", 0, hidden=True),
        _row("m-tr", "outflow", None, "Transfer", 3, key="outflow:transfer"),
        _row("s-tr", "outflow", "m-tr", "Family wallet", 0, key="outflow:transfer/family_wallet"),
        _row("m-in", "inflow", None, "Work", 0),
        _row("s-in", "inflow", "m-in", "Salary", 0),
        # the same sub name hidden twice under one hidden main: ties go to position, then id
        _row("m-dup", "outflow", None, "Dup", 4, hidden=True),
        _row("s-dup-b", "outflow", "m-dup", "Twin", 1, hidden=True),
        _row("s-dup-a", "outflow", "m-dup", "twin", 1, hidden=True),
    ]
    ix = CategoryIndex(rows)
    r = ix.resolve("outflow", "food", "GROCERIES")
    check(r is not None and r.id == "s-groc",
          "index: resolve is case-insensitive, and a visible 'Groceries' beats a hidden 'groceries' under the same main",
          r)
    r = ix.resolve("outflow", "Food", "groceries")
    check(r is not None and r.id == "s-groc",
          "index: the hidden 'groceries' is not picked while a visible match exists", r)
    check(ix.resolve("outflow", "Gone", "Gone sub").id == "s-gone",
          "index: resolve includes hidden categories when there is no visible one")
    check(ix.resolve("outflow", "Dup", "twin").id == "s-dup-a",
          "index: among several hidden matches the pick is deterministic (position, then id)")
    check(ix.resolve("outflow", "Food", None).id == "m-food" and ix.resolve("outflow", "Food", "  ").id == "m-food",
          "index: sub None (or blank) gives the main")
    check(ix.resolve("inflow", "Food", "Groceries") is None and ix.resolve("outflow", "Food", "Nope") is None
          and ix.resolve("outflow", "Nope", "Groceries") is None and ix.resolve("outflow", "", "Cafe") is None,
          "index: a wrong type, sub or main resolves to nothing")
    check(ix.selectable("s-groc") and ix.selectable("m-food") and ix.selectable("s-cafe"),
          "index: visible categories are selectable")
    check(not ix.selectable("s-hid") and not ix.selectable("s-old") and not ix.selectable("m-old")
          and not ix.selectable("s-tr") and not ix.selectable("m-tr") and not ix.selectable("nope")
          and not ix.selectable(None),
          "index: hidden, hidden-main, transfer and unknown categories are not selectable")
    check(ix.visible_tree("outflow") == {"Food": ["Groceries", "Cafe"]}
          and ix.visible_tree("inflow") == {"Work": ["Salary"]},
          "index: visible_tree keeps the order, leaves out hidden, transfer and empty mains", ix.visible_tree("outflow"))
    check([c.id for c in ix.tree("outflow", include_hidden=True)] == ["m-food", "m-old", "m-only-hidden", "m-dup"]
          and [c.id for c in ix.tree("outflow", include_hidden=False)] == ["m-food", "m-only-hidden"],
          "index: tree lists the mains in order, hidden only when asked, never the transfer main")
    check(ix.label("s-groc") == "Food > Groceries" and ix.label("s-groc", " / ") == "Food / Groceries"
          and ix.label("m-food") == "Food", "index: label is 'Main > Sub', or 'Main' for a main")
    check(ix.main_of("s-groc").id == "m-food" and ix.main_of("m-food").id == "m-food"
          and ix.by_key("outflow:food/groceries").id == "s-groc" and ix.get("zzz") is None,
          "index: main_of, by_key and get")
    try:
        ix.by_key("nope")
        check(False, "index: by_key raises KeyError for a missing key")
    except KeyError:
        check(True, "index: by_key raises KeyError for a missing key")


# ----------------------------------------------------------------------------------------------------- shared helpers
def _person(c, tag, made, name="Cat", plan=None):
    email = f"cid-{name.lower()}-{tag}@example.com"
    c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
    db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
    uid = db.users.find_one({"email": email})["_id"]
    made.append(uid)
    if plan:
        set_plan_sql(uid, plan, in_days(30))
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    return {"id": uid, "h": {"Authorization": f"Bearer {token}"}, "book": book}


def _cat(key):
    rows = db.sql("SELECT * FROM categories WHERE key = %s", key)
    return rows[0] if rows else None


GROC, FUEL, SALARY = ("outflow:food_daily_living/groceries", "outflow:transportation/fuel",
                      "inflow:employment_income/salary")


def _entry_row(tid):
    """The stored entry row, with the names read through its category (entries store only the id)."""
    return db.sql("SELECT t.*, m.name AS main_category, s.name AS sub_category FROM transactions t "
                  "JOIN categories s ON s.id = t.category_id JOIN categories m ON m.id = s.parent_id "
                  "WHERE t.id = %s", tid)[0]


def _code(r):
    try:
        d = r.json().get("detail")
    except ValueError:
        return None
    return d.get("code") if isinstance(d, dict) else None


def _day(back=0):
    return (app_now() - timedelta(days=back)).replace(tzinfo=None).isoformat()


def _new_tx(c, user, **kw):
    body = {"type": "outflow", "date": _day(), "amount": 10, "currency": "usd"} | kw
    return c.post("/api/transactions", headers=user["h"], json=body)


async def _run_job(job_id, subject_id):
    return await stubenv.run_local_job(job_id, subject_id)


# --------------------------------------------------------------------------------------------------------- entries
def section_entries():
    from sql.transactions import category_totals, currency_totals
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, extra_cats = [], []
    groc, fuel, salary = _cat(GROC), _cat(FUEL), _cat(SALARY)
    food = db.sql("SELECT * FROM categories WHERE id = %s", groc["parent_id"])[0]
    main_fuel = db.sql("SELECT name FROM categories WHERE id = %s", fuel["parent_id"])[0]["name"]
    try:
        u = _person(c, tag, made, plan="plus")
        # a hidden legacy-style sub under a visible main, and a hidden main with a visible sub
        hidden_sub, hidden_main, under_hidden_main = (str(uuid.uuid4()) for _ in range(3))
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', %s, %s, 99, true)", hidden_sub, food["id"], f"Legacy Sub {tag}")
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', NULL, %s, 98, true)", hidden_main, f"Legacy Main {tag}")
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', %s, %s, 0, false)", under_hidden_main, hidden_main, f"Under Hidden {tag}")
        extra_cats += [under_hidden_main, hidden_main, hidden_sub]

        # ---- create by names (old app)
        r = _new_tx(c, u, main_category=food["name"], sub_category=groc["name"], description="by names")
        j = r.json() if r.status_code == 200 else {}
        row = _entry_row(j["id"]) if j else {}
        check(r.status_code == 200 and j.get("category_id") == groc["id"] and j.get("main_category_id") == food["id"]
              and j.get("main_category") == food["name"] and j.get("sub_category") == groc["name"]
              and "main_category_my" in j and "sub_category_my" in j
              and row.get("category_id") == groc["id"] and row.get("main_category") == food["name"]
              and row.get("sub_category") == groc["name"],
              "entries: create by names (old app) stores the id and returns names plus ids",
              f"{r.status_code} {r.text[:300]}")
        by_names = j.get("id")

        # ---- create by id (new app); the id wins over the names
        r = _new_tx(c, u, category_id=fuel["id"])
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("category_id") == fuel["id"] and j.get("sub_category") == fuel["name"]
              and j.get("main_category") == main_fuel,
              "entries: create by category_id (new app) returns the names", f"{r.status_code} {r.text[:300]}")
        r = _new_tx(c, u, category_id=fuel["id"], main_category=food["name"], sub_category=groc["name"])
        check(r.status_code == 200 and r.json().get("category_id") == fuel["id"],
              "entries: a given category_id wins over the names", f"{r.status_code} {r.text[:200]}")

        # ---- unknown names and ids
        for label, body in (
                ("an unknown name", {"main_category": "No Such Main", "sub_category": "No Such Sub"}),
                ("a sub under the wrong main", {"main_category": main_fuel, "sub_category": groc["name"]}),
                ("a main without a sub", {"main_category": food["name"], "sub_category": ""}),
                ("a main id", {"category_id": food["id"]}),
                ("an unknown id", {"category_id": str(uuid.uuid4())}),
                ("an id of the other type", {"category_id": salary["id"]}),
                ("nothing at all", {}),
                ("the transfer category by name", {"main_category": "Transfer", "sub_category": "Family wallet"})):
            r = _new_tx(c, u, **body)
            check(r.status_code == 422 and _code(r) == "unknown_category",
                  f"entries: {label} is 422 unknown_category", f"{r.status_code} {r.text[:200]}")

        # ---- a rename shows on old entries (totals unchanged); an old app's old name is refused, never a 500
        before = db.sql("SELECT COUNT(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
        try:
            db.sql("UPDATE categories SET name = %s WHERE id = %s", f"Supermarket {tag}", groc["id"])
            r = _new_tx(c, u, main_category=food["name"], sub_category=groc["name"])
            check(r.status_code == 422 and _code(r) == "unknown_category",
                  "entries: an older app sending a renamed category's old name gets 422 unknown_category",
                  f"{r.status_code} {r.text[:200]}")
            after = db.sql("SELECT COUNT(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
            check(before == after, "entries: a refused entry is not stored")
            r = c.get(f"/api/transactions/{by_names}", headers=u["h"])
            j = r.json()
            check(r.status_code == 200 and j["sub_category"] == f"Supermarket {tag}" and j["category_id"] == groc["id"],
                  "entries: a renamed category shows the new name on old entries", f"{r.status_code} {r.text[:200]}")
            listed = c.get("/api/transactions", headers=u["h"], params={"limit": 100}).json()
            check(any(t["category_id"] == groc["id"] for t in listed)
                  and all(t["sub_category"] == f"Supermarket {tag}" for t in listed if t["category_id"] == groc["id"]),
                  "entries: the list shows the new name too")
            by_id = {t["category_id"]: t for t in _backend_async(lambda: category_totals(u["book"]))}
            check(by_id[groc["id"]]["total"] == 10.0 and by_id[groc["id"]]["count"] == 1
                  and by_id[groc["id"]]["sub_category"] == f"Supermarket {tag}"
                  and by_id[groc["id"]]["main_category_id"] == food["id"]
                  and {"main_category_my", "sub_category_my"} <= set(by_id[groc["id"]]),
                  "entries: category_totals groups by category_id with the joined names; totals unchanged by the rename",
                  by_id.get(groc["id"]))
            r = c.put(f"/api/transactions/{by_names}", headers=u["h"],
                      json={"type": "outflow", "main_category": food["name"], "sub_category": f"Supermarket {tag}",
                            "amount": 11})
            check(r.status_code == 200 and r.json()["amount"] == 11 and r.json()["category_id"] == groc["id"],
                  "entries: update by the new name keeps the category", f"{r.status_code} {r.text[:200]}")
        finally:
            db.sql("UPDATE categories SET name = %s WHERE id = %s", groc["name"], groc["id"])

        # ---- hidden: refused for a new entry, kept for an old one
        old = str(uuid.uuid4())
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, date, account_id) "
               "VALUES (%s, %s, 'outflow', %s, 20, now(), %s)", old, u["book"], hidden_sub, db.account_id(u["book"]))
        r = _new_tx(c, u, category_id=hidden_sub)
        check(r.status_code == 422 and _code(r) == "category_hidden",
              "entries: a hidden category is refused for a new entry (422 category_hidden) by id",
              f"{r.status_code} {r.text[:200]}")
        r = _new_tx(c, u, main_category=food["name"], sub_category=f"Legacy Sub {tag}")
        check(r.status_code == 422 and _code(r) == "category_hidden",
              "entries: ... and by name", f"{r.status_code} {r.text[:200]}")
        r = _new_tx(c, u, category_id=under_hidden_main)
        check(r.status_code == 422 and _code(r) == "category_hidden",
              "entries: a visible sub of a hidden main is refused too (category_hidden)",
              f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{old}", headers=u["h"],
                  json={"type": "outflow", "main_category": food["name"], "sub_category": f"Legacy Sub {tag}",
                        "amount": 25, "description": "edited"})
        row = _entry_row(old)
        check(r.status_code == 200 and r.json()["amount"] == 25 and r.json()["category_id"] == hidden_sub
              and row["category_id"] == hidden_sub and float(row["amount"]) == 25,
              "entries: a hidden category is refused for a new entry (422 category_hidden) but an old entry in it "
              "updates its amount (names resent), keeping its category", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{old}", headers=u["h"], json={"amount": 26})
        check(r.status_code == 200 and r.json()["category_id"] == hidden_sub,
              "entries: ... also when only the amount is sent", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{old}", headers=u["h"], json={"category_id": hidden_sub, "amount": 27})
        check(r.status_code == 200 and r.json()["category_id"] == hidden_sub,
              "entries: ... and when its own category_id is sent back", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{by_names}", headers=u["h"], json={"category_id": hidden_sub})
        check(r.status_code == 422 and _code(r) == "category_hidden",
              "entries: changing an entry INTO a hidden category is refused", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{old}", headers=u["h"],
                  json={"main_category": "No Such Main", "sub_category": "x"})
        check(r.status_code == 422 and _code(r) == "unknown_category",
              "entries: update to an unknown name is 422 unknown_category", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{old}", headers=u["h"], json={"type": "inflow"})
        check(r.status_code == 422 and _code(r) == "unknown_category",
              "entries: changing only the type (the category does not exist in the other type) is 422", r.status_code)
        r = c.put(f"/api/transactions/{old}", headers=u["h"], json={"category_id": fuel["id"]})
        row = _entry_row(old)
        check(r.status_code == 200 and row["category_id"] == fuel["id"] and row["sub_category"] == fuel["name"],
              "entries: moving an entry out of a hidden category works and writes the id and the names together",
              f"{r.status_code} {r.text[:200]}")

        # ---- the category list
        for t in ("outflow", "inflow"):
            r = c.get(f"/api/categories/{t}")
            lst = r.json() if r.status_code == 200 else []
            names = {m["main_category"] for m in lst} | {s for m in lst for s in m["sub_categories"]}
            shaped = all(m.get("id") and "name_my" in m and m.get("icon") and m.get("subs")
                         and [s["name"] for s in m["subs"]] == m["sub_categories"]
                         and all(s.get("id") and "name_my" in s for s in m["subs"]) for m in lst)
            check(r.status_code == 200 and lst and shaped
                  and not names & {"Transfer", "Family wallet", f"Legacy Sub {tag}", f"Legacy Main {tag}",
                                   f"Under Hidden {tag}"},
                  f"entries: the {t} category list leaves out hidden and transfer categories and carries ids, "
                  "name_my and icon", f"{r.status_code} {str(lst)[:200]}")

        # ---- batch
        r = c.post("/api/transactions/batch-create", headers=u["h"], json={"transactions": [
            {"type": "outflow", "category_id": fuel["id"], "date": _day(), "amount": 1, "currency": "usd"},
            {"type": "outflow", "main_category": food["name"], "sub_category": groc["name"], "date": _day(),
             "amount": 2, "currency": "usd"},
            {"type": "inflow", "main_category": "Employment Income", "sub_category": "Salary", "date": _day(),
             "amount": 3, "currency": "usd"}]})
        j = r.json()["transactions"] if r.status_code == 200 else []
        stored = [_entry_row(x["id"])["category_id"] for x in j]
        check(r.status_code == 200 and stored == [fuel["id"], groc["id"], salary["id"]]
              and [x["category_id"] for x in j] == stored,
              "entries: batch-create with a mix of ids and names stores all ids", f"{r.status_code} {r.text[:300]}")
        n0 = db.sql("SELECT COUNT(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
        r = c.post("/api/transactions/batch-create", headers=u["h"], json={"transactions": [
            {"type": "outflow", "category_id": fuel["id"], "date": _day(), "amount": 1, "currency": "usd"},
            {"type": "outflow", "category_id": hidden_sub, "date": _day(), "amount": 1, "currency": "usd",
             "description": "bad one"}]})
        n1 = db.sql("SELECT COUNT(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
        check(r.status_code == 422 and _code(r) == "category_hidden" and "Transaction #2" in r.text and n0 == n1,
              "entries: batch-create refuses the whole batch for one hidden category, naming the item",
              f"{r.status_code} {r.text[:300]} {n0} {n1}")

        # ---- a recurring child copies the parent's category_id, also after that category is hidden
        r = _new_tx(c, u, category_id=fuel["id"], date=_day(3), description="recurring",
                    recurrence={"enabled": True, "config": {"frequency": "daily"}})
        parent = r.json()["id"] if r.status_code == 200 else None
        check(parent is not None, "entries: setup, a recurring parent", f"{r.status_code} {r.text[:200]}")
        db.sql("UPDATE categories SET hidden = true WHERE id = %s", fuel["id"])
        try:
            if parent:
                created = _backend_async(lambda: _run_job("recurring_transactions", u["book"]))
                kids = db.sql("SELECT category_id FROM transactions WHERE repeat_id = %s AND id <> %s", parent, parent)
                check(len(kids) >= 1 and all(k["category_id"] == fuel["id"] for k in kids),
                      "entries: a repeat's copies keep its category_id, also after that category is hidden",
                      (created, kids))
        finally:
            db.sql("UPDATE categories SET hidden = false WHERE id = %s", fuel["id"])

        # ---- family transfers, both types
        r = c.post("/api/family", headers=u["h"], json={"name": f"Cat Fam {tag}"})
        check(r.status_code == 200, "entries: setup, a family", f"{r.status_code} {r.text[:200]}")
        _new_tx(c, u, type="inflow", category_id=salary["id"], amount=100000, date=_day(1))
        wallet = "family_wallet"  # the family has no USD wallet yet: the move makes it
        mine = db.sql("SELECT id FROM accounts WHERE book_id = %s AND currency = 'usd' AND kind <> 'family_wallet'",
                      u["book"])[0]["id"]
        moves = [c.post("/api/moves", headers=u["h"], json={"from_account_id": src, "to_account_id": dst, "amount": a,
                                                             "date": _day()})
                 for src, dst, a in ((mine, wallet, 5000), (wallet, mine, 2000))]
        check(all(m.status_code in (200, 201) for m in moves), "entries: setup, a transfer each way",
              [m.text[:200] for m in moves])
        legs = db.sql("SELECT t.type, c.key, m.name AS main_category, c.name AS sub_category FROM transactions t "
                      "JOIN categories c ON c.id = t.category_id JOIN categories m ON m.id = c.parent_id WHERE t.move_id IS NOT NULL AND t.book_id IN "
                      "(SELECT id FROM books WHERE person_id = %s OR family_id IN (SELECT family_id FROM "
                      "family_members WHERE user_id = %s))", u["id"], u["id"])
        keys = sorted((x["type"], x["key"]) for x in legs)
        check(keys == [("inflow", "inflow:transfer/family_wallet")] * 2 + [("outflow", "outflow:transfer/family_wallet")] * 2
              and all((x["main_category"], x["sub_category"]) == ("Transfer", "Family wallet") for x in legs),
              "entries: a transfer still creates both legs in the transfer categories of their type, both types",
              legs)
        listed = c.get("/api/transactions", headers=u["h"], params={"limit": 200}).json()
        tl = [t for t in listed if t.get("move_id")]
        check(len(tl) == 2 and all(t["main_category"] == "Transfer" and t["sub_category"] == "Family wallet"
                                   and t["category_id"] for t in tl),
              "entries: transfer legs are still labelled Transfer / Family wallet in the list", tl)
        totals = _backend_async(lambda: category_totals(u["book"]))
        check(not any(t["main_category"] == "Transfer" for t in totals),
              "entries: a transfer is excluded from category totals",
              [t for t in totals if t["main_category"] == "Transfer"])
        usd = next((x for x in _backend_async(lambda: currency_totals(u["book"])) if x["currency"] == "usd"), {})
        check(usd.get("total_inflow") == 100003.0 and usd.get("transfer_out") == 5000.0
              and usd.get("transfer_in") == 2000.0,
              "entries: ... and from income and spending totals (counted only as transfer_in / transfer_out)", usd)

        # ---- no write path left an id empty or pointing at a main
        left = db.sql("SELECT COUNT(*) AS n FROM transactions t LEFT JOIN categories c ON c.id = t.category_id "
                      "WHERE t.book_id = %s AND t.id <> %s AND (c.id IS NULL OR c.parent_id IS NULL)",
                      u["book"], by_names)[0]["n"]
        nulls = db.sql("SELECT COUNT(*) AS n FROM transactions WHERE book_id = %s AND category_id IS NULL",
                       u["book"])[0]["n"]
        check(left == 0 and nulls == 0,
              "entries: after every path above each entry has a category_id that is a sub category",
              (left, nulls))
    finally:
        for cid in extra_cats:
            db.sql("DELETE FROM transactions WHERE category_id = %s", cid)
            db.sql("DELETE FROM categories WHERE id = %s", cid)
        if made:
            db.sql("DELETE FROM families WHERE id IN (SELECT family_id FROM family_members WHERE user_id = ANY(%s))",
                   made)
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


# ------------------------------------------------------------------------------------------------------- extraction
async def _build(item, keep=True):
    import transaction_routes as tr
    return await tr._build_extraction(item, "usd", keep, today=date(2026, 12, 6))


def _hidden(category_id):
    rows = db.sql("SELECT hidden FROM categories WHERE id = %s", category_id) if category_id else []
    return rows[0]["hidden"] if rows else None


def section_extraction():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        u = _person(c, tag, made, name="Ext")
        # the fake AI answers "Food & Drinks / Coffee" (one item) or Lunch, Taxi Ride, Clothes (several)
        r = c.post("/api/transactions/extract-from-text", headers=u["h"], json={"text": "coffee 2.5 dollars"})
        j = r.json() if r.status_code == 200 else {}
        coffee = _cat("outflow:food_daily_living/coffee_snacks")
        check(r.status_code == 200 and j.get("category_id") == coffee["id"]
              and (j["main_category"], j["sub_category"]) == ("Food & Daily Living", "Coffee & Snacks"),
              "extraction: the fake AI's near-miss names snap and return a category_id (one item)",
              f"{r.status_code} {r.text[:300]}")
        r = c.post("/api/transactions/extract-multiple-from-text", headers=u["h"],
                   json={"text": "lunch, grab, clothes"})
        items = r.json().get("transactions", []) if r.status_code == 200 else []
        want = [_cat("outflow:food_daily_living/restaurants")["id"], _cat("outflow:transportation/taxi")["id"]]
        check(r.status_code == 200 and [i.get("category_id") for i in items][:2] == want,
              "extraction: ... and for several items", f"{r.status_code} {r.text[:300]}")

        # an answer naming a hidden category snaps to a visible one
        food = _cat("outflow:food_daily_living")
        hid_main, hid_sub, hid_food_sub = (str(uuid.uuid4()) for _ in range(3))
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', NULL, %s, 97, true)", hid_main, f"Retired Main {tag}")
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', %s, %s, 0, true)", hid_sub, hid_main, f"Retired Sub {tag}")
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', %s, %s, 77, true)", hid_food_sub, food["id"], f"Retired Food {tag}")
        try:
            x = _backend_async(lambda: _build({"type": "outflow", "main_category": f"Retired Main {tag}",
                                               "sub_category": f"Retired Sub {tag}", "amount": 5}))
            check(x is not None and _hidden(x.category_id) is False,
                  "extraction: an answer naming a hidden category snaps to a visible one",
                  x and (x.main_category, x.sub_category, x.category_id))
            x = _backend_async(lambda: _build({"type": "outflow", "main_category": food["name"],
                                               "sub_category": f"Retired Food {tag}", "amount": 5}))
            check(x is not None and _hidden(x.category_id) is False and x.main_category == food["name"],
                  "extraction: a hidden sub of a visible main snaps to a visible sub of that main",
                  x and (x.main_category, x.sub_category))
        finally:
            db.sql("DELETE FROM categories WHERE id = ANY(%s)", [hid_sub, hid_food_sub, hid_main])

        # the catch-all still works after it is renamed
        fb = _cat("outflow:other_adjustments/other_expenses")
        fbi = _cat("inflow:other_income/other_income")
        try:
            db.sql("UPDATE categories SET name = %s WHERE id = %s", f"Everything Else {tag}", fb["id"])
            db.sql("UPDATE categories SET name = %s WHERE id = %s", f"Misc Income {tag}", fbi["id"])
            x = _backend_async(lambda: _build({"type": "outflow", "main_category": "zzzz", "sub_category": "qqqq",
                                               "amount": 5}))
            y = _backend_async(lambda: _build({"type": "inflow", "main_category": "zzzz", "sub_category": "qqqq",
                                               "amount": 5}))
            check(x is not None and y is not None and x.category_id == fb["id"]
                  and x.sub_category == f"Everything Else {tag}" and y.category_id == fbi["id"]
                  and y.sub_category == f"Misc Income {tag}",
                  "extraction: the catch-all still works after the catch-all is renamed (both types)",
                  (x and (x.sub_category, x.category_id), y and (y.sub_category, y.category_id)))
        finally:
            db.sql("UPDATE categories SET name = %s WHERE id = %s", fb["name"], fb["id"])
            db.sql("UPDATE categories SET name = %s WHERE id = %s", fbi["name"], fbi["id"])
    finally:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


# --------------------------------------------------------------------------------------------------------- budgets
def _som(user):
    """Midnight of the first of the month on the user's book's own calendar (the server decides active/upcoming on the
    book's day, which near a month boundary is not the test machine's day)."""
    from tz_utils import local_today, zone_for
    rows = db.sql("SELECT u.timezone FROM books b JOIN users u ON u.id = b.person_id WHERE b.id = %s", user["book"])
    first = local_today(zone_for(rows[0]["timezone"] if rows else None)).replace(day=1)
    return datetime(first.year, first.month, 1)


def _post_budget(c, user, lines, total=1000, name="CI budget", start=None, **extra):
    body = {"name": name, "period": "monthly", "start_date": (start or _som(user)).isoformat(), "currency": "usd",
            "total_budget": total, "category_budgets": lines} | extra
    return c.post("/api/budgets", headers=user["h"], json=body)


def _line_rows(budget_id):
    """The stored lines, with the names read through the category each points at (a main-only line has sub None)."""
    return db.sql("SELECT a.*, COALESCE(p.name, c.name) AS main_category, CASE WHEN p.id IS NOT NULL THEN c.name END "
                  "AS sub_category FROM budget_allocations a JOIN categories c ON c.id = a.category_id "
                  "LEFT JOIN categories p ON p.id = c.parent_id WHERE a.budget_id = %s ORDER BY a.position", budget_id)


def _by_id(body):
    return {x.get("category_id"): x for x in (body or {}).get("category_budgets") or []}


def section_budgets():
    import budget_service as bs
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, extra_cats = [], []
    groc, fuel = _cat(GROC), _cat(FUEL)
    rest = _cat("outflow:food_daily_living/restaurants")
    food = db.sql("SELECT * FROM categories WHERE id = %s", groc["parent_id"])[0]
    main_fuel = db.sql("SELECT * FROM categories WHERE id = %s", fuel["parent_id"])[0]
    salary = _cat(SALARY)
    renamed = []
    try:
        u = _person(c, tag, made, name="Bud", plan="plus")
        hidden_sub, hidden_sub2 = str(uuid.uuid4()), str(uuid.uuid4())
        for cid, pos in ((hidden_sub, 97), (hidden_sub2, 98)):
            db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
                   "(%s, 'outflow', %s, %s, %s, true)", cid, food["id"], f"Old Bud {pos} {tag}", pos)
        extra_cats += [hidden_sub, hidden_sub2]

        # ---- create by names (an older app) and by ids; responses carry both
        r = _post_budget(c, u, [
            {"main_category": food["name"], "sub_category": None, "allocated_amount": 300},
            {"category_id": groc["id"], "allocated_amount": 100},
            {"main_category": main_fuel["name"], "sub_category": fuel["name"], "allocated_amount": 50}], total=350)
        body = r.json() if r.status_code == 200 else {}
        lines = _by_id(body)
        fl, gl, ul = lines.get(food["id"], {}), lines.get(groc["id"], {}), lines.get(fuel["id"], {})
        check(r.status_code == 200 and len(lines) == 3
              and (fl.get("main_category"), fl.get("sub_category"), fl.get("main_category_my")) == (food["name"], None, food["name_my"])
              and (gl.get("main_category"), gl.get("sub_category"), gl.get("sub_category_my")) == (food["name"], groc["name"], groc["name_my"])
              and (ul.get("main_category"), ul.get("sub_category")) == (main_fuel["name"], fuel["name"])
              and "main_category_my" in ul and "sub_category_my" in ul,
              "budgets: create by names and by ids; responses carry both", f"{r.status_code} {r.text[:400]}")
        bid = body.get("id")
        rows = _line_rows(bid) if bid else []
        check([x["category_id"] for x in rows] == [food["id"], groc["id"], fuel["id"]]
              and [(x["main_category"], x["sub_category"]) for x in rows]
              == [(food["name"], None), (food["name"], groc["name"]), (main_fuel["name"], fuel["name"])],
              "budgets: the stored lines hold the ids (a main id for a main-only line) and the names together", rows)
        g = c.get(f"/api/budgets/{bid}", headers=u["h"]).json() if bid else {}
        check(set(_by_id(g)) == {food["id"], groc["id"], fuel["id"]} and all(
            "main_category_my" in x and "sub_category_my" in x for x in g.get("category_budgets", [])),
              "budgets: a GET carries the ids and Myanmar names too")
        for label, line in (("an unknown name", {"main_category": "No Such Main", "sub_category": "No Such Sub"}),
                            ("an unknown id", {"category_id": str(uuid.uuid4())}),
                            ("an inflow id", {"category_id": salary["id"]}),
                            ("the transfer category", {"main_category": "Transfer", "sub_category": "Family wallet"}),
                            ("no category at all", {})):
            r = _post_budget(c, u, [line | {"allocated_amount": 5}])
            check(r.status_code == 422 and _code(r) == "unknown_category",
                  f"budgets: {label} is 422 unknown_category", f"{r.status_code} {r.text[:200]}")

        # ---- spent: a main-only line counts its subs' entries, a sub line only its own sub
        for cat, amount in ((groc, 40), (rest, 20), (fuel, 10)):
            _new_tx(c, u, category_id=cat["id"], amount=amount)
        c.post(f"/api/budgets/{bid}/refresh", headers=u["h"])
        g = c.get(f"/api/budgets/{bid}", headers=u["h"]).json()
        spent = {k: (v["spent_amount"], v["percentage_used"]) for k, v in _by_id(g).items()}
        want = {food["id"]: (60.0, 20.0), groc["id"]: (40.0, 40.0), fuel["id"]: (10.0, 20.0)}
        check(spent == want and abs(g["total_spent"] - 70) < 1e-9,
              "budgets: spent for a main-only line counts its subs' entries; a sub line counts only its sub",
              (spent, g.get("total_spent")))

        # ---- renaming the main (and a sub) changes no spent or percentage
        try:
            for cat, name in ((food, f"Eats {tag}"), (groc, f"Market {tag}")):
                db.sql("UPDATE categories SET name = %s WHERE id = %s", name, cat["id"])
                renamed.append(cat)
            c.post(f"/api/budgets/{bid}/refresh", headers=u["h"])
            g = c.get(f"/api/budgets/{bid}", headers=u["h"]).json()
            after = {k: (v["spent_amount"], v["percentage_used"]) for k, v in _by_id(g).items()}
            gl = _by_id(g).get(groc["id"], {})
            check(after == want and abs(g["total_spent"] - 70) < 1e-9
                  and (gl.get("main_category"), gl.get("sub_category")) == (f"Eats {tag}", f"Market {tag}"),
                  "budgets: renaming the main changes no spent or percentage (and the lines show the new names)",
                  (after, gl))
            # an older app sending the old name for a NEW line gets a clean 422, never a 500
            r = _post_budget(c, u, [{"main_category": food["name"], "sub_category": groc["name"],
                                     "allocated_amount": 5}])
            check(r.status_code == 422 and _code(r) == "unknown_category",
                  "budgets: a line with a renamed category's old name is 422 unknown_category",
                  f"{r.status_code} {r.text[:200]}")
        finally:
            for cat in renamed:
                db.sql("UPDATE categories SET name = %s WHERE id = %s", cat["name"], cat["id"])
            renamed.clear()

        # ---- hidden: refused for a new line, kept for an existing one
        r = _post_budget(c, u, [{"category_id": hidden_sub, "allocated_amount": 5}])
        check(r.status_code == 422 and _code(r) == "category_hidden",
              "budgets: a hidden category is refused for a new budget (422 category_hidden) by id",
              f"{r.status_code} {r.text[:200]}")
        r = _post_budget(c, u, [{"main_category": food["name"], "sub_category": f"Old Bud 97 {tag}",
                                 "allocated_amount": 5}])
        check(r.status_code == 422 and _code(r) == "category_hidden", "budgets: ... and by name",
              f"{r.status_code} {r.text[:200]}")
        r = _post_budget(c, u, [{"category_id": groc["id"], "allocated_amount": 100}], total=100, name="hid")
        hb = r.json().get("id") if r.status_code == 200 else None
        check(hb is not None, "budgets: setup, a budget to carry an old hidden line", f"{r.status_code} {r.text[:200]}")
        if hb:
            db.sql("INSERT INTO budget_allocations (budget_id, position, category_id, "
                   "allocated_amount) VALUES (%s, 1, %s, 20)", hb, hidden_sub)
            r = c.put(f"/api/budgets/{hb}", headers=u["h"], json={"category_budgets": [
                {"category_id": groc["id"], "allocated_amount": 100},
                {"main_category": food["name"], "sub_category": f"Old Bud 97 {tag}", "allocated_amount": 55}]})
            rows = _line_rows(hb)
            check(r.status_code == 200 and [x["category_id"] for x in rows] == [groc["id"], hidden_sub]
                  and float(rows[1]["allocated_amount"]) == 55.0,
                  "budgets: a hidden category is refused for a new line, but an existing budget with it still "
                  "updates its amount (names sent)", f"{r.status_code} {r.text[:200]}")
            r = c.put(f"/api/budgets/{hb}", headers=u["h"], json={"category_budgets": [
                {"category_id": groc["id"], "allocated_amount": 100},
                {"category_id": hidden_sub, "allocated_amount": 56}]})
            check(r.status_code == 200 and float(_line_rows(hb)[1]["allocated_amount"]) == 56.0,
                  "budgets: ... and with its own category_id sent back", f"{r.status_code} {r.text[:200]}")
            r = c.put(f"/api/budgets/{hb}", headers=u["h"], json={"category_budgets": [
                {"category_id": groc["id"], "allocated_amount": 100},
                {"category_id": hidden_sub, "allocated_amount": 56},
                {"category_id": hidden_sub2, "allocated_amount": 5}]})
            check(r.status_code == 422 and _code(r) == "category_hidden",
                  "budgets: adding another hidden category to an existing budget is refused",
                  f"{r.status_code} {r.text[:200]}")
            r = c.get(f"/api/budgets/{hb}", headers=u["h"])
            check(r.status_code == 200 and hidden_sub in _by_id(r.json()),
                  "budgets: a hidden line is still read back with its names")

            # ---- a budget that already has a Transfer line (made before lines were checked) can still be edited
            transfer_main = _cat("outflow:transfer")
            db.sql("INSERT INTO budget_allocations (budget_id, position, category_id, allocated_amount) "
                   "VALUES (%s, 2, %s, 10)", hb, transfer_main["id"])
            keep_lines = [{"category_id": groc["id"], "allocated_amount": 100},
                          {"category_id": hidden_sub, "allocated_amount": 56}]
            r = c.put(f"/api/budgets/{hb}", headers=u["h"], json={"name": "renamed", "category_budgets": keep_lines + [
                {"category_id": transfer_main["id"], "allocated_amount": 11}]})
            rows = _line_rows(hb)
            check(r.status_code == 200 and rows[-1]["category_id"] == transfer_main["id"]
                  and float(rows[-1]["allocated_amount"]) == 11.0,
                  "budgets: a PUT resending an existing Transfer line (by id) is 200 and keeps its category",
                  f"{r.status_code} {r.text[:200]}")
            r = c.put(f"/api/budgets/{hb}", headers=u["h"], json={"category_budgets": keep_lines + [
                {"main_category": "Transfer", "allocated_amount": 12}]})
            rows = _line_rows(hb)
            check(r.status_code == 200 and rows[-1]["category_id"] == transfer_main["id"],
                  "budgets: ... and by name (an older app)", f"{r.status_code} {r.text[:200]}")
            r = _post_budget(c, u, [{"main_category": "Transfer", "allocated_amount": 5}])
            check(r.status_code == 422 and _code(r) == "unknown_category",
                  "budgets: a NEW Transfer line is still refused", f"{r.status_code} {r.text[:200]}")

            # ---- a hidden line resent by name stays on its hidden category when a visible one now has that name
            old_name = f"Old Bud 97 {tag}"
            dup = str(uuid.uuid4())
            db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
                   "(%s, 'outflow', %s, %s, 96, false)", dup, food["id"], old_name)
            extra_cats.append(dup)
            db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, "
                   "date, currency, account_id) VALUES (%s, %s, 'outflow', %s, 7, %s, 'usd', %s)", str(uuid.uuid4()),
                   u["book"], hidden_sub, app_now().replace(tzinfo=None), db.account_id(u["book"], "usd"))
            c.post(f"/api/budgets/{hb}/refresh", headers=u["h"])
            before = _by_id(c.get(f"/api/budgets/{hb}", headers=u["h"]).json()).get(hidden_sub, {})
            r = c.put(f"/api/budgets/{hb}", headers=u["h"], json={"category_budgets": [
                {"category_id": groc["id"], "allocated_amount": 100},
                {"main_category": food["name"], "sub_category": old_name, "allocated_amount": 60}]})
            after = _by_id(c.get(f"/api/budgets/{hb}", headers=u["h"]).json()).get(hidden_sub, {})
            rows = _line_rows(hb)
            check(r.status_code == 200 and [x["category_id"] for x in rows] == [groc["id"], hidden_sub]
                  and before.get("spent_amount") == 7.0 and after.get("spent_amount") == 7.0,
                  "budgets: a hidden line resent by name keeps its category and spent when a visible category was "
                  "later given the same name", (r.status_code, r.text[:200], before, after))
            db.sql("DELETE FROM categories WHERE id = %s", dup)  # the AI check below expects the hidden one alone

        # ---- the AI suggestion maps "Main" and "Main - Sub" answers to ids and drops unknown ones
        import json as _json
        from ai_providers.types import Completion

        def item(text, amount=10):
            return {"main_category": text, "allocated_amount": amount}

        async def parse(answer):
            from sql.categories import load_index
            index = await load_index()
            return bs._parse_budget_answer(index)(Completion(_json.dumps(answer), 1, 1, "stop"))
        answer = {"categories": [
            item(f"{food['name']} - {groc['name']}", 100), item("food & daily living", 300), item("Nope"),
            item(f"{food['name']} - Nope"), item(f"{food['name']} - Old Bud 97 {tag}"), item(food["name"], 5),
            item(f"{main_fuel['name']} - {fuel['name']}", 50)], "reasoning": "r"}
        try:
            got = _backend_async(lambda: parse(answer))["categories"]
            got = [(x.category_id, x.sub_category, x.allocated_amount) for x in got]
        except Exception as e:  # noqa: BLE001
            got = repr(e)[:300]
        want_lines = [(groc["id"], groc["name"], 100), (food["id"], None, 300), (fuel["id"], fuel["name"], 50)]
        check(got == want_lines,
              "budgets: the AI suggestion maps 'Main' and 'Main - Sub' answers to ids, drops unknown and hidden ones "
              "and a repeated line", got)

        # ---- defaults for a new user (too little data) use the keyed mains, also after one is renamed
        from budget_models import BudgetPeriod
        empty = _person(c, tag, made, name="Empty")
        default_keys = list(bs._DEFAULT_MONTHLY_BUDGETS)
        want_ids = [_cat(k)["id"] for k in default_keys if _cat(k)]

        async def basic(include=None):
            s = await bs.BudgetAnalyzer(empty["book"]).generate_ai_suggestions(
                BudgetPeriod.MONTHLY, app_today(), None, 3, include, None, "usd")
            return [(getattr(x, "category_id", None), x.main_category, x.sub_category) for x in s.category_budgets]
        try:
            db.sql("UPDATE categories SET name = %s WHERE id = %s", f"Eats {tag}", food["id"])
            renamed.append(food)
            got = _backend_async(basic)
            check(len(want_ids) == len(default_keys) and [g[0] for g in got] == want_ids
                  and (food["id"], f"Eats {tag}", None) in got,
                  "budgets: defaults for a new user use the keyed mains after one is renamed", got)
            got = _backend_async(lambda: basic([f"Eats {tag}"]))
            check(got == [(food["id"], f"Eats {tag}", None)],
                  "budgets: include_categories names resolve to main ids (the renamed main is found by its name)", got)
        finally:
            for cat in renamed:
                db.sql("UPDATE categories SET name = %s WHERE id = %s", cat["name"], cat["id"])
            renamed.clear()

        # ---- rollover copies line ids to the next budget (also after the main is renamed)
        last = (_som(u) - timedelta(days=1)).replace(day=1)
        r = _post_budget(c, u, [
            {"category_id": food["id"], "allocated_amount": 300}, {"category_id": groc["id"], "allocated_amount": 100},
            {"category_id": fuel["id"], "allocated_amount": 50}], total=350, name="CI roll", start=last)
        pid = r.json().get("id") if r.status_code == 200 else None
        check(pid is not None, "budgets: setup, last month's budget", f"{r.status_code} {r.text[:200]}")
        if pid:
            db.sql("UPDATE budgets SET auto_create_enabled = true, auto_create_with_ai = false "
                   "WHERE id = %s", pid)

            async def roll():
                from sql import budgets as budgets_db
                stubenv.patch_loaded_modules()
                return await bs.auto_create_next_budget(await budgets_db.get_budget(pid, u["book"]))
            try:
                db.sql("UPDATE categories SET name = %s WHERE id = %s", f"Eats {tag}", food["id"])
                renamed.append(food)
                child = _backend_async(roll)
            finally:
                for cat in renamed:
                    db.sql("UPDATE categories SET name = %s WHERE id = %s", cat["name"], cat["id"])
                renamed.clear()
            rows = _line_rows(child) if child else []
            check(child and [x["category_id"] for x in rows] == [food["id"], groc["id"], fuel["id"]]
                  and [float(x["allocated_amount"]) for x in rows] == [300.0, 100.0, 50.0],
                  "budgets: rollover copies line ids to the next budget (a renamed main changes nothing stored)",
                  (child, rows))
    finally:
        for cid in renamed:
            db.sql("UPDATE categories SET name = %s WHERE id = %s", cid["name"], cid["id"])
        if made:
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)
        for cid in extra_cats:
            db.sql("DELETE FROM budget_allocations WHERE category_id = %s", cid)
            db.sql("DELETE FROM categories WHERE id = %s", cid)


# --------------------------------------------------------------------------------------------------------- readers
def _bare_entry(book, cat, amount, when, **extra):
    """An entry stored by id (the name columns hold the names it was made with)."""
    sub = db.sql("SELECT * FROM categories WHERE id = %s", cat)[0]
    main = db.sql("SELECT * FROM categories WHERE id = %s", sub["parent_id"])[0]
    return _entry(book, "outflow", main["name"], sub["name"], amount, category_id=cat, date=when, currency="usd",
                  **extra)


def section_readers():
    from tz_utils import default_zone
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, extra_cats, renamed = [], [], []
    groc = _cat(GROC)
    old_sub = groc["name"]
    food = db.sql("SELECT * FROM categories WHERE id = %s", groc["parent_id"])[0]

    def rename(cat, name, name_my=None):
        if cat not in renamed:
            renamed.append(cat)
        db.sql("UPDATE categories SET name = %s, name_my = %s WHERE id = %s", name, name_my, cat["id"])

    try:
        # ---- an unusual-spending notice is not repeated after its main is renamed
        import notification_service as ns
        n = _person(c, tag, made, name="Ntc", plan="plus")
        for back in (15, 17, 19, 21, 23):
            _bare_entry(n["book"], groc["id"], 10, _day(back))
        _bare_entry(n["book"], groc["id"], 900, _day(1))

        def notices():
            return db.sql("SELECT * FROM notifications WHERE user_id = %s AND type = 'unusual_spending'", n["id"])

        _backend_async(lambda: ns.analyze_unusual_spending(n["book"]))
        first = notices()
        check(len(first) == 1 and first[0]["category_id"] == food["id"] and first[0]["label"] is None and food["name"] in first[0]["message"],
              "readers: an unusual-spending notice is keyed by the main's id and names the main",
              [(x["category_id"], x["label"], x["message"]) for x in first])
        rename(food, f"Eating {tag}")
        _backend_async(lambda: ns.analyze_unusual_spending(n["book"]))
        check(len(notices()) == 1,
              "readers: an unusual-spending notice is not repeated after its main is renamed",
              [(x["category_id"], x["message"]) for x in notices()])
        db.sql("DELETE FROM notifications WHERE user_id = %s", n["id"])
        db.sql("UPDATE users SET language = 'my' WHERE id = %s", n["id"])
        rename(food, f"Eating {tag}", f"စားသောက် {tag}")
        _backend_async(lambda: ns.analyze_unusual_spending(n["book"]))
        got = notices()
        check(len(got) == 1 and f"စားသောက် {tag}" in got[0]["message"] and f"Eating {tag}" not in got[0]["message"],
              "readers: the notice shows the main's Myanmar name in a Myanmar person's language",
              [x["message"] for x in got])
        # the app's API gives the main's current English name, never the stored id
        def api_names(user, type_):
            return [x["label"] for x in c.get("/api/notifications", headers=user["h"]).json() if x["type"] == type_]

        check(api_names(n, "unusual_spending") == [f"Eating {tag}"],
              "readers: the notifications API shows an unusual-spending notice's label as the main's current "
              "English name (stored: the id)", api_names(n, "unusual_spending"))
        rename(food, f"Dining {tag}", f"စားသောက် {tag}")
        check(api_names(n, "unusual_spending") == [f"Dining {tag}"],
              "readers: ... and after another rename the new name", api_names(n, "unusual_spending"))

        # a large-expense notice names the main in the person's language
        def large(user_id, book):
            db.sql("DELETE FROM notifications WHERE user_id = %s AND type = 'large_transaction'", user_id)
            doc = {"_id": str(uuid.uuid4()), "amount": 100000, "type": "outflow", "currency": "usd",
                   "description": "big", "main_category": f"Dining {tag}", "main_category_my": f"စားသောက် {tag}"}
            _backend_async(lambda: ns.check_large_transaction(book, doc))
            return [x["message"] for x in db.sql(
                "SELECT message FROM notifications WHERE user_id = %s AND type = 'large_transaction'", user_id)]
        msgs = large(n["id"], n["book"])
        check(len(msgs) == 1 and f"စားသောက် {tag}" in msgs[0] and f"Dining {tag}" not in msgs[0],
              "readers: a large-expense notice shows the main's Myanmar name to a Myanmar person", msgs)
        db.sql("UPDATE users SET language = 'en' WHERE id = %s", n["id"])
        msgs = large(n["id"], n["book"])
        check(len(msgs) == 1 and f"Dining {tag}" in msgs[0] and "စားသောက်" not in msgs[0],
              "readers: ... and the English name to an English person", msgs)
        rename(food, food["name"])  # back to the seeded name for the rest

        # ---- a payment reminder for a description-less monthly pattern is keyed by the category's id
        p = _person(c, tag, made, name="Pay", plan="plus")
        for back in (27, 57, 87):
            _bare_entry(p["book"], groc["id"], 30, _day(back))
        fuel_id = _cat(FUEL)["id"]
        for i in range(7):
            _bare_entry(p["book"], fuel_id, 5, _day(3 + i), description=f"filler {i}")

        def remind():
            _backend_async(lambda: ns.payment_reminders_for_person(p["id"], app_today(), default_zone()))
            return db.sql("SELECT category_id, label FROM notifications WHERE user_id = %s AND type = 'payment_reminder'",
                          p["id"])
        rows = remind()
        check(len(rows) == 1 and rows[0]["category_id"] == groc["id"] and rows[0]["label"] is None
              and api_names(p, "payment_reminder") == [old_sub],
              "readers: a description-less payment reminder is stored by category id, and the API shows the "
              "category's English name", (rows, api_names(p, "payment_reminder")))
        rename(groc, f"Shop {tag}")
        check(len(remind()) == 1 and api_names(p, "payment_reminder") == [f"Shop {tag}"],
              "readers: ... it is not repeated after the category is renamed, and shows the new name",
              api_names(p, "payment_reminder"))
        rename(groc, old_sub)

        # ---- the report's by-category items carry ids and the current names; two categories of one name stay two items
        r_user = _person(c, tag, made, name="Rdr", plan="plus")
        twin = str(uuid.uuid4())
        db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES "
               "(%s, 'outflow', %s, %s, 97, true)", twin, food["id"], old_sub)
        extra_cats.append(twin)
        _bare_entry(r_user["book"], groc["id"], 10, _day())
        _bare_entry(r_user["book"], groc["id"], 5, _day())
        _bare_entry(r_user["book"], twin, 7, _day())
        db.sql("UPDATE categories SET name = %s, name_my = %s WHERE id = %s", f"Market {tag}", f"ဈေး {tag}", groc["id"])
        db.sql("UPDATE categories SET name = %s WHERE id = %s", f"Market {tag}", twin)
        renamed.append(groc)
        main_my = f"အစား {tag}"
        renamed.append(food)
        db.sql("UPDATE categories SET name_my = %s WHERE id = %s", main_my, food["id"])
        r = c.post("/api/reports/generate", headers=r_user["h"], json={"period": "month", "currency": "usd"})
        items = r.json().get("outflow_by_category", []) if r.status_code == 200 else []
        by_id = {i.get("category_id"): i for i in items}
        want = f"{food['name']} > Market {tag}"
        check(r.status_code == 200 and len(items) == 2 and set(by_id) == {groc["id"], twin}
              and all(i["category"] == want for i in items)
              and by_id[groc["id"]]["amount"] == 15 and by_id[groc["id"]]["transaction_count"] == 2
              and by_id[twin]["amount"] == 7
              and all(i["main_category_id"] == food["id"] and i["main_category"] == food["name"]
                      and i["main_category_my"] == main_my for i in items)
              and by_id[groc["id"]]["sub_category_my"] == f"ဈေး {tag}"
              and {"percentage", "transaction_count", "amount"} <= set(items[0]),
              "readers: the report's by-category items carry ids and the current names",
              f"{r.status_code} {r.text[:500]}")
        r = c.post("/api/reports/generate-multi-currency", headers=r_user["h"], json={"period": "month"})
        usd = [x for x in (r.json().get("currency_reports", []) if r.status_code == 200 else [])
               if x["currency"] == "usd"]
        multi = usd[0]["outflow_by_category"] if usd else []
        check(len(multi) == 2 and {i["category_id"] for i in multi} == {groc["id"], twin}
              and all(i["category"] == want and i["main_category_id"] == food["id"] for i in multi),
              "readers: the multi-currency report's items carry ids and the current names too",
              f"{r.status_code} {r.text[:300]}")
        top = c.post("/api/reports/generate", headers=r_user["h"], json={"period": "month", "currency": "usd"}
                     ).json().get("top_expense_category")
        check(top == want, "readers: the top expense category is the current label", top)

        # ---- the chatbot context and the insight inputs use the current names
        from ai_chatbot import FinancialChatbot, FinancialDataProcessor
        import custom_insights_service as cis
        import insights_service as ins
        proc = FinancialDataProcessor(r_user["book"], default_zone())

        async def chat_inputs():
            return (await proc.get_period_totals(), await proc.get_financial_summary(),
                    await proc.create_financial_documents())
        periods, summary, docs = _backend_async(chat_inputs)
        text = FinancialChatbot._period_totals_text(periods)
        cats = summary["currencies"]["usd"]["top_outflow_categories"]
        doc_text = "\n".join(d.page_content for d in docs)
        check(want in text and old_sub not in text,
              "readers: the chatbot's period totals use the current names", text[:300])
        check(cats == {want: 22} and want in doc_text and old_sub not in doc_text
              and doc_text.count(f"─── Category: {want} (USD)") == 2,
              "readers: the chatbot context and insight input use current names (summary, category documents)",
              (cats, doc_text[:200]))
        today = app_today()
        start = today - timedelta(days=13)
        figures = _backend_async(lambda: cis.compute_figures(r_user["book"], start, today))
        tops = figures["currencies"][0]["top_categories"] if figures["currencies"] else []
        ctx = cis.build_custom_context({"name": "R"}, figures, [], [], start, today, None, today=today)
        check([(t["main_category"], t["sub_category"], t["amount"]) for t in tops]
              == [(food["name"], f"Market {tag}", 15.0), (food["name"], f"Market {tag}", 7.0)]
              and f"{food['name']} > Market {tag}: $15.00" in ctx and old_sub not in ctx,
              "readers: the custom insight's figures and context use current names", tops)
        week_start = datetime.combine(today - timedelta(days=6), datetime.min.time())
        week_end = datetime.combine(today, datetime.max.time())

        async def weekly():
            cur = await ins.get_financial_summary(r_user["book"], week_start, week_end)
            prev = await ins.get_financial_summary(r_user["book"], week_start - timedelta(days=7), week_start)
            return cur, ins._build_weekly_context({"name": "R"}, cur, prev, [], [], week_start, week_end, None,
                                                  today=today)
        cur, wctx = _backend_async(weekly)
        items = cur["categories"][0]["top_items"] if cur["categories"] else []
        check(wctx.count(f"{food['name']} > Market {tag}") == 2 and old_sub not in wctx
              and {i["category_id"] for i in items} == {groc["id"], twin}
              and all(i["main_category_id"] == food["id"] for i in items),
              "readers: the weekly insight's input uses current names and carries the ids", items)

        # ---- family spending groups by id and shows renamed names
        fam = _person(c, tag, made, name="Fam", plan="plus")
        r = c.post("/api/family", headers=fam["h"], json={"name": f"Readers family {tag}"})
        fid = (r.json().get("family") or {}).get("id") if r.status_code == 200 else None
        fbook = db.sql("SELECT id FROM books WHERE family_id = %s", fid)[0]["id"] if fid else None
        if fbook:
            _bare_entry(fbook, groc["id"], 40, _day(0))
            _bare_entry(fbook, twin, 25, _day(0))
            r = c.get("/api/family/spending/person", headers={**fam["h"], "X-Book": "family"},
                      params={"month": app_today().strftime("%Y-%m"), "currency": "usd"})
            j = r.json() if r.status_code == 200 else {}
            mains = j.get("categories", [])
            subs = mains[0]["sub_categories"] if len(mains) == 1 else []
            check(len(mains) == 1 and mains[0]["main_category"] == food["name"]
                  and mains[0]["main_category_id"] == food["id"] and mains[0]["main_category_my"] == main_my
                  and mains[0]["amount"] == 65.0
                  and [(x["sub_category"], x["category_id"], x["amount"]) for x in subs]
                  == [(f"Market {tag}", groc["id"], 40.0), (f"Market {tag}", twin, 25.0)]
                  and subs[0]["sub_category_my"] == f"ဈေး {tag}",
                  "readers: family spending groups by id and shows renamed names", f"{r.status_code} {r.text[:600]}")
            tops = j.get("top_entries", [])
            check([(x["category_id"], x["main_category_id"], x["sub_category"], x["main_category"],
                    x["main_category_my"], x["sub_category_my"]) for x in tops][:1]
                  == [(groc["id"], food["id"], f"Market {tag}", food["name"], main_my, f"ဈေး {tag}")],
                  "readers: family spending's top entries carry ids and the current names", tops)
        else:
            check(False, "readers: family spending groups by id and shows renamed names", "no family book")
    finally:
        for cat in renamed:
            db.sql("UPDATE categories SET name = %s, name_my = %s WHERE id = %s", cat["name"], cat["name_my"], cat["id"])
        if made:
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)
        for cid in extra_cats:
            db.sql("DELETE FROM transactions WHERE category_id = %s", cid)  # the family book's entries outlive the user
            db.sql("DELETE FROM categories WHERE id = %s", cid)


SECTIONS = {"migration": section_migration, "family_pets": section_family_pets, "seed": section_seed, "index": section_index,
            "entries": section_entries, "extraction": section_extraction, "budgets": section_budgets,
            "readers": section_readers}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        if name == "seed" and not os.environ.get("E2E_IN_SUITE"):
            # section_seed empties transactions and budget_allocations of the shared stub DB: only safe as the suite's last file
            print("[SKIP] seed section: it deletes every entry and budget line of the shared database; "
                  "run it through run_backend_suite.py (or set E2E_IN_SUITE=1 on a throwaway database)", flush=True)
            continue
        SECTIONS[name]()
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
