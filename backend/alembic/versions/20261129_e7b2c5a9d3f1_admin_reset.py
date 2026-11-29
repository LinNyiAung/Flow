"""admin reset

admins: password_reset_otp / password_reset_otp_expiry / password_reset_attempts / password_reset_attempts_since /
password_reset_locked_until (an admin's forgotten-password code, kept like the users': hashed, 10 minutes, 5 wrong
codes lock for 30 minutes). All nullable. Downgrade drops the columns.

Revision ID: e7b2c5a9d3f1
Revises: d4a8f1b6c2e7
Create Date: 2026-11-29 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7b2c5a9d3f1'
down_revision: Union[str, None] = 'd4a8f1b6c2e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('admins', sa.Column('password_reset_otp', sa.Text(), nullable=True))
    op.add_column('admins', sa.Column('password_reset_otp_expiry', sa.DateTime(timezone=True), nullable=True))
    op.add_column('admins', sa.Column('password_reset_attempts', sa.Integer(), nullable=True))
    op.add_column('admins', sa.Column('password_reset_attempts_since', sa.DateTime(timezone=True), nullable=True))
    op.add_column('admins', sa.Column('password_reset_locked_until', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('admins', 'password_reset_locked_until')
    op.drop_column('admins', 'password_reset_attempts_since')
    op.drop_column('admins', 'password_reset_attempts')
    op.drop_column('admins', 'password_reset_otp_expiry')
    op.drop_column('admins', 'password_reset_otp')
