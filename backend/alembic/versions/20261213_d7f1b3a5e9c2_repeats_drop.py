"""repeats: drop the old recurrence columns from transactions

The schedule and the parent link now live in `repeats` and `transactions.repeat_id` (migration c6e9a2f4d8b1 copied
them). This drops `recurrence_*` (8 columns), `parent_transaction_id`, the two checks on them and their two indexes.

Downgrade adds them back empty, with their checks, indexes and the parent foreign key; the downgrade of c6e9a2f4d8b1
then writes each repeat's schedule and pointer onto its first entry and relinks the copies.

Revision ID: d7f1b3a5e9c2
Revises: c6e9a2f4d8b1
Create Date: 2026-12-13 20:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd7f1b3a5e9c2'
down_revision: Union[str, None] = 'c6e9a2f4d8b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SMALLINT_COLUMNS = ('recurrence_day_of_week', 'recurrence_day_of_month', 'recurrence_month', 'recurrence_day_of_year')


def upgrade() -> None:
    op.drop_index(op.f('ix_transactions_recurring'), table_name='transactions')
    op.drop_index(op.f('ix_transactions_parent_date'), table_name='transactions')
    op.drop_constraint(op.f('ck_transactions_recurrence_needs_frequency'), 'transactions', type_='check')
    op.drop_constraint(op.f('ck_transactions_recurrence_frequency'), 'transactions', type_='check')
    op.drop_constraint(op.f('fk_transactions_parent_transaction_id_transactions'), 'transactions', type_='foreignkey')
    for column in ('parent_transaction_id', 'recurrence_last_created_date', 'recurrence_end_date', 'recurrence_day_of_year',
                   'recurrence_month', 'recurrence_day_of_month', 'recurrence_day_of_week', 'recurrence_frequency',
                   'recurrence_enabled'):
        op.drop_column('transactions', column)


def downgrade() -> None:
    op.add_column('transactions', sa.Column('recurrence_enabled', sa.Boolean(), server_default=sa.text('false'),
                                            nullable=False))
    op.add_column('transactions', sa.Column('recurrence_frequency', sa.Text(), nullable=True))
    for column in _SMALLINT_COLUMNS:
        op.add_column('transactions', sa.Column(column, sa.SmallInteger(), nullable=True))
    op.add_column('transactions', sa.Column('recurrence_end_date', sa.Date(), nullable=True))
    op.add_column('transactions', sa.Column('recurrence_last_created_date', sa.Date(), nullable=True))
    op.add_column('transactions', sa.Column('parent_transaction_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_transactions_parent_transaction_id_transactions'), 'transactions', 'transactions',
                          ['parent_transaction_id'], ['id'], ondelete='SET NULL')
    op.create_check_constraint(
        op.f('ck_transactions_recurrence_frequency'), 'transactions',
        "recurrence_frequency IS NULL OR recurrence_frequency IN ('daily','weekly','monthly','annually')")
    op.create_check_constraint(
        op.f('ck_transactions_recurrence_needs_frequency'), 'transactions',
        'NOT recurrence_enabled OR recurrence_frequency IS NOT NULL')
    op.create_index(op.f('ix_transactions_parent_date'), 'transactions', ['parent_transaction_id', 'date'], unique=False)
    op.create_index(op.f('ix_transactions_recurring'), 'transactions', ['recurrence_enabled'], unique=False,
                    postgresql_where=sa.text('recurrence_enabled'))
