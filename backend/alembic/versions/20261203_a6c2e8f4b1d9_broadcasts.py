"""broadcasts

One row per admin broadcast (sent now, or scheduled for later), with who made it and the results. Downgrade drops it.

Revision ID: a6c2e8f4b1d9
Revises: f1c3d5e7a9b2
Create Date: 2026-12-03 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a6c2e8f4b1d9'
down_revision: Union[str, None] = 'f1c3d5e7a9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'broadcasts',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('notification_type', sa.Text(), nullable=False),
        sa.Column('target', sa.Text(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('send_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by_id', sa.Text(), nullable=True),
        sa.Column('created_by_email', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancelled_by_email', sa.Text(), nullable=True),
        sa.Column('total_users', sa.Integer(), nullable=True),
        sa.Column('notifications_sent', sa.Integer(), nullable=True),
        sa.Column('fcm_sent', sa.Integer(), nullable=True),
        sa.Column('fcm_failed', sa.Integer(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.CheckConstraint("notification_type IN ('system_broadcast','admin_announcement')",
                           name=op.f('ck_broadcasts_notification_type')),
        sa.CheckConstraint("target IN ('all','free','plus','pro','paid')", name=op.f('ck_broadcasts_target')),
        sa.CheckConstraint("status IN ('scheduled','sending','sent','cancelled','missed','failed')",
                           name=op.f('ck_broadcasts_status')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_broadcasts')),
    )
    op.create_index('ix_broadcasts_status_send_at', 'broadcasts', ['status', 'send_at'], unique=False)
    op.create_index('ix_broadcasts_created_at', 'broadcasts', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_broadcasts_created_at', table_name='broadcasts')
    op.drop_index('ix_broadcasts_status_send_at', table_name='broadcasts')
    op.drop_table('broadcasts')
