"""The keys of saves (saved_requests): one row per save an app sent with a key of its own. Used by save_once.

A row is always read with the person it belongs to. Every helper joins the caller's transaction() when inside one.
"""
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from sql.db import execute, fetch_one
from sql.tables import saved_requests as sr


async def get_saved(user_id: str, key: str) -> Optional[Dict[str, Any]]:
    """{"request_hash", "result"} of the save this person sent with `key`, or None."""
    return await fetch_one(select(sr.c.request_hash, sr.c.result).where(sr.c.user_id == user_id, sr.c.key == key))


async def claim(user_id: str, key: str, request_hash: str, result: Dict[str, Any]) -> bool:
    """Take the key for the save being written; False when the person has it already. While another transaction holds
    the same key uncommitted this waits for that one's end."""
    return await execute(insert(sr).values(user_id=user_id, key=key, request_hash=request_hash, result=result)
                         .on_conflict_do_nothing()) == 1


async def prune(before: datetime) -> int:
    """Delete the keys taken before `before`; how many."""
    return await execute(delete(sr).where(sr.c.created_at < before))
