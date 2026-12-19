"""Admin tags (labels on people) and which person has which. Every function joins an open transaction() when there is
one."""
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import and_, delete as sa_delete, func, insert as sa_insert, select, update as sa_update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.tables import admin_tags as tags, user_tags, users


def _public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "name": row["name"], "tone": row["tone"]}


async def list_with_counts() -> List[Dict[str, Any]]:
    """Every tag with `count` (people who have it, a held account not counted: the Users list hides it), by
    lower(name)."""
    n = func.count(users.c.id)
    stmt = (select(tags, n.label("count"))
            .select_from(tags.outerjoin(user_tags, user_tags.c.tag_id == tags.c.id)
                         .outerjoin(users, and_(users.c.id == user_tags.c.user_id, users.c.deleted_at.is_(None))))
            .group_by(tags.c.id).order_by(func.lower(tags.c.name), tags.c.id))
    return await fetch_all(stmt)


async def get(tag_id: str) -> Optional[Dict[str, Any]]:
    return await fetch_one(select(tags).where(tags.c.id == tag_id))


async def get_many(ids: Iterable[str]) -> List[Dict[str, Any]]:
    ids = list(ids)
    if not ids:
        return []
    return await fetch_all(select(tags).where(tags.c.id.in_(ids)).order_by(func.lower(tags.c.name), tags.c.id))


async def create(name: str, tone: str) -> Dict[str, Any]:
    """Raises sqlalchemy.exc.IntegrityError when the name is taken (case-insensitively)."""
    return await write_returning(sa_insert(tags).values(id=str(uuid.uuid4()), name=name, tone=tone).returning(tags))


async def update(tag_id: str, name: Optional[str] = None, tone: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Rename and/or recolour; None when the tag is missing. IntegrityError on a taken name."""
    values = {k: v for k, v in (("name", name), ("tone", tone)) if v is not None}
    if not values:
        return await get(tag_id)
    return await write_returning(sa_update(tags).where(tags.c.id == tag_id).values(**values).returning(tags))


async def delete(tag_id: str) -> Optional[int]:
    """Delete the tag; the number of people it was on, or None when it is missing."""
    async with transaction():
        if await get(tag_id) is None:
            return None
        n = await fetch_value(select(func.count()).select_from(user_tags).where(user_tags.c.tag_id == tag_id))
        await execute(sa_delete(tags).where(tags.c.id == tag_id))
        return int(n or 0)


async def tags_for_users(user_ids: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
    """{user_id: [{id, name, tone}, ...]} by lower(name); people with no tag are absent."""
    user_ids = list(user_ids)
    if not user_ids:
        return {}
    stmt = (select(user_tags.c.user_id, tags.c.id, tags.c.name, tags.c.tone)
            .select_from(user_tags.join(tags, tags.c.id == user_tags.c.tag_id))
            .where(user_tags.c.user_id.in_(user_ids)).order_by(func.lower(tags.c.name), tags.c.id))
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in await fetch_all(stmt):
        out.setdefault(r["user_id"], []).append(_public(r))
    return out


async def set_for_user(user_id: str, tag_ids: Iterable[str], admin_id: Optional[str]) -> Tuple[List[str], List[str]]:
    """Make the person's tags exactly `tag_ids` (which must exist); returns (added ids, removed ids)."""
    want = set(tag_ids)
    async with transaction():
        have = {r["tag_id"] for r in await fetch_all(select(user_tags.c.tag_id).where(user_tags.c.user_id == user_id))}
        added, removed = sorted(want - have), sorted(have - want)
        if added:
            await execute(sa_insert(user_tags).values([{"user_id": user_id, "tag_id": t, "added_by_admin_id": admin_id}
                                                       for t in added]))
        if removed:
            await execute(sa_delete(user_tags).where(user_tags.c.user_id == user_id,
                                                      user_tags.c.tag_id.in_(removed)))
    return added, removed


async def add(user_id: str, tag_id: str, admin_id: Optional[str]) -> bool:
    """Put the tag on the person; False when they already had it."""
    stmt = (pg_insert(user_tags).values(user_id=user_id, tag_id=tag_id, added_by_admin_id=admin_id)
            .on_conflict_do_nothing().returning(user_tags.c.user_id))
    return await write_returning(stmt) is not None


async def remove(user_id: str, tag_id: str) -> bool:
    """Take the tag off the person; False when they didn't have it."""
    stmt = sa_delete(user_tags).where(user_tags.c.user_id == user_id, user_tags.c.tag_id == tag_id).returning(
        user_tags.c.user_id)
    return await write_returning(stmt) is not None
