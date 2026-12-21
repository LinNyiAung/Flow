"""exchange_rate_changes and an index on plan_periods(ends_at) (growth and money)

`exchange_rate_changes` keeps every save of a dollar rate (append-only, no foreign key: a change outlives a rate row):
the month, the new value and the one before it, who saved it and when. `before_history` marks the rows this migration
copies in from `exchange_rates` (values overwritten before it are not known; their Activity log lines are). The index
on `plan_periods(ends_at)` serves the renewal and reminder counts.

Upgrade: creates the table with its check and indexes, copies every exchange_rates row into it as a before-history
change (id 'bf-' || the rate's id, no previous value, no admin id, admin_email = set_by, changed_at = created_at), and
adds the plan_periods index.
Downgrade: drops the plan_periods index and the table.

Revision ID: a2e6c9f4d7b1
Revises: f9b4c7d2e6a8
Create Date: 2026-12-20 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a2e6c9f4d7b1'
down_revision: Union[str, None] = 'f9b4c7d2e6a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'exchange_rate_changes',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('from_month', sa.Date(), nullable=False),
        sa.Column('mmk_per_usd', sa.Numeric(12, 4), nullable=False),
        sa.Column('previous_mmk_per_usd', sa.Numeric(12, 4), nullable=True),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('admin_email', sa.Text(), nullable=False),
        sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('before_history', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.CheckConstraint('mmk_per_usd > 0', name=op.f('ck_exchange_rate_changes_rate_positive')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_exchange_rate_changes')),
    )
    op.create_index('ix_exchange_rate_changes_month_changed', 'exchange_rate_changes',
                    ['from_month', sa.text('changed_at DESC')])
    op.create_index('ix_exchange_rate_changes_changed', 'exchange_rate_changes', [sa.text('changed_at DESC')])
    op.execute(
        "INSERT INTO exchange_rate_changes (id, from_month, mmk_per_usd, previous_mmk_per_usd, admin_id, admin_email, "
        "changed_at, before_history) "
        "SELECT 'bf-' || id, from_month, mmk_per_usd, NULL, NULL, set_by, created_at, true FROM exchange_rates"
    )

    op.create_index('ix_plan_periods_ends_at', 'plan_periods', ['ends_at'])


def downgrade() -> None:
    op.drop_index('ix_plan_periods_ends_at', table_name='plan_periods')
    op.drop_index('ix_exchange_rate_changes_changed', table_name='exchange_rate_changes')
    op.drop_index('ix_exchange_rate_changes_month_changed', table_name='exchange_rate_changes')
    op.drop_table('exchange_rate_changes')
