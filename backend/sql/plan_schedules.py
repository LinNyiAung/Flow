"""Scheduled plan changes (plan_schedules; spec section 7). Every function joins an open transaction() when there is
one. A status change is one conditional UPDATE (claim), so the minute job, Run now, Cancel and End now never act on a
row twice."""
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func, insert as sa_insert, or_, select, update

from sql.db import execute, fetch_all, fetch_one, write_returning
from sql.tables import admins, plan_schedules as ps

ON = ("scheduled", "running")
KEEP_FINISHED = timedelta(days=90)


def _with_name():
    return select(ps, admins.c.name.label("created_by_name")).select_from(
        ps.outerjoin(admins, admins.c.id == ps.c.created_by_id))


async def insert(name: str, items: List[Dict[str, Any]], starts_at: datetime, ends_at: Optional[datetime],
                 has_price: bool, created_by_id: Optional[str], created_by_email: str) -> Dict[str, Any]:
    """Add a `scheduled` row and return it as get() does."""
    row = await write_returning(sa_insert(ps).values(
        id=str(uuid.uuid4()), name=name, items=items, starts_at=starts_at, ends_at=ends_at, has_price=has_price,
        status="scheduled", created_by_id=created_by_id, created_by_email=created_by_email).returning(ps.c.id))
    return await get(row["id"])


async def get(schedule_id: str) -> Optional[Dict[str, Any]]:
    """The schedule with created_by_name (None when that admin is gone)."""
    return await fetch_one(_with_name().where(ps.c.id == schedule_id))


async def list_recent(now: datetime) -> List[Dict[str, Any]]:
    """Scheduled and running schedules, plus those that finished (or were cancelled) in the last 90 days; the ones
    still on first, then newest first."""
    since = now - KEEP_FINISHED
    finished = func.coalesce(ps.c.finished_at, ps.c.cancelled_at, ps.c.created_at)
    return await fetch_all(_with_name().where(or_(ps.c.status.in_(ON), finished >= since))
                           .order_by(ps.c.status.in_(ON).desc(), ps.c.starts_at.desc(), ps.c.id))


async def active() -> List[Dict[str, Any]]:
    """The schedules that are scheduled or running."""
    return await fetch_all(select(ps).where(ps.c.status.in_(ON)))


async def claim(schedule_id: str, from_status: str, to_status: str, **values: Any) -> Optional[Dict[str, Any]]:
    """Move the row from `from_status` to `to_status` (setting `values` too) and return it; None when it is not in
    `from_status` (another run, a Cancel or an End now came first)."""
    return await write_returning(update(ps).where(ps.c.id == schedule_id, ps.c.status == from_status)
                                 .values(status=to_status, **values).returning(ps))


async def set_values(schedule_id: str, **values: Any) -> None:
    """Set columns of a row this transaction has claimed (before, the change ids)."""
    await execute(update(ps).where(ps.c.id == schedule_id).values(**values))


async def due_starts(now: datetime) -> List[Dict[str, Any]]:
    """Scheduled rows whose start has come and whose end (if any) hasn't (R24: a late start still applies)."""
    return await fetch_all(select(ps).where(ps.c.status == "scheduled", ps.c.starts_at <= now,
                                            or_(ps.c.ends_at.is_(None), ps.c.ends_at > now))
                           .order_by(ps.c.starts_at, ps.c.id))


async def due_ends(now: datetime) -> List[Dict[str, Any]]:
    """Running rows whose end has come."""
    return await fetch_all(select(ps).where(ps.c.status == "running", ps.c.ends_at <= now)
                           .order_by(ps.c.ends_at, ps.c.id))


async def missed(now: datetime) -> List[Dict[str, Any]]:
    """Scheduled rows whose end has passed before they started (R24)."""
    return await fetch_all(select(ps).where(ps.c.status == "scheduled", ps.c.ends_at.is_not(None),
                                            ps.c.ends_at <= now).order_by(ps.c.ends_at, ps.c.id))
