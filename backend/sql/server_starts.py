"""Each start of the server process (server_starts): when, the checkout's commit and the database's migration.
Written once per start (server_info.record_start); the newest 50 are kept (tidy.tidy_records)."""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, insert, select, text

from sql.db import execute, fetch_all, fetch_value
from sql.tables import server_starts as ss

KEEP = 50


async def insert_start(start_id: str, started_at: datetime, commit: Optional[str], migration: Optional[str]) -> None:
    await execute(insert(ss).values(id=start_id, started_at=started_at, commit=commit, migration=migration))


async def current_migration() -> Optional[str]:
    """The database's Alembic revision (alembic_version), or None when it has none."""
    return await fetch_value(text("SELECT version_num FROM alembic_version LIMIT 1"))


async def prune_beyond(keep: int = KEEP) -> int:
    """Delete every start but the newest `keep`; how many."""
    newest = select(ss.c.id).order_by(ss.c.started_at.desc(), ss.c.id.desc()).limit(keep)
    return await execute(delete(ss).where(ss.c.id.not_in(newest)))


async def recent(limit: int = 10) -> List[Dict[str, Any]]:
    """The newest `limit` starts, newest first: {id, started_at, commit, migration}."""
    return await fetch_all(select(ss).order_by(ss.c.started_at.desc(), ss.c.id.desc()).limit(limit))
