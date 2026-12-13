"""budget_alerts: which budget alerts were sent

A budget's 80% and 100% alerts are sent once per (budget, line, level) whatever the entries do later; this table is that
record (line: a line's category id, or '' for the whole budget). Existing budgets are seeded from their stored
percentages, so a budget that was already past 80% (or 100%) and alerted gets no second notice after the deploy.
Downgrade drops the table.

Revision ID: a4e7c2d9b1f6
Revises: f2b8d4a6c1e3
Create Date: 2026-12-13 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a4e7c2d9b1f6'
down_revision: Union[str, None] = 'f2b8d4a6c1e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'budget_alerts',
        sa.Column('budget_id', sa.Text(), nullable=False),
        sa.Column('line', sa.Text(), nullable=False),
        sa.Column('level', sa.SmallInteger(), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('level IN (80,100)', name=op.f('ck_budget_alerts_level')),
        sa.ForeignKeyConstraint(['budget_id'], ['budgets.id'], name=op.f('fk_budget_alerts_budget_id_budgets'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('budget_id', 'line', 'level', name=op.f('pk_budget_alerts')),
    )
    # From the stored figures (they still exist here): a line or a budget at 80% or more was alerted at 80, at 100% or
    # more at 100 too. Two lines of one budget with the same category share a key.
    for level in (80, 100):
        op.execute(sa.text(
            "INSERT INTO budget_alerts (budget_id, line, level) "
            "SELECT budget_id, category_id, :level FROM budget_allocations WHERE percentage_used >= :level "
            "ON CONFLICT DO NOTHING").bindparams(level=level))
        op.execute(sa.text(
            "INSERT INTO budget_alerts (budget_id, line, level) "
            "SELECT id, '', :level FROM budgets WHERE percentage_used >= :level "
            "ON CONFLICT DO NOTHING").bindparams(level=level))


def downgrade() -> None:
    op.drop_table('budget_alerts')
