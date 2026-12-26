"""The daily tidy (scheduled as tidy_records, 03:25 in the default zone). It deletes, for good:
- the running-the-app records: job runs older than 14 days, alert events resolved over 90 days ago, and every server
  start but the newest 50 (spec ruling R27);
- people's in-app notifications older than 183 days, read or not, except the ones a job still looks up so as not to send
  the same message twice (sql.notifications.KEPT_WHILE_SUBJECT_EXISTS);
- moves of money whose entries are all gone (a deleted person's or family's): they hold no amount and no name;
- the keys of saves older than 7 days (save_once): a save sent again later than that is a new one;
- failed admin sign-ins older than 365 days. Every other row of the admin activity log is the audit trail and stays.
Nothing else about a person is touched."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete

from sql import job_runs, notifications, saved_requests, server_starts, transactions
from sql.db import execute
from sql.tables import admin_action_logs, alert_events

KEEP_RUNS = timedelta(days=14)
KEEP_RESOLVED_ALERTS = timedelta(days=90)
KEEP_NOTIFICATIONS = timedelta(days=183)
KEEP_SAVED_REQUESTS = timedelta(days=7)
KEEP_FAILED_SIGN_INS = timedelta(days=365)


async def tidy_records(now: Optional[datetime] = None) -> int:
    """Delete the old records; how many rows were deleted."""
    now = now or datetime.now(timezone.utc)
    deleted = await job_runs.prune(now - KEEP_RUNS)
    deleted += await execute(delete(alert_events).where(alert_events.c.resolved_at < now - KEEP_RESOLVED_ALERTS))
    deleted += await server_starts.prune_beyond(server_starts.KEEP)
    deleted += await notifications.prune(now - KEEP_NOTIFICATIONS)
    deleted += await transactions.prune_empty_moves()
    deleted += await saved_requests.prune(now - KEEP_SAVED_REQUESTS)
    deleted += await execute(delete(admin_action_logs).where(
        admin_action_logs.c.action == "admin_login_failed",
        admin_action_logs.c.timestamp < now - KEEP_FAILED_SIGN_INS))
    return deleted
