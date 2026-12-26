"""the second schema review: four rules the code already kept, and columns nothing needs

1. transactions: an entry's account must be an account of the entry's own book, in the entry's currency. The foreign
   key on account_id becomes (account_id, book_id, currency) -> accounts (id, book_id, currency), for which accounts
   gets a unique constraint. Upgrade stops, changing nothing, if an entry breaks the rule: moving money between
   accounts is not for a migration to decide.
2. money_moves: a move whose entries are all gone (its people or families were deleted) is deleted. The daily tidy does
   the same from now on (tidy.py).
3. currencies: at most 2 decimals, as many as an amount is stored with. A currency with more is set to 2: its amounts
   were already stored with 2.
4. repeats: the day fields a schedule needs are there. A missing one is filled in from the repeat's first date; such a
   repeat, if still active, is stopped, as the daily run would have done.
5. Dropped: budgets.rolled_over_to (the next budget's parent_budget_id says the same), budgets.started_notified_at and
   users.verified_via (never read), feedback.user_name and user_email (copies that went stale; read from users).

Downgrade brings the columns back: rolled_over_to and the feedback copies are filled in again, the two never-read ones
stay empty. Deleted moves, filled-in days and lowered decimals stay as they are.

Revision ID: f1a6d3c8e5b2
Revises: e4a7c1b9d3f6
Create Date: 2026-12-25 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1a6d3c8e5b2'
down_revision: Union[str, None] = 'e4a7c1b9d3f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_WRONG_ACCOUNT = """
SELECT count(*) FROM transactions t JOIN accounts a ON a.id = t.account_id
WHERE a.book_id <> t.book_id OR a.currency <> t.currency
"""
_EMPTY_MOVES = """
DELETE FROM money_moves m
WHERE NOT EXISTS (SELECT 1 FROM transactions t WHERE t.move_id = m.id)
  AND NOT EXISTS (SELECT 1 FROM transactions t WHERE t.paid_by_move_id = m.id)
"""
_SCHEDULE = ("(frequency <> 'weekly' OR day_of_week IS NOT NULL) "
             "AND (frequency <> 'monthly' OR day_of_month IS NOT NULL) "
             "AND (frequency <> 'annually' OR (month IS NOT NULL AND day_of_year IS NOT NULL))")
# day_of_week is 0-6 for Monday-Sunday; day_of_year is the day within `month`. Every SET reads the row as it was.
_FILL_SCHEDULES = f"""
UPDATE repeats SET
    day_of_week = CASE WHEN frequency = 'weekly' THEN COALESCE(day_of_week, EXTRACT(ISODOW FROM starts_at) - 1)
                       ELSE day_of_week END,
    day_of_month = CASE WHEN frequency = 'monthly' THEN COALESCE(day_of_month, EXTRACT(DAY FROM starts_at))
                        ELSE day_of_month END,
    month = CASE WHEN frequency = 'annually' THEN COALESCE(month, EXTRACT(MONTH FROM starts_at)) ELSE month END,
    day_of_year = CASE WHEN frequency = 'annually' THEN COALESCE(day_of_year, EXTRACT(DAY FROM starts_at))
                       ELSE day_of_year END,
    stopped_on = CASE WHEN status = 'active' THEN CURRENT_DATE ELSE stopped_on END,
    status = CASE WHEN status = 'active' THEN 'stopped' ELSE status END
WHERE NOT ({_SCHEDULE})
"""
# A next budget that was marked on its parent but does not name it (none is expected) keeps the link the other way
# round, unless the parent has a next budget starting that day already (uq_budgets_rollover_child).
_KEEP_ROLLOVERS = """
UPDATE budgets c SET parent_budget_id = p.id
FROM budgets p
WHERE p.rolled_over_to = c.id AND c.parent_budget_id IS NULL AND c.book_id = p.book_id AND c.id <> p.id
  AND NOT EXISTS (SELECT 1 FROM budgets o WHERE o.parent_budget_id = p.id AND o.start_date = c.start_date)
"""
_MARK_ROLLOVERS = """
UPDATE budgets p SET rolled_over_to = (
    SELECT c.id FROM budgets c WHERE c.parent_budget_id = p.id AND c.book_id = p.book_id
    ORDER BY c.start_date DESC, c.id LIMIT 1)
"""


def upgrade() -> None:
    conn = op.get_bind()
    wrong = conn.execute(sa.text(_WRONG_ACCOUNT)).scalar()
    if wrong:
        raise RuntimeError(f"{wrong} entr(ies) are on an account of another book or currency; put them on the right "
                           "account first. Nothing was changed.")
    op.create_unique_constraint(op.f('uq_accounts_id_book_id_currency'), 'accounts', ['id', 'book_id', 'currency'])
    op.drop_constraint(op.f('fk_transactions_account_id_accounts'), 'transactions', type_='foreignkey')
    op.create_foreign_key(op.f('fk_transactions_account_id_accounts'), 'transactions', 'accounts',
                          ['account_id', 'book_id', 'currency'], ['id', 'book_id', 'currency'])

    moves = conn.execute(sa.text(_EMPTY_MOVES)).rowcount

    currencies = conn.execute(sa.text("UPDATE currencies SET decimals = 2 WHERE decimals > 2")).rowcount
    op.drop_constraint(op.f('ck_currencies_decimals'), 'currencies', type_='check')
    op.create_check_constraint(op.f('ck_currencies_decimals'), 'currencies', 'decimals BETWEEN 0 AND 2')

    repeats = conn.execute(sa.text(_FILL_SCHEDULES)).rowcount
    op.create_check_constraint(op.f('ck_repeats_schedule'), 'repeats', _SCHEDULE)

    op.execute(sa.text(_KEEP_ROLLOVERS))
    op.drop_constraint(op.f('fk_budgets_rolled_over_to_budgets'), 'budgets', type_='foreignkey')
    op.drop_column('budgets', 'rolled_over_to')
    op.drop_column('budgets', 'started_notified_at')
    op.drop_column('users', 'verified_via')
    op.drop_column('feedback', 'user_name')
    op.drop_column('feedback', 'user_email')
    print(f"schema fixes: {moves} empty move(s) deleted, {currencies} currenc(ies) set to 2 decimals, "
          f"{repeats} repeat(s) given the day they lacked")


def downgrade() -> None:
    op.add_column('feedback', sa.Column('user_email', sa.Text(), nullable=True))
    op.add_column('feedback', sa.Column('user_name', sa.Text(), nullable=True))
    op.execute(sa.text("UPDATE feedback f SET user_email = u.email, user_name = u.name FROM users u "
                       "WHERE u.id = f.user_id"))
    op.add_column('users', sa.Column('verified_via', sa.Text(), nullable=True))
    op.add_column('budgets', sa.Column('started_notified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('budgets', sa.Column('rolled_over_to', sa.Text(), nullable=True))
    op.execute(sa.text(_MARK_ROLLOVERS))
    op.create_foreign_key(op.f('fk_budgets_rolled_over_to_budgets'), 'budgets', 'budgets', ['rolled_over_to'], ['id'],
                          ondelete='SET NULL')
    op.drop_constraint(op.f('ck_repeats_schedule'), 'repeats', type_='check')
    op.drop_constraint(op.f('ck_currencies_decimals'), 'currencies', type_='check')
    op.create_check_constraint(op.f('ck_currencies_decimals'), 'currencies', 'decimals BETWEEN 0 AND 4')
    op.drop_constraint(op.f('fk_transactions_account_id_accounts'), 'transactions', type_='foreignkey')
    op.create_foreign_key(op.f('fk_transactions_account_id_accounts'), 'transactions', 'accounts', ['account_id'], ['id'])
    op.drop_constraint(op.f('uq_accounts_id_book_id_currency'), 'accounts', type_='unique')
