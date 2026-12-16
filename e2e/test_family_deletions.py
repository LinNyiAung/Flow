"""Family book deletions e2e (docs/superpowers/specs/2026-12-15-family-deletions-design.md). One function per section,
called from main(); name sections on the command line to run only those (all by default). `migration` always runs last.

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  schema -- Task 1: the book_deletions table (columns, constraints, indexes, cascades) and families.deletions.record_deletion
    (refuses to run outside a transaction, refuses an unknown item type, adds the snapshot version, rounds the amount) and
    entry_title.
  entries -- Task 2: deleting a family entry records it (snapshot, titles, paid bills, the race).
  moves -- Task 2: undoing a family-wallet move records it; nothing for own-accounts moves.
  goals_budgets -- Task 3: deleting a family goal or budget records it, with its history; the races.
  list -- Task 4: GET /api/family/deletions paging and GET /api/family's deletions_recent.
  lifecycle -- Task 4: the records go with their book and their member; a forced failure rolls back both.
  migration -- Task 1: the d4f8b2a6c9e1 revision, downgrade and upgrade. Downgrades the SHARED e2e database, leaves it at
    head: run nothing else against the stub at the same time. Always runs last.
"""
import os
import sys
import uuid
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plans as t  # noqa: E402  (its alembic / connect helpers; it also runs stubenv)
import test_family as tf  # noqa: E402  (_registrar, _cleanup_people, _code, _backend_async, FAM, BASE)

db = tf.db
failures = 0

REVISION = "d4f8b2a6c9e1"
BEFORE = "c3e7a1f5b9d2"


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""))


def _snapshot_of(deletion_id):
    rows = db.sql("SELECT * FROM book_deletions WHERE id = %s", deletion_id)
    return rows[0] if rows else None


def section_schema():
    cols = tf._columns("book_deletions")
    check(bool(cols), "schema: the book_deletions table exists")
    if not cols:
        return
    tf._expect_cols("book_deletions", {
        "id": "NO", "book_id": "NO", "item_type": "NO", "item_id": "NO", "deleted_by_member_id": "NO", "deleted_at": "NO",
        "title": "NO", "amount": "YES", "currency": "YES", "snapshot": "NO"})
    check(cols["snapshot"]["data_type"] == "jsonb", "schema: book_deletions.snapshot is jsonb", cols["snapshot"]["data_type"])

    defs = {r["indexname"]: r["indexdef"] for r in db.sql(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' AND tablename = 'book_deletions'")}
    check("book_id, deleted_at DESC, id DESC" in defs.get("ix_book_deletions_book_deleted", ""),
          "schema: ix_book_deletions_book_deleted is on (book_id, deleted_at DESC, id DESC)", defs.get("ix_book_deletions_book_deleted"))
    check("ix_book_deletions_deleted_by_member_id" in defs, "schema: ix_book_deletions_deleted_by_member_id exists")

    tag = uuid.uuid4().hex[:8]
    ids = {k: f"t-{tag}-{k}" for k in ("u1", "f", "b", "m1", "m2", "d1", "d2", "d3", "d4")}
    insert = ("INSERT INTO book_deletions (id, book_id, item_type, item_id, deleted_by_member_id, title, amount, currency, "
              "snapshot) VALUES (%s, %s, %s, 'item-1', %s, 'T', %s, %s, %s)")
    try:
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'x', %s, 'x')", ids["u1"], f"{ids['u1']}@famdel.test")
        db.sql("INSERT INTO families (id, name) VALUES (%s, 'F')", ids["f"])
        db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", ids["b"], ids["f"])
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role) VALUES (%s, %s, 'A', 'placeholder', 'owner')",
               ids["m1"], ids["f"])
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role) VALUES (%s, %s, 'B', 'placeholder', NULL)",
               ids["m2"], ids["f"])
        ok = '{"version": 1}'
        check(tf._violates(insert, ids["d1"], ids["b"], "note", ids["m1"], 5, "usd", ok) is not None,
              "schema: an item_type outside entry, move, goal, budget is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 1e16, "usd", ok) is not None,
              "schema: an amount of 1e16 is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 5, "zzz", ok) is not None,
              "schema: an unknown currency is refused")
        check(tf._violates(insert, ids["d1"], "no-such-book", "entry", ids["m1"], 5, "usd", ok) is not None,
              "schema: an unknown book is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", "no-such-member", 5, "usd", ok) is not None,
              "schema: an unknown member is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 5, "usd", None) is not None,
              "schema: a NULL snapshot is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 5, "usd", ok) is None,
              "schema: a valid row is accepted")
        row = _snapshot_of(ids["d1"])
        check(row is not None and row["deleted_at"] is not None, "schema: deleted_at defaults to now()")
        check(tf._violates(insert, ids["d2"], ids["b"], "goal", ids["m2"], None, None, ok) is None,
              "schema: amount and currency may be NULL")
        db.sql(insert, ids["d3"], ids["b"], "budget", ids["m2"], 7, "usd", ok)

        db.sql("DELETE FROM family_members WHERE id = %s", ids["m2"])
        left = {r["id"] for r in db.sql("SELECT id FROM book_deletions WHERE book_id = %s", ids["b"])}
        check(left == {ids["d1"]}, "schema: deleting a member removes only that member's records", sorted(left))
        db.sql("DELETE FROM families WHERE id = %s", ids["f"])
        check(not db.sql("SELECT 1 FROM book_deletions WHERE book_id = %s", ids["b"]),
              "schema: deleting the family (its book) removes the rest")

        _record_deletion_checks()
    finally:
        db.sql("DELETE FROM families WHERE id = %s", ids["f"])
        db.sql("DELETE FROM users WHERE id = %s", ids["u1"])


def _record_deletion_checks():
    """families.deletions.record_deletion and entry_title, run through the backend's own engine."""
    tag = uuid.uuid4().hex[:8]
    ids = {k: f"t-{tag}-{k}" for k in ("f", "b", "m")}
    try:
        db.sql("INSERT INTO families (id, name) VALUES (%s, 'F')", ids["f"])
        db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", ids["b"], ids["f"])
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role) VALUES (%s, %s, 'A', 'placeholder', 'owner')",
               ids["m"], ids["f"])

        async def outside():
            from families import deletions
            try:
                await deletions.record_deletion(ids["b"], ids["m"], "entry", "i1", "T", 1.0, "usd", {})
            except RuntimeError:
                return "RuntimeError"
            except Exception as e:  # noqa: BLE001
                return type(e).__name__
            return "no error"
        got = tf._backend_async(outside)
        check(got == "RuntimeError", "record_deletion: outside a transaction it raises RuntimeError", got)
        check(not db.sql("SELECT 1 FROM book_deletions WHERE book_id = %s", ids["b"]),
              "record_deletion: outside a transaction it writes no row")

        async def inside():
            from families import deletions
            from sql.db import transaction
            async with transaction():
                return await deletions.record_deletion(ids["b"], ids["m"], "entry", "i2", "Rice", 12.345, "usd",
                                                       {"item": {"x": 1}})
        new_id = tf._backend_async(inside)
        row = _snapshot_of(new_id) if new_id else None
        check(row is not None and row["snapshot"] == {"version": 1, "item": {"x": 1}},
              "record_deletion: inside a transaction it stores {version: 1, ...snapshot}", row and row["snapshot"])
        check(row is not None and row["amount"] == Decimal("12.35") and row["title"] == "Rice"
              and row["item_type"] == "entry" and row["item_id"] == "i2" and row["currency"] == "usd",
              "record_deletion: the row holds the title, type, item id, currency and the amount in cents", row)

        async def bad_type():
            from families import deletions
            from sql.db import transaction
            try:
                async with transaction():
                    await deletions.record_deletion(ids["b"], ids["m"], "note", "i3", "T", None, None, {})
            except ValueError:
                return "ValueError"
            return "no error"
        got = tf._backend_async(bad_type)
        check(got == "ValueError", "record_deletion: an unknown item type raises ValueError", got)
        check(len(db.sql("SELECT 1 FROM book_deletions WHERE book_id = %s", ids["b"])) == 1,
              "record_deletion: an unknown item type writes no row")

        async def titles():
            from families.deletions import entry_title
            return [entry_title("  Rice ", "Groceries"), entry_title("   ", "Groceries"), entry_title(None, "Groceries")]
        got = tf._backend_async(titles)
        check(got == ["Rice", "Groceries", "Groceries"], "entry_title: the stripped description, else the category", got)
    finally:
        db.sql("DELETE FROM families WHERE id = %s", ids["f"])


# The sections below are filled in by later tasks.
def section_entries():
    pass


def section_moves():
    pass


def section_goals_budgets():
    pass


def section_list():
    pass


def section_lifecycle():
    pass


def section_migration():
    with t.connect() as conn:
        at_head = t.current_revision(conn)
        check(at_head == REVISION, "migration: the e2e database is at the book_deletions revision", at_head)
        try:
            ok, out = t.alembic("downgrade", BEFORE)
            check(ok and t.current_revision(conn) == BEFORE and "book_deletions" not in t.table_names(conn),
                  "migration: downgrade to the plan-history revision drops book_deletions", out)
            ok, out = t.alembic("upgrade", "head")
            ix = {r[0] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'book_deletions'")}
            check(ok and "book_deletions" in t.table_names(conn)
                  and {"ix_book_deletions_book_deleted", "ix_book_deletions_deleted_by_member_id"} <= ix,
                  "migration: upgrade to head brings back the table and both indexes", out)
        finally:
            ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
            check(ok and t.current_revision(conn) == at_head, "migration: the e2e database is left at head", out)


SECTIONS = {
    "schema": section_schema,
    "entries": section_entries,
    "moves": section_moves,
    "goals_budgets": section_goals_budgets,
    "list": section_list,
    "lifecycle": section_lifecycle,
    "migration": section_migration,
}


def main():
    """Runs every section, or only the ones named on the command line; `migration` always runs last."""
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in [w for w in wanted if w != "migration"] + [w for w in wanted if w == "migration"]:
        SECTIONS[name]()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
