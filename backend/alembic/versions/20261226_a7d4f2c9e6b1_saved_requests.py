"""saved_requests: the keys of saves, so that the same save sent again is stored once

One row per save an app sent with a key of its own (the Idempotency-Key header): what it was sent with, as a hash, and
the ids of what it stored. Rows go with their person, or after 7 days (the daily tidy). No backfill: earlier saves had no
key. Downgrade drops the table.

Revision ID: a7d4f2c9e6b1
Revises: f1a6d3c8e5b2
Create Date: 2026-12-26 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'a7d4f2c9e6b1'
down_revision: Union[str, None] = 'f1a6d3c8e5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'saved_requests',
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('request_hash', sa.Text(), nullable=False),
        sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_saved_requests_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'key', name=op.f('pk_saved_requests')),
    )


def downgrade() -> None:
    op.drop_table('saved_requests')
