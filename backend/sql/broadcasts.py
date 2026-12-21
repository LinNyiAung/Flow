"""Admin broadcasts: one row per broadcast, sent now or scheduled. Every function joins an open transaction()."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, insert as sa_insert, select, update

from sql.db import fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.tables import broadcasts


async def insert(row: Dict[str, Any]) -> Dict[str, Any]:
    """Insert one broadcast and return it. `id` is made when missing. A group broadcast (target 'group') carries
    `group_id`, `group_name` and `group_rules` (the group's copy, R10)."""
    values = {"id": str(uuid.uuid4()), **row}
    return await write_returning(sa_insert(broadcasts).values(**values).returning(broadcasts))


async def get(broadcast_id: str) -> Optional[Dict[str, Any]]:
    return await fetch_one(select(broadcasts).where(broadcasts.c.id == broadcast_id))


async def mark_sent(broadcast_id: str, counts: Dict[str, int], now: datetime) -> Optional[Dict[str, Any]]:
    """Sending finished: `sent`, with the four counts."""
    return await write_returning(update(broadcasts).where(broadcasts.c.id == broadcast_id).values(
        status="sent", sent_at=now, total_users=counts["total_users"], notifications_sent=counts["notifications_sent"],
        fcm_sent=counts["fcm_sent"], fcm_failed=counts["fcm_failed"]).returning(broadcasts))


async def mark_failed(broadcast_id: str, error: str, now: datetime) -> Optional[Dict[str, Any]]:
    """Sending did not happen or broke: `failed`, with a short reason."""
    return await write_returning(update(broadcasts).where(broadcasts.c.id == broadcast_id).values(
        status="failed", error=error, sent_at=now).returning(broadcasts))


async def cancel(broadcast_id: str, admin_email: str, now: datetime) -> Optional[Dict[str, Any]]:
    """Cancel a scheduled broadcast. None when it is not (or no longer) scheduled."""
    return await write_returning(update(broadcasts).where(
        broadcasts.c.id == broadcast_id, broadcasts.c.status == "scheduled").values(
        status="cancelled", cancelled_at=now, cancelled_by_email=admin_email).returning(broadcasts))


async def list_scheduled() -> List[Dict[str, Any]]:
    return await fetch_all(select(broadcasts).where(broadcasts.c.status == "scheduled").order_by(
        broadcasts.c.send_at, broadcasts.c.id))


async def scheduled_summary() -> Dict[str, Any]:
    """{"scheduled": how many are waiting to go, "next_at": the earliest send time (None when none)}."""
    row = await fetch_one(select(func.count().label("n"), func.min(broadcasts.c.send_at).label("next_at"))
                          .where(broadcasts.c.status == "scheduled"))
    return {"scheduled": int((row or {}).get("n") or 0), "next_at": (row or {}).get("next_at")}


async def list_done(skip: int, limit: int) -> List[Dict[str, Any]]:
    """Every broadcast that is not waiting to go, newest send_at first."""
    return await fetch_all(select(broadcasts).where(broadcasts.c.status != "scheduled").order_by(
        broadcasts.c.send_at.desc(), broadcasts.c.id.desc()).offset(skip).limit(limit))


async def count_done() -> int:
    return await fetch_value(select(func.count()).select_from(broadcasts).where(broadcasts.c.status != "scheduled"))


async def mark_missed(due_before: datetime, error: str, now: datetime) -> List[Dict[str, Any]]:
    """Scheduled rows with send_at before `due_before` are never sent: `missed`, with the reason. Returns them."""
    stmt = update(broadcasts).where(broadcasts.c.status == "scheduled", broadcasts.c.send_at < due_before).values(
        status="missed", error=error, sent_at=now).returning(broadcasts)
    async with transaction():
        return await fetch_all(stmt)


async def fail_stuck(started_before: datetime, error: str, now: datetime) -> List[Dict[str, Any]]:
    """`sending` rows started before `started_before` (a restart cut them off) become `failed`. Never re-sent."""
    stmt = update(broadcasts).where(broadcasts.c.status == "sending", broadcasts.c.started_at < started_before).values(
        status="failed", error=error, sent_at=now).returning(broadcasts)
    async with transaction():
        return await fetch_all(stmt)


async def claim_due(now: datetime) -> List[Dict[str, Any]]:
    """Move every due scheduled row to `sending` in one statement and return them, earliest send_at first.
    SKIP LOCKED: a run at the same moment claims other rows, never the same one."""
    due = (select(broadcasts.c.id).where(broadcasts.c.status == "scheduled", broadcasts.c.send_at <= now)
           .order_by(broadcasts.c.send_at).with_for_update(skip_locked=True))
    stmt = update(broadcasts).where(broadcasts.c.id.in_(due)).values(status="sending", started_at=now).returning(
        broadcasts)
    async with transaction():
        rows = await fetch_all(stmt)
    return sorted(rows, key=lambda r: (r["send_at"], r["id"]))


async def claim_one(broadcast_id: str, now: datetime) -> Optional[Dict[str, Any]]:
    """Move this one row to `sending` if it is still scheduled and due, and return it; None otherwise (cancelled -- an
    Undo that came first --, already claimed by the minute job or another timer, or not yet due). The held send's
    timer uses it: one conditional UPDATE, so the timer, claim_due and cancel can never all win."""
    return await write_returning(update(broadcasts).where(
        broadcasts.c.id == broadcast_id, broadcasts.c.status == "scheduled", broadcasts.c.send_at <= now).values(
        status="sending", started_at=now).returning(broadcasts))


async def count_by_status_since(statuses: Any, since: datetime) -> Dict[str, int]:
    """{status: how many} of the broadcasts in `statuses` whose send_at is at or after `since` (Server health)."""
    rows = await fetch_all(select(broadcasts.c.status, func.count().label("n"))
                           .where(broadcasts.c.status.in_(tuple(statuses)), broadcasts.c.send_at >= since)
                           .group_by(broadcasts.c.status))
    return {row["status"]: int(row["n"]) for row in rows}
