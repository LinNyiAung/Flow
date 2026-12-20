"""User feedback (submitted from the app, managed in the admin panel)."""
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import case, delete, func, insert, select, update

from sql.db import execute, fetch_all, fetch_one, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import admins, feedback, feedback_replies

_fr = feedback_replies.c


async def insert_feedback(doc: Dict[str, Any]) -> None:
    await execute(insert(feedback).values(**{("id" if k == "_id" else k): v for k, v in doc.items()}))


def _list_select():
    """A feedback row with its assignee's name (assignee_name; null when unassigned), how many replies it has had and
    when the newest went out."""
    reply_count = (select(func.count()).select_from(feedback_replies).where(_fr.feedback_id == feedback.c.id)
                   .scalar_subquery())
    last_reply_at = select(func.max(_fr.sent_at)).where(_fr.feedback_id == feedback.c.id).scalar_subquery()
    return (select(feedback, admins.c.name.label("assignee_name"), reply_count.label("reply_count"),
                   last_reply_at.label("last_reply_at"))
            .select_from(feedback.outerjoin(admins, admins.c.id == feedback.c.assigned_to)))


async def list_feedback(category: Optional[str], status: Optional[str], skip: int, limit: int,
                        assigned: Optional[str] = None) -> List[Dict[str, Any]]:
    """Newest first. assigned: "none" (unassigned only) or an admin id (assigned to them only)."""
    stmt = _list_select()
    if category:
        stmt = stmt.where(feedback.c.category == category)
    if status:
        stmt = stmt.where(feedback.c.status == status)
    if assigned == "none":
        stmt = stmt.where(feedback.c.assigned_to.is_(None))
    elif assigned is not None:
        stmt = stmt.where(feedback.c.assigned_to == assigned)
    stmt = stmt.order_by(feedback.c.created_at.desc(), feedback.c.id).offset(skip).limit(limit)
    return rows_to_docs(await fetch_all(stmt))


async def get_listed(feedback_id: str) -> Optional[Dict[str, Any]]:
    """One feedback as list_feedback gives it, or None."""
    return row_to_doc(await fetch_one(_list_select().where(feedback.c.id == feedback_id)))


async def set_assignee(feedback_id: str, admin_id: Optional[str], now: datetime
                       ) -> Tuple[Literal["changed", "same", "missing"], Optional[Dict[str, Any]]]:
    """Assign a feedback to `admin_id` (None: unassign), any status. One conditional UPDATE (only when the assignee
    differs), then a read to tell "same" from "missing". Returns (outcome, the row as list_feedback gives it)."""
    changed = await write_returning(
        update(feedback).where(feedback.c.id == feedback_id, feedback.c.assigned_to.is_distinct_from(admin_id))
        .values(assigned_to=admin_id, assigned_at=now if admin_id is not None else None).returning(feedback.c.id))
    row = await get_listed(feedback_id)
    if row is None:
        return "missing", None
    return ("changed" if changed is not None else "same"), row


async def stats() -> Dict[str, Any]:
    def count(value: str):
        return func.count(case((feedback.c.status == value, 1)))

    row = await fetch_one(select(
        func.count().label("total"),
        count("pending").label("pending"),
        count("reviewed").label("reviewed"),
        count("resolved").label("resolved"),
        func.avg(feedback.c.rating).label("average_rating"),  # NULL ratings are ignored
    ))
    return row or {"total": 0, "pending": 0, "reviewed": 0, "resolved": 0, "average_rating": None}


async def pending_counts() -> Dict[str, int]:
    """Feedback waiting for review: {"pending": all of it, "bugs": of those, the ones marked as bugs}."""
    row = await fetch_one(select(
        func.count().label("pending"),
        func.count(case((feedback.c.category == "bug", 1))).label("bugs"),
    ).where(feedback.c.status == "pending"))
    return {"pending": int((row or {}).get("pending") or 0), "bugs": int((row or {}).get("bugs") or 0)}


async def get_feedback(feedback_id: str) -> Optional[Dict[str, Any]]:
    rows = rows_to_docs(await fetch_all(select(feedback).where(feedback.c.id == feedback_id)))
    return rows[0] if rows else None


async def set_status(feedback_id: str, status: str) -> int:
    """Row count of matched feedback (setting the same status again still counts)."""
    return await execute(update(feedback).where(feedback.c.id == feedback_id).values(status=status))


async def delete_feedback(feedback_id: str) -> int:
    return await execute(delete(feedback).where(feedback.c.id == feedback_id))
