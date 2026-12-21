"""job_runs, alert_events, server_starts and admins.alert_email / summary_email (running the app)

`job_runs` records every run of a scheduled job (written by the scheduler's listener, job_events.py): when it started
and finished, its status, who asked for a manual run (an admin id, no foreign key), a short summary, the number of
problems it reported, a redacted error and a little JSON detail. Kept 14 days by the daily tidy job.
`alert_events` holds each problem an alert was sent about: at most one open row per (rule, key), except `once` rows
(one per (rule, key) for ever, closed when written); `closed_quietly` marks a row closed without a "Fixed" message.
`server_starts` notes each start of the server with its commit and database migration. `admins.alert_email` /
`summary_email` are a super admin's choice to get alerts and the daily summary by email (default off). An index on
`local_job_runs(done_at)` serves the Background jobs page's "Done in 24 h" count.

Upgrade: creates the three tables with their checks and indexes, adds the two admins columns and the local_job_runs
index.
Downgrade: drops the local_job_runs index, the two columns and the three tables.

Revision ID: f9b4c7d2e6a8
Revises: e8a3b6c1d5f7
Create Date: 2026-12-20 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'f9b4c7d2e6a8'
down_revision: Union[str, None] = 'e8a3b6c1d5f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'job_runs',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('job_id', sa.Text(), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('trigger', sa.Text(), server_default='schedule', nullable=False),
        sa.Column('triggered_by', sa.Text(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('problems', sa.Integer(), server_default='0', nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint("status IN ('running','ok','problem','failed','skipped','missed','interrupted')",
                           name=op.f('ck_job_runs_status')),
        sa.CheckConstraint("trigger IN ('schedule','manual')", name=op.f('ck_job_runs_trigger')),
        sa.CheckConstraint('char_length(summary) <= 200', name=op.f('ck_job_runs_summary_len')),
        sa.CheckConstraint('problems >= 0', name=op.f('ck_job_runs_problems_nonnegative')),
        sa.CheckConstraint('char_length(error) <= 500', name=op.f('ck_job_runs_error_len')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_job_runs')),
    )
    op.create_index('ix_job_runs_job_started', 'job_runs', ['job_id', sa.text('started_at DESC')])
    op.create_index('ix_job_runs_started', 'job_runs', ['started_at'])

    op.create_table(
        'alert_events',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('rule', sa.Text(), nullable=False),
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('label', sa.Text(), nullable=False),
        sa.Column('once', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('opened_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('value', sa.Numeric(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_quietly', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_alert_events')),
    )
    op.create_index('ux_alert_events_open', 'alert_events', ['rule', 'key'], unique=True,
                    postgresql_where=sa.text('resolved_at IS NULL AND NOT once'))
    op.create_index('ux_alert_events_once', 'alert_events', ['rule', 'key'], unique=True,
                    postgresql_where=sa.text('once'))
    op.create_index('ix_alert_events_opened', 'alert_events', ['opened_at'])

    op.create_table(
        'server_starts',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('commit', sa.Text(), nullable=True),
        sa.Column('migration', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_server_starts')),
    )
    op.create_index(op.f('ix_server_starts_started_at'), 'server_starts', ['started_at'])

    op.add_column('admins', sa.Column('alert_email', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('admins', sa.Column('summary_email', sa.Boolean(), server_default=sa.text('false'), nullable=False))

    op.create_index('ix_local_job_runs_done_at', 'local_job_runs', ['done_at'])


def downgrade() -> None:
    op.drop_index('ix_local_job_runs_done_at', table_name='local_job_runs')
    op.drop_column('admins', 'summary_email')
    op.drop_column('admins', 'alert_email')
    op.drop_index(op.f('ix_server_starts_started_at'), table_name='server_starts')
    op.drop_table('server_starts')
    op.drop_index('ix_alert_events_opened', table_name='alert_events')
    op.drop_index('ux_alert_events_once', table_name='alert_events', postgresql_where=sa.text('once'))
    op.drop_index('ux_alert_events_open', table_name='alert_events',
                  postgresql_where=sa.text('resolved_at IS NULL AND NOT once'))
    op.drop_table('alert_events')
    op.drop_index('ix_job_runs_started', table_name='job_runs')
    op.drop_index('ix_job_runs_job_started', table_name='job_runs')
    op.drop_table('job_runs')
