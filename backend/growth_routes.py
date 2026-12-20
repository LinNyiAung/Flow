"""Admin Growth routes: the sign-up funnel (moderator and up) and its CSV download (super admin).
Spec: docs/superpowers/specs/2026-12-20-admin-step2-round-d-design.md section 2. The answers hold counts only: no email,
no name, no person id."""
from datetime import UTC, date, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Response

import growth
from admin_utils import log_admin_action, require_moderator_or_above, require_super_admin
from money_periods import add_months, month_label
from month_query import month_bounds, parse_month
from sql import growth as growth_db
from sql.trends import today_in_app_zone

router = APIRouter(prefix="/api/admin/growth", tags=["admin", "growth"])


async def _funnel(month: date, now: datetime) -> Dict[str, Any]:
    start, end = month_bounds(month)
    prev = add_months(month, -1)
    prev_start, prev_end = month_bounds(prev)
    today = today_in_app_zone(now)
    return {
        "month": month_label(month),
        "today": today.isoformat(),
        "steps": await growth_db.funnel_steps(start, end, now),
        "previous": {"month": month_label(prev), "steps": await growth_db.funnel_steps(prev_start, prev_end, now)},
        "first_entry_median_minutes": await growth_db.first_entry_median_minutes(start, end),
        "weeks": await growth_db.week_groups(growth.week_starts(today, 5), now),
    }


@router.get("/funnel")
async def funnel(month: Optional[str] = Query(None), admin: dict = Depends(require_moderator_or_above)):
    """The sign-up funnel of a Yangon month (default the last full month): each step's count and who had the chance to
    reach it, the month before for comparison, the median time to a first entry and the 5 newest weekly groups."""
    now = datetime.now(UTC)
    return await _funnel(parse_month(month, now, "last"), now)


@router.get("/funnel.csv")
async def funnel_csv(month: Optional[str] = Query(None), admin: dict = Depends(require_super_admin)):
    """The funnel as a CSV file (counts only). Logged as funnel_exported."""
    now = datetime.now(UTC)
    chosen = parse_month(month, now, "last")
    body = growth.funnel_csv(await _funnel(chosen, now))
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action="funnel_exported",
                           details=month_label(chosen))
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{growth.funnel_filename(chosen)}"',
                             "Cache-Control": "no-store"})
