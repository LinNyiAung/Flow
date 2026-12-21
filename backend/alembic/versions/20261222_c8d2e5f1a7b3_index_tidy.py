"""index tidy for many users (indexes only; no data changes)

- transactions: (book_id, created_at) serves "newest / oldest entry of a book" (last active, first entry, the Growth
  funnel) as one index probe per book; it replaces the plain book_id index (a prefix of it, and of ix_transactions_book_date).
- notifications: the 8 link indexes become partial (WHERE link IS NOT NULL): a notice has at most one or two links, so the
  NULLs no longer cost an index write each. `link = $1` implies IS NOT NULL, so the SET NULL foreign key actions and the
  readers by link still use them. The plain user_id index goes (ix_notifications_user_created leads with user_id).
- Redundant single-column indexes dropped, each a prefix of a composite that is kept: ai_usage.user_id,
  chat_sessions.user_id, budgets.book_id, goals.book_id, insights.book_id.
- admin_action_logs: partial (target_user_id, timestamp DESC) for last_action_at.
- ai_usage: (created_at) INCLUDE (estimated_cost_usd) replaces ix_ai_usage_created (same leading column, serves every
  lookup it did) and makes the alert's cost sum over days an index-only scan.

Plain CREATE / DROP INDEX (the tables are small today). IF [NOT] EXISTS keeps it safe where a name differs.
Downgrade puts back exactly the previous indexes (names, columns, plain) and drops the new ones.

Revision ID: c8d2e5f1a7b3
Revises: b3f7d1e9a5c2
Create Date: 2026-12-22 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'c8d2e5f1a7b3'
down_revision: Union[str, None] = 'b3f7d1e9a5c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LINKS = ('goal_id', 'budget_id', 'transaction_id', 'repeat_id', 'custom_insight_id', 'family_invite_id', 'family_id',
          'book_id')
# (index, table, column): the redundant single-column indexes
_REDUNDANT = (
    ('ix_transactions_book_id', 'transactions', 'book_id'),
    ('ix_notifications_user_id', 'notifications', 'user_id'),
    ('ix_ai_usage_user_id', 'ai_usage', 'user_id'),
    ('ix_chat_sessions_user_id', 'chat_sessions', 'user_id'),
    ('ix_budgets_book_id', 'budgets', 'book_id'),
    ('ix_goals_book_id', 'goals', 'book_id'),
    ('ix_insights_book_id', 'insights', 'book_id'),
)


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS ix_transactions_book_created ON transactions (book_id, created_at)")
    for link in _LINKS:
        op.execute(f"DROP INDEX IF EXISTS ix_notifications_{link}")
        op.execute(f"CREATE INDEX ix_notifications_{link} ON notifications ({link}) WHERE {link} IS NOT NULL")
    for name, _table, _col in _REDUNDANT:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    op.execute("CREATE INDEX IF NOT EXISTS ix_admin_action_logs_target_ts ON admin_action_logs "
               "(target_user_id, timestamp DESC) WHERE target_user_id IS NOT NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_usage_created_cost ON ai_usage (created_at) "
               "INCLUDE (estimated_cost_usd)")
    op.execute("DROP INDEX IF EXISTS ix_ai_usage_created")


def downgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS ix_ai_usage_created ON ai_usage (created_at)")
    op.execute("DROP INDEX IF EXISTS ix_ai_usage_created_cost")
    op.execute("DROP INDEX IF EXISTS ix_admin_action_logs_target_ts")
    for name, table, col in _REDUNDANT:
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({col})")
    for link in _LINKS:
        op.execute(f"DROP INDEX IF EXISTS ix_notifications_{link}")
        op.execute(f"CREATE INDEX ix_notifications_{link} ON notifications ({link})")
    op.execute("DROP INDEX IF EXISTS ix_transactions_book_created")
