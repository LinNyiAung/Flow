"""workflow and messaging (admin redesign Step 2, Round E)

Assignment, feedback replies, saved groups, group broadcasts, the change history of Plans / App control /
announcements and scheduled plan changes:
- upgrade_requests: assigned_to (-> admins, cleared when the admin is deleted), assigned_at, quoted_price_mmk (the price
  the person was shown when they asked; positive or null), and a partial index on the assignee of pending requests.
- feedback: assigned_to, assigned_at; the status check gains 'waiting'; an index on (assigned_to, status).
- feedback_replies: one row per reply an admin sent to a feedback's person (goes with the feedback).
- saved_groups: a named list of rules (never a list of people); names unique ignoring case.
- broadcasts: the target check gains 'group'; group_id / group_name / group_rules (a copy of the group when it was
  scheduled or sent; no foreign key, the record outlives the group), required exactly for target 'group'.
- settings_changes: one row per save of Plans, App control or announcements (edits, undos, schedule starts and ends).
- plan_schedules: plan changes that start (and optionally end) by themselves.
No back-fill: everything starts unassigned, empty and with no quoted price.

Downgrade: feedback marked 'waiting' goes back to 'pending', and group broadcasts are deleted (an unsent one cancelled
first) -- the old checks can't hold either; then everything above is dropped in reverse order and the two old checks
come back.

Revision ID: b3f7d1e9a5c2
Revises: a2e6c9f4d7b1
Create Date: 2026-12-21 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'b3f7d1e9a5c2'
down_revision: Union[str, None] = 'a2e6c9f4d7b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    # ------------------------------------------------------------------------------------------ upgrade_requests
    op.add_column('upgrade_requests', sa.Column('assigned_to', sa.Text(), nullable=True))
    op.add_column('upgrade_requests', sa.Column('assigned_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('upgrade_requests', sa.Column('quoted_price_mmk', sa.Integer(), nullable=True))
    op.create_foreign_key(op.f('fk_upgrade_requests_assigned_to_admins'), 'upgrade_requests', 'admins',
                          ['assigned_to'], ['id'], ondelete='SET NULL')
    op.create_check_constraint(op.f('ck_upgrade_requests_quoted_price_positive'), 'upgrade_requests',
                               'quoted_price_mmk IS NULL OR quoted_price_mmk > 0')
    op.create_index('ix_upgrade_requests_assigned_pending', 'upgrade_requests', ['assigned_to'],
                    postgresql_where=sa.text("status = 'pending'"))

    # -------------------------------------------------------------------------------------------------- feedback
    op.add_column('feedback', sa.Column('assigned_to', sa.Text(), nullable=True))
    op.add_column('feedback', sa.Column('assigned_at', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(op.f('fk_feedback_assigned_to_admins'), 'feedback', 'admins',
                          ['assigned_to'], ['id'], ondelete='SET NULL')
    op.drop_constraint(op.f('ck_feedback_status'), 'feedback', type_='check')
    op.create_check_constraint(op.f('ck_feedback_status'), 'feedback',
                               "status IN ('pending','waiting','reviewed','resolved')")
    op.create_index('ix_feedback_assigned_status', 'feedback', ['assigned_to', 'status'])

    # ------------------------------------------------------------------------------------------ feedback_replies
    op.create_table(
        'feedback_replies',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('feedback_id', sa.Text(), nullable=False),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('admin_email', sa.Text(), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('devices', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.CheckConstraint('char_length(message) BETWEEN 1 AND 300', name=op.f('ck_feedback_replies_message_len')),
        sa.ForeignKeyConstraint(['feedback_id'], ['feedback.id'], ondelete='CASCADE',
                                name=op.f('fk_feedback_replies_feedback_id_feedback')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_feedback_replies')),
    )
    op.create_index('ix_feedback_replies_feedback_sent', 'feedback_replies', ['feedback_id', 'sent_at'])

    # ---------------------------------------------------------------------------------------------- saved_groups
    op.create_table(
        'saved_groups',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('rules', JSONB, nullable=False),
        sa.Column('created_by_id', sa.Text(), nullable=True),
        sa.Column('created_by_email', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_by_email', sa.Text(), nullable=True),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('char_length(name) BETWEEN 1 AND 60', name=op.f('ck_saved_groups_name_len')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_saved_groups')),
    )
    op.create_index('uq_saved_groups_lower_name', 'saved_groups', [sa.text('lower(name)')], unique=True)

    # ------------------------------------------------------------------------------------------------ broadcasts
    op.drop_constraint(op.f('ck_broadcasts_target'), 'broadcasts', type_='check')
    op.create_check_constraint(op.f('ck_broadcasts_target'), 'broadcasts',
                               "target IN ('all','free','plus','pro','paid','group')")
    op.add_column('broadcasts', sa.Column('group_id', sa.Text(), nullable=True))
    op.add_column('broadcasts', sa.Column('group_name', sa.Text(), nullable=True))
    op.add_column('broadcasts', sa.Column('group_rules', JSONB, nullable=True))
    op.create_check_constraint(op.f('ck_broadcasts_group_rules'), 'broadcasts',
                               "(target = 'group') = (group_rules IS NOT NULL)")

    # ------------------------------------------------------------------------------------------ settings_changes
    op.create_table(
        'settings_changes',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('area', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('items', JSONB, nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('admin_email', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('undoes_id', sa.Text(), nullable=True),
        sa.Column('schedule_id', sa.Text(), nullable=True),
        sa.CheckConstraint("area IN ('plans','app_control','announcements')", name=op.f('ck_settings_changes_area')),
        sa.CheckConstraint("kind IN ('edit','undo','schedule_start','schedule_end')",
                           name=op.f('ck_settings_changes_kind')),
        sa.CheckConstraint('char_length(summary) <= 2000', name=op.f('ck_settings_changes_summary_len')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_settings_changes')),
    )
    op.create_index('ix_settings_changes_area_created', 'settings_changes', ['area', sa.text('created_at DESC')])
    op.create_index('ix_settings_changes_undoes', 'settings_changes', ['undoes_id'])

    # -------------------------------------------------------------------------------------------- plan_schedules
    op.create_table(
        'plan_schedules',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('items', JSONB, nullable=False),
        sa.Column('before', JSONB, nullable=True),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ends_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('has_price', sa.Boolean(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('start_change_id', sa.Text(), nullable=True),
        sa.Column('end_change_id', sa.Text(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_by_id', sa.Text(), nullable=True),
        sa.Column('created_by_email', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancelled_by_email', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('char_length(name) BETWEEN 1 AND 60', name=op.f('ck_plan_schedules_name_len')),
        sa.CheckConstraint('ends_at IS NULL OR ends_at > starts_at', name=op.f('ck_plan_schedules_ends_after_start')),
        sa.CheckConstraint("status IN ('scheduled','running','done','ended','cancelled','missed','failed')",
                           name=op.f('ck_plan_schedules_status')),
        sa.CheckConstraint('char_length(error) <= 500', name=op.f('ck_plan_schedules_error_len')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_plan_schedules')),
    )
    op.create_index('ix_plan_schedules_status_starts', 'plan_schedules', ['status', 'starts_at'])
    op.create_index('ix_plan_schedules_status_ends', 'plan_schedules', ['status', 'ends_at'])


def downgrade() -> None:
    # The old checks can't hold these values: a 'waiting' mark goes back to 'pending'; a group broadcast is deleted
    # (cancelled first while unsent) rather than rewritten to 'all', which a rolled-back server could send to everyone.
    op.execute("UPDATE feedback SET status = 'pending' WHERE status = 'waiting'")
    op.execute("UPDATE broadcasts SET status = 'cancelled', cancelled_at = now() "
               "WHERE target = 'group' AND status = 'scheduled'")
    op.execute("DELETE FROM broadcasts WHERE target = 'group'")

    op.drop_index('ix_plan_schedules_status_ends', table_name='plan_schedules')
    op.drop_index('ix_plan_schedules_status_starts', table_name='plan_schedules')
    op.drop_table('plan_schedules')

    op.drop_index('ix_settings_changes_undoes', table_name='settings_changes')
    op.drop_index('ix_settings_changes_area_created', table_name='settings_changes')
    op.drop_table('settings_changes')

    op.drop_constraint(op.f('ck_broadcasts_group_rules'), 'broadcasts', type_='check')
    op.drop_column('broadcasts', 'group_rules')
    op.drop_column('broadcasts', 'group_name')
    op.drop_column('broadcasts', 'group_id')
    op.drop_constraint(op.f('ck_broadcasts_target'), 'broadcasts', type_='check')
    op.create_check_constraint(op.f('ck_broadcasts_target'), 'broadcasts',
                               "target IN ('all','free','plus','pro','paid')")

    op.drop_index('uq_saved_groups_lower_name', table_name='saved_groups')
    op.drop_table('saved_groups')

    op.drop_index('ix_feedback_replies_feedback_sent', table_name='feedback_replies')
    op.drop_table('feedback_replies')

    op.drop_index('ix_feedback_assigned_status', table_name='feedback')
    op.drop_constraint(op.f('ck_feedback_status'), 'feedback', type_='check')
    op.create_check_constraint(op.f('ck_feedback_status'), 'feedback', "status IN ('pending','reviewed','resolved')")
    op.drop_constraint(op.f('fk_feedback_assigned_to_admins'), 'feedback', type_='foreignkey')
    op.drop_column('feedback', 'assigned_at')
    op.drop_column('feedback', 'assigned_to')

    op.drop_index('ix_upgrade_requests_assigned_pending', table_name='upgrade_requests')
    op.drop_constraint(op.f('ck_upgrade_requests_quoted_price_positive'), 'upgrade_requests', type_='check')
    op.drop_constraint(op.f('fk_upgrade_requests_assigned_to_admins'), 'upgrade_requests', type_='foreignkey')
    op.drop_column('upgrade_requests', 'quoted_price_mmk')
    op.drop_column('upgrade_requests', 'assigned_at')
    op.drop_column('upgrade_requests', 'assigned_to')
