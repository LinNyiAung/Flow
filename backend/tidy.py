"""The daily tidy of the running-the-app records (scheduled as tidy_records, 03:25 in the default zone): job runs
older than 14 days, alert events resolved over 90 days ago, and every server start but the newest 50 (spec ruling R27).
Nothing about a person is touched."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete

from sql import job_runs, server_starts
from sql.db import execute
from sql.tables import alert_events

KEEP_RUNS = timedelta(days=14)
KEEP_RESOLVED_ALERTS = timedelta(days=90)


async def tidy_records(now: Optional[datetime] = None) -> int:
    """Delete the old records; how many rows were deleted."""
    now = now or datetime.now(timezone.utc)
    deleted = await job_runs.prune(now - KEEP_RUNS)
    deleted += await execute(delete(alert_events).where(alert_events.c.resolved_at < now - KEEP_RESOLVED_ALERTS))
    deleted += await server_starts.prune_beyond(server_starts.KEEP)
    return deleted
