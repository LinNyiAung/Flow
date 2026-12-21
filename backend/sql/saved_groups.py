"""Saved groups (spec section 4): a name and its rules (saved_groups.py), never a list of people; and the counts and
the sample a group's conditions give. Every function joins an open transaction() when there is one.

A name taken ignoring case raises sqlalchemy.exc.IntegrityError (unique index on lower(name)); the routes answer it
with 409 group_exists."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import and_, delete as sa_delete, func, insert as sa_insert, select, update as sa_update
from sqlalchemy.sql import ColumnElement

from sql import users as users_db
from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.tables import admins, broadcasts, saved_groups as groups, users

_LOCK = "saved_groups"  # pg_advisory_xact_lock(hashtext(...)): held while a group is added, so the cap holds


def _with_author():
    return (select(groups, admins.c.name.label("created_by_name"))
            .select_from(groups.outerjoin(admins, admins.c.id == groups.c.created_by_id)))


async def list_groups() -> List[Dict[str, Any]]:
    """Every group with `created_by_name` (the author's name now; None when that admin is gone), by lower(name)."""
    return await fetch_all(_with_author().order_by(func.lower(groups.c.name), groups.c.id))


async def get(group_id: str) -> Optional[Dict[str, Any]]:
    return await fetch_one(_with_author().where(groups.c.id == group_id))


async def count_groups() -> int:
    return int(await fetch_value(select(func.count()).select_from(groups)) or 0)


async def insert(name: str, rules: List[Dict[str, Any]], admin: Dict[str, Any], *,
                 max_groups: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Add a group made by `admin` and return it as get() does; None when there are already `max_groups` (checked
    under a lock, so two adds at once can't pass the cap). IntegrityError when the name is taken."""
    async with transaction():
        await execute(select(func.pg_advisory_xact_lock(func.hashtext(_LOCK))))
        if max_groups is not None and await count_groups() >= max_groups:
            return None
        row = await write_returning(sa_insert(groups).values(
            id=str(uuid.uuid4()), name=name, rules=rules, created_by_id=admin.get("_id"),
            created_by_email=admin["email"]).returning(groups.c.id))
        return await get(row["id"])


async def update(group_id: str, name: str, rules: List[Dict[str, Any]], admin_email: str) -> Optional[Dict[str, Any]]:
    """Replace the name and rules; the group as get() has it, or None when it is gone. IntegrityError when the name
    is taken."""
    async with transaction():
        row = await write_returning(sa_update(groups).where(groups.c.id == group_id)
                                    .values(name=name, rules=rules, updated_at=func.now(), updated_by_email=admin_email)
                                    .returning(groups.c.id))
        return await get(row["id"]) if row else None


async def delete(group_id: str) -> bool:
    return await execute(sa_delete(groups).where(groups.c.id == group_id)) > 0


async def mark_used(group_id: str, now: datetime) -> None:
    """A broadcast with the group was scheduled or sent."""
    await execute(sa_update(groups).where(groups.c.id == group_id).values(last_used_at=now))


async def scheduled_broadcasts(group_id: str) -> int:
    """How many broadcasts with this group are still waiting to go (each keeps the rules it was scheduled with)."""
    return int(await fetch_value(select(func.count()).select_from(broadcasts)
                                 .where(broadcasts.c.status == "scheduled", broadcasts.c.group_id == group_id)) or 0)


async def count(conditions: Sequence[ColumnElement]) -> int:
    """How many people match (held accounts never do)."""
    return int(await users_db.count_users(*conditions) or 0)


async def counts(condition_sets: Sequence[Sequence[ColumnElement]]) -> List[int]:
    """count() of each set of conditions, all in ONE pass over the people (count(*) FILTER per set) instead of one scan
    per set; the same figures as count() for each."""
    if not condition_sets:
        return []
    columns = [(func.count().filter(and_(*conds)) if conds else func.count()).label(f"g{i}")
               for i, conds in enumerate(condition_sets)]
    row = await fetch_one(select(*columns).select_from(users).where(users_db.not_deleted()))
    return [int(row[f"g{i}"] or 0) for i in range(len(condition_sets))]


async def count_with_push(conditions: Sequence[ColumnElement]) -> int:
    """How many of them are not suspended and have a device for pushes."""
    return int(await users_db.count_users(users_db.not_suspended(), users_db.HAS_DEVICE, *conditions) or 0)


async def sample(conditions: Sequence[ColumnElement], limit: int = 20) -> List[Dict[str, Any]]:
    """The newest `limit` people who match: [{id, name, email}] (full emails: the caller masks them)."""
    stmt = (select(users.c.id, users.c.name, users.c.email).where(users_db.not_deleted(), *conditions)
            .order_by(users.c.created_at.desc(), users.c.id).limit(limit))
    return await fetch_all(stmt)
