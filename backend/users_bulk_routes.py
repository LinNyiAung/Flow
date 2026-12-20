"""The users list for write roles: how many people match, a CSV download of them, and actions on several ticked people
at once. Registered before admin_router so `/users/export.csv` and `/users/count` are not taken by `/users/{user_id}`.
The count and the CSV read the list's own filters (admin_routes.users_filters) and build their WHERE from the same
sql.users._admin_conditions (through admin_count and admin_list), a saved group's conditions included.
See docs/superpowers/specs/2026-12-19-admin-step2-round-a-design.md (sections 6 and 7)."""
import logging
from datetime import UTC, date, datetime, time
from typing import Annotated, Any, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

import admin_tags_routes
import saved_groups_service
import users_csv
from admin_routes import apply_plan, users_filters
from admin_utils import email_for, log_admin_action, require_admin_or_super
from plans.access import effective_plan, is_trial
from plans.catalog import PLAN_RANK
from renew_rule import add_months_yangon
from sql import admin_tags as tags_db
from sql import saved_groups as groups_db
from sql import users as users_db
from user_admin_routes import clean_message_text, send_person_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/users", tags=["admin", "users"])

MAX_BULK = 100
_YANGON = ZoneInfo("Asia/Yangon")
# Reasons for an HTTP error that comes with a plain-text detail.
_STATUS_REASONS = {400: "invalid", 404: "not_found", 409: "conflict"}


@router.get("/count")
async def count_users(f: Dict[str, Any] = Depends(users_filters), admin: dict = Depends(require_admin_or_super)):
    """How many people the list shows for these filters (the export pop-up says how many rows it will hold)."""
    now = datetime.now(UTC)
    extra = await saved_groups_service.filter_conditions(f["group"], now)
    return {"count": await users_db.admin_count(f["search"], f["subscription_type"], f["status"], f["tag"], now,
                                                extra=extra)}


@router.get("/export.csv")
async def export_users(f: Dict[str, Any] = Depends(users_filters),
                       sort: Literal["newest", "oldest", "last_active", "ai_cost"] = Query("newest"),
                       admin: dict = Depends(require_admin_or_super)):
    """The people the list shows for these filters (at most MAX_EXPORT_ROWS) as a CSV file. When more people match,
    the file holds the first MAX_EXPORT_ROWS and the response has `X-Truncated: 1`."""
    now = datetime.now(UTC)
    extra = await saved_groups_service.filter_conditions(f["group"], now)
    rows = await users_db.admin_list(f["search"], f["subscription_type"], 0, users_csv.MAX_EXPORT_ROWS + 1, now, sort,
                                     f["status"], exact_email=False, tag=f["tag"], extra=extra)
    truncated = len(rows) > users_csv.MAX_EXPORT_ROWS
    rows = rows[:users_csv.MAX_EXPORT_ROWS]
    role = admin.get("role")
    for row in rows:  # write roles only, so nothing is hidden today; kept so a moderator could never get full emails
        row["email"] = email_for(role, row["email"])
    tags_by_user = await tags_db.tags_for_users([r["_id"] for r in rows])
    body = users_csv.users_csv(rows, tags_by_user, now)
    tag_name = ""
    if f["tag"]:
        found = await tags_db.get(f["tag"])
        tag_name = found["name"] if found else f["tag"]
    group_name = ""
    if f["group"]:
        group = await groups_db.get(f["group"])
        group_name = group["name"] if group else f["group"]
    details = (f"{len(rows)} rows{' (cut at the limit)' if truncated else ''}; search={f['search'] or ''}, "
               f"plan={f['subscription_type'] or ''}, status={f['status'] or ''}, tag={tag_name}, group={group_name}, "
               f"sort={sort}")
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action="users_exported",
                           details=details)
    headers = {"Content-Disposition": f'attachment; filename="{users_csv.export_filename(now)}"',
               "Cache-Control": "no-store"}  # full emails: never kept by a cache
    if truncated:
        headers["X-Truncated"] = "1"
    return Response(content=body, media_type="text/csv; charset=utf-8", headers=headers)


UserId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class BulkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: List[UserId] = Field(min_length=1, max_length=MAX_BULK)
    action: Literal["message", "give_plan", "extend_plan", "add_tag", "remove_tag"]
    title: Optional[str] = None
    message: Optional[str] = None
    notification_type: Optional[Literal["system_broadcast", "admin_announcement"]] = None
    plan: Optional[Literal["plus", "pro"]] = None
    until: Optional[date] = None
    months: Optional[int] = Field(default=None, ge=1, le=12)
    tag_id: Optional[str] = None

    @field_validator("title", "message")
    @classmethod
    def _length(cls, v: Optional[str], info) -> Optional[str]:
        return None if v is None else clean_message_text(v, info.field_name)

    @field_validator("until")
    @classmethod
    def _future(cls, v: Optional[date]) -> Optional[date]:
        if v is not None and v <= datetime.now(_YANGON).date():
            raise ValueError("must be after today")
        return v

    @model_validator(mode="after")
    def _needs(self):
        need = {"message": ("title", "message", "notification_type"), "give_plan": ("plan", "until"),
                "extend_plan": ("months",), "add_tag": ("tag_id",), "remove_tag": ("tag_id",)}[self.action]
        missing = [f for f in need if getattr(self, f) is None]
        if missing:
            raise ValueError(f"{self.action} needs: {', '.join(missing)}")
        return self


def _refuse(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": code, "message": message})


def _as_utc(when: datetime) -> datetime:
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _gift_guard(plan: str, new_end: datetime):
    """For give_plan, run under the person's row lock: the one-click grant's rule, and a plan that would run shorter is
    refused too. A paid plan (not a trial) that ranks higher, has no end date, or runs past the gift's end would be
    lowered or cut by it. So is a trial that ends after the gift does."""
    def check(user: dict) -> None:
        now = datetime.now(UTC)
        have = effective_plan(user, now)
        if have == "free":
            return
        if is_trial(user, now):
            trial_end = user.get("trial_ends_at")
            if trial_end is not None and _as_utc(trial_end) > new_end:
                raise _refuse("would_downgrade", "This person's trial runs longer than the gift, so the gift would "
                                                 "cut it short. Change it on their page if you mean to.")
            return
        ends = user.get("subscription_expires_at")
        if PLAN_RANK[have] > PLAN_RANK[plan] or ends is None or _as_utc(ends) > new_end:
            raise _refuse("would_downgrade", "This person already has a higher plan or a longer one, so the gift "
                                             "would lower it. Change it on their page if you mean to.")
    return check


def _extend_guard(read_plan: str, read_end: datetime):
    """For extend_plan, run under the person's row lock: still a paid, non-trial plan, the plan and end that were read."""
    def check(user: dict) -> None:
        now = datetime.now(UTC)
        have = effective_plan(user, now)
        if have == "free" or is_trial(user, now):
            raise _refuse("not_paid", "Only people on a paid plan can be extended.")
        ends = user.get("subscription_expires_at")
        if ends is None:
            raise _refuse("lifetime", "This plan has no end date.")
        if have != read_plan or _as_utc(ends) != read_end:
            raise _refuse("changed", "This person's plan changed while the extension was running. Try again.")
    return check


async def _plan_is(user_id: str, plan: str, end: datetime) -> bool:
    """True when the person's plan now is `plan` ending `end`: the change got through before something later raised."""
    after = await users_db.get_user(user_id)
    ends = after.get("subscription_expires_at") if after else None
    return bool(after and effective_plan(after) == plan and ends is not None and _as_utc(ends) == end)


async def _plan_action(admin: dict, user: dict, plan: str, new_end: datetime, guard) -> None:
    """apply_plan as a 0 Ks gift. A failure after the plan was written (the notice, the log) is not the person's
    failure: when the plan is as asked the person counts as done."""
    try:
        await apply_plan(admin, user, plan, new_end, amount_received_mmk=0, guard=guard)
    except HTTPException:
        raise
    except Exception:
        if await _plan_is(user["_id"], plan, new_end):
            logger.exception("Bulk plan change for %s went through but a later step failed", user["_id"])
            return
        raise


async def _act(admin: dict, user: dict, body: BulkBody, tag: Optional[dict]) -> None:
    """Do the action for one person."""
    if body.action == "message":
        await send_person_message(admin, user, body.title, body.message, body.notification_type)
    elif body.action == "give_plan":
        ends = datetime.combine(body.until, time(23, 59, 59), tzinfo=_YANGON).astimezone(UTC)
        await _plan_action(admin, user, body.plan, ends, _gift_guard(body.plan, ends))
    elif body.action == "extend_plan":
        now = datetime.now(UTC)
        plan = effective_plan(user, now)
        if plan == "free" or is_trial(user, now):
            raise _refuse("not_paid", "Only people on a paid plan can be extended.")
        ends = user.get("subscription_expires_at")
        if ends is None:
            raise _refuse("lifetime", "This plan has no end date.")
        ends = _as_utc(ends)
        await _plan_action(admin, user, plan, add_months_yangon(ends, body.months), _extend_guard(plan, ends))
    elif body.action == "add_tag":
        await admin_tags_routes.add_user_tag(admin, user, tag)
    else:
        await admin_tags_routes.remove_user_tag(admin, user, tag)


@router.post("/bulk")
async def bulk_action(body: BulkBody, admin: dict = Depends(require_admin_or_super)):
    """One action on up to 100 ticked people. Each person is handled on their own: one failing does not stop the rest.
    (The people are handled one after another; the cap of 100 keeps the request short enough.)"""
    tag = None
    if body.action in ("add_tag", "remove_tag"):
        tag = await tags_db.get(body.tag_id)
        if tag is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail={"code": "tag_not_found", "message": "Tag not found"})
    done: List[str] = []
    failed: List[Dict[str, str]] = []
    for user_id in dict.fromkeys(body.user_ids):  # each id once, in order
        try:
            user = await users_db.get_user(user_id)
            if user is None:
                failed.append({"id": user_id, "reason": "not_found", "message": "Person not found"})
                continue
            await _act(admin, user, body, tag)
            done.append(user_id)
        except HTTPException as e:
            if isinstance(e.detail, dict):
                failed.append({"id": user_id, "reason": str(e.detail.get("code") or "error"),
                               "message": str(e.detail.get("message") or "")})
            else:
                failed.append({"id": user_id, "reason": _STATUS_REASONS.get(e.status_code, f"http_{e.status_code}"),
                               "message": str(e.detail)})
        except Exception:
            logger.exception("Bulk %s failed for %s", body.action, user_id)
            failed.append({"id": user_id, "reason": "error", "message": "Something went wrong for this person."})
    return {"done": done, "failed": failed}
