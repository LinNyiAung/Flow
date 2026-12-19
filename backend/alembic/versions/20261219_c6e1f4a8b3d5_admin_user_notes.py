"""admin_user_notes: private notes an admin keeps about a person

One row per note. The note goes when the person is deleted; it stays (with the author's email as it was) when the
admin who wrote it is deleted.

Upgrade: creates admin_user_notes with its indexes.
Downgrade: drops it.

Revision ID: c6e1f4a8b3d5
Revises: b5d9e3f7a2c4
Create Date: 2026-12-19 11:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c6e1f4a8b3d5'
down_revision: Union[str, None] = 'b5d9e3f7a2c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'admin_user_notes',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('admin_email', sa.Text(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('edited_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('char_length(body) BETWEEN 1 AND 2000', name=op.f('ck_admin_user_notes_body_len')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_admin_user_notes_user_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], name=op.f('fk_admin_user_notes_admin_id_admins'),
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_user_notes')),
    )
    op.create_index('ix_admin_user_notes_user_id_created_at', 'admin_user_notes',
                    ['user_id', sa.text('created_at DESC')])
    op.create_index(op.f('ix_admin_user_notes_admin_id'), 'admin_user_notes', ['admin_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_admin_user_notes_admin_id'), table_name='admin_user_notes')
    op.drop_index('ix_admin_user_notes_user_id_created_at', table_name='admin_user_notes')
    op.drop_table('admin_user_notes')
