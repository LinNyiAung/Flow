"""Category ids e2e. One function per section, called from main() (or only the sections named on the command line).

Sections:
  migration -- the category-ids migration on a database in the old shape (categories keyed by names, entries and budget
    lines holding names): upgrade gives every entry and budget line a category_id with unchanged totals, family transfer
    legs point at the built-in transfer category of their type, an unknown name becomes a hidden category with that name,
    the seeded categories keep today's order and get keys and icons; downgrade restores the name columns and the old
    list with the same values (Task 1).
  seed -- seeding an empty categories table gives the default tree plus the transfer categories, and a restart never
    overwrites what is already there (Task 1).
"""
import os
import sys
import uuid
from collections import defaultdict
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

db = __import__("pgcompat").get_db()
failures = 0

BEFORE_IDS = "a6c2e8f4b1d9"  # the revision the category-ids migration revises
REV_IDS = "c3d9e1b7a5f2"  # the category-ids migration

MAIN1, SUB1 = "Food & Daily Living", "Groceries"
MAIN2, SUB2 = "Transportation", "Fuel"
UNKNOWN_MAIN, UNKNOWN_SUB = "Old Main", "Old Sub"
KNOWN_MAIN_UNKNOWN_SUB = "Mystery Sub"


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
    cols = {"id": tid, "book_id": book, "type": type_, "main_category": main, "sub_category": sub, "amount": amount,
            "date": "2026-11-15 10:00:00", **extra}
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
    return sorted((r["budget_id"], r["position"], r["main_category"], r["sub_category"], r["allocated_amount"],
                   r["spent_amount"]) for r in db.sql(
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
        "SELECT a.budget_id, a.position, c.name AS name, p.name AS parent, a.allocated_amount, a.spent_amount "
        "FROM budget_allocations a JOIN categories c ON c.id = a.category_id "
        "LEFT JOIN categories p ON p.id = c.parent_id WHERE a.budget_id = ANY(%s)", budget_ids)
    # a main-only line points at a main (no parent): (name, None); a sub line at a sub: (parent, name)
    return sorted((r["budget_id"], r["position"], r["parent"] or r["name"], r["name"] if r["parent"] else None,
                   r["allocated_amount"], r["spent_amount"]) for r in rows)


def section_migration():
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402

    head = head_revision()
    tag = uuid.uuid4().hex[:8]
    uids = []
    with t.connect() as conn:
        check(t.current_revision(conn) == head, "migration: the e2e database starts at head", t.current_revision(conn))
    check(head == REV_IDS, f"migration: head is the category-ids migration {REV_IDS}", head)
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
        parent = _entry(book1, "outflow", MAIN1, SUB1, 100, recurrence_enabled=True, recurrence_frequency="monthly")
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
        check(_lines_by_joined_names(budgets) == [(b, p, m, s, a, sp) for b, p, m, s, a, sp in lines_before],
              "migration: budget lines keep their (main, sub), allocated and spent through the joined names",
              (_lines_by_joined_names(budgets), lines_before))

        legs = db.sql("SELECT t.type, c.key FROM transactions t JOIN categories c ON c.id = t.category_id "
                      "WHERE t.transfer_id = %s ORDER BY t.type", tr)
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
        check(new_list == old_list and len(old_list) == 95,
              "migration: categories keep today's order (95 visible subs, mains and subs in the old order)",
              (len(new_list), len(old_list)))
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
        check(db.sql("SELECT COUNT(*) AS n FROM categories WHERE parent_id IS NOT NULL AND key IS NOT NULL")[0]["n"] == 97
              and db.sql("SELECT COUNT(*) AS n FROM categories WHERE parent_id IS NULL AND key IS NOT NULL")[0]["n"] == 19,
              "migration: 95 seeded subs + 2 transfer subs and 17 seeded mains + 2 transfer mains have keys")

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


# ------------------------------------------------------------------------------------------------------------ seed
def section_seed():
    import test_plans as t  # noqa: E402  (alembic helper)
    from category_defaults import DEFAULT_TREE, TRANSFER_KEYS
    from sql.categories import get_categories_doc, seed_default_categories

    try:
        # Empty the list (entries and budget lines point at categories: let go of them first, they are rebuilt below).
        db.sql("UPDATE transactions SET category_id = NULL WHERE category_id IS NOT NULL")
        db.sql("UPDATE budget_allocations SET category_id = NULL WHERE category_id IS NOT NULL")
        db.sql("DELETE FROM categories WHERE parent_id IS NOT NULL")
        db.sql("DELETE FROM categories")

        seeded = _backend_async(seed_default_categories)
        total = db.sql("SELECT COUNT(*) AS n FROM categories")[0]["n"]
        subs = db.sql("SELECT COUNT(*) AS n FROM categories WHERE parent_id IS NOT NULL")[0]["n"]
        keys = {r["key"] for r in db.sql("SELECT key FROM categories")}
        want_subs = sum(len(m["subs"]) for mains in DEFAULT_TREE.values() for m in mains)
        want_mains = sum(len(mains) for mains in DEFAULT_TREE.values())
        check(seeded is True and subs == want_subs + 2 and total == want_mains + 2 + want_subs + 2 and want_subs == 95,
              "seed: an empty table gets the default tree (95 subs) plus the transfer categories",
              (seeded, total, subs))
        check(set(TRANSFER_KEYS.values()) <= keys and "outflow:food_daily_living/groceries" in keys,
              "seed: the seeded categories have their keys, the transfer categories too")

        doc = _backend_async(lambda: get_categories_doc("outflow"))
        inflow = _backend_async(lambda: get_categories_doc("inflow"))
        want_doc = {"_id": "outflow", "categories": [
            {"main_category": m["name"], "sub_categories": [s["name"] for s in m["subs"]]}
            for m in DEFAULT_TREE["outflow"]]}
        check(doc == want_doc and inflow and len(inflow["categories"]) == 6,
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
        # Entries and lines are given their ids again by the migration (by names): down and up.
        ok1, _ = t.alembic("downgrade", BEFORE_IDS)
        ok2, out = t.alembic("upgrade", "head")
        left = db.sql("SELECT COUNT(*) AS n FROM transactions WHERE category_id IS NULL")[0]["n"] if ok2 else None
        check(ok1 and ok2 and left == 0, "seed: the e2e database is rebuilt and left at head with every entry filled",
              (ok1, ok2, left, out))


SECTIONS = {"migration": section_migration, "seed": section_seed}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        SECTIONS[name]()
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
