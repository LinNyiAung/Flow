"""Upgrade requests: users ask for Plus or Pro from the app, the owner handles them in the admin panel."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql import users as users_db
from sql.db import fetch_all, fetch_one, fetch_value, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import admins, upgrade_requests, user_plan_now, users

_ur = upgrade_requests.c
STATUSES = ("pending", "done", "dismissed")


async def upsert_pending(user_id: str, plan: str, note: Optional[str], now: datetime,
                         viber_number: Optional[str] = None, billing: Optional[str] = None,
                         quoted_price_mmk: Optional[int] = None) -> Dict[str, Any]:
    """The user's pending request: created, or (when one is pending already) its plan, note, Viber number, billing
    period, quoted price (the listed price shown for that plan and billing; None without billing) and date replaced.

    One conditional upsert on the partial unique index (one pending row per user), so two taps at once never
    make two rows. Returns the row.
    """
    stmt = pg_insert(upgrade_requests).values(id=str(uuid.uuid4()), user_id=user_id, plan=plan, note=note,
                                              viber_number=viber_number, billing=billing,
                                              quoted_price_mmk=quoted_price_mmk, status="pending", created_at=now)
    stmt = stmt.on_conflict_do_update(
        # The predicate must be a literal (not a bind parameter) for Postgres to match it to the partial index.
        index_elements=[_ur.user_id], index_where=text("status = 'pending'"),
        set_={"plan": stmt.excluded.plan, "note": stmt.excluded.note, "viber_number": stmt.excluded.viber_number,
              "billing": stmt.excluded.billing, "quoted_price_mmk": stmt.excluded.quoted_price_mmk,
              "created_at": stmt.excluded.created_at}
    ).returning(*upgrade_requests.c)
    return row_to_doc(await write_returning(stmt))


async def get_pending(user_id: str) -> Optional[Dict[str, Any]]:
    return row_to_doc(await fetch_one(
        select(upgrade_requests).where(_ur.user_id == user_id, _ur.status == "pending")))


async def get(request_id: str) -> Optional[Dict[str, Any]]:
    return row_to_doc(await fetch_one(select(upgrade_requests).where(_ur.id == request_id)))


def _list_select():
    """A request with the requesting user's name, email and plan fields (from user_plan_now) and its assignee's name
    (assignee_name; null when unassigned). A held account's requests are left out (they come back with a restore)."""
    return (select(upgrade_requests, users.c.name.label("user_name"), users.c.email.label("user_email"),
                   user_plan_now.c.subscription_type, user_plan_now.c.subscription_expires_at,
                   user_plan_now.c.trial_ends_at, admins.c.name.label("assignee_name"))
            .select_from(upgrade_requests.join(users, users.c.id == _ur.user_id)
                         .join(user_plan_now, user_plan_now.c.user_id == users.c.id)
                         .outerjoin(admins, admins.c.id == _ur.assigned_to))
            .where(users_db.not_deleted()))


async def list_with_users(status: str, skip: int, limit: int,
                          assigned_to: Optional[str] = None) -> List[Dict[str, Any]]:
    """Requests in `status` (only those assigned to `assigned_to` when given), newest first (pending: oldest first, the
    order to work through them), each as _list_select gives it."""
    order = _ur.created_at.asc() if status == "pending" else func.coalesce(_ur.handled_at, _ur.created_at).desc()
    stmt = _list_select().where(_ur.status == status)
    if assigned_to is not None:
        stmt = stmt.where(_ur.assigned_to == assigned_to)
    return rows_to_docs(await fetch_all(stmt.order_by(order, _ur.id).offset(skip).limit(limit)))


async def get_listed(request_id: str) -> Optional[Dict[str, Any]]:
    """One request as list_with_users gives it (None when gone or its account is held)."""
    return row_to_doc(await fetch_one(_list_select().where(_ur.id == request_id)))


async def count_pending() -> int:
    """Pending requests, a held account's left out (as list_with_users)."""
    stmt = (select(func.count()).select_from(upgrade_requests.join(users, users.c.id == _ur.user_id))
            .where(_ur.status == "pending", users_db.not_deleted()))
    return await fetch_value(stmt) or 0


async def count_pending_assigned(admin_id: str) -> int:
    """Pending requests assigned to the admin, a held account's left out (as count_pending)."""
    stmt = (select(func.count()).select_from(upgrade_requests.join(users, users.c.id == _ur.user_id))
            .where(_ur.status == "pending", _ur.assigned_to == admin_id, users_db.not_deleted()))
    return await fetch_value(stmt) or 0


async def set_assignee(request_id: str, admin_id: Optional[str], now: datetime
                       ) -> Tuple[Literal["changed", "same", "handled", "missing"], Optional[Dict[str, Any]]]:
    """Assign a pending request to `admin_id` (None: unassign). One conditional UPDATE (only a pending request, only
    when the assignee differs), then a read to tell the other outcomes apart: "same" (already so), "handled" (done or
    dismissed: it keeps its assignee) or "missing". Returns (outcome, the stored row)."""
    row = await write_returning(
        update(upgrade_requests)
        .where(_ur.id == request_id, _ur.status == "pending", _ur.assigned_to.is_distinct_from(admin_id))
        .values(assigned_to=admin_id, assigned_at=now if admin_id is not None else None)
        .returning(*upgrade_requests.c))
    if row is not None:
        return "changed", row_to_doc(row)
    current = await get(request_id)
    if current is None:
        return "missing", None
    return ("same" if current["status"] == "pending" else "handled"), current


async def oldest_pending() -> Optional[datetime]:
    """When the oldest pending request was made (the conditions of count_pending: a held account's left out), or None."""
    stmt = (select(func.min(_ur.created_at)).select_from(upgrade_requests.join(users, users.c.id == _ur.user_id))
            .where(_ur.status == "pending", users_db.not_deleted()))
    return await fetch_value(stmt)


async def mark(request_id: str, status: str, admin_id: str, now: datetime) -> Optional[Dict[str, Any]]:
    """pending -> done / dismissed; None when the request is not pending (any more)."""
    stmt = (update(upgrade_requests).where(_ur.id == request_id, _ur.status == "pending")
            .values(status=status, handled_at=now, handled_by=admin_id).returning(*upgrade_requests.c))
    return row_to_doc(await write_returning(stmt))


async def reopen(request_id: str) -> Optional[Dict[str, Any]]:
    """Back to pending (a grant whose plan change failed after the request was closed); clears who and when."""
    stmt = (update(upgrade_requests).where(_ur.id == request_id)
            .values(status="pending", handled_at=None, handled_by=None).returning(*upgrade_requests.c))
    return row_to_doc(await write_returning(stmt))


async def mark_user_done_if_covered(user_id: str, covered_plans: Sequence[str], admin_id: str,
                                    now: datetime) -> Optional[Dict[str, Any]]:
    """The user's pending request -> done, but only when it asks for one of `covered_plans` (the plans the user's new
    plan includes). One conditional UPDATE, so a request that changed to a higher plan in the meantime stays pending.
    Returns the row, or None when nothing changed."""
    stmt = (update(upgrade_requests)
            .where(_ur.user_id == user_id, _ur.status == "pending", _ur.plan.in_(list(covered_plans)))
            .values(status="done", handled_at=now, handled_by=admin_id).returning(*upgrade_requests.c))
    return row_to_doc(await write_returning(stmt))
