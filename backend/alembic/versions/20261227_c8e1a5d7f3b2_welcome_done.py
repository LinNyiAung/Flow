"""users: welcome_done_at

When the person saw (or skipped) the app's welcome guide. NULL: not yet, so the app shows it to them once.

Upgrade: adds users.welcome_done_at (timestamptz, nullable), set to now for everybody who exists: the guide is only for
new people.
Downgrade: drops it.

Revision ID: c8e1a5d7f3b2
Revises: a7d4f2c9e6b1
Create Date: 2026-12-27 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c8e1a5d7f3b2'
down_revision: Union[str, None] = 'a7d4f2c9e6b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('welcome_done_at', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE users SET welcome_done_at = now()")


def downgrade() -> None:
    op.drop_column('users', 'welcome_done_at')
