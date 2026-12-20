"""Growth arithmetic (pure: no database): the sign-up funnel's shares, Monday weeks, when a week's share is final and
its CSV; the renewal constants and rate, days left, an ending plan's status and the renewals CSV.
Weeks and days are Asia/Yangon. Spec: docs/superpowers/specs/2026-12-20-admin-step2-round-d-design.md sections 1-3."""
import csv
import io
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

import users_csv
from plans.catalog import PLAN_RANK
from tz_utils import DEFAULT_APP_TIMEZONE

_ZONE = ZoneInfo(DEFAULT_APP_TIMEZONE)

# Up for renewal (spec section 1, R8): a new paid period renews an old one when it starts from EARLY_DAYS before the old
# one's end to GRACE_DAYS after it; a period replaced more than EARLY_DAYS before its end is a plan change, not up for
# renewal.
GRACE_DAYS = 14
EARLY_DAYS = 30

EndingStatus = Literal["asked_upgrade", "asked_renew", "reminded_last", "reminded", "none"]
RenewalsList = Literal["ending", "lapsed"]

STEP_IDS = ("signed_up", "verified", "first_entry", "budget_or_goal", "active_week1", "active_after_30")
STEP_LABELS = {
    "signed_up": "Signed up",
    "verified": "Verified their email",
    "first_entry": "Added a first entry",
    "budget_or_goal": "Set a budget or goal",
    "active_week1": "Active on 3 or more days in the first week",
    "active_after_30": "Still active after 30 days",
}


def share(n: int, of: int) -> Optional[float]:
    """n out of `of` as a 4-decimal fraction; None when nobody could have."""
    return None if of == 0 else round(n / of, 4)


def week_starts(today: date, n: int = 5) -> List[date]:
    """The Mondays of the `n` newest weeks, newest first, the current week first."""
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(days=7 * i) for i in range(n)]


def week_share_ready(week_start: date, k: int, now: datetime) -> bool:
    """True once everyone who joined in the week has finished their week k: Yangon midnight of the week's start plus
    7 days plus 7k days has passed."""
    end = week_start + timedelta(days=7 + 7 * k)
    return datetime(end.year, end.month, end.day, tzinfo=_ZONE) <= now


def funnel_filename(month: date) -> str:
    return f"toe-pwar-funnel-{month.year:04d}-{month.month:02d}.csv"


def _fraction(value: Optional[float]) -> str:
    return "" if value is None else f"{value:.4f}"


def funnel_csv(data: Dict[str, Any]) -> bytes:
    """The funnel answer as a CSV: Step, People, Of, Share for the month and the month before, then the weekly groups.
    Counts only, no person. `\\r\\n` line ends, UTF-8 with a BOM, every text cell through safe_cell."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")

    def steps_block(month: str, steps: List[Dict[str, Any]]) -> None:
        writer.writerow([users_csv.safe_cell(f"Joined in {month}")])
        writer.writerow(["Step", "People", "Of", "Share"])
        for s in steps:
            writer.writerow([users_csv.safe_cell(STEP_LABELS.get(s["id"], s["id"])), s["count"], s["counted"],
                             _fraction(share(s["count"], s["counted"]))])
        writer.writerow([])

    steps_block(data["month"], data["steps"])
    steps_block(data["previous"]["month"], data["previous"]["steps"])
    writer.writerow(["Joined week of", "People", "Week 1", "Week 2", "Week 3", "Week 4"])
    for w in data["weeks"]:
        writer.writerow([users_csv.safe_cell(w["week_start"]), w["people"]] + [_fraction(s) for s in w["shares"]])
    return out.getvalue().encode("utf-8-sig")


# ------------------------------------------------------------------------------------------------ renewals & conversion
def renewal_rate(renewed: int, lapsed: int) -> Optional[float]:
    """Renewed out of renewed + lapsed (waiting ones are left out); None when both are 0."""
    return share(renewed, renewed + lapsed)


def _yangon_day(at: datetime) -> date:
    return at.astimezone(_ZONE).date()


def days_left(ends_at: datetime, now: datetime) -> int:
    """Whole Yangon days from today to the end day (0: it ends today)."""
    return (_yangon_day(ends_at) - _yangon_day(now)).days


def _day_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=_ZONE)


def ending_until(now: datetime, days: int) -> datetime:
    """The ending lists' bound: Yangon midnight after the day `days` days from today, so a plan with days_left <= days
    is in (ends_at < this)."""
    return _day_start(_yangon_day(now) + timedelta(days=days + 1))


def lapsed_since(now: datetime, days: int) -> datetime:
    """The lapsed lists' bound: Yangon midnight starting the day `days` days before today (real end >= this)."""
    return _day_start(_yangon_day(now) - timedelta(days=days))


def ending_status(plan: str, pending_plan: Optional[str], soon_at: Optional[datetime],
                  last_at: Optional[datetime]) -> EndingStatus:
    """An ending plan's status, the first that applies: a pending upgrade request for a higher plan (asked_upgrade) or
    for the same or a lower one (asked_renew), then the period's last-day reminder stamp, then its ends-soon stamp."""
    if pending_plan:
        return "asked_upgrade" if PLAN_RANK.get(pending_plan, 0) > PLAN_RANK.get(plan, 0) else "asked_renew"
    if last_at is not None:
        return "reminded_last"
    if soon_at is not None:
        return "reminded"
    return "none"


STATUS_LABELS = {
    "asked_renew": "Asked to renew",
    "reminded_last": "Last-day reminder sent",
    "reminded": "Reminder sent",
    "none": "No reminder yet",
}


def _plan_label(plan: Optional[str]) -> str:
    return (plan or "").capitalize()


def _status_label(row: Dict[str, Any]) -> str:
    status = ending_status(row["plan"], row.get("pending_plan"), row.get("reminder_soon_at"), row.get("reminder_last_at"))
    if status == "asked_upgrade":
        return f"Asked for {_plan_label(row['pending_plan'])}"
    return STATUS_LABELS[status]


def renewals_filename(kind: RenewalsList, days: int, now: datetime) -> str:
    """`toe-pwar-renewals-ending-7-days-YYYY-MM-DD.csv` / `toe-pwar-renewals-lapsed-30-days-...` (today in Yangon)."""
    return f"toe-pwar-renewals-{kind}-{days}-days-{_yangon_day(now).isoformat()}.csv"


def renewals_csv(kind: RenewalsList, rows: List[Dict[str, Any]], days: int, now: datetime) -> bytes:
    """The ending list (Name, Email, Plan, Ends, Days left, Status) or the lapsed list (Name, Email, Was on, Ended, Paid
    months) as a CSV, rows from sql.growth.ending / lapsed with full emails. Dates are Yangon days. `days` is the window
    the rows were read for (the filename carries it). `\\r\\n` line ends, UTF-8 with a BOM, every text cell through
    safe_cell."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    cell = users_csv.safe_cell
    if kind == "ending":
        writer.writerow(["Name", "Email", "Plan", "Ends", "Days left", "Status"])
        for r in rows:
            writer.writerow([cell(r["name"] or ""), cell(r["email"] or ""), cell(_plan_label(r["plan"])),
                             cell(_yangon_day(r["ends_at"]).isoformat()), days_left(r["ends_at"], now),
                             cell(_status_label(r))])
    else:
        writer.writerow(["Name", "Email", "Was on", "Ended", "Paid months"])
        for r in rows:
            writer.writerow([cell(r["name"] or ""), cell(r["email"] or ""), cell(_plan_label(r["was_on"])),
                             cell(_yangon_day(r["ended_at"]).isoformat()), r["paid_months"]])
    return out.getvalue().encode("utf-8-sig")
