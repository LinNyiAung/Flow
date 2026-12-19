"""The admin users list as a CSV file (pure: rows in, bytes out). Dates are Yangon time; a cell that a spreadsheet
could read as a formula gets a leading quote; the file is UTF-8 with a byte-order mark so Excel reads Myanmar text."""
import csv
import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from account_guard import is_suspended
from plans.access import effective_plan, is_trial

COLUMNS = ["Name", "Email", "Plan", "Plan ends", "Trial ends", "Language", "Currency", "Joined", "Last active",
           "Transactions", "Tags", "Suspended"]
MAX_EXPORT_ROWS = 10_000
_ZONE = ZoneInfo("Asia/Yangon")
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: str) -> str:
    """The text with a leading ' when a spreadsheet would read it as a formula (starts with = + - @, tab or CR)."""
    return "'" + value if value.startswith(_FORMULA_STARTS) else value


def yangon_time(dt: Optional[datetime]) -> str:
    """`YYYY-MM-DD HH:MM` in Yangon time; "" for None."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_ZONE).strftime("%Y-%m-%d %H:%M")


def export_filename(now: datetime) -> str:
    return f"toe-pwar-users-{yangon_time(now)[:10]}.csv"


def _row(user: Dict[str, Any], tags: List[Dict[str, Any]], now: datetime) -> List[str]:
    plan = effective_plan(user, now)
    trial = plan != "free" and is_trial(user, now)
    ends = ""
    if plan != "free" and not trial:
        expires = user.get("subscription_expires_at")
        ends = yangon_time(expires) if expires is not None else "No end date"
    cells = [
        user.get("name") or "",
        user.get("email") or "",
        plan.capitalize(),
        ends,
        yangon_time(user.get("trial_ends_at")) if trial else "",
        "Myanmar" if user.get("language") == "my" else "English",
        (user.get("default_currency") or "usd").upper(),
        yangon_time(user.get("created_at")),
        yangon_time(user.get("last_active")),
        str(user.get("total_transactions") or 0),
        "; ".join(t["name"] for t in tags),
        "Yes" if is_suspended(user) else "No",
    ]
    return [safe_cell(c) for c in cells]


def users_csv(rows: List[Dict[str, Any]], tags_by_user: Dict[str, List[Dict[str, Any]]], now: datetime) -> bytes:
    """The header and one line per person, `\\r\\n` line ends, UTF-8 with a BOM."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for user in rows:
        writer.writerow(_row(user, tags_by_user.get(user["_id"], []), now))
    return out.getvalue().encode("utf-8-sig")
