"""User feedback (submitted from the app, managed in the admin panel)."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import and_, case, delete, func, insert, null, select, update

from sql.db import execute, fetch_all, fetch_one, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import admins, feedback, feedback_replies, users

_fr = feedback_replies.c


async def insert_feedback(doc: Dict[str, Any]) -> None:
    await execute(insert(feedback).values(**{("id" if k == "_id" else k): v for k, v in doc.items()}))


# Who wrote it, as their account reads now (a held account included).
_PERSON = (users.c.email.label("user_email"), users.c.name.label("user_name"))


def _list_select():
    """A feedback row with the person's email and name (user_email, user_name), its assignee's name (assignee_name; null
    when unassigned), how many replies it has had and when the newest went out."""
    reply_count = (select(func.count()).select_from(feedback_replies).where(_fr.feedback_id == feedback.c.id)
                   .scalar_subquery())
    last_reply_at = select(func.max(_fr.sent_at)).where(_fr.feedback_id == feedback.c.id).scalar_subquery()
    return (select(feedback, *_PERSON, admins.c.name.label("assignee_name"), reply_count.label("reply_count"),
                   last_reply_at.label("last_reply_at"))
            .select_from(feedback.join(users, users.c.id == feedback.c.user_id)
                         .outerjoin(admins, admins.c.id == feedback.c.assigned_to)))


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


async def stats(admin_id: Optional[str] = None) -> Dict[str, Any]:
    """Counts over all feedback. `mine`: the admin's own unresolved feedback; None when admin_id is None (a moderator)."""
    def count(value: str):
        return func.count(case((feedback.c.status == value, 1)))

    mine = (func.count(case((and_(feedback.c.assigned_to == admin_id, feedback.c.status != "resolved"), 1)))
            if admin_id is not None else null())
    row = await fetch_one(select(
        func.count().label("total"),
        count("pending").label("pending"),
        count("waiting").label("waiting"),
        count("reviewed").label("reviewed"),
        count("resolved").label("resolved"),
        mine.label("mine"),
        func.avg(feedback.c.rating).label("average_rating"),  # NULL ratings are ignored
    ))
    return row or {"total": 0, "pending": 0, "waiting": 0, "reviewed": 0, "resolved": 0, "mine": None,
                   "average_rating": None}


async def insert_reply(feedback_id: str, admin_id: str, admin_email: str, message: str, devices: int,
                       now: datetime) -> Dict[str, Any]:
    """Record a reply that went out (the row as stored)."""
    reply_id = str(uuid.uuid4())
    await execute(insert(feedback_replies).values(id=reply_id, feedback_id=feedback_id, admin_id=admin_id,
                                                  admin_email=admin_email, message=message, sent_at=now,
                                                  devices=devices))
    return {"id": reply_id, "feedback_id": feedback_id, "admin_id": admin_id, "admin_email": admin_email,
            "message": message, "sent_at": now, "devices": devices}


async def pending_counts() -> Dict[str, int]:
    """Feedback waiting for review: {"pending": all of it, "bugs": of those, the ones marked as bugs}."""
    row = await fetch_one(select(
        func.count().label("pending"),
        func.count(case((feedback.c.category == "bug", 1))).label("bugs"),
    ).where(feedback.c.status == "pending"))
    return {"pending": int((row or {}).get("pending") or 0), "bugs": int((row or {}).get("bugs") or 0)}


async def get_feedback(feedback_id: str) -> Optional[Dict[str, Any]]:
    """The feedback with the person's email and name, or None."""
    return row_to_doc(await fetch_one(select(feedback, *_PERSON).select_from(
        feedback.join(users, users.c.id == feedback.c.user_id)).where(feedback.c.id == feedback_id)))


async def set_status(feedback_id: str, status: str) -> int:
    """Row count of matched feedback (setting the same status again still counts)."""
    return await execute(update(feedback).where(feedback.c.id == feedback_id).values(status=status))


async def delete_feedback(feedback_id: str) -> int:
    return await execute(delete(feedback).where(feedback.c.id == feedback_id))
