"""Daily sign-up and active-people counts for the admin Overview, by Asia/Yangon calendar day.

Active = a transaction created in a personal book (the join transactions.active_user_ids uses) or a chat message the
person sent (role 'user'), counted on the day it was created. Only current accounts are counted: a deleted user's
sign-up and activity drop out."""
from datetime import date, datetime, timedelta
from typing import Dict, List, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Integer, cast, distinct, func, null, select, union, union_all

from sql.db import fetch_all
from sql.tables import books, chat_messages, chat_sessions, transactions, users
from tz_utils import DEFAULT_APP_TIMEZONE

_ZONE = ZoneInfo(DEFAULT_APP_TIMEZONE)


def today_in_app_zone(now: datetime) -> date:
    return now.astimezone(_ZONE).date()


def day_of(column):
    """The Yangon calendar day of a timestamp column."""
    return cast(func.timezone(DEFAULT_APP_TIMEZONE, column), Date)


def start_instant(day: date) -> datetime:
    """The moment `day` begins in Yangon (aware), so a range filter on the raw column can use its index."""
    return datetime(day.year, day.month, day.day, tzinfo=_ZONE)


def _active_pairs(first_day: date):
    """Subquery of distinct (day, user_id) pairs of activity from `first_day` on."""
    start = start_instant(first_day)
    tx = (select(day_of(transactions.c.created_at).label("day"), books.c.person_id.label("user_id"))
          .select_from(transactions.join(books, books.c.id == transactions.c.book_id))
          .where(transactions.c.created_at >= start, books.c.person_id.isnot(None)))
    chat = (select(day_of(chat_messages.c.timestamp).label("day"), chat_sessions.c.user_id.label("user_id"))
            .select_from(chat_messages.join(chat_sessions, chat_sessions.c.id == chat_messages.c.session_id))
            .where(chat_messages.c.timestamp >= start, chat_messages.c.role == "user"))
    return union(tx, chat).subquery("pairs")  # UNION de-duplicates the pairs


async def signups_by_day(first_day: date) -> Dict[date, int]:
    day = day_of(users.c.created_at)
    rows = await fetch_all(select(day.label("day"), func.count().label("n"))
                           .where(users.c.created_at >= start_instant(first_day)).group_by(day))
    return {r["day"]: r["n"] for r in rows}


async def active_stats(first_day: date, split_day: date) -> Tuple[Dict[date, int], int, int]:
    """(active people per day from first_day on, distinct active people from split_day on, distinct active people
    from first_day up to split_day), from ONE read of the activity: the (day, person) pairs are built once (a CTE
    used by both answers) instead of once per answer."""
    pairs = _active_pairs(first_day).select().cte("pairs")
    per_day = select(pairs.c.day.label("day"), func.count().label("n"), cast(null(), Integer).label("previous")
                     ).group_by(pairs.c.day)
    totals = select(cast(null(), Date).label("day"),
                    func.count(distinct(pairs.c.user_id)).filter(pairs.c.day >= split_day).label("n"),
                    func.count(distinct(pairs.c.user_id)).filter(pairs.c.day < split_day).label("previous"))
    rows = await fetch_all(union_all(per_day, totals))
    by_day = {r["day"]: r["n"] for r in rows if r["day"] is not None}
    total = next(r for r in rows if r["day"] is None)
    return by_day, total["n"], total["previous"]


async def trends(days: int, now: datetime) -> Dict:
    """The last `days` Yangon days ending today, zero-filled, plus the same-length period just before for the totals."""
    today = today_in_app_zone(now)
    first = today - timedelta(days=days - 1)
    prev_first = first - timedelta(days=days)
    signups = await signups_by_day(prev_first)
    active, active_total, prev_active_total = await active_stats(prev_first, first)
    window: List[date] = [first + timedelta(days=i) for i in range(days)]
    return {
        "days": days,
        "signups": [{"date": d.isoformat(), "count": signups.get(d, 0)} for d in window],
        "active": [{"date": d.isoformat(), "count": active.get(d, 0)} for d in window],
        "signups_total": sum(signups.get(d, 0) for d in window),
        "signups_prev_total": sum(n for d, n in signups.items() if d < first),
        "active_total": active_total,
        "active_prev_total": prev_active_total,
    }
