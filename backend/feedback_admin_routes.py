"""Admin API for feedback beyond the list, stats, status and delete (which stay in admin_routes): who is on a feedback
(assignment). See docs/superpowers/specs/2026-12-21-admin-step2-round-e-design.md (section 1).

Every assignment change is logged as feedback_assigned ("to <name>" / "unassigned"); assigning the same admin again
changes and logs nothing.
"""
from datetime import datetime, UTC
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.exc import IntegrityError

from admin_models import AdminFeedbackListResponse
from admin_utils import email_for, log_admin_action, require_admin_or_super
from assign_routes import AssigneeBody, assign_log_text, assignee_for, assignee_out, not_assignable
from sql import feedback as feedback_db
from sql.db import transaction

router = APIRouter(prefix="/api/admin/feedback", tags=["admin"])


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
