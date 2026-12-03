"""Admin broadcasts: one row per broadcast, sent now or scheduled. Every function joins an open transaction()."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, insert as sa_insert, select, update

from sql.db import fetch_all, fetch_one, fetch_value, write_returning
from sql.tables import broadcasts


async def insert(row: Dict[str, Any]) -> Dict[str, Any]:
    """Insert one broadcast and return it. `id` is made when missing."""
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


async def list_done(skip: int, limit: int) -> List[Dict[str, Any]]:
    """Every broadcast that is not waiting to go, newest send_at first."""
    return await fetch_all(select(broadcasts).where(broadcasts.c.status != "scheduled").order_by(
        broadcasts.c.send_at.desc(), broadcasts.c.id.desc()).offset(skip).limit(limit))


async def count_done() -> int:
    return await fetch_value(select(func.count()).select_from(broadcasts).where(broadcasts.c.status != "scheduled"))
