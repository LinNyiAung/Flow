"""category ids

`categories` becomes one row per category (a main or a sub) with a permanent id, an optional Myanmar name, a hidden
flag, an icon and a key (a fixed code word for the seeded categories the code relies on). Entries
(`transactions.category_id`, a sub) and budget lines (`budget_allocations.category_id`, a main for a main-only line or
a sub) get the id of the category their (type, main, sub) names point at. A name that matches no category gets a hidden
category with that name, so history is kept exactly. Family transfer legs point at the built-in "Transfer" /
"Family wallet" category of their type. The migration compares counts and totals before and after and raises if they
differ. The name columns stay until the code stops using them. Downgrade restores the old leaf rows (visible,
non-transfer categories only) and gives entries and budget lines their name columns back from the categories they
point at.

Revision ID: c3d9e1b7a5f2
Revises: a6c2e8f4b1d9
Create Date: 2026-12-06 12:00:00.000000
"""
import re
import uuid
from collections import defaultdict
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3d9e1b7a5f2'
down_revision: Union[str, None] = 'a6c2e8f4b1d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# A frozen copy of the key and icon data (this migration must not import the application's defaults, which change).
# (main name, icon key, [sub names]) per type.
_TREE = {
    "inflow": [
        ("Employment Income", "work", ["Salary", "Overtime Pay", "Bonus", "Commission", "Allowances", "Pension"]),
        ("Self-Employment & Business", "work", ["Freelance Income", "Business Income", "Side Hustle", "Royalties"]),
        ("Investment Income", "trending_up",
         ["Dividends", "Interest Income", "Capital Gains", "Crypto Gains", "Rental Income"]),
        ("Gifts & Support", "card_giftcard", ["Gifts Received", "Family Support", "Wedding / Events", "Inheritance"]),
        ("Refunds & Reimbursements", "replay",
         ["Tax Refund", "Expense Reimbursement", "Purchase Refund", "Insurance Claim", "Cashback / Rewards"]),
        ("Other Income", "category", ["Asset Sale", "Prize / Lottery", "Other Income"]),
    ],
    "outflow": [
        ("Food & Daily Living", "restaurant", ["Groceries", "Restaurants", "Fast Food", "Coffee & Snacks", "Alcohol"]),
        ("Housing & Utilities", "home",
         ["Rent", "Mortgage", "Electricity", "Water", "Gas", "Internet", "Mobile Phone", "Home Maintenance"]),
        ("Transportation", "bus",
         ["Fuel", "Public Transport", "Taxi", "Vehicle Maintenance", "Vehicle Insurance", "Parking", "Toll Fees"]),
        ("Shopping & Lifestyle", "shopping_bag",
         ["Clothing", "Footwear", "Accessories", "Electronics", "Home Supplies", "Furniture"]),
        ("Entertainment & Leisure", "movie",
         ["Movies & Streaming", "Games", "Music", "Events & Concerts", "Hobbies", "Subscriptions"]),
        ("Health & Insurance", "favorite",
         ["Doctor Visits", "Dental", "Pharmacy", "Health Insurance", "Mental Health", "Fitness & Gym"]),
        ("Education & Self-Improvement", "school",
         ["Tuition Fees", "Online Courses", "Books", "Professional Development", "Workshops",
          "Learning Subscriptions"]),
        ("Travel & Vacation", "flight",
         ["Flights", "Accommodation", "Transport (Travel)", "Food (Travel)", "Activities", "Travel Insurance"]),
        ("Financial Expenses", "account_balance",
         ["Bank Fees", "Loan Repayment", "Credit Card Payment", "Interest Paid", "Taxes", "Investment Fees"]),
        ("Business Expenses", "work",
         ["Software & Tools", "Marketing & Ads", "Office Supplies", "Hosting & Domains", "Business Travel",
          "Contractor Payments"]),
        ("Other & Adjustments", "category",
         ["Cash Withdrawal", "Currency Exchange Loss", "Correction / Adjustment", "Miscellaneous",
          "Emergency Expenses", "Other Expenses"]),
    ],
}
_TRANSFER_MAIN, _TRANSFER_SUB = "Transfer", "Family wallet"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


_FROZEN_MAIN = {}  # (type, main name) -> (key, icon)
_FROZEN_SUB = {}  # (type, main name, sub name) -> key
for _t, _mains in _TREE.items():
    for _m, _icon, _subs in _mains:
        _FROZEN_MAIN[(_t, _m)] = (f"{_t}:{_slug(_m)}", _icon)
        for _s in _subs:
            _FROZEN_SUB[(_t, _m, _s)] = f"{_t}:{_slug(_m)}/{_slug(_s)}"

_CATEGORIES = sa.table(
    'categories',
    sa.column('id', sa.Text), sa.column('type', sa.Text), sa.column('parent_id', sa.Text), sa.column('name', sa.Text),
    sa.column('name_my', sa.Text), sa.column('position', sa.SmallInteger), sa.column('hidden', sa.Boolean),
    sa.column('icon', sa.Text), sa.column('key', sa.Text),
)
_OLD_CATEGORIES = sa.table(
    'categories',
    sa.column('type', sa.Text), sa.column('main_category', sa.Text), sa.column('sub_category', sa.Text),
    sa.column('main_position', sa.SmallInteger), sa.column('sub_position', sa.SmallInteger),
)


class _Builder:
    """The new category rows, with lookups by name and the hidden categories made for unknown names."""

    def __init__(self):
        self.rows = []
        self.main_id = {}  # (type, main name) -> id
        self.sub_id = {}  # (type, main name, sub name) -> id
        self.next_main_pos = defaultdict(int)  # type -> next main position
        self.next_sub_pos = defaultdict(int)  # main id -> next sub position
        self.taken = defaultdict(set)  # (type, "main"|"sub") -> lowercased names in use
        self.transfer_sub = {}  # type -> id of the transfer category

    def _add(self, type_, parent_id, name, position, hidden, icon, key):
        cid = str(uuid.uuid4())
        self.rows.append({"id": cid, "type": type_, "parent_id": parent_id, "name": name, "name_my": None,
                          "position": position, "hidden": hidden, "icon": icon, "key": key})
        self.taken[(type_, "main" if parent_id is None else "sub")].add(name.lower())
        return cid

    def _unique(self, type_, level, name):
        """`name`, or with a suffix when another category of the level already has it ignoring case (the names are
        unique per type, case-insensitively)."""
        taken = self.taken[(type_, level)]
        if name.lower() not in taken:
            return name
        n, candidate = 1, f"{name} (old)"
        while candidate.lower() in taken:
            n += 1
            candidate = f"{name} (old {n})"
        return candidate

    def main(self, type_, name, hidden=False, icon=None, key=None):
        found = self.main_id.get((type_, name))
        if found:
            return found
        pos = self.next_main_pos[type_]
        self.next_main_pos[type_] += 1
        cid = self._add(type_, None, name if not hidden else self._unique(type_, "main", name), pos, hidden,
                        icon, key)
        self.main_id[(type_, name)] = cid
        return cid

    def sub(self, type_, main_name, name, hidden=False, key=None):
        found = self.sub_id.get((type_, main_name, name))
        if found:
            return found
        parent = self.main(type_, main_name, hidden=True)  # an unknown main: hidden
        pos = self.next_sub_pos[parent]
        self.next_sub_pos[parent] += 1
        cid = self._add(type_, parent, name if not hidden else self._unique(type_, "sub", name), pos, hidden, None,
                        key)
        self.sub_id[(type_, main_name, name)] = cid
        return cid


def _money(v):
    return None if v is None else round(float(v), 2)


def upgrade() -> None:
    conn = op.get_bind()

    # ---- before: what must still be true after
    old = conn.execute(sa.text(
        "SELECT type, main_category, sub_category, main_position, sub_position FROM categories "
        "ORDER BY type, main_position, sub_position")).mappings().all()
    tx_before = conn.execute(sa.text(
        "SELECT book_id, type, main_category, sub_category, transfer_id IS NOT NULL AS is_transfer, "
        "COUNT(*) AS n, SUM(amount) AS total FROM transactions GROUP BY 1, 2, 3, 4, 5")).mappings().all()
    ba_before = conn.execute(sa.text(
        "SELECT budget_id, position, main_category, sub_category, allocated_amount, spent_amount "
        "FROM budget_allocations")).mappings().all()

    # ---- the new table, beside nothing: the old one is read above and replaced
    op.drop_table('categories')
    op.create_table(
        'categories',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('type', sa.Text(), nullable=False),
        sa.Column('parent_id', sa.Text(), nullable=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('name_my', sa.Text(), nullable=True),
        sa.Column('position', sa.SmallInteger(), nullable=False),
        sa.Column('hidden', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('icon', sa.Text(), nullable=True),
        sa.Column('key', sa.Text(), nullable=True),
        sa.CheckConstraint("type IN ('inflow','outflow')", name=op.f('ck_categories_type')),
        sa.ForeignKeyConstraint(['parent_id'], ['categories.id'], name=op.f('fk_categories_parent_id_categories')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_categories')),
        sa.UniqueConstraint('key', name=op.f('uq_categories_key')),
    )
    op.execute("CREATE UNIQUE INDEX uq_categories_main_name ON categories (type, lower(name)) WHERE parent_id IS NULL")
    op.execute("CREATE UNIQUE INDEX uq_categories_sub_name ON categories (type, lower(name)) "
               "WHERE parent_id IS NOT NULL")
    op.create_index('ix_categories_parent', 'categories', ['parent_id'], unique=False)

    # ---- the old leaf rows become mains and subs, in their order, with keys and icons by today's names
    if not old:  # a new database (nothing seeded before this migration): start from the default list
        old = [{"type": t, "main_category": m, "sub_category": s}
               for t, mains in _TREE.items() for m, _icon, subs in mains for s in subs]
    b = _Builder()
    for r in old:
        t, m, s = r["type"], r["main_category"], r["sub_category"]
        key, icon = _FROZEN_MAIN.get((t, m), (None, None))
        b.main(t, m, icon=icon, key=key)
        b.sub(t, m, s, key=_FROZEN_SUB.get((t, m, s)))
    for t in ("inflow", "outflow"):  # the built-in transfer categories, last in their type
        b.main(t, _TRANSFER_MAIN, icon="category", key=f"{t}:{_slug(_TRANSFER_MAIN)}")
        b.transfer_sub[t] = b.sub(t, _TRANSFER_MAIN, _TRANSFER_SUB,
                                  key=f"{t}:{_slug(_TRANSFER_MAIN)}/{_slug(_TRANSFER_SUB)}")

    # ---- every (type, main, sub) of an entry and every budget line gets its category (hidden when unknown)
    tx_id = {}  # (type, main, sub, is_transfer) -> category id
    for g in tx_before:
        if g["is_transfer"]:
            tx_id[(g["type"], g["main_category"], g["sub_category"], True)] = b.transfer_sub[g["type"]]
        else:
            tx_id[(g["type"], g["main_category"], g["sub_category"], False)] = b.sub(
                g["type"], g["main_category"], g["sub_category"], hidden=True)
    line_id = {}  # (main, sub or None) -> category id (budgets are outflow)
    for a in ba_before:
        k = (a["main_category"], a["sub_category"])
        if k not in line_id:
            line_id[k] = (b.main("outflow", k[0], hidden=True) if k[1] is None
                          else b.sub("outflow", k[0], k[1], hidden=True))

    # mains are inserted before their subs (the self reference)
    op.bulk_insert(_CATEGORIES, [r for r in b.rows if r["parent_id"] is None])
    op.bulk_insert(_CATEGORIES, [r for r in b.rows if r["parent_id"] is not None])

    # ---- the new columns
    op.add_column('transactions', sa.Column('category_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_transactions_category_id_categories'), 'transactions', 'categories',
                          ['category_id'], ['id'])
    op.create_index(op.f('ix_transactions_category_id'), 'transactions', ['category_id'], unique=False)
    op.add_column('budget_allocations', sa.Column('category_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_budget_allocations_category_id_categories'), 'budget_allocations', 'categories',
                          ['category_id'], ['id'])

    for (t, m, s, is_transfer), cid in tx_id.items():
        if is_transfer:
            conn.execute(sa.text("UPDATE transactions SET category_id = :c WHERE type = :t AND main_category = :m "
                                 "AND sub_category = :s AND transfer_id IS NOT NULL"),
                         {"c": cid, "t": t, "m": m, "s": s})
        else:
            conn.execute(sa.text("UPDATE transactions SET category_id = :c WHERE type = :t AND main_category = :m "
                                 "AND sub_category = :s AND transfer_id IS NULL"), {"c": cid, "t": t, "m": m, "s": s})
    for (m, s), cid in line_id.items():
        conn.execute(sa.text("UPDATE budget_allocations SET category_id = :c WHERE main_category = :m "
                             "AND sub_category IS NOT DISTINCT FROM :s"), {"c": cid, "m": m, "s": s})

    # ---- after: the same entries, the same totals, every line filled
    if conn.execute(sa.text("SELECT COUNT(*) FROM transactions WHERE category_id IS NULL")).scalar():
        raise RuntimeError("category ids: an entry has no category after the backfill")
    if conn.execute(sa.text("SELECT COUNT(*) FROM budget_allocations WHERE category_id IS NULL")).scalar():
        raise RuntimeError("category ids: a budget line has no category after the backfill")
    want = defaultdict(lambda: [0, 0.0])
    for g in tx_before:
        w = want[(g["book_id"], tx_id[(g["type"], g["main_category"], g["sub_category"], bool(g["is_transfer"]))])]
        w[0] += g["n"]
        w[1] += float(g["total"])
    got = {(r["book_id"], r["category_id"]): [r["n"], float(r["total"])] for r in conn.execute(sa.text(
        "SELECT book_id, category_id, COUNT(*) AS n, SUM(amount) AS total FROM transactions "
        "GROUP BY 1, 2")).mappings()}
    if set(got) != set(want) or any(got[k][0] != want[k][0] or abs(got[k][1] - want[k][1]) > 0.005 for k in want):
        raise RuntimeError("category ids: entry counts or totals per category changed")
    after = {(r["budget_id"], r["position"]): r for r in conn.execute(sa.text(
        "SELECT budget_id, position, category_id, allocated_amount, spent_amount FROM budget_allocations")).mappings()}
    if len(after) != len(ba_before):
        raise RuntimeError("category ids: the number of budget lines changed")
    for a in ba_before:
        r = after[(a["budget_id"], a["position"])]
        if (r["category_id"] != line_id[(a["main_category"], a["sub_category"])]
                or _money(r["allocated_amount"]) != _money(a["allocated_amount"])
                or _money(r["spent_amount"]) != _money(a["spent_amount"])):
            raise RuntimeError("category ids: a budget line changed")


def downgrade() -> None:
    conn = op.get_bind()
    # names back on entries and budget lines, from the categories they point at (an entry written since the upgrade
    # without an id keeps its names)
    conn.execute(sa.text(
        "UPDATE transactions t SET main_category = m.name, sub_category = s.name "
        "FROM categories s JOIN categories m ON m.id = s.parent_id WHERE t.category_id = s.id"))
    conn.execute(sa.text(
        "UPDATE budget_allocations a SET main_category = m.name, sub_category = s.name "
        "FROM categories s JOIN categories m ON m.id = s.parent_id WHERE a.category_id = s.id"))
    conn.execute(sa.text(
        "UPDATE budget_allocations a SET main_category = m.name, sub_category = NULL "
        "FROM categories m WHERE a.category_id = m.id AND m.parent_id IS NULL"))

    # the old leaf rows: visible categories only, the transfer categories excluded
    keep = conn.execute(sa.text(
        "SELECT s.type, m.name AS main_category, s.name AS sub_category, m.position AS main_position, "
        "s.position AS sub_position FROM categories s JOIN categories m ON m.id = s.parent_id "
        "WHERE NOT s.hidden AND NOT m.hidden "
        "AND COALESCE(m.key, '') NOT IN ('inflow:transfer', 'outflow:transfer') "
        "ORDER BY s.type, m.position, s.position")).mappings().all()
    rows = [dict(r) for r in keep]

    op.drop_constraint(op.f('fk_budget_allocations_category_id_categories'), 'budget_allocations', type_='foreignkey')
    op.drop_column('budget_allocations', 'category_id')
    op.drop_index(op.f('ix_transactions_category_id'), table_name='transactions')
    op.drop_constraint(op.f('fk_transactions_category_id_categories'), 'transactions', type_='foreignkey')
    op.drop_column('transactions', 'category_id')

    op.drop_table('categories')
    op.create_table(
        'categories',
        sa.Column('type', sa.Text(), nullable=False),
        sa.Column('main_category', sa.Text(), nullable=False),
        sa.Column('sub_category', sa.Text(), nullable=False),
        sa.Column('main_position', sa.SmallInteger(), nullable=False),
        sa.Column('sub_position', sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("type IN ('inflow','outflow')", name=op.f('ck_categories_type')),
        sa.PrimaryKeyConstraint('type', 'main_category', 'sub_category', name=op.f('pk_categories')),
    )
    if rows:
        op.bulk_insert(_OLD_CATEGORIES, rows)
