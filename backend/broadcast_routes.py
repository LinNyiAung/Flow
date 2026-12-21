"""Admin broadcast history: schedule one for later, send one now with a 10-second hold, send a test to yourself, cancel
a scheduled one (also the held send's Undo), and list what is waiting and what went out.
See docs/superpowers/specs/2026-12-03-broadcast-history-design.md and 2026-12-21-admin-step2-round-e-design.md
sections 4-5 (R10, R13, R14; plan-time rulings 22-25).
"""
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Dict
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import field_validator

import broadcast_service
import saved_groups_service
from admin_models import BroadcastNotificationRequest, BroadcastText
from admin_utils import email_for, log_admin_action, require_admin_or_super, require_moderator_or_above
from sql import admins as admins_db
from sql import broadcasts as broadcasts_db
from sql import saved_groups as groups_db
from sql import users as users_db
from user_admin_routes import send_person_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/broadcasts", tags=["admin", "broadcasts"])

MIN_LEAD = timedelta(minutes=1)
MAX_LEAD = timedelta(days=90)
YANGON = ZoneInfo("Asia/Yangon")
TESTS_PER_HOUR = 20
NO_USERS = "No users found matching the criteria"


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


async def _target_fields(body: BroadcastNotificationRequest) -> Dict[str, Any]:
    """The audience columns of the new row. With `group_id` (target_users ignored): the group's id, name and a copy of
    its rules (R10: editing the group later changes nothing here), 404 group_not_found when it is gone; else the plan
    target."""
    if body.group_id is None:
        return {"target": body.target_users}
    group = await groups_db.get(body.group_id)
    if group is None:
        raise saved_groups_service.not_found()
    return {"target": "group", "group_id": group["id"], "group_name": group["name"], "group_rules": group["rules"]}


async def _mark_used(fields: Dict[str, Any], now: datetime) -> None:
    """R10: a broadcast with the group was scheduled or sent (called once the row exists, so a refusal doesn't count).
    Only a label: a failure is logged, never a 500 after the broadcast is on its way (the admin would send it again)."""
    if fields.get("group_id"):
        try:
            await groups_db.mark_used(fields["group_id"], now)
        except Exception:  # noqa: BLE001
            logger.exception("Could not mark saved group %s as used", fields["group_id"])


def _new_row(body: BroadcastNotificationRequest, fields: Dict[str, Any], send_at: datetime, admin: dict) -> dict:
    return {"title": body.title, "message": body.message, "notification_type": body.notification_type.value,
            **fields, "status": "scheduled", "send_at": send_at, "created_by_id": admin["_id"],
            "created_by_email": admin["email"]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def schedule_broadcast(body: ScheduleBroadcastRequest, admin: dict = Depends(require_admin_or_super)):
    now = datetime.now(UTC)
    if body.send_at < now + MIN_LEAD:
        raise HTTPException(status_code=422, detail="Pick a time at least a minute from now")
    if body.send_at > now + MAX_LEAD:
        raise HTTPException(status_code=422, detail="Pick a time up to 90 days ahead")
    fields = await _target_fields(body)
    row = await broadcasts_db.insert(_new_row(body, fields, body.send_at, admin))
    await _mark_used(fields, now)
    when = body.send_at.astimezone(YANGON).strftime("%Y-%m-%d %H:%M")
    await _log(admin, "broadcast_scheduled",
               f"Scheduled '{body.title}' to {broadcast_service.audience_text(fields)} for {when} Yangon")
    return _row_out(row)


@router.post("/send", status_code=status.HTTP_202_ACCEPTED)
async def send_broadcast(body: BroadcastNotificationRequest, admin: dict = Depends(require_admin_or_super)):
    """Send now, held for broadcast_service.HOLD (R14): a `scheduled` row due then, sent by the in-process timer (or
    the minute job after a restart). Undo = POST /{id}/cancel before it goes. 400 when nobody is in the audience."""
    now = datetime.now(UTC)
    fields = await _target_fields(body)
    conditions = broadcast_service.audience_conditions(fields["target"], fields.get("group_rules"), now)
    audience = int(await users_db.count_users(*conditions) or 0)
    if audience == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=NO_USERS)
    send_at = now + broadcast_service.HOLD
    row = await broadcasts_db.insert(_new_row(body, fields, send_at, admin))
    broadcast_service.hold_timer(row["id"])
    await _mark_used(fields, now)
    await _log(admin, "broadcast_scheduled",
               f"Send now (held 10 s) '{body.title}' to {broadcast_service.audience_text(fields)}")
    return {**_row_out(row), "undo_until": send_at.isoformat(), "audience": audience}


@router.post("/test")
async def test_broadcast(body: BroadcastText, admin: dict = Depends(require_admin_or_super)):
    """R13: the notice and push go only to the app account whose email is the admin's (ignoring case), exactly as a
    real one (no "Test" prefix). Not a broadcast row; logged `broadcast_test_sent` with the title."""
    user = await users_db.get_user_by_email(admin["email"])  # never a held account
    if user is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "no_app_account",
            "message": f"No app account uses your email ({admin['email']}). Sign up in the app with it to get test "
                       "messages."})
    since = datetime.now(UTC) - timedelta(hours=1)
    if await admins_db.count_actions_since(admin["_id"], "broadcast_test_sent", since) >= TESTS_PER_HOUR:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail={
            "code": "too_many_tests", "message": "You can send 20 tests an hour. Try again later."})
    devices = await send_person_message(admin, user, body.title, body.message, body.notification_type.value,
                                        action="broadcast_test_sent", details=body.title)
    return {"devices": devices}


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
    role = admin.get("role")

    def shown(row: Dict[str, Any]) -> Dict[str, Any]:  # a moderator sees admins' emails masked
        out = _row_out(row)
        for key in ("created_by_email", "cancelled_by_email"):
            if out.get(key):
                out[key] = email_for(role, out[key])
        return out

    return {"scheduled": [shown(r) for r in await broadcasts_db.list_scheduled()],
            "items": [shown(r) for r in await broadcasts_db.list_done(skip, limit)],
            "total": await broadcasts_db.count_done()}
