"""Admin API for plans: every plan's per-feature limits, monthly AI cost cap and price in kyat, the upgrade contact texts
and the owner's own contact details (email, Viber, Telegram, Facebook page, Messenger), and the users' upgrade
requests (at the end of this file).

Moderators can view; admins and super admins can change. A change applies in this process at once and in
other workers within a minute (plans.store refreshes every 60 s). Every change is written to the admin action log and,
with its before and after values, to the change history (settings_changes_service), from where it can be undone.
"""
from datetime import datetime, timedelta, UTC
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt

from sqlalchemy.exc import IntegrityError

import money_pricing
import renew_rule
import settings_changes_service
from admin_routes import apply_plan, payment_summary
from admin_utils import (WRITE_ROLES, email_for, log_admin_action, require_admin_or_super,
                         require_moderator_or_above)
from assign_routes import AssigneeBody, assign_log_text, assignee_for, assignee_out, not_assignable
from plans import store
from plans.access import effective_plan, is_trial
from plans.catalog import PLAN_RANK, Limit
from tz_utils import as_utc
from subscription_service import notify_upgrade_request_declined
from sql import admins as admins_db
from sql import money as money_db
from sql import upgrade_requests as requests_db
from sql import users as users_db
from sql.db import transaction

router = APIRouter(prefix="/api/admin/plans", tags=["admin", "plans"])


# ==================== MODELS ====================
# Shape and basic types only; what values are allowed (modes, periods, ranges, completeness) is decided by
# plans.store.save, so a bad request gets one readable 422 message.

class LimitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str
    quota: Optional[StrictInt] = None
    period: Optional[str] = None


class PlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limits: Dict[str, LimitBody]
    cost_cap_usd: StrictFloat
    # Whole kyat; null: not set. Left out of every plan (an older admin panel): the prices stay as they are.
    price_monthly_mmk: Optional[StrictInt] = None
    price_yearly_mmk: Optional[StrictInt] = None
    # Family limits (whole numbers, 0 to 50; plans.store.save checks the range). Left out or null: that plan's stored
    # value stays as it is (an older admin panel).
    family_max_members: Optional[StrictInt] = None
    family_max_placeholders: Optional[StrictInt] = None


class ContactBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    en: str
    my: str


class OwnerContactBody(BaseModel):
    """The owner's own email, Viber number, Telegram number or username, Facebook page link and Messenger link;
    "" clears one. plans.store.save validates them. Telegram, Facebook and Messenger came later: one left out (an older
    admin panel still open) keeps its stored value (only the fields sent are passed on, model_fields_set)."""
    model_config = ConfigDict(extra="forbid")
    email: str
    viber: str
    telegram: str = ""
    facebook: str = ""
    messenger: str = ""


class PlansBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plans: Dict[str, PlanBody]
    upgrade_contact: ContactBody
    # Left out: the owner's contact details all stay as they are.
    owner_contact: Optional[OwnerContactBody] = None
    # R17: the newest Plans change when the page loaded (GET's head_change_id); a newer one refuses the save (409
    # changed_since). Sent as null: the page saw no change yet. Left out (an older panel): no check.
    base_change_id: Optional[str] = None
    # GET's own field, sent back by a caller that PUTs what it read: ignored (it is not a base check).
    head_change_id: Optional[str] = None


# ==================== HELPERS ====================

def _after_of(body: PlansBody, stored: dict) -> dict:
    """Ruling 26: the whole snapshot to store, from the database's snapshot and the body. The limits, cost caps and
    upgrade contact are the body's (a plan or feature left out is a validation error); prices: the body's once any
    plan sends a price field (a plan without them has none), else the stored ones; a family limit left out or null
    keeps the stored value; an owner contact field left out keeps the stored value."""
    sends_prices = any({"price_monthly_mmk", "price_yearly_mmk"} & p.model_fields_set for p in body.plans.values())
    plans = {}
    for plan, p in body.plans.items():
        kept = stored["plans"].get(plan) or {}
        plans[plan] = {
            "limits": {f: lim.model_dump() for f, lim in p.limits.items()},
            "cost_cap_usd": p.cost_cap_usd,
            "price_monthly_mmk": p.price_monthly_mmk if sends_prices else kept.get("price_monthly_mmk"),
            "price_yearly_mmk": p.price_yearly_mmk if sends_prices else kept.get("price_yearly_mmk"),
            "family_max_members": (kept.get("family_max_members") if p.family_max_members is None
                                   else p.family_max_members),
            "family_max_placeholders": (kept.get("family_max_placeholders") if p.family_max_placeholders is None
                                        else p.family_max_placeholders),
        }
    owner = dict(stored["owner_contact"])
    if body.owner_contact is not None:
        owner.update(body.owner_contact.model_dump(include=body.owner_contact.model_fields_set))
    return {"plans": plans, "upgrade_contact": body.upgrade_contact.model_dump(), "owner_contact": owner}


# ==================== ROUTES ====================

@router.get("")
async def get_plans(current_admin: dict = Depends(require_moderator_or_above)):
    """Every plan's limits, cost cap and prices, the upgrade contact texts and the owner's contact details, as the
    database holds them, and head_change_id (the newest Plans change, the page's base_change_id). The head is read
    first: a save between the two reads gives an older base, which only refuses a save, never lets a stale one by."""
    head = await settings_changes_service.head_id("plans")
    return {**await store.stored_snapshot(), "head_change_id": head}


@router.put("")
async def put_plans(body: PlansBody, current_admin: dict = Depends(require_admin_or_super)):
    """Replace all plans' limits, cost caps and the upgrade contact (and the owner's contact details when
    `owner_contact` is sent, and every plan's prices when any plan sends a price field, and the family limits any plan
    sends) -> the GET shape plus change_id (null when nothing changed). 409 changed_since for a stale base_change_id;
    422 carries the validation message. Logged plans_update when something changed."""
    after, row = await settings_changes_service.save_plans(
        lambda stored: _after_of(body, stored), current_admin, base_change_id=body.base_change_id,
        check_base="base_change_id" in body.model_fields_set)
    if row is not None:
        await log_admin_action(
            admin_id=current_admin["_id"],
            admin_email=current_admin["email"],
            action="plans_update",
            details=row["summary"],
        )
    head = row["id"] if row is not None else await settings_changes_service.head_id("plans")
    return {**after, "head_change_id": head, "change_id": row["id"] if row is not None else None}


@router.get("/changes")
async def list_plan_changes(skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                            current_admin: dict = Depends(require_moderator_or_above)):
    """Plans' change history, newest first: {items, total, head_change_id, history_start} (spec section 6)."""
    return await settings_changes_service.change_list(("plans",), current_admin.get("role"), skip, limit)


@router.post("/changes/{change_id}/undo")
async def undo_plan_change(change_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """Put a Plans change's earlier values back as a new change -> that change. 404 (gone, or not a Plans change),
    409 changed_since / use_end_now, 422 when the values no longer pass validation."""
    return await settings_changes_service.undo(change_id, current_admin, areas=("plans",))


# ==================== UPGRADE REQUESTS ====================
# Users ask for Plus or Pro from the app (POST /api/plan/upgrade-request); the owner sees the requests here, changes
# the user's plan by hand (which marks the request done by itself, see admin_routes.update_user_subscription) or
# dismisses it. Moderators can view; admins and super admins can handle.

requests_router = APIRouter(prefix="/api/admin/upgrade-requests", tags=["admin", "plans"])


def grant_until(user: dict, plan: str, billing: Optional[str], now: datetime) -> datetime:
    """When a granted request's plan should end: 30 days ("month" or no billing) or 365 days ("year") after the base.
    The base is the person's current end date when they hold a paid plan, not on a trial, of at least the requested
    rank, that is still running (a renewal adds to it); otherwise now."""
    base = now
    have = effective_plan(user, now)
    ends = user.get("subscription_expires_at")
    if (have != "free" and not is_trial(user, now) and PLAN_RANK[have] >= PLAN_RANK[plan]
            and ends is not None and as_utc(ends) > now):
        base = as_utc(ends)
    return base + timedelta(days=365 if billing == "year" else 30)


def _request_row(row: dict, role: str = "super_admin", last_payment: Optional[dict] = None,
                 prices: Optional[money_pricing.Prices] = None) -> dict:
    """A request as the list shows it. For an admin or super admin it carries quoted_price_mmk (the price the person
    was shown when they sent it, R26), price_now_mmk (today's for the same plan and billing) and, on a pending renewal,
    renew_as_before (renew_rule.offer from `last_payment`, their latest payment that counts, and `prices`, from
    sql.money.load_prices; null when not offered). A moderator gets all three null (no kyat, no write)."""
    kyat = role in WRITE_ROLES
    plan = effective_plan({"subscription_type": row["subscription_type"],
                           "subscription_expires_at": row["subscription_expires_at"]})
    on_trial = plan != "free" and is_trial({"trial_ends_at": row["trial_ends_at"]})
    # A renewal: a pending request for the paid plan the user has now (not a trial, which asks to buy the plan it is
    # trying). Worked out when the list is read; a handled request is never marked, since by then the user usually
    # has the plan they asked for whether it was a renewal or an upgrade.
    is_renewal = row["status"] == "pending" and not on_trial and plan == row["plan"]
    out = {
        "id": row["_id"],
        "user_id": row["user_id"],
        "name": row["user_name"],
        "email": email_for(role, row["user_email"]),
        "current_plan": plan,
        "is_trial": on_trial,
        # When the trial ends, for "On trial until {date}" in the admin panel; null when the user is not on a trial.
        "trial_ends_at": row["trial_ends_at"].isoformat() if on_trial else None,
        "requested_plan": row["plan"],
        "is_renewal": is_renewal,
        "note": row["note"],
        # The number the user gave for the owner to contact them on Viber; null: contact them by their account email.
        "viber_number": row["viber_number"],
        # "month" / "year": the price the user picked; null when the plan had no price shown.
        "billing": row["billing"],
        "created_at": row["created_at"].isoformat(),
        "status": row["status"],
        "handled_at": row["handled_at"].isoformat() if row["handled_at"] else None,
        # Who is on it ({id, name}); null when unassigned or that admin is gone. A handled request keeps it as history.
        "assigned_to": assignee_out(row),
        "quoted_price_mmk": row.get("quoted_price_mmk") if kyat else None,
        # Today's listed price for the plan and billing the request names (plans.store); null without billing.
        "price_now_mmk": money_pricing.billing_price_mmk(store.prices(row["plan"]), row["billing"]) if kyat else None,
    }
    if row["status"] == "pending":
        now = datetime.now(UTC)
        # What the one-click grant would set the plan's end to, for the panel's "Grant until" button.
        out["grant_until"] = grant_until(row, row["plan"], row["billing"], now).isoformat()
        if is_renewal:
            out["renew_as_before"] = (renew_rule.offer_json(renew_rule.offer(row, last_payment, now, prices))
                                      if kyat and prices is not None else None)
    return out


async def _request_rows(rows: List[dict], role: Optional[str]) -> List[dict]:
    """_request_row for each row, with the latest payments of the page's pending people and the prices read once (not
    for a moderator, who gets no kyat)."""
    pending = [r["user_id"] for r in rows if r["status"] == "pending"]
    lasts: Dict[str, dict] = {}
    prices = None
    if role in WRITE_ROLES and pending:
        lasts = await money_db.latest_paid_payments(pending)
        prices = await money_db.load_prices()
    return [_request_row(r, role, lasts.get(r["user_id"]), prices) for r in rows]


def _already_handled() -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT,
                         detail={"code": "request_already_handled", "message": "This request was already handled."})


def _can_be_assigned(admin: dict) -> bool:
    return admin.get("role") in admins_db.ASSIGNABLE_ROLES


@requests_router.get("")
async def list_upgrade_requests(
    status_filter: Literal["pending", "done", "dismissed"] = Query("pending", alias="status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    mine: bool = Query(False),
    current_admin: dict = Depends(require_moderator_or_above),
):
    """Requests in one status (default pending), each with the user's name, email, current effective plan and
    assignee. mine=true: only those assigned to the caller (403 for a moderator, who is never assigned)."""
    if mine and not _can_be_assigned(current_admin):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Moderators are never assigned upgrade requests")
    rows = await requests_db.list_with_users(status_filter, skip, limit,
                                             assigned_to=current_admin["_id"] if mine else None)
    return await _request_rows(rows, current_admin.get("role"))


@requests_router.get("/counts")
async def upgrade_request_counts(current_admin: dict = Depends(require_moderator_or_above)):
    """For the tabs: {pending, mine} -- mine is the caller's pending requests, null for a moderator."""
    return {"pending": await requests_db.count_pending(),
            "mine": await requests_db.count_pending_assigned(current_admin["_id"])
            if _can_be_assigned(current_admin) else None}


@requests_router.put("/{request_id}/assignee")
async def set_upgrade_request_assignee(body: AssigneeBody, request_id: str = Path(...),
                                       current_admin: dict = Depends(require_admin_or_super)):
    """Assign a pending request to an admin or super admin, or unassign it (admin_id null) -> the row as the list shows
    it. 422 not_assignable; 404 when the request or its person is gone (or held); 409 request_already_handled once it
    is done or dismissed (it keeps its assignee). Assigning the same admin again changes and logs nothing."""
    request = await requests_db.get(request_id)
    user = await users_db.get_user(request["user_id"]) if request else None
    if not request or not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upgrade request not found")
    try:
        # One transaction: the assignee's row is read FOR SHARE (assignee_for), so a demotion at the same moment can't
        # leave a moderator assigned.
        async with transaction():
            assignee = await assignee_for(body)
            outcome, _ = await requests_db.set_assignee(request_id, body.admin_id, datetime.now(UTC))
    except IntegrityError:  # that admin was deleted in the meantime
        raise not_assignable()
    if outcome == "missing":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upgrade request not found")
    if outcome == "handled":
        raise _already_handled()
    if outcome == "changed":
        await log_admin_action(
            admin_id=current_admin["_id"],
            admin_email=current_admin["email"],
            action="upgrade_request_assigned",
            target_user_id=user["_id"],
            target_user_email=user["email"],
            details=assign_log_text(assignee),
        )
    row = await requests_db.get_listed(request_id)
    if row is None:  # its person was held in the meantime
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upgrade request not found")
    return (await _request_rows([row], current_admin.get("role")))[0]


async def _handle(request_id: str, new_status: str, action: str, current_admin: dict) -> dict:
    request = await requests_db.get(request_id)
    # The person is read first: a held person's request (an admin's delete, account_hold) is hidden like the person,
    # and stays pending so it comes back on a restore.
    user = await users_db.get_user(request["user_id"]) if request else None
    if not request or not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upgrade request not found")
    row = await requests_db.mark(request_id, new_status, current_admin["_id"], datetime.now(UTC))
    if row is None:  # handled in the meantime, or already handled
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This request has already been handled")
    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action=action,
        target_user_id=request["user_id"],
        target_user_email=user["email"],
        details=f"Upgrade request for {request['plan']}: {new_status}",
    )
    # A dismissal is the one answer the user is not otherwise shown (an admin plan change tells them itself; "done" is
    # bookkeeping), so tell them. Never fails the call.
    if new_status == "dismissed":
        await notify_upgrade_request_declined(user, request["plan"])
    return {"id": row["_id"], "status": row["status"], "handled_at": row["handled_at"].isoformat()}


@requests_router.post("/{request_id}/done")
async def mark_upgrade_request_done(request_id: str = Path(...),
                                    current_admin: dict = Depends(require_admin_or_super)):
    """The owner has dealt with the request (for instance by changing the user's plan by hand)."""
    return await _handle(request_id, "done", "upgrade_request_done", current_admin)


@requests_router.post("/{request_id}/dismiss")
async def dismiss_upgrade_request(request_id: str = Path(...),
                                  current_admin: dict = Depends(require_admin_or_super)):
    """Turn the request down without changing the user's plan."""
    return await _handle(request_id, "dismissed", "upgrade_request_dismissed", current_admin)


class GrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expires_at: Optional[datetime] = None
    amount_received_mmk: Optional[int] = Field(None, ge=0, le=100_000_000)


@requests_router.post("/{request_id}/grant")
async def grant_upgrade_request(request_id: str = Path(...), body: Optional[GrantBody] = None,
                                current_admin: dict = Depends(require_admin_or_super)):
    """Give the person the plan they asked for, until `expires_at` (default: grant_until), and close the request."""
    request = await requests_db.get(request_id)
    if not request:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upgrade request not found")
    if request["status"] != "pending":
        raise _already_handled()
    user = await users_db.get_user(request["user_id"])
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    now = datetime.now(UTC)
    # A grant only ever gives or extends: never a lower plan than the person has, never an end date on a plan without one.
    have = effective_plan(user, now)
    if have != "free" and not is_trial(user, now):
        if PLAN_RANK[have] > PLAN_RANK[request["plan"]]:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "grant_would_downgrade",
                "message": "This person already has a higher plan. Change it on the Users tab if you mean to."})
        if user.get("subscription_expires_at") is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "grant_no_end_date",
                "message": "This person's plan has no end date. Change it on the Users tab if you mean to."})
    expires_at = body.expires_at if body and body.expires_at else None
    if expires_at is None:
        expires_at = grant_until(user, request["plan"], request["billing"], now)
    elif as_utc(expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="The end date must be in the future")
    # Closed first, by a conditional update: of two grants at once only one gets past here, so the plan is extended once.
    row = await requests_db.mark(request_id, "done", current_admin["_id"], now)
    if row is None:
        raise _already_handled()
    try:
        applied = await apply_plan(current_admin, user, request["plan"], expires_at,
                                   body.amount_received_mmk if body else None, upgrade_request_id=request_id)
    except Exception:
        # The plan did not change: put the request back so it can be granted again, then report the real error.
        try:
            await requests_db.reopen(request_id)
        except Exception:
            pass
        raise
    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="upgrade_request_granted",
        target_user_id=user["_id"],
        target_user_email=user["email"],
        details=f"{request['plan']} until {as_utc(expires_at).date().isoformat()}",
    )
    fresh = await users_db.get_user(user["_id"])
    assignee = await admins_db.get_admin_by_id(row["assigned_to"]) if row.get("assigned_to") else None
    return {**_request_row({**row, "user_name": fresh["name"], "user_email": fresh["email"],
                            "subscription_type": fresh["subscription_type"],
                            "subscription_expires_at": fresh.get("subscription_expires_at"),
                            "trial_ends_at": fresh.get("trial_ends_at"),
                            "assignee_name": assignee["name"] if assignee else None}),
            "payment": payment_summary(applied["payment"])}
