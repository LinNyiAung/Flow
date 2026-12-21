"""Admin API for scheduled plan changes (spec section 7): list, create, cancel and End now. The minute job that starts and
ends them is plan_schedules_service.run_due (scheduler job `plan_schedules`).

Moderators can view; admins and super admins can schedule, cancel and end a change without a price; one with a price
needs a super admin (R25, ruling 36).
"""
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import Field

import plan_schedules_service as service
from admin_utils import require_admin_or_super, require_moderator_or_above
from plans_admin_routes import PlansBody, _after_of

router = APIRouter(prefix="/api/admin/plans/schedules", tags=["admin", "plans"])


class ScheduleBody(PlansBody):
    """Ruling 35: the whole edited Plans form (PlansBody) plus the schedule's name, its start (a date and time with its
    offset; the panel sends Yangon +06:30) and its optional last day (a date)."""
    name: str = Field(..., min_length=1, max_length=60)
    starts_at: datetime
    last_day: Optional[date] = None


@router.get("")
async def list_schedules(current_admin: dict = Depends(require_moderator_or_above)):
    """{items}: scheduled and running schedules, plus those that finished in the last 90 days (emails masked for a
    moderator)."""
    return await service.list_items(current_admin.get("role"))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_schedule(body: ScheduleBody, current_admin: dict = Depends(require_admin_or_super)):
    """Schedule the fields of the form that differ from the values saved now -> the schedule. 422 (dates,
    not_schedulable, no_changes, the store's message), 409 changed_since (base_change_id sent and not the newest Plans
    change, as PUT /plans; left out: no check), 409 schedule_overlap, 403 price_needs_super_admin."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The name can't be empty")
    row = await service.create(name, body.starts_at, body.last_day, lambda stored: _after_of(body, stored),
                               current_admin, check_base="base_change_id" in body.model_fields_set,
                               base_change_id=body.base_change_id)
    return service.item_out(row, current_admin.get("role"))


@router.post("/{schedule_id}/cancel")
async def cancel_schedule(schedule_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """Cancel a schedule that hasn't started (nothing changes) -> the schedule. 404, 409 not_scheduled, 403."""
    row = await service.cancel(schedule_id, current_admin)
    return service.item_out(row, current_admin.get("role"))


@router.post("/{schedule_id}/end-now")
async def end_schedule_now(schedule_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """End a running schedule at once (the fields still at its value go back) -> the schedule (`ended`, or `failed`
    with the reason when putting back only some fields would break the price rules). 404, 409 not_running, 403."""
    row = await service.end_now(schedule_id, current_admin)
    return service.item_out(row, current_admin.get("role"))
