"""categories: "Family & Pets" added, "Cash Withdrawal" removed

Upgrade: a spending main "Family & Pets" with "Kids & Baby", "Elderly Care" and "Pets", just after Education (or before
Other & Adjustments). One an admin already made by hand is kept and only gets what is missing; a name already shown
elsewhere in the spending list is not added twice. "Cash Withdrawal", hidden since accounts (a withdrawal is a move),
is deleted: what was still on it (entries, repeats, budget lines, budget alerts, notices) goes to "Other Expenses", so
every total stays as it was. An empty table is left alone: the app fills it with its own default list.

Downgrade: the family categories go, with what is on them to "Other Expenses" ("Other & Adjustments" for a line on the
whole group), and "Cash Withdrawal" comes back hidden, with nothing on it.

Revision ID: b6d2f8c4a1e7
Revises: e4b9c2d7a6f1
Create Date: 2027-01-01 23:30:00.000000
"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b6d2f8c4a1e7'
down_revision: Union[str, None] = 'e4b9c2d7a6f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# A frozen copy of the names and keys (this migration must not import the application's defaults, which change).
_MAIN = ("outflow:family_pets", "Family & Pets", "မိသားစုနှင့် အိမ်မွေးတိရစ္ဆာန်", "family")
_SUBS = [
    ("outflow:family_pets/kids_baby", "Kids & Baby", "ကလေးအသုံးစရိတ်"),
    ("outflow:family_pets/elderly_care", "Elderly Care", "သက်ကြီးရွယ်အို စောင့်ရှောက်စရိတ်"),
    ("outflow:family_pets/pets", "Pets", "အိမ်မွေးတိရစ္ဆာန်"),
]
_EDUCATION, _OTHER_MAIN = "outflow:education_self_improvement", "outflow:other_adjustments"
_OTHER_EXPENSES = "outflow:other_adjustments/other_expenses"
_CASH_WITHDRAWAL = ("outflow:other_adjustments/cash_withdrawal", "Cash Withdrawal", "ငွေသား ထုတ်ယူမှု")


def _row(conn, key):
    return conn.execute(sa.text("SELECT id, parent_id, position FROM categories WHERE key = :k"), {"k": key}).mappings().first()


def _move_uses(conn, old, new) -> None:
    """Everything on category `old` goes to `new`. A budget with a line on both gets one line with the two amounts."""
    ids = {"old": old, "new": new}
    for table in ("transactions", "repeats", "notifications"):
        conn.execute(sa.text(f"UPDATE {table} SET category_id = :new WHERE category_id = :old"), ids)
    conn.execute(sa.text(
        "UPDATE budget_allocations n SET allocated_amount = n.allocated_amount + o.amount FROM "
        "(SELECT budget_id, SUM(allocated_amount) AS amount FROM budget_allocations WHERE category_id = :old "
        " GROUP BY budget_id) o "
        "WHERE n.budget_id = o.budget_id AND n.category_id = :new AND n.position = (SELECT MIN(position) "
        "FROM budget_allocations m WHERE m.budget_id = n.budget_id AND m.category_id = :new)"), ids)
    conn.execute(sa.text("DELETE FROM budget_allocations o WHERE o.category_id = :old AND EXISTS (SELECT 1 "
                         "FROM budget_allocations n WHERE n.budget_id = o.budget_id AND n.category_id = :new)"), ids)
    conn.execute(sa.text("UPDATE budget_allocations SET category_id = :new WHERE category_id = :old"), ids)
    conn.execute(sa.text("DELETE FROM budget_alerts o WHERE o.line = :old AND EXISTS (SELECT 1 FROM budget_alerts n "
                         "WHERE n.budget_id = o.budget_id AND n.level = o.level AND n.line = :new)"), ids)
    conn.execute(sa.text("UPDATE budget_alerts SET line = :new WHERE line = :old"), ids)


def _main_id(conn) -> str:
    """The id of the "Family & Pets" main: the one there is (made by hand), or a new one in its place."""
    key, name, name_my, icon = _MAIN
    found = conn.execute(sa.text("SELECT id FROM categories WHERE type = 'outflow' AND parent_id IS NULL "
                                 "AND NOT hidden AND lower(name) = lower(:n)"), {"n": name}).scalar()
    if found:
        conn.execute(sa.text("UPDATE categories SET key = COALESCE(key, :k), name_my = COALESCE(name_my, :my) "
                             "WHERE id = :id"), {"k": key, "my": name_my, "id": found})
        return found
    education, other = _row(conn, _EDUCATION), _row(conn, _OTHER_MAIN)
    at = education["position"] + 1 if education else other["position"]
    conn.execute(sa.text("UPDATE categories SET position = position + 1 WHERE type = 'outflow' AND parent_id IS NULL "
                         "AND position >= :at"), {"at": at})
    new = str(uuid.uuid4())
    conn.execute(sa.text("INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, icon, key) "
                         "VALUES (:id, 'outflow', NULL, :n, :my, :at, false, :icon, :k)"),
                 {"id": new, "n": name, "my": name_my, "at": at, "icon": icon, "k": key})
    return new


def upgrade() -> None:
    conn = op.get_bind()
    if not conn.execute(sa.text("SELECT EXISTS (SELECT 1 FROM categories)")).scalar():
        return

    main = _main_id(conn)
    for key, name, name_my in _SUBS:
        shown = conn.execute(sa.text("SELECT id, parent_id FROM categories WHERE type = 'outflow' AND NOT hidden "
                                     "AND lower(name) = lower(:n)"), {"n": name}).mappings().first()
        if shown and shown["parent_id"] == main:
            conn.execute(sa.text("UPDATE categories SET key = COALESCE(key, :k), name_my = COALESCE(name_my, :my) "
                                 "WHERE id = :id"), {"k": key, "my": name_my, "id": shown["id"]})
        elif not shown:
            conn.execute(sa.text(
                "INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, key) "
                "SELECT :id, 'outflow', :p, :n, :my, COALESCE(MAX(position) + 1, 0), false, :k FROM categories "
                "WHERE parent_id = :p"),
                {"id": str(uuid.uuid4()), "p": main, "n": name, "my": name_my, "k": key})

    cash = _row(conn, _CASH_WITHDRAWAL[0])
    if cash:
        _move_uses(conn, cash["id"], _row(conn, _OTHER_EXPENSES)["id"])
        conn.execute(sa.text("DELETE FROM categories WHERE id = :id"), {"id": cash["id"]})


def downgrade() -> None:
    conn = op.get_bind()
    if not conn.execute(sa.text("SELECT EXISTS (SELECT 1 FROM categories)")).scalar():
        return

    other_main, other_expenses = _row(conn, _OTHER_MAIN)["id"], _row(conn, _OTHER_EXPENSES)["id"]
    main = _row(conn, _MAIN[0])
    if main:
        # every sub of the group, one an admin added later too: it can't stay without its main
        for sub in conn.execute(sa.text("SELECT id FROM categories WHERE parent_id = :p"), {"p": main["id"]}).scalars().all():
            _move_uses(conn, sub, other_expenses)
            conn.execute(sa.text("DELETE FROM categories WHERE id = :id"), {"id": sub})
        _move_uses(conn, main["id"], other_main)
        conn.execute(sa.text("DELETE FROM categories WHERE id = :id"), {"id": main["id"]})
        conn.execute(sa.text("UPDATE categories SET position = position - 1 WHERE type = 'outflow' "
                             "AND parent_id IS NULL AND position > :at"), {"at": main["position"]})

    key, name, name_my = _CASH_WITHDRAWAL
    conn.execute(sa.text(
        "INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, key) "
        "SELECT :id, 'outflow', :p, :n, :my, COALESCE(MIN(position) - 1, 0), true, :k FROM categories WHERE parent_id = :p"),
        {"id": str(uuid.uuid4()), "p": other_main, "n": name, "my": name_my, "k": key})
