"""users: deleted_at, deleted_by, deleted_reason (the 30-day hold of an admin's delete)

An admin's delete no longer removes the account at once: it holds it for 30 days (hidden from the app, the panel and
the jobs, nothing removed), then it is removed for good. `deleted_by` is the admin id (no foreign key, as
`suspended_by`); `deleted_reason` is optional, at most 200 characters. `deleted_by` and `deleted_reason` are set only
while `deleted_at` is. A partial index on `deleted_at` serves the list of held accounts and the removal job.

Upgrade: adds the three nullable columns, the checks ck_users_deleted_reason_len and ck_users_deleted_fields, and the
partial index ix_users_deleted_at.
Downgrade: drops the index, both checks and the three columns.

Revision ID: e8a3b6c1d5f7
Revises: d7f2a5b9c4e6
Create Date: 2026-12-19 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e8a3b6c1d5f7'
down_revision: Union[str, None] = 'd7f2a5b9c4e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('deleted_by', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('deleted_reason', sa.Text(), nullable=True))
    op.create_check_constraint(op.f('ck_users_deleted_reason_len'), 'users', 'char_length(deleted_reason) <= 200')
    op.create_check_constraint(op.f('ck_users_deleted_fields'), 'users',
                               'deleted_at IS NOT NULL OR (deleted_by IS NULL AND deleted_reason IS NULL)')
    op.create_index(op.f('ix_users_deleted_at'), 'users', ['deleted_at'],
                    postgresql_where=sa.text('deleted_at IS NOT NULL'))


def downgrade() -> None:
    op.drop_index(op.f('ix_users_deleted_at'), table_name='users', postgresql_where=sa.text('deleted_at IS NOT NULL'))
    op.drop_constraint(op.f('ck_users_deleted_fields'), 'users', type_='check')
    op.drop_constraint(op.f('ck_users_deleted_reason_len'), 'users', type_='check')
    op.drop_column('users', 'deleted_reason')
    op.drop_column('users', 'deleted_by')
    op.drop_column('users', 'deleted_at')
