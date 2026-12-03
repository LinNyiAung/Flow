"""Admin broadcast history: schedule one for later, cancel a scheduled one, and list what is waiting and what went out.
See docs/superpowers/specs/2026-12-03-broadcast-history-design.md.
"""
from datetime import UTC, datetime, timedelta
from typing import Any, Dict
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import field_validator

from admin_models import BroadcastNotificationRequest
from admin_utils import log_admin_action, require_admin_or_super, require_moderator_or_above
from sql import broadcasts as broadcasts_db

router = APIRouter(prefix="/api/admin/broadcasts", tags=["admin", "broadcasts"])

MIN_LEAD = timedelta(minutes=1)
MAX_LEAD = timedelta(days=90)
YANGON = ZoneInfo("Asia/Yangon")


class ScheduleBroadcastRequest(BroadcastNotificationRequest):
    send_at: datetime

    @field_validator("send_at")
    @classmethod
    def _has_offset(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("send_at needs a time zone offset")
        return v


def _row_out(row: Dict[str, Any]) -> Dict[str, Any]:
    """The row as JSON: every column, datetimes as ISO strings with an offset."""
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()}


def _log(admin: dict, action: str, details: str):
    return log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action,
                            target_user_id=None, target_user_email=None, details=details)


@router.post("", status_code=status.HTTP_201_CREATED)
async def schedule_broadcast(body: ScheduleBroadcastRequest, admin: dict = Depends(require_admin_or_super)):
    now = datetime.now(UTC)
    if body.send_at < now + MIN_LEAD:
        raise HTTPException(status_code=422, detail="Pick a time at least a minute from now")
    if body.send_at > now + MAX_LEAD:
        raise HTTPException(status_code=422, detail="Pick a time up to 90 days ahead")
    row = await broadcasts_db.insert({
        "title": body.title,
        "message": body.message,
        "notification_type": body.notification_type.value,
        "target": body.target_users,
        "status": "scheduled",
        "send_at": body.send_at,
        "created_by_id": admin["_id"],
        "created_by_email": admin["email"],
    })
    when = body.send_at.astimezone(YANGON).strftime("%Y-%m-%d %H:%M")
    await _log(admin, "broadcast_scheduled", f"Scheduled '{body.title}' to {body.target_users} users for {when} Yangon")
    return _row_out(row)


@router.post("/{broadcast_id}/cancel")
async def cancel_broadcast(broadcast_id: str, admin: dict = Depends(require_admin_or_super)):
    row = await broadcasts_db.cancel(broadcast_id, admin["email"], datetime.now(UTC))
    if row is None:
        if await broadcasts_db.get(broadcast_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Broadcast not found")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This broadcast has already gone out or been cancelled")
    await _log(admin, "broadcast_cancelled", f"Cancelled scheduled broadcast '{row['title']}'")
    return _row_out(row)


@router.get("")
async def list_broadcasts(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                          admin: dict = Depends(require_moderator_or_above)):
    return {"scheduled": [_row_out(r) for r in await broadcasts_db.list_scheduled()],
            "items": [_row_out(r) for r in await broadcasts_db.list_done(skip, limit)],
            "total": await broadcasts_db.count_done()}
