"""The users list for write roles: how many people match, a CSV download of them, and actions on several ticked people
at once. Registered before admin_router so `/users/export.csv` and `/users/count` are not taken by `/users/{user_id}`.
The count and the CSV use the list's own filters (sql.users._admin_conditions, through admin_count and admin_list).
See docs/superpowers/specs/2026-12-19-admin-step2-round-a-design.md (sections 6 and 7)."""
import calendar
import logging
from datetime import UTC, date, datetime, time
from typing import Any, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import admin_tags_routes
import users_csv
from admin_routes import apply_plan
from admin_utils import email_for, log_admin_action, require_admin_or_super
from models import SubscriptionType
from plans.access import effective_plan, is_trial
from sql import admin_tags as tags_db
from sql import users as users_db
from user_admin_routes import MAX_MESSAGE, MAX_TITLE, send_person_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/users", tags=["admin", "users"])

MAX_BULK = 100
_YANGON = ZoneInfo("Asia/Yangon")


def _filters(search: Optional[str] = Query(None),
             subscription_type: Optional[SubscriptionType] = Query(None),
             status_filter: Optional[Literal["active", "suspended"]] = Query(None, alias="status"),
             tag: Optional[str] = Query(None)) -> Dict[str, Any]:
    """The list's filters, as the list route reads them."""
    return {"search": search, "subscription_type": subscription_type.value if subscription_type else None,
            "status": status_filter, "tag": tag}


@router.get("/count")
async def count_users(f: Dict[str, Any] = Depends(_filters), admin: dict = Depends(require_admin_or_super)):
    """How many people the list shows for these filters (the export pop-up says how many rows it will hold)."""
    return {"count": await users_db.admin_count(f["search"], f["subscription_type"], f["status"], f["tag"],
                                                datetime.now(UTC))}


@router.get("/export.csv")
async def export_users(f: Dict[str, Any] = Depends(_filters),
                       sort: Literal["newest", "oldest", "last_active", "ai_cost"] = Query("newest"),
                       admin: dict = Depends(require_admin_or_super)):
    """The people the list shows for these filters (at most MAX_EXPORT_ROWS) as a CSV file."""
    now = datetime.now(UTC)
    rows = await users_db.admin_list(f["search"], f["subscription_type"], 0, users_csv.MAX_EXPORT_ROWS, now, sort,
                                     f["status"], exact_email=False, tag=f["tag"])
    role = admin.get("role")
    for row in rows:  # write roles only, so nothing is hidden today; kept so a moderator could never get full emails
        row["email"] = email_for(role, row["email"])
    tags_by_user = await tags_db.tags_for_users([r["_id"] for r in rows])
    body = users_csv.users_csv(rows, tags_by_user, now)
    tag_name = ""
    if f["tag"]:
        found = await tags_db.get(f["tag"])
        tag_name = found["name"] if found else f["tag"]
    details = (f"{len(rows)} rows; search={f['search'] or ''}, plan={f['subscription_type'] or ''}, "
               f"status={f['status'] or ''}, tag={tag_name}, sort={sort}")
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action="users_exported",
                           details=details)
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{users_csv.export_filename(now)}"'})


class BulkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: List[str] = Field(min_length=1, max_length=MAX_BULK)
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
        if v is None:
            return v
        v = v.strip()
        limit = MAX_TITLE if info.field_name == "title" else MAX_MESSAGE
        if not 1 <= len(v) <= limit:
            raise ValueError(f"must be 1 to {limit} characters")
        return v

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


def _add_months(when: datetime, months: int) -> datetime:
    """`when` plus calendar months (UTC), the day clamped to the length of the month it lands in."""
    index = when.year * 12 + (when.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(when.day, calendar.monthrange(year, month)[1])
    return when.replace(year=year, month=month, day=day)


def _refuse(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": code, "message": message})


async def _extend(admin: dict, user: dict, months: int) -> None:
    """Add calendar months to a paid (non-trial) plan, as a gift (no money recorded)."""
    now = datetime.now(UTC)
    plan = effective_plan(user, now)
    if plan == "free" or is_trial(user, now):
        raise _refuse("not_paid", "Only people on a paid plan can be extended.")
    ends = user.get("subscription_expires_at")
    if ends is None:
        raise _refuse("lifetime", "This plan has no end date.")
    if ends.tzinfo is None:
        ends = ends.replace(tzinfo=UTC)
    await apply_plan(admin, user, plan, _add_months(ends.astimezone(UTC), months), amount_received_mmk=0)


async def _act(admin: dict, user: dict, body: BulkBody, tag: Optional[dict]) -> None:
    if body.action == "message":
        await send_person_message(admin, user, body.title, body.message, body.notification_type)
    elif body.action == "give_plan":
        ends = datetime.combine(body.until, time(23, 59, 59), tzinfo=_YANGON).astimezone(UTC)
        await apply_plan(admin, user, body.plan, ends, amount_received_mmk=0)
    elif body.action == "extend_plan":
        await _extend(admin, user, body.months)
    elif body.action == "add_tag":
        await admin_tags_routes.add_user_tag(admin, user, tag)
    else:
        await admin_tags_routes.remove_user_tag(admin, user, tag)


@router.post("/bulk")
async def bulk_action(body: BulkBody, admin: dict = Depends(require_admin_or_super)):
    """One action on up to 100 ticked people. Each person is handled on their own: one failing does not stop the rest."""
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
                failed.append({"id": user_id, "reason": "error", "message": str(e.detail)})
        except Exception:
            logger.exception("Bulk %s failed for %s", body.action, user_id)
            failed.append({"id": user_id, "reason": "error", "message": "Something went wrong for this person."})
    return {"done": done, "failed": failed}
