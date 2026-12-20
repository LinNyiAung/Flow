"""The `month=YYYY-MM` query of the admin Growth and Money routes: one parser, so every route reads a month the same way.

A month is the Asia/Yangon calendar month, named by its first day. Months run from 2000-01 and none may be later than
the current Yangon month."""
import re
from datetime import date, datetime
from typing import Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from money_periods import add_months, month_start_of
from tz_utils import DEFAULT_APP_TIMEZONE

_ZONE = ZoneInfo(DEFAULT_APP_TIMEZONE)
_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


def last_full_month(now: datetime) -> date:
    """The 1st of the Yangon month before the one `now` falls in."""
    return add_months(month_start_of(now), -1)


def parse_month(value: Optional[str], now: datetime, default: Literal["last", "current"]) -> date:
    """The 1st of the asked month. None: the last full Yangon month (default "last") or the current one ("current").
    A value that is not YYYY-MM, or a year outside 2000-2100, is a 422; a month after the current one is a 422 with the
    code month_in_future."""
    current = month_start_of(now)
    if value is None:
        return last_full_month(now) if default == "last" else current
    if not _MONTH.fullmatch(value) or not 2000 <= int(value[:4]) <= 2100:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM from 2000 to 2100")
    month = date(int(value[:4]), int(value[5:]), 1)
    if month > current:
        raise HTTPException(status_code=422, detail={"code": "month_in_future",
                                                     "message": "That month hasn't started yet."})
    return month


def month_bounds(month: date) -> Tuple[datetime, datetime]:
    """The aware instants the month and the next month start, in Yangon time."""
    nxt = add_months(month, 1)
    return (datetime(month.year, month.month, 1, tzinfo=_ZONE), datetime(nxt.year, nxt.month, 1, tzinfo=_ZONE))
