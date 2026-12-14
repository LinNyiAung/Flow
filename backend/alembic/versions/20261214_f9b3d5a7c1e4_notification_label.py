"""notifications: goal_name becomes category_id and label

`goal_name` held three different things: a category id (the dedupe key of unusual-spending and payment-reminder
notices), a goal or budget name, and other short text (a family name, a repeat description). It is split in two:
`category_id` (a foreign key to categories) and `label` (text).

Upgrade: `category_id = goal_name` for an unusual_spending or payment_reminder notice whose goal_name is a category id;
every other non-null goal_name goes to `label`; then goal_name is dropped. Prints the counts moved.

Downgrade: goal_name = coalesce(category_id, label), then both new columns are dropped.

Revision ID: f9b3d5a7c1e4
Revises: e8a2c4f6b1d3
Create Date: 2026-12-14 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f9b3d5a7c1e4'
down_revision: Union[str, None] = 'e8a2c4f6b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('notifications', sa.Column('label', sa.Text(), nullable=True))
    op.add_column('notifications', sa.Column('category_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_notifications_category_id_categories'), 'notifications', 'categories',
                          ['category_id'], ['id'])
    conn = op.get_bind()
    by_category = conn.execute(sa.text(
        "UPDATE notifications SET category_id = goal_name "
        "WHERE type IN ('unusual_spending', 'payment_reminder') AND goal_name IN (SELECT id FROM categories)")).rowcount
    as_label = conn.execute(sa.text(
        "UPDATE notifications SET label = goal_name WHERE goal_name IS NOT NULL AND category_id IS NULL")).rowcount
    print(f"notification_label: {by_category} notice(s) moved to category_id, {as_label} to label")
    op.drop_column('notifications', 'goal_name')


def downgrade() -> None:
    op.add_column('notifications', sa.Column('goal_name', sa.Text(), nullable=True))
    op.execute(sa.text("UPDATE notifications SET goal_name = coalesce(category_id, label)"))
    op.drop_constraint(op.f('fk_notifications_category_id_categories'), 'notifications', type_='foreignkey')
    op.drop_column('notifications', 'category_id')
    op.drop_column('notifications', 'label')
