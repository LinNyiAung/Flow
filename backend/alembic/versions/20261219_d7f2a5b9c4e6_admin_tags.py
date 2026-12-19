"""admin_tags and user_tags: labels admins put on people

`admin_tags` is the list of labels (name unique case-insensitively, one of five tones); `user_tags` says which
person has which label. Three labels are seeded with fixed ids. A label's rows go when the label or the person is
deleted; they stay (with no adder) when the admin who tagged is deleted.

Upgrade: creates both tables, their indexes and the three seed labels.
Downgrade: drops both.

Revision ID: d7f2a5b9c4e6
Revises: c6e1f4a8b3d5
Create Date: 2026-12-19 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd7f2a5b9c4e6'
down_revision: Union[str, None] = 'c6e1f4a8b3d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'admin_tags',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('tone', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('char_length(name) BETWEEN 1 AND 24', name=op.f('ck_admin_tags_name_len')),
        sa.CheckConstraint("tone IN ('jade','gold','blue','red','grey')", name=op.f('ck_admin_tags_tone')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_tags')),
    )
    op.create_index('uq_admin_tags_lower_name', 'admin_tags', [sa.text('lower(name)')], unique=True)
    op.create_table(
        'user_tags',
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('tag_id', sa.Text(), nullable=False),
        sa.Column('added_by_admin_id', sa.Text(), nullable=True),
        sa.Column('added_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_tags_user_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tag_id'], ['admin_tags.id'], name=op.f('fk_user_tags_tag_id_admin_tags'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['added_by_admin_id'], ['admins.id'],
                                name=op.f('fk_user_tags_added_by_admin_id_admins'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('user_id', 'tag_id', name=op.f('pk_user_tags')),
    )
    op.create_index(op.f('ix_user_tags_tag_id'), 'user_tags', ['tag_id'])
    op.execute("INSERT INTO admin_tags (id, name, tone) VALUES "
               "('tester', 'Tester', 'blue'), ('vip', 'VIP', 'gold'), ('shop-owner', 'Shop owner', 'jade')")


def downgrade() -> None:
    op.drop_index(op.f('ix_user_tags_tag_id'), table_name='user_tags')
    op.drop_table('user_tags')
    op.drop_index('uq_admin_tags_lower_name', table_name='admin_tags')
    op.drop_table('admin_tags')
