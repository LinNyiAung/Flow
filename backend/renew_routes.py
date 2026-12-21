"""Renew as before: one route for Upgrade requests and Renewals (spec 2026-12-21 round E, section 3, R6-R8).

POST /api/admin/users/{id}/renew (admin and up) gives the person the plan and months of their latest payment that
counts (renew_rule.offer), from the end of their current plan or from now. The panel sends back the months and the end
it showed (expected_end); under the person's row lock the offer is worked out again and must still match, so a plan
changed in the meantime, or a second click, renews nothing (409 changed). An empty amount records today's listed price
for exactly those months, as every grant does (R7: the last amount paid is never recorded by itself).
"""
from datetime import UTC, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field

import renew_rule
from admin_routes import apply_plan, payment_summary
from admin_utils import log_admin_action, require_admin_or_super
from sql import money as money_db
from sql import upgrade_requests as requests_db
from sql import users as users_db
from tz_utils import as_utc

router = APIRouter(prefix="/api/admin/users", tags=["admin", "users"])

LOG_NOTE = "renew as before"


class RenewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    months: int = Field(..., ge=1, le=renew_rule.MAX_MONTHS)  # the months the panel showed
    amount_received_mmk: Optional[int] = Field(None, ge=0, le=100_000_000)  # null: today's listed price
    expected_end: Optional[datetime] = None  # the offer's current_end the panel showed (null: from now)
    upgrade_request_id: Optional[str] = None  # the person's pending request this answers, when renewed from one


def _changed() -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
        "code": "changed", "message": "This person's plan changed. Reload and try again."})


def _not_offered() -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
        "code": "not_offered", "message": "Renew as before doesn't apply to this person now. Change the plan by hand."})


def _to_second(at: Optional[datetime]) -> Optional[datetime]:
    """UTC, cut to the whole second: the panel's JavaScript Date keeps milliseconds only, so the end it sends back may
    have lost the stored microseconds. A real change moves an end by months, never by less than a second."""
    at = as_utc(at)
    return at.replace(microsecond=0) if at is not None else None


def _same(o: Dict[str, Any], months: int, current_end: Optional[datetime]) -> bool:
    return o["months"] == months and _to_second(o["current_end"]) == _to_second(current_end)


def _renew_guard(o: Dict[str, Any], last: Optional[Dict[str, Any]], prices):
    """For apply_plan, under the person's row lock: the offer worked out again from the locked row must still exist
    (else 409 not_offered, ruling 10) and be the same plan, months and current end (else 409 changed: a renewal or plan
    change that got in first moves the end)."""
    def check(user: dict) -> None:
        again = renew_rule.offer(user, last, datetime.now(UTC), prices)
        if again is None:
            raise _not_offered()
        if again["plan"] != o["plan"] or not _same(again, o["months"], o["current_end"]):
            raise _changed()
    return check


@router.post("/{user_id}/renew")
async def renew_as_before(body: RenewBody, user_id: str = Path(...),
                          current_admin: dict = Depends(require_admin_or_super)):
    """Renew the person as before -> {plan, ends_at, payment}. 404 when the person (or the named request) is gone or
    held; 409 not_offered when "as before" doesn't apply (or the request asks for another plan); 409 changed when the
    months or the current end are not what the panel showed; 409 request_already_handled for a handled request."""
    user = await users_db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    last = (await money_db.latest_paid_payments([user_id])).get(user_id)
    prices = await money_db.load_prices()
    o = renew_rule.offer(user, last, datetime.now(UTC), prices)
    if o is None:
        raise _not_offered()
    if not _same(o, body.months, body.expected_end):
        raise _changed()

    request_id = body.upgrade_request_id
    if request_id is not None:
        request = await requests_db.get(request_id)
        if request is None or request["user_id"] != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upgrade request not found")
        if request["status"] != "pending":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "request_already_handled", "message": "This request was already handled."})
        if request["plan"] != o["plan"]:
            raise _not_offered()
        # Closed first, by a conditional update (the grant pattern): of two at once only one gets past here.
        if await requests_db.mark(request_id, "done", current_admin["_id"], datetime.now(UTC)) is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "request_already_handled", "message": "This request was already handled."})
    try:
        applied = await apply_plan(current_admin, user, o["plan"], o["new_end"], body.amount_received_mmk,
                                   upgrade_request_id=request_id, guard=_renew_guard(o, last, prices),
                                   months=o["months"], log_note=LOG_NOTE)
    except Exception:
        if request_id is not None:
            # The plan did not change: put the request back so it can be handled again, then report the real error.
            try:
                await requests_db.reopen(request_id)
            except Exception:
                pass
        raise
    if request_id is not None:
        await log_admin_action(
            admin_id=current_admin["_id"],
            admin_email=current_admin["email"],
            action="upgrade_request_granted",
            target_user_id=user_id,
            target_user_email=user["email"],
            details=f"{o['plan']} until {o['new_end'].date().isoformat()} ({LOG_NOTE})",
        )
    return {"plan": o["plan"], "ends_at": o["new_end"].isoformat(), "payment": payment_summary(applied["payment"])}
