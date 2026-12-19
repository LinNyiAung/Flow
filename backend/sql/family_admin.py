"""Family books for the admin panel: read-only selects (families, their members, invites, and how many items members
deleted). Only ids, names, roles, statuses, dates and counts come out: never an entry's description or amount, a goal's
or budget's name, or the title, amount, currency or snapshot of a book_deletions row (the owner's privacy ruling).

Rows come back as plain dicts with `id`. A held owner (users.deleted_at set) still shows: the family keeps working on
their plan until removal (Round B ruling 5); the caller shows the held flag.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select

from sql import ai_usage as ai_usage_db
from sql import users as users_db
from sql.db import fetch_all, fetch_one, fetch_value
from sql.tables import (book_deletions as bd, books as bk, families as f, family_invites as fi,
                        family_members as fm, transactions as t, user_plan_now, users)

DELETION_KINDS = ("entry", "move", "goal", "budget")
_OWNER = fm.alias("own")  # the family's active owner member
_PLAN = user_plan_now.alias("own_plan")  # the owner's plan now


def _count_of(**where) -> Any:
    """A scalar subquery: the family's active members of `kind` (correlated to families)."""
    return (select(func.count()).select_from(fm)
            .where(fm.c.family_id == f.c.id, fm.c.kind == where["kind"], fm.c.status == "active")
            .scalar_subquery())


def _families_select():
    """One row per family with its book, owner (outer joined: none = the owner's account is gone), the owner's plan
    fields and the four counts, all in one statement."""
    entries = (select(func.count()).select_from(t).where(t.c.book_id == bk.c.id, t.c.move_id.is_(None))
               .scalar_subquery())
    last_entry = (select(func.max(t.c.created_at)).select_from(t).where(t.c.book_id == bk.c.id, t.c.move_id.is_(None))
                  .scalar_subquery())
    return (select(f.c.id, f.c.name, f.c.created_at, bk.c.id.label("book_id"),
                   users.c.id.label("owner_user_id"), users.c.name.label("owner_name"),
                   users.c.email.label("owner_email"), users.c.deleted_at.label("owner_deleted_at"),
                   _PLAN.c.subscription_type.label("owner_subscription_type"),
                   _PLAN.c.subscription_expires_at.label("owner_subscription_expires_at"),
                   _count_of(kind="account").label("members"),
                   _count_of(kind="placeholder").label("placeholders"),
                   entries.label("entries"), last_entry.label("last_entry_at"))
            .select_from(f.outerjoin(bk, bk.c.family_id == f.c.id)
                         .outerjoin(_OWNER, (_OWNER.c.family_id == f.c.id) & (_OWNER.c.role == "owner")
                                    & (_OWNER.c.status == "active"))
                         .outerjoin(users, users.c.id == _OWNER.c.user_id)
                         .outerjoin(_PLAN, _PLAN.c.user_id == users.c.id)))


async def list_page(plan: Optional[str], search: Optional[str], skip: int, limit: int,
                    now: datetime) -> List[Dict[str, Any]]:
    """A page of families, newest activity first. `plan`: the owner's effective plan (no active owner = free).
    `search`: part of the family's or the owner's name, never an e-mail."""
    stmt = _families_select()
    if plan in ("plus", "pro"):
        stmt = stmt.where(users_db.active_plan(plan, now))
    elif plan == "free":
        stmt = stmt.where(users_db.effectively_free(now))
    needle = (search or "").strip().lower()
    if needle:
        stmt = stmt.where((func.strpos(func.lower(f.c.name), needle) > 0)
                          | (func.strpos(func.lower(users.c.name), needle) > 0))
    last = stmt.selected_columns.last_entry_at
    stmt = stmt.order_by(last.desc().nulls_last(), f.c.created_at.desc(), f.c.id).offset(skip).limit(limit)
    return await fetch_all(stmt)


async def stats(now: datetime) -> Dict[str, Any]:
    """The totals of the page's stat cards. members = active account members; placeholders = active placeholders;
    read_only = families whose owner isn't on an effective Plus or Pro (or has no active owner); deleted_30d =
    book_deletions rows of the last 30 days, every family."""
    families = int(await fetch_value(select(func.count()).select_from(f)) or 0)
    members = int(await fetch_value(select(func.count()).select_from(fm).where(fm.c.kind == "account",
                                                                               fm.c.status == "active")) or 0)
    placeholders = int(await fetch_value(select(func.count()).select_from(fm).where(fm.c.kind == "placeholder",
                                                                                    fm.c.status == "active")) or 0)
    read_only = int(await fetch_value(
        select(func.count()).select_from(
            f.outerjoin(_OWNER, (_OWNER.c.family_id == f.c.id) & (_OWNER.c.role == "owner")
                        & (_OWNER.c.status == "active"))
            .outerjoin(users, users.c.id == _OWNER.c.user_id))
        .where(users_db.effectively_free(now))) or 0)
    deleted = int(await fetch_value(select(func.count()).select_from(bd)
                                    .where(bd.c.deleted_at > now - timedelta(days=30))) or 0)
    average = round((members + placeholders) / families, 1) if families else 0.0
    return {"families": families, "members": members, "placeholders": placeholders, "average_size": average,
            "read_only": read_only, "deleted_30d": deleted}


async def detail(family_id: str) -> Optional[Dict[str, Any]]:
    """The family's row as list_page gives it, plus `member_rows` (every member, active and former, oldest first); None
    when there is no such family."""
    row = await fetch_one(_families_select().where(f.c.id == family_id))
    if row is None:
        return None
    members = await fetch_all(select(fm.c.id, fm.c.display_name, fm.c.kind, fm.c.role, fm.c.status, fm.c.joined_at,
                                     fm.c.left_at, fm.c.user_id)
                              .where(fm.c.family_id == family_id).order_by(fm.c.joined_at, fm.c.id))
    return {**row, "member_rows": members}


async def deletion_counts(book_id: str, since: datetime) -> Dict[str, Any]:
    """How many items were deleted from the book since `since`: {"total", "by_type": {entry, move, goal, budget},
    "by_member": [{member_id, display_name, count}]} (most first). Counts only."""
    kinds = await fetch_all(select(bd.c.item_type, func.count().label("n")).where(
        bd.c.book_id == book_id, bd.c.deleted_at > since).group_by(bd.c.item_type))
    by_type = {k: 0 for k in DELETION_KINDS}
    by_type.update({r["item_type"]: int(r["n"]) for r in kinds})
    people = await fetch_all(
        select(bd.c.deleted_by_member_id.label("member_id"), fm.c.display_name, func.count().label("n"))
        .select_from(bd.join(fm, fm.c.id == bd.c.deleted_by_member_id))
        .where(bd.c.book_id == book_id, bd.c.deleted_at > since)
        .group_by(bd.c.deleted_by_member_id, fm.c.display_name)
        .order_by(func.count().desc(), fm.c.display_name, bd.c.deleted_by_member_id))
    return {"total": sum(by_type.values()), "by_type": by_type,
            "by_member": [{"member_id": r["member_id"], "display_name": r["display_name"], "count": int(r["n"])}
                          for r in people]}


async def invites(family_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """The family's newest invites with who invited and who the invite was for (display names)."""
    inviter, linked = fm.alias("inviter"), fm.alias("linked")
    stmt = (select(fi.c.id, fi.c.email, fi.c.status, fi.c.created_at, fi.c.expires_at,
                   inviter.c.display_name.label("invited_by"), linked.c.display_name.label("linked_to"))
            .select_from(fi.outerjoin(inviter, inviter.c.id == fi.c.invited_by_member_id)
                         .outerjoin(linked, linked.c.id == fi.c.link_member_id))
            .where(fi.c.family_id == family_id).order_by(fi.c.created_at.desc(), fi.c.id).limit(limit))
    return await fetch_all(stmt)


async def ai_cost_since(book_id: str, since: datetime) -> float:
    """The family book's own estimated AI spend (USD) since `since`."""
    return await ai_usage_db.book_cost_since(book_id, since)
