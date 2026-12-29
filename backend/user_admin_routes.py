"""Admin actions on one person: suspend, unsuspend, sign out everywhere, edit the name or currency, send a message.

Admins and super admins act; every success is written to the admin action log. A suspension is the account switch
described in account_guard.py. Nothing here reveals or sets a password or a reset code.
"""
import logging
import uuid
from datetime import UTC, datetime
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, status
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

import app_control
import auth_routes
import currency_list
import custom_insights_service
import insights_service
from account_guard import is_suspended
from admin_models import UserDetailResponse
from admin_routes import REGENERATE_EVERY, build_user_detail, push_plan_refresh
from plans import quota
from plans import store as plan_store
from plans.access import effective_plan
from plans.catalog import PAID_PLANS
from sql import admins as admins_db
from sql import books as books_db
from user_zones import book_zone
from admin_utils import log_admin_action, require_admin_or_super, require_super_admin
from firebase_service import send_push
from email_service import send_email_changed_email
from models import CurrencyCode, NormalizedEmail
from sql import auth_codes as auth_codes_db
from sql import devices as devices_db
from sql import notifications as notifications_db
from sql import plan_periods as periods_db
from sql import users as users_db
from sql.db import transaction

logger = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/api/admin/users", tags=["admin", "users"])

MAX_REASON = 500
MAX_TITLE = 100  # the Broadcast form's limits
MAX_MESSAGE = 500
MAX_NAME = 100  # the app's own limit (models.ProfileUpdate)
MAX_TRIAL_DAYS = 90
MAX_TRIAL_REASON = 200


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": code, "message": message})


class SuspendBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= MAX_REASON:
            raise ValueError(f"must be 1 to {MAX_REASON} characters")
        return v


class ProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = None
    default_currency: Optional[CurrencyCode] = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        if len(v) > MAX_NAME:
            raise ValueError(f"Name must be at most {MAX_NAME} characters")
        return v

    @model_validator(mode="after")
    def _something(self):
        if self.name is None and self.default_currency is None:
            raise ValueError("send a name or a default_currency")
        return self


class EmailBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: NormalizedEmail


def clean_message_text(v: str, field: str) -> str:
    """A message title or body, trimmed, 1 to its limit characters (ValueError otherwise). Shared by the single and the
    bulk message."""
    v = v.strip()
    limit = MAX_TITLE if field == "title" else MAX_MESSAGE
    if not 1 <= len(v) <= limit:
        raise ValueError(f"must be 1 to {limit} characters")
    return v


class MessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    message: str
    notification_type: Literal["system_broadcast", "admin_announcement"]

    @field_validator("title", "message")
    @classmethod
    def _not_blank(cls, v: str, info) -> str:
        return clean_message_text(v, info.field_name)


class TrialDaysBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(ge=1, le=MAX_TRIAL_DAYS)
    reason: Optional[str] = Field(default=None, max_length=MAX_TRIAL_REASON)

    @field_validator("reason")
    @classmethod
    def _strip(cls, v: Optional[str]) -> Optional[str]:
        return (v.strip() or None) if v is not None else None


async def _person(user_id: str) -> dict:
    user = await users_db.get_user(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


async def _log(admin: dict, action: str, user: dict, details: Optional[str] = None) -> None:
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action,
                           target_user_id=user["_id"], target_user_email=user["email"], details=details)


@admin_router.post("/{user_id}/suspend")
async def suspend_user(body: SuspendBody, user_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    user = await _person(user_id)
    now = datetime.now(UTC)
    if not await users_db.suspend(user_id, body.reason, current_admin["_id"], now):
        raise _conflict("already_suspended", "This person is already suspended.")
    await devices_db.remove_all(user_id)
    await _log(current_admin, "user_suspended", user, body.reason)
    return {"suspended_at": now, "suspended_reason": body.reason}


@admin_router.post("/{user_id}/unsuspend")
async def unsuspend_user(user_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    user = await _person(user_id)
    if not await users_db.unsuspend(user_id):
        raise _conflict("not_suspended", "This person is not suspended.")
    await _log(current_admin, "user_unsuspended", user)
    return {"message": "Suspension lifted"}


@admin_router.post("/{user_id}/sign-out")
async def sign_out_user(user_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    user = await _person(user_id)
    devices = len(await devices_db.list_for(user_id))
    await users_db.sign_out_everywhere(user_id)
    await _log(current_admin, "user_signed_out", user, f"{devices} devices")
    return {"devices_removed": devices}


@admin_router.put("/{user_id}/profile", response_model=UserDetailResponse)
async def update_user_profile(body: ProfileBody, user_id: str = Path(...),
                              current_admin: dict = Depends(require_admin_or_super)):
    user = await _person(user_id)
    changes = []
    if body.name is not None:
        new_name = await auth_routes.apply_profile_name(user_id, body.name)  # the app's rule: 400 when too short
        if new_name != user["name"]:
            changes.append(f"name: {user['name']} -> {new_name}")
    if body.default_currency is not None:
        old = user.get("default_currency") or "usd"
        if body.default_currency != old:
            currency_list.require_active(body.default_currency, current_admin)
            await users_db.update_user(user_id, default_currency=body.default_currency)
            changes.append(f"default_currency: {old} -> {body.default_currency}")
    if changes:
        await _log(current_admin, "user_profile_updated", user, "; ".join(changes))
    return await build_user_detail(await users_db.get_user(user_id), role=current_admin["role"])


@admin_router.post("/{user_id}/message")
async def message_user(body: MessageBody, user_id: str = Path(...),
                       current_admin: dict = Depends(require_admin_or_super)):
    user = await _person(user_id)
    sent = await send_person_message(current_admin, user, body.title, body.message, body.notification_type)
    return {"devices": sent}


async def send_person_message(admin: dict, user: dict, title: str, message: str, notification_type: str, *,
                              action: str = "user_message_sent", details: Optional[str] = None) -> int:
    """Store a notice for the person, push it to their devices and log it (as `action`, with `details`, by default
    "user_message_sent" with the title); the number of devices reached. 409 `user_suspended` for a suspended person.
    Used by the single message route, the bulk action and the feedback reply."""
    if is_suspended(user):
        raise _conflict("user_suspended", "This person is suspended. Unsuspend them first.")
    user_id = user["_id"]
    now = datetime.now(UTC)
    await notifications_db.insert_many([{
        "_id": str(uuid.uuid4()), "user_id": user_id, "type": notification_type, "title": title,
        "message": message, "currency": None, "created_at": now, "is_read": False,
    }])
    # The notification is stored: a push that fails must not make this a 500 (the admin would send it twice).
    sent = 0
    try:
        tokens = await devices_db.active_tokens(user_id, now)
        if tokens:
            result = await run_in_threadpool(send_push, tokens, title, message, {"type": notification_type})
            sent = result.get("success", 0)
            await devices_db.delete_tokens(result.get("unregistered") or [])
    except Exception as e:
        logger.warning(f"Could not push the admin message: {e}")
    await _log(admin, action, user, title if details is None else details)
    return sent


_NOT_SENT = {
    "recent": "A code was sent less than a minute ago.",
    "hourly_limit": "Too many codes this hour.",
    "locked": "Too many wrong codes; the account is locked for now.",
    "suspended": "This person is suspended.",
}


@admin_router.post("/{user_id}/reset-code")
async def send_reset_code(background_tasks: BackgroundTasks, user_id: str = Path(...),
                          current_admin: dict = Depends(require_admin_or_super)):
    """E-mail the person a reset code (the same one "Forgot password" sends). The admin never sees it."""
    user = await _person(user_id)
    result = await auth_routes.issue_reset_code(user, background_tasks)
    if not result.sent:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "reset_code_not_sent", "reason": result.reason, "message": _NOT_SENT[result.reason],
            "retry_at": result.retry_at.isoformat() if result.retry_at else None})
    await _log(current_admin, "user_reset_code_sent", user)
    return {"sent": True}


@admin_router.post("/{user_id}/unlock-reset-codes")
async def unlock_reset_codes(user_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """End a reset-code lockout (too many wrong codes) and let a new code go out at once."""
    user = await _person(user_id)
    if not await auth_codes_db.unlock_resets(user_id, datetime.now(UTC)):
        raise _conflict("not_locked", "This person's reset codes are not locked.")
    auth_routes.forget_reset_requests(user["email"])
    await _log(current_admin, "user_reset_codes_unlocked", user)
    return {"unlocked": True}


@admin_router.post("/{user_id}/trial-days")
async def give_trial_days(body: TrialDaysBody, user_id: str = Path(...),
                          current_admin: dict = Depends(require_admin_or_super)):
    """Give a person on a running trial more days. No payment, no new plan period; the plan history stays as it is."""
    user = await _person(user_id)
    try:
        result = await periods_db.extend_trial(user_id, body.days, datetime.now(UTC))
    except LookupError:  # deleted or held since the read above (re-read under the row lock)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if result is None:
        raise _conflict("no_trial", "This person is not on a running trial.")
    old_end, new_end = result
    devices = await push_plan_refresh(user_id, user.get("subscription_type") or "plus")
    details = f"{old_end.astimezone(UTC).isoformat()} -> {new_end.astimezone(UTC).isoformat()} (+{body.days} days)"
    if body.reason:
        details += f"; {body.reason}"
    await _log(current_admin, "user_trial_extended", user, details)
    return {"trial_ends_at": new_end, "previous_ends_at": old_end, "devices": devices}


@admin_router.post("/{user_id}/fix/release-stuck-report")
async def release_stuck_report(user_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """Let go of the person's custom report that has been pending for 5 minutes or more: it ends as failed, the use is
    given back and the person gets the "not created" notice. The AI work is never run again."""
    user = await _person(user_id)
    try:
        released = await custom_insights_service.release_stuck_for(user_id, datetime.now(UTC))
    except custom_insights_service.ReportStillRunning:
        raise _conflict("still_running", "The report is still being written. Try again in a few minutes.")
    if not released:
        raise _conflict("nothing_stuck", "No report of this person has been waiting for 5 minutes.")
    await _log(current_admin, "user_stuck_report_released", user, f"{released} report(s)")
    return {"released": released}


async def _write_weekly_insight(book_id: str, user_id: str) -> None:
    """The background run of "write this week's insight again": errors are logged, never raised."""
    try:
        await insights_service.generate_weekly_insight(book_id, tz=await book_zone(book_id))
    except Exception:  # noqa: BLE001
        logger.exception("Admin insight rewrite for %s failed", user_id)


@admin_router.post("/{user_id}/fix/regenerate-insight", status_code=status.HTTP_202_ACCEPTED)
async def regenerate_insight(background_tasks: BackgroundTasks, user_id: str = Path(...),
                             current_admin: dict = Depends(require_admin_or_super)):
    """Write the person's weekly insight again (AI spend is theirs; no allowance is used). Once per person per 24 hours."""
    user = await _person(user_id)
    if is_suspended(user):
        raise _conflict("user_suspended", "This person is suspended. Unsuspend them first.")
    if app_control.is_paused("reports"):
        raise _conflict("reports_paused", "Reports are paused in App control.")
    book_id = await books_db.personal_book_id(user_id)
    if not book_id:
        raise _conflict("no_book", "This person has no book to write an insight for.")
    # Only the allowance is waived: a paid plan (as the app and the weekly job require), the plan lock and the monthly
    # AI cost cap hold as they do for the app and the job.
    if effective_plan(user) not in PAID_PLANS or plan_store.limits(effective_plan(user))["insight_weekly"].mode == "locked":
        raise _conflict("plan_locked", "This person's plan has no weekly insights.")
    if await quota.over_cost_cap(user):
        raise _conflict("cost_cap", "This person has reached their monthly AI cost cap.")
    now = datetime.now(UTC)
    # The check and the log row commit together under the person's row lock: a second request waits here and then finds
    # the first one's row.
    async with transaction():
        await users_db.lock_user(user_id)
        last = await admins_db.last_action_at("user_insight_regenerated", user_id)
        if last is not None and last + REGENERATE_EVERY > now:
            retry_at = last + REGENERATE_EVERY
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "too_soon", "message": "This person's insight was already rewritten in the last 24 hours.",
                "retry_at": retry_at.isoformat()})
        await _log(current_admin, "user_insight_regenerated", user)
        last = await admins_db.last_action_at("user_insight_regenerated", user_id)
    background_tasks.add_task(_write_weekly_insight, book_id, user_id)
    return {"queued": True, "retry_at": (last + REGENERATE_EVERY).isoformat()}


@admin_router.post("/{user_id}/fix/refresh-plan")
async def refresh_plan(user_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """Send the silent "subscription_updated" message to the person's devices so the app re-reads their plan."""
    user = await _person(user_id)
    devices = await push_plan_refresh(user_id, effective_plan(user))
    await _log(current_admin, "user_plan_refresh_sent", user, f"{devices} devices")
    return {"devices": devices}


@admin_router.put("/{user_id}/email")
async def change_user_email(body: EmailBody, background_tasks: BackgroundTasks, user_id: str = Path(...),
                            current_admin: dict = Depends(require_super_admin)):
    """Correct the sign-in email (super admin). The person is signed out and the OLD address is told."""
    user = await _person(user_id)
    old, new = user["email"], body.email
    if new == (old or "").strip().lower():
        return {"email": old}
    taken = await users_db.get_user_by_email(new)
    if taken and taken["_id"] != user_id:
        raise _conflict("email_taken", "Another account uses this email.")
    try:
        # A reset code or token issued before the correction must not finish a reset for the new address, nor a
        # verification link sent to the old address verify the new one
        # (the lockout time is kept so a lockout still holds). One transaction, so the address and the codes change
        # together.
        async with transaction():
            await users_db.update_user(user_id, email=new)
            await auth_codes_db.forget_codes(user_id)
    except IntegrityError:
        raise _conflict("email_taken", "Another account uses this email.")
    await users_db.sign_out_everywhere(user_id)
    background_tasks.add_task(send_email_changed_email, old, auth_routes.user_language(user))
    await _log(current_admin, "user_email_changed", user, f"{old} -> {new}")
    return {"email": new}
