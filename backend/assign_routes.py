"""Who can be put on an upgrade request or a feedback (assignment), and what both assignment routes share.
See docs/superpowers/specs/2026-12-21-admin-step2-round-e-design.md (section 1).

Assignment says who is on it; it is not a lock. Only admins and super admins assign or are assigned (moderators can't
act on either list). The assignment routes themselves are PUT /api/admin/upgrade-requests/{id}/assignee
(plans_admin_routes) and PUT /api/admin/feedback/{id}/assignee (feedback_admin_routes).
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from admin_utils import require_admin_or_super
from sql import admins as admins_db

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AssigneeBody(BaseModel):
    """Who to assign to: an admin's or super admin's id; null unassigns."""
    model_config = ConfigDict(extra="forbid")
    admin_id: Optional[str]


def not_assignable() -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
        "code": "not_assignable", "message": "Only an admin or a super admin can be assigned."})


async def assignee_for(body: AssigneeBody) -> Optional[Dict[str, Any]]:
    """The admin the body names ({id, name, role}); None to unassign. 422 not_assignable when the id isn't an admin or
    a super admin. Call it inside the transaction that writes the assignment: the admin row is read FOR SHARE, so a
    demotion to moderator running at the same time either waits for that transaction (and then clears the new
    assignment) or finishes first (and this read finds no assignable admin). An EXISTS check inside the UPDATE would
    not close that race under READ COMMITTED."""
    if body.admin_id is None:
        return None
    assignee = await admins_db.is_assignable(body.admin_id, lock=True)
    if assignee is None:
        raise not_assignable()
    return assignee


def assignee_out(row: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """{id, name} of a listed row's assignee (its assigned_to and assignee_name); None when unassigned or that admin is
    gone."""
    if row.get("assigned_to") and row.get("assignee_name") is not None:
        return {"id": row["assigned_to"], "name": row["assignee_name"]}
    return None


def assign_log_text(assignee: Optional[Dict[str, Any]]) -> str:
    """The Activity log details of an assignment: "to <name>" or "unassigned"."""
    return f"to {assignee['name']}" if assignee else "unassigned"


@router.get("/assignees")
async def list_assignees(current_admin: dict = Depends(require_admin_or_super)):
    """Admins and super admins, by name: {"items": [{id, name, role}]}."""
    return {"items": [{"id": a["id"], "name": a["name"], "role": a["role"]}
                      for a in await admins_db.list_assignable()]}
