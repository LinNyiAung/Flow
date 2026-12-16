"""book_deletions: a record of each item a family member deleted from a family book

Append-only: one row per deleted entry, family-wallet move, goal or budget, with a snapshot of what it held. Rows go only
with their book (or their member). No backfill: nothing was recorded before. Downgrade drops the table.

Revision ID: d4f8b2a6c9e1
Revises: c3e7a1f5b9d2
Create Date: 2026-12-15 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'd4f8b2a6c9e1'
down_revision: Union[str, None] = 'c3e7a1f5b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'book_deletions',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('book_id', sa.Text(), nullable=False),
        sa.Column('item_type', sa.Text(), nullable=False),
        sa.Column('item_id', sa.Text(), nullable=False),
        sa.Column('deleted_by_member_id', sa.Text(), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column('currency', sa.Text(), nullable=True),
        sa.Column('snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("item_type IN ('entry','move','goal','budget')", name=op.f('ck_book_deletions_item_type')),
        sa.CheckConstraint('amount IS NULL OR (amount > -1e16 AND amount < 1e16)',
                           name=op.f('ck_book_deletions_amount_finite')),
        sa.ForeignKeyConstraint(['book_id'], ['books.id'], name=op.f('fk_book_deletions_book_id_books'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['currency'], ['currencies.code'], name=op.f('fk_book_deletions_currency_currencies')),
        sa.ForeignKeyConstraint(['deleted_by_member_id'], ['family_members.id'],
                                name=op.f('fk_book_deletions_deleted_by_member_id_family_members'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_book_deletions')),
    )
    op.create_index('ix_book_deletions_book_deleted', 'book_deletions',
                    ['book_id', sa.text('deleted_at DESC'), sa.text('id DESC')], unique=False)
    op.create_index(op.f('ix_book_deletions_deleted_by_member_id'), 'book_deletions', ['deleted_by_member_id'],
                    unique=False)


def downgrade() -> None:
    op.drop_table('book_deletions')
