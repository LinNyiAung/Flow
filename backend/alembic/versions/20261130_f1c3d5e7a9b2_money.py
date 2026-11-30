"""money

payments (one row per plan grant that brought money in), bills (regular costs) and exchange_rates (kyat per US dollar
from a month). Downgrade drops the three tables.

Revision ID: f1c3d5e7a9b2
Revises: e7b2c5a9d3f1
Create Date: 2026-11-30 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1c3d5e7a9b2'
down_revision: Union[str, None] = 'e7b2c5a9d3f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'payments',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=True),
        sa.Column('user_email', sa.Text(), nullable=False),
        sa.Column('plan', sa.Text(), nullable=False),
        sa.Column('months', sa.SmallInteger(), nullable=False),
        sa.Column('amount_mmk', sa.Integer(), nullable=False),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('list_price_mmk', sa.Integer(), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("plan IN ('plus','pro')", name=op.f('ck_payments_plan')),
        sa.CheckConstraint("source IN ('entered','list_price','estimated')", name=op.f('ck_payments_source')),
        sa.CheckConstraint("months BETWEEN 0 AND 1200", name=op.f('ck_payments_months_range')),
        sa.CheckConstraint("amount_mmk BETWEEN 0 AND 100000000", name=op.f('ck_payments_amount_range')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_payments_user_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_payments')),
    )
    op.create_index(op.f('ix_payments_user_id'), 'payments', ['user_id'], unique=False)
    op.create_index('ix_payments_paid_at', 'payments', ['paid_at'], unique=False)

    op.create_table(
        'bills',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('currency', sa.Text(), nullable=False),
        sa.Column('every', sa.Text(), nullable=False),
        sa.Column('from_month', sa.Date(), nullable=False),
        sa.Column('to_month', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("currency IN ('usd','mmk')", name=op.f('ck_bills_currency')),
        sa.CheckConstraint("every IN ('month','year')", name=op.f('ck_bills_every')),
        sa.CheckConstraint("amount >= 0", name=op.f('ck_bills_amount_non_negative')),
        sa.CheckConstraint("to_month IS NULL OR to_month >= from_month", name=op.f('ck_bills_months_order')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_bills')),
    )

    op.create_table(
        'exchange_rates',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('mmk_per_usd', sa.Numeric(12, 4), nullable=False),
        sa.Column('from_month', sa.Date(), nullable=False),
        sa.Column('set_by', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("mmk_per_usd > 0", name=op.f('ck_exchange_rates_rate_positive')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_exchange_rates')),
        sa.UniqueConstraint('from_month', name='uq_exchange_rates_from_month'),
    )


def downgrade() -> None:
    op.drop_table('exchange_rates')
    op.drop_table('bills')
    op.drop_index('ix_payments_paid_at', table_name='payments')
    op.drop_index(op.f('ix_payments_user_id'), table_name='payments')
    op.drop_table('payments')
