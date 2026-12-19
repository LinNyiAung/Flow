"""Recently deleted (super admins only): the accounts an admin deleted, held for account_hold.HOLD_DAYS, with Restore
and Remove for good now. Spec: docs/superpowers/specs/2026-12-19-admin-step2-round-b-design.md ("Recently deleted
routes"). A prefix of its own, so a list under /api/admin/users can't be taken by /api/admin/users/{user_id}.

Errors are {"detail": {"code", "message"}}: 404 not_found, 409 not_deleted or confirm_mismatch, 422 for a bad body.
Every write is logged with the person as the target.
"""
from datetime import UTC, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, StrictStr

import account_hold
from admin_utils import log_admin_action, require_super_admin
from plans.access import effective_plan

router = APIRouter(prefix="/api/admin/deleted-users", tags=["admin"])


class RemoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_email: StrictStr


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _same_email(typed: str, email: str) -> bool:
    """The typed confirmation matches the person's e-mail, ignoring case and every space."""
    return "".join(typed.split()).lower() == "".join((email or "").split()).lower()


def _item(user: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    deleted_at = user["deleted_at"]
    by = user.get("deleted_by")
    return {
        "id": user["_id"],
        "name": user.get("name"),
        "email": user.get("email"),
        "plan": effective_plan(user, now),
        "deleted_at": _iso(deleted_at),
        "removed_on": _iso(account_hold.removal_at(deleted_at)),
        "days_left": account_hold.days_left(deleted_at, now),
        # null when no admin is recorded or that admin has since been deleted
        "deleted_by": ({"id": by, "name": user.get("deleted_by_name"), "email": user.get("deleted_by_email")}
                       if by and user.get("deleted_by_name") is not None else None),
        "reason": user.get("deleted_reason"),
    }


@router.get("")
async def list_deleted_users(current_admin: dict = Depends(require_super_admin)):
    """The held accounts, newest deletion first, with their plan now, the days until removal, who deleted and why."""
    now = datetime.now(UTC)
    return {"items": [_item(u, now) for u in await account_hold.held_people()]}


@router.post("/{user_id}/restore")
async def restore_deleted_user(user_id: str = Path(...), current_admin: dict = Depends(require_super_admin)):
    """Bring the account back as it is (everything was kept). Their sessions stay ended: they sign in again."""
    user = await account_hold.restore(user_id)
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"], action="user_restored",
                           target_user_id=user_id, target_user_email=user["email"],
                           details=f"held since {user['deleted_at'].astimezone(UTC).date().isoformat()}")
    return {"restored": True}


@router.post("/{user_id}/remove")
async def remove_deleted_user(body: RemoveBody, user_id: str = Path(...),
                              current_admin: dict = Depends(require_super_admin)):
    """Remove a held account for good now, through the same path as the purge after the hold. The person's e-mail
    must be typed to confirm (case and spaces ignored)."""
    user = await account_hold.held_person(user_id)  # 404 not_found / 409 not_deleted
    if not _same_email(body.confirm_email, user["email"]):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "confirm_mismatch", "message": "The email doesn't match this person's email."})
    now = datetime.now(UTC)
    removed = await account_hold.remove_for_good(user_id)
    if removed is None:  # restored or removed since the read above: answer as for that state
        await account_hold.held_person(user_id)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "not_deleted", "message": "This person is not in Recently deleted."})
    early = account_hold.days_left(removed["deleted_at"], now)
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                           action="user_removed_for_good", target_user_id=user_id, target_user_email=removed["email"],
                           details=f"removed now, {early} day{'' if early == 1 else 's'} early")
    return {"removed": True}
