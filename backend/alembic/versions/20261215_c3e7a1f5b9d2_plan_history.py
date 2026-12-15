"""plan_history: a person's plan as a history of periods (docs/superpowers/specs/2026-12-15-plan-history-design.md)

Adds plan_periods (one row per stretch of Plus or Pro a person had), the view user_plan_now (the one definition of a
person's plan now, derived from the latest period), backfills the periods from the plan columns on users, then drops
those nine columns (and ix_users_premium, ck_users_subscription_type). Upgrade prints how many periods each rule made.
Downgrade re-adds the columns, fills them from the view, then drops the view and the table.

Revision ID: c3e7a1f5b9d2
Revises: f9b3d5a7c1e4
Create Date: 2026-12-15 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3e7a1f5b9d2'
down_revision: Union[str, None] = 'f9b3d5a7c1e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The lateral subquery below selects * from plan_periods: a later migration that changes plan_periods' columns must
# drop and re-create this view.
VIEW = """
CREATE VIEW user_plan_now AS
SELECT u.id AS user_id, p.id AS period_id, p.plan, p.source, p.starts_at, p.ends_at, p.ended_at, p.end_reason,
       p.reminder_soon_at, p.reminder_last_at,
       CASE WHEN p.id IS NOT NULL AND p.ended_at IS NULL THEN p.plan ELSE 'free' END AS subscription_type,
       CASE WHEN p.end_reason IS DISTINCT FROM 'ended_by_admin' THEN p.ends_at END AS subscription_expires_at,
       CASE WHEN p.ended_at IS NULL AND p.source = 'trial' THEN p.ends_at END AS trial_ends_at,
       EXISTS (SELECT 1 FROM plan_periods t WHERE t.user_id = u.id AND t.source = 'trial') AS has_claimed_free_trial
FROM users u
LEFT JOIN LATERAL (SELECT * FROM plan_periods x WHERE x.user_id = u.id
                   ORDER BY x.ended_at DESC NULLS FIRST, x.starts_at DESC, x.id DESC LIMIT 1) p ON true
"""


def upgrade() -> None:
    op.create_table(
        'plan_periods',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('plan', sa.Text(), nullable=False),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ends_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('end_reason', sa.Text(), nullable=True),
        sa.Column('granted_by', sa.Text(), nullable=True),
        sa.Column('ended_by', sa.Text(), nullable=True),
        sa.Column('upgrade_request_id', sa.Text(), nullable=True),
        sa.Column('payment_id', sa.Text(), nullable=True),
        sa.Column('reminder_soon_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reminder_last_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("plan IN ('plus','pro')", name=op.f('ck_plan_periods_plan')),
        sa.CheckConstraint("source IN ('trial','admin','request','migrated')", name=op.f('ck_plan_periods_source')),
        sa.CheckConstraint("end_reason IN ('expired','replaced','ended_by_admin')",
                           name=op.f('ck_plan_periods_end_reason')),
        sa.CheckConstraint("(ended_at IS NULL) = (end_reason IS NULL)", name=op.f('ck_plan_periods_ended_with_reason')),
        sa.CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name=op.f('ck_plan_periods_ends_after_start')),
        sa.CheckConstraint("ended_at IS NULL OR ended_at >= starts_at", name=op.f('ck_plan_periods_ended_after_start')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_plan_periods_user_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['upgrade_request_id'], ['upgrade_requests.id'],
                                name=op.f('fk_plan_periods_upgrade_request_id_upgrade_requests'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], name=op.f('fk_plan_periods_payment_id_payments'),
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_plan_periods')),
    )
    op.create_index('uq_plan_periods_open_user', 'plan_periods', ['user_id'], unique=True,
                    postgresql_where=sa.text('ended_at IS NULL'))
    op.create_index('uq_plan_periods_trial_user', 'plan_periods', ['user_id'], unique=True,
                    postgresql_where=sa.text("source = 'trial'"))
    op.create_index('ix_plan_periods_user_ended', 'plan_periods', ['user_id', sa.text('ended_at DESC')])
    op.create_index(op.f('ix_plan_periods_upgrade_request_id'), 'plan_periods', ['upgrade_request_id'])
    op.create_index(op.f('ix_plan_periods_payment_id'), 'plan_periods', ['payment_id'])
    op.execute(sa.text(VIEW))
    _backfill(op.get_bind())
    # The plan is the periods' now: the columns it was kept in (and their guards) go.
    op.drop_index('ix_users_premium', table_name='users')
    op.drop_constraint(op.f('ck_users_subscription_type'), 'users', type_='check')
    for name in ('subscription_type', 'subscription_expires_at', 'premium_ended_at', 'trial_ends_at',
                 'has_claimed_free_trial', 'trial_reminder_3d_at', 'trial_reminder_last_at', 'plan_reminder_3d_for',
                 'plan_reminder_last_for'):
        op.drop_column('users', name)


def _backfill(conn) -> None:
    # 1. A paid plan (plus / pro): one open period. A trial copies the trial reminder stamps; any other plan counts a
    # reminder as sent (stamped now) when it was sent for this very end date.
    paid = conn.execute(sa.text("""
        INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at, reminder_soon_at, reminder_last_at)
        SELECT gen_random_uuid()::text, id, subscription_type,
               CASE WHEN trial_ends_at IS NOT NULL THEN 'trial' ELSE 'migrated' END,
               LEAST(created_at, COALESCE(subscription_expires_at, created_at)), subscription_expires_at,
               CASE WHEN trial_ends_at IS NOT NULL THEN trial_reminder_3d_at
                    WHEN plan_reminder_3d_for = subscription_expires_at THEN now() END,
               CASE WHEN trial_ends_at IS NOT NULL THEN trial_reminder_last_at
                    WHEN plan_reminder_last_for = subscription_expires_at THEN now() END
        FROM users WHERE subscription_type IN ('plus', 'pro')
    """)).rowcount
    # 2. Free with an expiry kept (a lapsed plan the job already downgraded): one closed period. The old plan is
    # unknowable, so plus (ruling in the design).
    lapsed = conn.execute(sa.text("""
        INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at, ended_at, end_reason,
                                  reminder_soon_at, reminder_last_at)
        SELECT gen_random_uuid()::text, id, 'plus',
               CASE WHEN trial_ends_at IS NOT NULL THEN 'trial' ELSE 'migrated' END,
               LEAST(created_at, subscription_expires_at), subscription_expires_at, subscription_expires_at, 'expired',
               CASE WHEN trial_ends_at IS NOT NULL THEN trial_reminder_3d_at END,
               CASE WHEN trial_ends_at IS NOT NULL THEN trial_reminder_last_at END
        FROM users WHERE subscription_type = 'free' AND subscription_expires_at IS NOT NULL
    """)).rowcount
    # 3. Claimed the free trial but no trial row yet: a closed zero-length trial dated before everything else the
    # person has, so it is never the latest period ahead of a real one. Its end is left empty (not its start): a person
    # on Free with only this row must not get an end date they never had.
    claimed = conn.execute(sa.text("""
        INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ended_at, end_reason)
        SELECT gen_random_uuid()::text, u.id, 'plus', 'trial',
               LEAST(u.created_at, (SELECT min(p.starts_at) FROM plan_periods p WHERE p.user_id = u.id)),
               LEAST(u.created_at, (SELECT min(p.starts_at) FROM plan_periods p WHERE p.user_id = u.id)), 'expired'
        FROM users u
        WHERE u.has_claimed_free_trial
          AND NOT EXISTS (SELECT 1 FROM plan_periods t WHERE t.user_id = u.id AND t.source = 'trial')
    """)).rowcount
    print(f"plan_history: periods made: {paid} open (paid plans), {lapsed} closed (lapsed plans), "
          f"{claimed} closed zero-length trials")


def downgrade() -> None:
    # The nine columns come back, filled from the view (a plan period is the truth now). Values the periods cannot give
    # are left empty: a trial_ends_at for a person who is not on, or did not just finish, a trial; a plan reminder for a
    # date it was not sent for.
    for name in ('subscription_expires_at', 'premium_ended_at', 'trial_ends_at', 'trial_reminder_3d_at',
                 'trial_reminder_last_at', 'plan_reminder_3d_for', 'plan_reminder_last_for'):
        op.add_column('users', sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('subscription_type', sa.Text(), server_default='free', nullable=False))
    op.add_column('users', sa.Column('has_claimed_free_trial', sa.Boolean(), server_default=sa.text('false'),
                                     nullable=False))
    op.create_check_constraint(op.f('ck_users_subscription_type'), 'users', "subscription_type IN ('free','plus','pro')")
    op.create_index('ix_users_premium', 'users', ['subscription_type', 'subscription_expires_at'], unique=False)
    op.execute(sa.text("""
        UPDATE users u SET
            subscription_type = p.subscription_type,
            subscription_expires_at = p.subscription_expires_at,
            has_claimed_free_trial = p.has_claimed_free_trial,
            trial_ends_at = CASE WHEN p.source = 'trial' AND p.end_reason IS DISTINCT FROM 'replaced'
                                      AND p.end_reason IS DISTINCT FROM 'ended_by_admin' THEN p.ends_at END,
            premium_ended_at = CASE WHEN p.end_reason = 'expired' THEN p.ended_at END,
            trial_reminder_3d_at = CASE WHEN p.source = 'trial' THEN p.reminder_soon_at END,
            trial_reminder_last_at = CASE WHEN p.source = 'trial' THEN p.reminder_last_at END,
            plan_reminder_3d_for = CASE WHEN p.source <> 'trial' AND p.reminder_soon_at IS NOT NULL THEN p.ends_at END,
            plan_reminder_last_for = CASE WHEN p.source <> 'trial' AND p.reminder_last_at IS NOT NULL THEN p.ends_at END
        FROM user_plan_now p WHERE p.user_id = u.id
    """))
    op.execute(sa.text('DROP VIEW user_plan_now'))
    op.drop_table('plan_periods')
