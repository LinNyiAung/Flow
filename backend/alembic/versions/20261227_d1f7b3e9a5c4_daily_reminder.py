"""users: daily_reminder_time and daily_reminder_set_at

The time of day, on the person's own clock, from which the daily reminder ("Did you spend anything today?") goes out, and
when it was last changed: a time that had passed already on the day it was set starts the next day. Both NULL: off.

Upgrade: adds both columns, NULL for everybody (the reminder is off until a person turns it on), and the CHECK that they
are set together.
Downgrade: drops them.

Revision ID: d1f7b3e9a5c4
Revises: c8e1a5d7f3b2
Create Date: 2026-12-27 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd1f7b3e9a5c4'
down_revision: Union[str, None] = 'c8e1a5d7f3b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('daily_reminder_time', sa.Time(), nullable=True))
    op.add_column('users', sa.Column('daily_reminder_set_at', sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(op.f('ck_users_daily_reminder'), 'users',
                               '(daily_reminder_time IS NULL) = (daily_reminder_set_at IS NULL)')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_users_daily_reminder'), 'users', type_='check')
    op.drop_column('users', 'daily_reminder_set_at')
    op.drop_column('users', 'daily_reminder_time')
