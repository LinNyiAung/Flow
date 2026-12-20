"""Admin Growth routes: the sign-up funnel (moderator and up) and its CSV download (super admin); renewals and
conversion, the ending and lapsed lists (moderator and up) and the renewals CSV download (super admin).
Spec: docs/superpowers/specs/2026-12-20-admin-step2-round-d-design.md sections 2 and 3. The funnel holds counts only: no
email, no name, no person id. The lists give emails through email_for (masked for moderators) and kyat (monthly_mmk)
only to a super admin."""
from datetime import UTC, date, datetime, timedelta
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

import growth
import money_pricing
import renew_rule
import tunables
import users_csv
from admin_utils import email_for, log_admin_action, require_moderator_or_above, require_super_admin
from money_periods import add_months, month_label, month_start_of
from month_query import month_bounds, parse_month
from sql import growth as growth_db
from sql import money as money_db
from sql.trends import today_in_app_zone

router = APIRouter(prefix="/api/admin/growth", tags=["admin", "growth"])

ENDING_DAYS = (7, 14, 30)  # the ending list's windows (a plain int query: FastAPI's Literal[7, 14, 30] refuses "7")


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


# ------------------------------------------------------------------------------------------------ renewals & conversion
def _is_super(admin: dict) -> bool:
    return admin.get("role") == "super_admin"


def _iso_day(at: Optional[datetime]) -> Optional[str]:
    return None if at is None else today_in_app_zone(at).isoformat()


async def _trial_rate(first: date, last: date, now: datetime) -> Optional[float]:
    """paid / joined for the people who signed up from the month `first` to the month `last`, inclusive."""
    counts = await growth_db.trial_to_paid(month_bounds(first)[0], month_bounds(last)[1], now)
    return growth.share(counts["paid"], counts["joined"])


async def _trial_to_paid(month: date, now: datetime) -> Dict[str, Any]:
    """The 3 months ending with `month` (from / to as Yangon dates, to the month's last day) and the 3 before."""
    first = add_months(month, -2)
    counts = await growth_db.trial_to_paid(month_bounds(first)[0], month_bounds(month)[1], now)
    return {"from": first.isoformat(), "to": (add_months(month, 1) - timedelta(days=1)).isoformat(), **counts,
            "rate": growth.share(counts["paid"], counts["joined"]),
            "previous_rate": await _trial_rate(add_months(month, -5), add_months(month, -3), now)}


async def _paid_over_time(now: datetime) -> Dict[str, Any]:
    """The 12 months ending with the current Yangon month, each counted at its end (the next month's start; now for the
    current month, so_far). A month that ends before the plan history began has plus and pro None (R10)."""
    current = month_start_of(now)
    months = [add_months(current, i - 11) for i in range(12)]
    instants = [now if m == current else month_bounds(m)[1] for m in months]
    start = await growth_db.history_start()
    counts = await growth_db.paid_counts_at(instants)
    out = []
    for m, at, c in zip(months, instants, counts):
        known = start is not None and at >= start
        out.append({"month": month_label(m), "plus": c["plus"] if known else None, "pro": c["pro"] if known else None,
                    "so_far": m == current})
    return {"history_start": _iso_day(start), "months": out}


@router.get("/renewals")
async def renewals(month: Optional[str] = Query(None), admin: dict = Depends(require_moderator_or_above)):
    """Renewals and conversion of a Yangon month (default the last full month): the renewal rate and the month before,
    trial to paid for the 3 months ending with it, plans ending in 7 days, people back on Free in the last 30 days, paid
    people over the last 12 months and the reminder rows. Kyat (ending_7d.monthly_mmk) only for a super admin."""
    now = datetime.now(UTC)
    chosen = parse_month(month, now, "last")
    start, end = month_bounds(chosen)
    prev = add_months(chosen, -1)
    prev_start, prev_end = month_bounds(prev)
    week = growth.ending_until(now, 7)
    return {
        "month": month_label(chosen),
        "grace_days": growth.GRACE_DAYS,
        "renewal": await growth_db.renewal_counts(start, end, now),
        "renewal_previous": {"month": month_label(prev), **await growth_db.renewal_counts(prev_start, prev_end, now)},
        "trial_to_paid": await _trial_to_paid(chosen, now),
        "trial_days": tunables.get("trial_days"),
        "ending_7d": {"count": (await growth_db.ending(now, week, 0, 1))[1],
                      "monthly_mmk": await growth_db.ending_monthly_mmk(now, week) if _is_super(admin) else None},
        "back_on_free_30d": (await growth_db.lapsed(growth.lapsed_since(now, 30), now, 0, 1))[1],
        "paid_over_time": await _paid_over_time(now),
        "reminders": {"month": month_label(chosen), "ends_soon_days": tunables.get("ends_soon_days"),
                      "rows": await growth_db.reminder_counts(start, end, now)},
    }


def _check_ending_days(days: int) -> None:
    if days not in ENDING_DAYS:
        raise HTTPException(status_code=422, detail="days must be 7, 14 or 30")


def _renew_as_before(row: Dict[str, Any], admin: dict, now: datetime, last: Optional[Dict[str, Any]],
                     prices: Optional[money_pricing.Prices]) -> Optional[Dict[str, Any]]:
    """Renew as before for an ending row (its period's plan and end as the person's plan): null for a moderator (no
    write); the two kyat amounts null unless super admin (Round D R1)."""
    if prices is None:
        return None
    user = {"subscription_type": row["plan"], "subscription_expires_at": row["ends_at"], "trial_ends_at": None}
    return renew_rule.offer_json(renew_rule.offer(user, last, now, prices), kyat=_is_super(admin))


def _ending_item(row: Dict[str, Any], admin: dict, now: datetime, last: Optional[Dict[str, Any]] = None,
                 prices: Optional[money_pricing.Prices] = None) -> Dict[str, Any]:
    return {"user_id": row["user_id"], "name": row["name"], "email": email_for(admin.get("role"), row["email"]),
            "plan": row["plan"], "ends_at": row["ends_at"], "days_left": growth.days_left(row["ends_at"], now),
            "status": growth.ending_status(row["plan"], row["pending_plan"], row["reminder_soon_at"],
                                           row["reminder_last_at"]),
            "monthly_mmk": row["price_monthly_mmk"] if _is_super(admin) else None,
            "renew_as_before": _renew_as_before(row, admin, now, last, prices)}


@router.get("/ending")
async def ending_list(days: int = Query(7), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                      admin: dict = Depends(require_moderator_or_above)):
    """Open paid plans ending in the next `days` Yangon days (7, 14 or 30: days_left at most `days`), soonest first.
    Emails through email_for; kyat (each plan's monthly price and the total) only for a super admin. Each item has
    renew_as_before (renew_rule.offer; null for a moderator, its kyat null unless super admin)."""
    _check_ending_days(days)
    now = datetime.now(UTC)
    until = growth.ending_until(now, days)
    rows, total = await growth_db.ending(now, until, skip, limit)
    lasts: Dict[str, Dict[str, Any]] = {}
    prices = None
    if admin.get("role") in ("admin", "super_admin") and rows:
        lasts = await money_db.latest_paid_payments([r["user_id"] for r in rows])
        prices = await money_db.load_prices()
    return {"items": [_ending_item(r, admin, now, lasts.get(r["user_id"]), prices) for r in rows], "total": total,
            "monthly_mmk": await growth_db.ending_monthly_mmk(now, until) if _is_super(admin) else None}


@router.get("/lapsed")
async def lapsed_list(days: int = Query(30, ge=1, le=90), skip: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=200), admin: dict = Depends(require_moderator_or_above)):
    """The people back on Free whose last paid plan really ended in the last `days` Yangon days (from the start of the
    day `days` days ago), newest end first. Emails through email_for."""
    now = datetime.now(UTC)
    rows, total = await growth_db.lapsed(growth.lapsed_since(now, days), now, skip, limit)
    role = admin.get("role")
    return {"items": [{"user_id": r["user_id"], "name": r["name"], "email": email_for(role, r["email"]),
                       "was_on": r["was_on"], "ended_at": r["ended_at"], "paid_months": r["paid_months"]}
                      for r in rows],
            "total": total}


@router.get("/renewals.csv")
async def renewals_csv(kind: Literal["ending", "lapsed"] = Query("ending", alias="list"),
                       days: int = Query(7, ge=1, le=90), admin: dict = Depends(require_super_admin)):
    """The ending list (days 7, 14 or 30) or the lapsed list (days 1-90) as a CSV file with full emails (R17), at most
    MAX_EXPORT_ROWS rows (`X-Truncated: 1` beyond). Logged as renewals_exported."""
    if kind == "ending":
        _check_ending_days(days)
    now = datetime.now(UTC)
    cap = users_csv.MAX_EXPORT_ROWS
    if kind == "ending":
        rows: List[Dict[str, Any]] = (await growth_db.ending(now, growth.ending_until(now, days), 0, cap + 1))[0]
    else:
        rows = (await growth_db.lapsed(growth.lapsed_since(now, days), now, 0, cap + 1))[0]
    truncated = len(rows) > cap
    rows = rows[:cap]
    body = growth.renewals_csv(kind, rows, days, now)
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action="renewals_exported",
                           details=f"{kind}, {days} days, {len(rows)} rows{' (cut at the limit)' if truncated else ''}")
    headers = {"Content-Disposition": f'attachment; filename="{growth.renewals_filename(kind, days, now)}"',
               "Cache-Control": "no-store"}  # full emails: never kept by a cache
    if truncated:
        headers["X-Truncated"] = "1"
    return Response(content=body, media_type="text/csv; charset=utf-8", headers=headers)
