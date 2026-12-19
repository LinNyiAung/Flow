"""users: last_sign_in_at

The time of the person's last successful app sign-in (email and password), shown on the admin sign-in card.
NULL until the first sign-in after this change.

Upgrade: adds users.last_sign_in_at (timestamptz, nullable).
Downgrade: drops it.

Revision ID: b5d9e3f7a2c4
Revises: a8c4e2f6d1b9
Create Date: 2026-12-19 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b5d9e3f7a2c4'
down_revision: Union[str, None] = 'a8c4e2f6d1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('last_sign_in_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'last_sign_in_at')
