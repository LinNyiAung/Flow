"""The change history of Plans, App control and announcements (settings_changes; spec section 6). Every function joins
an open transaction() when there is one; lock() must run inside one."""
import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import func, insert as sa_insert, select

from sql.db import execute, fetch_all, fetch_one, fetch_value, write_returning
from sql.tables import admins, plan_schedules, settings_changes as sc

AREAS = ("plans", "app_control", "announcements")
MAX_SUMMARY = 2000


async def lock(area: str) -> None:
    """Hold the area's advisory lock until the transaction ends (ruling 30): saves of one area run one after another."""
    await execute(select(func.pg_advisory_xact_lock(func.hashtext(f"settings_changes:{area}"))))


def _with_name():
    return (select(sc, admins.c.name.label("admin_name"))
            .select_from(sc.outerjoin(admins, admins.c.id == sc.c.admin_id)))


def _newest_first(stmt):
    return stmt.order_by(sc.c.created_at.desc(), sc.c.id.desc())


async def head(area: str) -> Optional[Dict[str, Any]]:
    """The area's newest change {id, admin_id, admin_email, admin_name, created_at}, or None."""
    return await fetch_one(_newest_first(
        select(sc.c.id, sc.c.admin_id, sc.c.admin_email, admins.c.name.label("admin_name"), sc.c.created_at)
        .select_from(sc.outerjoin(admins, admins.c.id == sc.c.admin_id)).where(sc.c.area == area)).limit(1))


async def insert(area: str, kind: str, items: List[Dict[str, Any]], summary: str, admin_id: Optional[str],
                 admin_email: str, undoes_id: Optional[str] = None, schedule_id: Optional[str] = None) -> Dict[str, Any]:
    """Add a change row and return it as get() does. created_at is the clock time of the insert (not the transaction's
    start), so rows written one after another under the area's lock are in that order."""
    if len(summary) > MAX_SUMMARY:
        summary = summary[:MAX_SUMMARY - 3] + "..."
    row = await write_returning(sa_insert(sc).values(
        id=str(uuid.uuid4()), area=area, kind=kind, items=items, summary=summary, admin_id=admin_id,
        admin_email=admin_email, created_at=func.clock_timestamp(), undoes_id=undoes_id,
        schedule_id=schedule_id).returning(sc.c.id))
    return await get(row["id"])


async def get(change_id: str) -> Optional[Dict[str, Any]]:
    """The change with `admin_name` (the admin's name now; None when that admin is gone)."""
    return await fetch_one(_with_name().where(sc.c.id == change_id))


async def list_changes(areas: Sequence[str], skip: int, limit: int) -> Tuple[List[Dict[str, Any]], int]:
    """(a page of the areas' changes, newest first, each with admin_name and undone_by {id, admin_name (None when that
    admin is gone), admin_email, created_at} -- the newest change that undid it -- or None; how many in all)."""
    rows = await fetch_all(_newest_first(_with_name().where(sc.c.area.in_(list(areas)))).offset(skip).limit(limit))
    total = int(await fetch_value(select(func.count()).select_from(sc).where(sc.c.area.in_(list(areas)))) or 0)
    ids = [r["id"] for r in rows]
    undone: Dict[str, Dict[str, Any]] = {}
    if ids:
        undos = await fetch_all(_newest_first(
            select(sc.c.id, sc.c.undoes_id, sc.c.created_at, sc.c.admin_email, admins.c.name.label("admin_name"))
            .select_from(sc.outerjoin(admins, admins.c.id == sc.c.admin_id)).where(sc.c.undoes_id.in_(ids))))
        for u in undos:
            undone.setdefault(u["undoes_id"], {"id": u["id"], "admin_name": u["admin_name"],
                                               "admin_email": u["admin_email"], "created_at": u["created_at"]})
    for r in rows:
        r["undone_by"] = undone.get(r["id"])
    return rows, total


async def later_touching(area: str, after_created_at: datetime, keys: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """For each key, the newest change of the area made after `after_created_at` that touched it: {key:
    {changed_by_name (None when that admin is gone), changed_by_email, changed_at}}; a key no later row touched is left
    out (ruling 32)."""
    wanted = set(keys)
    out: Dict[str, Dict[str, Any]] = {}
    rows = await fetch_all(_newest_first(_with_name().where(sc.c.area == area, sc.c.created_at > after_created_at)))
    for row in rows:
        for it in row["items"] or []:
            key = it.get("key")
            if key in wanted and key not in out:
                out[key] = {"changed_by_name": row["admin_name"], "changed_by_email": row["admin_email"],
                            "changed_at": row["created_at"]}
        if len(out) == len(wanted):
            break
    return out


async def history_start(areas: Sequence[str]) -> Optional[datetime]:
    """When the areas' first change was made (None: none yet)."""
    return await fetch_value(select(func.min(sc.c.created_at)).where(sc.c.area.in_(list(areas))))


async def is_undone(change_id: str) -> bool:
    """Whether a later change was made as the undo of this one (its undoes_id points here)."""
    return await fetch_value(select(sc.c.id).where(sc.c.undoes_id == change_id).limit(1)) is not None


async def schedule_status(schedule_id: str) -> Optional[str]:
    """The status of a plan schedule (a schedule_start change's), or None when it is gone."""
    return await fetch_value(select(plan_schedules.c.status).where(plan_schedules.c.id == schedule_id))
