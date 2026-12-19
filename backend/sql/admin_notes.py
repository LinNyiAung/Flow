"""Private admin notes on a person. Every function joins an open transaction() when there is one."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import delete as sa_delete, insert as sa_insert, select, update

from sql.db import fetch_all, fetch_one, write_returning
from sql.tables import admin_user_notes as notes, admins


async def list_for(user_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    """The person's notes, newest first, each with the author's current name (null when the admin is gone)."""
    stmt = (select(notes, admins.c.name.label("admin_name"))
            .select_from(notes.outerjoin(admins, admins.c.id == notes.c.admin_id))
            .where(notes.c.user_id == user_id)
            .order_by(notes.c.created_at.desc(), notes.c.id.desc()).limit(limit))
    return await fetch_all(stmt)


async def insert(note: Dict[str, Any]) -> Dict[str, Any]:
    """Insert one note and return it with `admin_name`. `id` is made when missing."""
    values = {"id": str(uuid.uuid4()), **note}
    row = await write_returning(sa_insert(notes).values(**values).returning(notes))
    return await get(row["id"])


async def get(note_id: str) -> Optional[Dict[str, Any]]:
    stmt = (select(notes, admins.c.name.label("admin_name"))
            .select_from(notes.outerjoin(admins, admins.c.id == notes.c.admin_id))
            .where(notes.c.id == note_id))
    return await fetch_one(stmt)


async def update_body(note_id: str, body: str, now: datetime) -> Optional[Dict[str, Any]]:
    row = await write_returning(update(notes).where(notes.c.id == note_id).values(
        body=body, edited_at=now).returning(notes.c.id))
    return await get(note_id) if row else None


async def delete(note_id: str) -> bool:
    row = await write_returning(sa_delete(notes).where(notes.c.id == note_id).returning(notes.c.id))
    return row is not None
