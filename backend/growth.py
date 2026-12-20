"""The sign-up funnel's arithmetic (pure: no database): shares, Monday weeks, when a week's share is final, the CSV.
Weeks and days are Asia/Yangon. Spec: docs/superpowers/specs/2026-12-20-admin-step2-round-d-design.md section 2."""
import csv
import io
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import users_csv
from tz_utils import DEFAULT_APP_TIMEZONE

_ZONE = ZoneInfo(DEFAULT_APP_TIMEZONE)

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
