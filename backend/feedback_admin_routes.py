"""Admin API for feedback beyond the list, stats, status and delete (which stay in admin_routes): who is on a feedback
(assignment). See docs/superpowers/specs/2026-12-21-admin-step2-round-e-design.md (section 1).

Every assignment change is logged as feedback_assigned ("to <name>" / "unassigned"); assigning the same admin again
changes and logs nothing.
"""
import logging
from datetime import datetime, UTC
from typing import Annotated, Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.exc import IntegrityError

from admin_models import AdminFeedbackListResponse
from admin_utils import email_for, log_admin_action, require_admin_or_super
from assign_routes import AssigneeBody, assign_log_text, assignee_for, assignee_out, not_assignable
from notification_service import translate
from plans.access import user_language
from sql import feedback as feedback_db
from sql import users as users_db
from sql.db import transaction

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/feedback", tags=["admin"])

FeedbackStatus = Literal["pending", "waiting", "reviewed", "resolved"]


class BulkFeedbackBody(BaseModel):
    """Many feedback at once: assign them all to one admin (admin_id null unassigns) or give them all one status."""
    model_config = ConfigDict(extra="forbid")
    ids: Annotated[List[Annotated[str, StringConstraints(min_length=1, max_length=64)]], Field(min_length=1, max_length=100)]
    action: Literal["assign", "status"]
    admin_id: Optional[str] = None
    status: Optional[FeedbackStatus] = None

    @model_validator(mode="after")
    def _needs(self):
        if self.action == "assign" and "admin_id" not in self.model_fields_set:
            raise ValueError("admin_id is needed to assign (null unassigns)")
        if self.action == "status" and self.status is None:
            raise ValueError("status is needed to change the status")
        return self


class ReplyBody(BaseModel):
    """A one-way reply to the person, and the status the feedback gets afterwards."""
    model_config = ConfigDict(extra="forbid")
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    then: Literal["reviewed", "waiting", "resolved"] = "reviewed"


def feedback_row(fb: Dict[str, Any], role: str) -> AdminFeedbackListResponse:
    """A feedback as the admin list shows it (sql.feedback.list_feedback's row); the email as `role` may see it."""
    return AdminFeedbackListResponse(
        id=fb["_id"],
        user_id=fb["user_id"],
        user_name=fb.get("user_name") or "Unknown",
        user_email=email_for(role, fb["user_email"]) if fb.get("user_email") else "Unknown",
        category=fb["category"],
        message=fb["message"],
        rating=fb.get("rating"),
        created_at=fb["created_at"],
        status=fb.get("status") or "pending",
        assigned_to=assignee_out(fb),
        reply_count=int(fb.get("reply_count") or 0),
        last_reply_at=fb.get("last_reply_at"),
    )


@router.put("/{feedback_id}/assignee", response_model=AdminFeedbackListResponse)
async def set_feedback_assignee(body: AssigneeBody, feedback_id: str = Path(...),
                                current_admin: dict = Depends(require_admin_or_super)):
    """Assign the feedback to an admin or super admin, or unassign it (admin_id null) -> the row as the list shows it.
    422 not_assignable; 404 when the feedback is gone."""
    try:
        # One transaction: the assignee's row is read FOR SHARE (assignee_for), so a demotion at the same moment can't
        # leave a moderator assigned.
        async with transaction():
            assignee = await assignee_for(body)
            outcome, row = await feedback_db.set_assignee(feedback_id, body.admin_id, datetime.now(UTC))
    except IntegrityError:  # that admin was deleted in the meantime
        raise not_assignable()
    if outcome == "missing":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    if outcome == "changed":
        await log_admin_action(current_admin["_id"], current_admin["email"], "feedback_assigned",
                               row.get("user_id"), row.get("user_email"), assign_log_text(assignee))
    return feedback_row(row, current_admin.get("role"))


def _not_found(feedback_id: str) -> Dict[str, str]:
    return {"id": feedback_id, "reason": "not_found", "message": "Feedback not found"}


async def _log_status_change(admin: dict, row: Dict[str, Any], new_status: str) -> None:
    await log_admin_action(admin["_id"], admin["email"], "feedback_status_changed", row.get("user_id"),
                           row.get("user_email"), f"{row.get('status')} -> {new_status}")


@router.post("/bulk")
async def bulk_feedback(body: BulkFeedbackBody, current_admin: dict = Depends(require_admin_or_super)):
    """Assign many feedback to one admin (or unassign them) or give them all one status -> {done: [ids], failed: [{id,
    reason, message}]}. Each id once, in order; each change logged on its own. An admin who can't be assigned refuses
    the whole request (422 not_assignable) before anything changes; a row that is gone is `not_found`."""
    ids = list(dict.fromkeys(body.ids))
    done: List[str] = []
    failed: List[Dict[str, str]] = []
    if body.action == "assign":
        changes = []
        try:
            async with transaction():  # the assignee is read FOR SHARE, as in the single route
                assignee = await assignee_for(AssigneeBody(admin_id=body.admin_id))
                now = datetime.now(UTC)
                for feedback_id in ids:
                    outcome, row = await feedback_db.set_assignee(feedback_id, body.admin_id, now)
                    if outcome == "missing":
                        failed.append(_not_found(feedback_id))
                        continue
                    done.append(feedback_id)
                    if outcome == "changed":
                        changes.append(row)
        except IntegrityError:  # that admin was deleted in the meantime
            raise not_assignable()
        for row in changes:
            await log_admin_action(current_admin["_id"], current_admin["email"], "feedback_assigned",
                                   row.get("user_id"), row.get("user_email"), assign_log_text(assignee))
    else:
        for feedback_id in ids:
            row = await feedback_db.get_feedback(feedback_id)
            if row is None or await feedback_db.set_status(feedback_id, body.status) == 0:
                failed.append(_not_found(feedback_id))
                continue
            done.append(feedback_id)
            if row.get("status") != body.status:
                await _log_status_change(current_admin, row, body.status)
    return {"done": done, "failed": failed}


@router.post("/{feedback_id}/reply")
async def reply_to_feedback(body: ReplyBody, feedback_id: str = Path(...),
                            current_admin: dict = Depends(require_admin_or_super)):
    """Answer the person in the app's inbox (and as a push), record the reply, then give the feedback the status
    `then` -> {devices, status}. 404 when the feedback or the person is gone or held; 409 user_suspended passes
    through. The reply is one way. Once the notice is out, a failure to record it or to change the status is logged
    and the answer is still 200, with the status as stored."""
    from user_admin_routes import send_person_message  # here: user_admin_routes imports admin_routes, which imports this
    fb = await feedback_db.get_feedback(feedback_id)
    if fb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    user = await users_db.get_user(fb["user_id"])  # None for a gone or held person
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    title = translate("feedback_reply_title", user_language(user))
    devices = await send_person_message(current_admin, user, title, body.message, "system_broadcast",
                                        action="feedback_reply_sent", details=body.message[:80])
    try:
        await feedback_db.insert_reply(feedback_id, current_admin["_id"], current_admin["email"], body.message,
                                       devices, datetime.now(UTC))
    except Exception:  # noqa: BLE001
        logger.exception("Feedback reply went out but could not be recorded")
    stored = fb.get("status") or "pending"
    try:
        if await feedback_db.set_status(feedback_id, body.then):
            stored = body.then
            if fb.get("status") != body.then:
                await _log_status_change(current_admin, fb, body.then)
    except Exception:  # noqa: BLE001
        logger.exception("Feedback reply went out but the status could not be changed")
    return {"devices": devices, "status": stored}
