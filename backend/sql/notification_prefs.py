"""Per-user notification preferences (one row per user; preferences is a JSON map of type -> bool)."""
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, cast, delete, func, literal_column, select
from sqlalchemy.dialects.postgresql import JSONB, insert

from sql.db import execute, fetch_all, fetch_one, write_returning
from sql.tables import notification_preferences as np, users


async def get(user_id: str) -> Optional[Dict[str, Any]]:
    return await fetch_one(select(np).where(np.c.user_id == user_id))


async def audience_wants(notification_type: str, conditions: Sequence[Any]) -> List[Tuple[str, bool]]:
    """[(user id, whether the person wants this type of notice)] for the people matching `conditions` (never a held
    account), oldest first, in ONE query: users LEFT JOIN preferences. Same answer as should_send_notification per
    person: no preferences row (or an empty map) or no entry for the type = wants it; an entry of false = does not."""
    stored = np.c.preferences
    declined = and_(stored.isnot(None), func.jsonb_exists(stored, notification_type),
                    stored.op("->")(notification_type) == literal_column("'false'::jsonb"))
    wants = ~declined
    stmt = (select(users.c.id, wants.label("wants"))
            .select_from(users.outerjoin(np, np.c.user_id == users.c.id))
            .where(users.c.deleted_at.is_(None), *conditions)
            .order_by(users.c.created_at))
    return [(r["id"], bool(r["wants"])) for r in await fetch_all(stmt)]


async def get_with_suspension(user_id: str) -> Tuple[Optional[Dict[str, Any]], bool]:
    """(the user's preferences row or None, whether the person must get no notice: suspended, or held after an admin's
    delete), in one read. An unknown user: (None, False)."""
    row = await fetch_one(select(np, users.c.suspended_at, users.c.deleted_at)
                          .select_from(users.outerjoin(np, np.c.user_id == users.c.id)).where(users.c.id == user_id))
    if row is None:
        return None, False
    blocked = row["suspended_at"] is not None or row["deleted_at"] is not None
    return (row if row["preferences"] is not None else None), blocked


async def get_or_create(user_id: str, defaults: Dict[str, bool], now: datetime) -> Dict[str, Any]:
    """The user's row, creating it with the defaults first if missing (race-free)."""
    await execute(insert(np).values(user_id=user_id, preferences=defaults, created_at=now, updated_at=now)
                  .on_conflict_do_nothing(index_elements=[np.c.user_id]))
    return await get(user_id)


async def merge(user_id: str, defaults: Dict[str, bool], changes: Dict[str, bool], now: datetime) -> Dict[str, Any]:
    """Apply `changes` atomically on top of the stored map (or of the defaults if no row yet)."""
    stmt = (insert(np).values(user_id=user_id, preferences={**defaults, **changes}, created_at=now, updated_at=now)
            .on_conflict_do_update(index_elements=[np.c.user_id],
                                   set_={"preferences": np.c.preferences.op("||")(cast(changes, JSONB)),
                                         "updated_at": now})
            .returning(*np.c))
    return await write_returning(stmt)


async def reset(user_id: str, defaults: Dict[str, bool], now: datetime) -> None:
    await execute(insert(np).values(user_id=user_id, preferences=defaults, created_at=now, updated_at=now)
                  .on_conflict_do_update(index_elements=[np.c.user_id],
                                         set_={"preferences": defaults, "updated_at": now}))


async def delete_for_user(user_id: str) -> None:
    await execute(delete(np).where(np.c.user_id == user_id))
