"""category ids, finish: entries and budget lines keep only the category id

`transactions.category_id` and `budget_allocations.category_id` become NOT NULL, `budget_allocations.category_id` gets
an index (the FK's), and the copied name columns (`main_category`, `sub_category` on both tables) are dropped: names
are read through the categories table. Downgrade adds the name columns back (nullable, as the previous revision
leaves them), fills them from the names of the categories the rows point at (a main-only budget line gets its main's
name and a NULL sub), and lets `category_id` be NULL again.

Revision ID: d8a4f6c2b9e3
Revises: c3d9e1b7a5f2
Create Date: 2026-12-06 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd8a4f6c2b9e3'
down_revision: Union[str, None] = 'c3d9e1b7a5f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    # the previous revision filled every row; entries and lines written since by an older build of the code may not be
    for table in ('transactions', 'budget_allocations'):
        if conn.execute(sa.text(f"SELECT COUNT(*) FROM {table} WHERE category_id IS NULL")).scalar():
            raise RuntimeError(f"category ids: {table} has rows without a category_id")
    op.alter_column('transactions', 'category_id', existing_type=sa.Text(), nullable=False)
    op.alter_column('budget_allocations', 'category_id', existing_type=sa.Text(), nullable=False)
    op.create_index(op.f('ix_budget_allocations_category_id'), 'budget_allocations', ['category_id'], unique=False)
    op.drop_column('transactions', 'main_category')
    op.drop_column('transactions', 'sub_category')
    op.drop_column('budget_allocations', 'main_category')
    op.drop_column('budget_allocations', 'sub_category')


def downgrade() -> None:
    conn = op.get_bind()
    op.add_column('transactions', sa.Column('main_category', sa.Text(), nullable=True))
    op.add_column('transactions', sa.Column('sub_category', sa.Text(), nullable=True))
    op.add_column('budget_allocations', sa.Column('main_category', sa.Text(), nullable=True))
    op.add_column('budget_allocations', sa.Column('sub_category', sa.Text(), nullable=True))
    conn.execute(sa.text(
        "UPDATE transactions t SET main_category = m.name, sub_category = s.name "
        "FROM categories s JOIN categories m ON m.id = s.parent_id WHERE t.category_id = s.id"))
    conn.execute(sa.text(
        "UPDATE budget_allocations a SET main_category = m.name, sub_category = s.name "
        "FROM categories s JOIN categories m ON m.id = s.parent_id WHERE a.category_id = s.id"))
    conn.execute(sa.text(
        "UPDATE budget_allocations a SET main_category = m.name, sub_category = NULL "
        "FROM categories m WHERE a.category_id = m.id AND m.parent_id IS NULL"))
    op.drop_index(op.f('ix_budget_allocations_category_id'), table_name='budget_allocations')
    op.alter_column('budget_allocations', 'category_id', existing_type=sa.Text(), nullable=True)
    op.alter_column('transactions', 'category_id', existing_type=sa.Text(), nullable=True)
