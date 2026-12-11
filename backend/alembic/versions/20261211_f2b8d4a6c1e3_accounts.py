"""accounts: every entry on an account, and moves

New tables `accounts` (where a book's money is: a person's cash, wallets and banks, or a family book's wallet, one per
currency) and `money_moves` (one row per move of money between accounts). `transactions` gets `account_id` (required),
`move_id` (the renamed `transfer_id`, now a foreign key to its move) and `paid_by_move_id`.

Categories: "Between my accounts" (the own-account move legs) under each built-in "Transfer" main, a protected inflow
"Correction / Adjustment" under Other Income, and "Cash Withdrawal" hidden (a withdrawal is now a move).

Existing data: every personal book gets one "Cash" account per currency its entries use plus one in the person's
default currency; every family book a "Family wallet" per currency its entries use; every entry the account of its
book and currency. Each old transfer becomes a money_moves row of kind family_wallet whose id is the old transfer_id,
made by the person whose personal leg it is. The migration records every book's balance per currency (money in minus
money out) before, compares it with the per-account sums after, and raises on any difference. Downgrade is the exact
reverse: transfer_id comes back from move_id, the new categories go (their entries move to the family-wallet transfer
category or to Other Income), Cash Withdrawal is shown again, and the new columns and tables are dropped.

Revision ID: f2b8d4a6c1e3
Revises: e7c1a9d3b5f8
Create Date: 2026-12-11 10:00:00.000000
"""
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f2b8d4a6c1e3'
down_revision: Union[str, None] = 'e7c1a9d3b5f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# A frozen copy of the names and keys (this migration must not import the application's defaults, which change).
_OWN_MOVE = {"outflow": "outflow:transfer/own_accounts", "inflow": "inflow:transfer/own_accounts"}
_OWN_MOVE_NAME, _OWN_MOVE_NAME_MY = "Between my accounts", "ကိုယ်ပိုင်အကောင့်များအကြား"
_FAMILY_WALLET = {"outflow": "outflow:transfer/family_wallet", "inflow": "inflow:transfer/family_wallet"}
_CORRECTION_IN = "inflow:other_income/correction_adjustment"
_CORRECTION_NAME, _CORRECTION_NAME_MY = "Correction / Adjustment", "ပြင်ဆင်မှု / ချိန်ညှိမှု"
_OTHER_INCOME_MAIN, _OTHER_INCOME = "inflow:other_income", "inflow:other_income/other_income"
_CASH_WITHDRAWAL = "outflow:other_adjustments/cash_withdrawal"
_CASH, _WALLET = "Cash", "Family wallet"

_ACCOUNTS = sa.table(
    'accounts',
    sa.column('id', sa.Text), sa.column('book_id', sa.Text), sa.column('kind', sa.Text), sa.column('name', sa.Text),
    sa.column('currency', sa.Text), sa.column('position', sa.SmallInteger),
)


def _balances(conn, sql):
    """{(book_id, currency): Decimal} from a query returning book_id, currency, balance."""
    return {(r["book_id"], r["currency"]): Decimal(r["balance"] or 0) for r in conn.execute(sa.text(sql)).mappings()}


def _sub_id(conn, key):
    return conn.execute(sa.text("SELECT id FROM categories WHERE key = :k"), {"k": key}).scalar()


def _add_categories(conn) -> None:
    """The new subs, by key (nothing is added twice), and Cash Withdrawal hidden."""
    for type_, key in _OWN_MOVE.items():  # beside "Family wallet", last under the built-in Transfer main
        if _sub_id(conn, key):
            continue
        main = conn.execute(sa.text("SELECT id FROM categories WHERE key = :k"), {"k": f"{type_}:transfer"}).scalar()
        conn.execute(sa.text(
            "INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, key) "
            "SELECT :id, :t, :p, :n, :my, COALESCE(MAX(position) + 1, 0), false, :k FROM categories WHERE parent_id = :p"),
            {"id": str(uuid.uuid4()), "t": type_, "p": main, "n": _OWN_MOVE_NAME, "my": _OWN_MOVE_NAME_MY, "k": key})
    if not _sub_id(conn, _CORRECTION_IN):  # just before the Other Income catch-all, which moves down one
        main = conn.execute(sa.text("SELECT id FROM categories WHERE key = :k"), {"k": _OTHER_INCOME_MAIN}).scalar()
        at = conn.execute(sa.text(
            "SELECT COALESCE((SELECT position FROM categories WHERE key = :k AND parent_id = :p), "
            "(SELECT COALESCE(MAX(position) + 1, 0) FROM categories WHERE parent_id = :p))"),
            {"k": _OTHER_INCOME, "p": main}).scalar()
        conn.execute(sa.text("UPDATE categories SET position = position + 1 WHERE parent_id = :p AND position >= :at"),
                     {"p": main, "at": at})
        conn.execute(sa.text(
            "INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, key) "
            "VALUES (:id, 'inflow', :p, :n, :my, :at, false, :k)"),
            {"id": str(uuid.uuid4()), "p": main, "n": _CORRECTION_NAME, "my": _CORRECTION_NAME_MY, "at": at,
             "k": _CORRECTION_IN})
    conn.execute(sa.text("UPDATE categories SET hidden = true WHERE key = :k"), {"k": _CASH_WITHDRAWAL})


def _create_accounts(conn) -> None:
    """A "Cash" account per currency a personal book's entries use plus the person's default currency (that one
    first), and a "Family wallet" per currency a family book's entries use."""
    wanted = defaultdict(list)  # book id -> [(kind, name, currency)] in position order
    for r in conn.execute(sa.text(
            "SELECT b.id AS book_id, u.default_currency AS currency FROM books b JOIN users u ON u.id = b.person_id "
            "WHERE b.kind = 'personal' ORDER BY b.id")).mappings():
        wanted[r["book_id"]].append(("cash", _CASH, r["currency"]))
    for r in conn.execute(sa.text(
            "SELECT DISTINCT t.book_id, t.currency, b.kind FROM transactions t JOIN books b ON b.id = t.book_id "
            "ORDER BY t.book_id, t.currency")).mappings():
        kind, name = ("family_wallet", _WALLET) if r["kind"] == "family" else ("cash", _CASH)
        if (kind, name, r["currency"]) not in wanted[r["book_id"]]:
            wanted[r["book_id"]].append((kind, name, r["currency"]))
    rows = [{"id": str(uuid.uuid4()), "book_id": book_id, "kind": kind, "name": name, "currency": currency,
             "position": position}
            for book_id, accounts in wanted.items() for position, (kind, name, currency) in enumerate(accounts)]
    if rows:
        op.bulk_insert(_ACCOUNTS, rows)


def upgrade() -> None:
    conn = op.get_bind()

    # ---- 1. the tables
    op.create_table(
        'accounts',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('book_id', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('currency', sa.Text(), nullable=False),
        sa.Column('opening_balance', sa.Numeric(precision=18, scale=2), server_default='0', nullable=False),
        sa.Column('position', sa.SmallInteger(), server_default='0', nullable=False),
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("kind IN ('cash','mobile_wallet','bank','other','family_wallet')",
                           name=op.f('ck_accounts_kind')),
        sa.CheckConstraint("currency IN ('usd','mmk','thb')", name=op.f('ck_accounts_currency')),
        sa.CheckConstraint("opening_balance > -1e16 AND opening_balance < 1e16",
                           name=op.f('ck_accounts_opening_balance_finite')),
        sa.ForeignKeyConstraint(['book_id'], ['books.id'], name=op.f('fk_accounts_book_id_books'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_accounts')),
    )
    op.create_index('ix_accounts_book_position', 'accounts', ['book_id', 'position'], unique=False)
    op.execute("CREATE UNIQUE INDEX uq_accounts_book_name ON accounts (book_id, currency, lower(name)) "
               "WHERE archived_at IS NULL")
    op.execute("CREATE UNIQUE INDEX uq_accounts_family_wallet ON accounts (book_id, currency) "
               "WHERE kind = 'family_wallet'")
    op.create_table(
        'money_moves',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("kind IN ('own_accounts','family_wallet','family_payment')", name=op.f('ck_money_moves_kind')),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_money_moves_created_by_users'),
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_money_moves')),
    )
    op.create_index(op.f('ix_money_moves_created_by'), 'money_moves', ['created_by'], unique=False)

    # ---- 2. the new columns, nullable while they are filled
    op.add_column('transactions', sa.Column('account_id', sa.Text(), nullable=True))
    op.add_column('transactions', sa.Column('move_id', sa.Text(), nullable=True))
    op.add_column('transactions', sa.Column('paid_by_move_id', sa.Text(), nullable=True))

    # ---- 3. categories
    _add_categories(conn)

    # ---- before: every book's balance per currency
    before = _balances(conn, "SELECT book_id, currency, SUM(CASE WHEN type = 'inflow' THEN amount ELSE -amount END) "
                             "AS balance FROM transactions GROUP BY 1, 2")

    # ---- 4, 5. the accounts, and every entry on the one of its book and currency
    _create_accounts(conn)
    conn.execute(sa.text("UPDATE transactions t SET account_id = a.id FROM accounts a "
                         "WHERE a.book_id = t.book_id AND a.currency = t.currency"))

    # ---- 6. a move per old transfer (its id kept), made by the person whose personal leg it is
    conn.execute(sa.text(
        "INSERT INTO money_moves (id, kind, created_by, created_at) "
        "SELECT t.transfer_id, 'family_wallet', MIN(b.person_id), MIN(t.created_at) "
        "FROM transactions t JOIN books b ON b.id = t.book_id WHERE t.transfer_id IS NOT NULL GROUP BY t.transfer_id"))
    conn.execute(sa.text("UPDATE transactions SET move_id = transfer_id WHERE transfer_id IS NOT NULL"))

    # ---- 7. transfer_id gone; the foreign keys, the indexes, account_id required
    op.drop_index('ix_transactions_transfer_id', table_name='transactions')
    op.drop_column('transactions', 'transfer_id')
    op.create_foreign_key(op.f('fk_transactions_account_id_accounts'), 'transactions', 'accounts',
                          ['account_id'], ['id'])
    op.create_foreign_key(op.f('fk_transactions_move_id_money_moves'), 'transactions', 'money_moves',
                          ['move_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key(op.f('fk_transactions_paid_by_move_id_money_moves'), 'transactions', 'money_moves',
                          ['paid_by_move_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_transactions_account_date', 'transactions', ['account_id', 'date'], unique=False)
    op.create_index(op.f('ix_transactions_move_id'), 'transactions', ['move_id'], unique=False)
    op.create_index(op.f('ix_transactions_paid_by_move_id'), 'transactions', ['paid_by_move_id'], unique=False)
    op.alter_column('transactions', 'account_id', existing_type=sa.Text(), nullable=False)

    # ---- 8. after: the same balance per book and currency, now from the accounts
    after = _balances(conn, "SELECT a.book_id, a.currency, SUM(a.opening_balance + COALESCE(s.total, 0)) AS balance "
                            "FROM accounts a LEFT JOIN (SELECT account_id, SUM(CASE WHEN type = 'inflow' THEN amount "
                            "ELSE -amount END) AS total FROM transactions GROUP BY 1) s ON s.account_id = a.id "
                            "GROUP BY 1, 2")
    changed = {k: (v, after.get(k)) for k, v in before.items() if after.get(k) != v}
    changed.update({k: (None, v) for k, v in after.items() if k not in before and v != 0})
    if changed:
        raise RuntimeError(f"accounts: a balance per book and currency changed: {changed}")


def downgrade() -> None:
    conn = op.get_bind()

    # transfer_id back, from move_id
    op.add_column('transactions', sa.Column('transfer_id', sa.Text(), nullable=True))
    op.create_index('ix_transactions_transfer_id', 'transactions', ['transfer_id'], unique=False)
    conn.execute(sa.text("UPDATE transactions SET transfer_id = move_id WHERE move_id IS NOT NULL"))

    # the new categories go: own-move legs to the family-wallet transfer category of their type, inflow corrections to
    # Other Income; Cash Withdrawal is shown again
    for type_, key in _OWN_MOVE.items():
        conn.execute(sa.text("UPDATE transactions SET category_id = :to WHERE category_id = :from"),
                     {"to": _sub_id(conn, _FAMILY_WALLET[type_]), "from": _sub_id(conn, key)})
        conn.execute(sa.text("DELETE FROM categories WHERE key = :k"), {"k": key})
    correction = conn.execute(sa.text("SELECT id, parent_id, position FROM categories WHERE key = :k"),
                              {"k": _CORRECTION_IN}).mappings().first()
    if correction:
        conn.execute(sa.text("UPDATE transactions SET category_id = :to WHERE category_id = :from"),
                     {"to": _sub_id(conn, _OTHER_INCOME), "from": correction["id"]})
        conn.execute(sa.text("DELETE FROM categories WHERE id = :id"), {"id": correction["id"]})
        conn.execute(sa.text("UPDATE categories SET position = position - 1 WHERE parent_id = :p AND position > :at"),
                     {"p": correction["parent_id"], "at": correction["position"]})
    conn.execute(sa.text("UPDATE categories SET hidden = false WHERE key = :k"), {"k": _CASH_WITHDRAWAL})

    # the new columns and tables
    op.drop_index(op.f('ix_transactions_paid_by_move_id'), table_name='transactions')
    op.drop_index(op.f('ix_transactions_move_id'), table_name='transactions')
    op.drop_index('ix_transactions_account_date', table_name='transactions')
    op.drop_constraint(op.f('fk_transactions_paid_by_move_id_money_moves'), 'transactions', type_='foreignkey')
    op.drop_constraint(op.f('fk_transactions_move_id_money_moves'), 'transactions', type_='foreignkey')
    op.drop_constraint(op.f('fk_transactions_account_id_accounts'), 'transactions', type_='foreignkey')
    op.drop_column('transactions', 'paid_by_move_id')
    op.drop_column('transactions', 'move_id')
    op.drop_column('transactions', 'account_id')
    op.drop_index(op.f('ix_money_moves_created_by'), table_name='money_moves')
    op.drop_table('money_moves')
    op.execute("DROP INDEX uq_accounts_family_wallet")
    op.execute("DROP INDEX uq_accounts_book_name")
    op.drop_index('ix_accounts_book_position', table_name='accounts')
    op.drop_table('accounts')
