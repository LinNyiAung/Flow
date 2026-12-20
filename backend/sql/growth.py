"""Growth counts for the admin panel: the sign-up funnel and the weekly groups (renewals and conversion are added by a
later task). Every count is of current accounts (users_db.not_deleted(): held accounts are left out) and every day, week
and month is Asia/Yangon.

Active is the Overview's definition (sql/trends.py): on a day the person added an entry to their personal book (by the
entry's created_at) or sent Ko Toe Pwar a message (role 'user'). Here it is read for a cohort, with the instant of each
event kept so a window counted from each person's own sign-up can be cut."""
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import distinct, func, select, union

import growth
from sql import users as users_db
from sql.db import fetch_all, fetch_one
from sql.tables import books, budgets, chat_messages, chat_sessions, goals, transactions, users
from sql.trends import _day_of, _start_instant


def _cohort(start: datetime, end: datetime):
    """Subquery of the current accounts created in [start, end): id, created_at, is_verified."""
    return (select(users.c.id, users.c.created_at, users.c.is_verified)
            .where(users_db.not_deleted(), users.c.created_at >= start, users.c.created_at < end).subquery("cohort"))


def _active_pairs_for(user_ids_subquery, since: datetime, until: Optional[datetime] = None):
    """Subquery of the distinct (user_id, Yangon day, instant) of activity of the people `user_ids_subquery` selects,
    from `since` up to `until` (open-ended when None). The sql/trends.py definition restricted to a cohort."""
    tx = (select(books.c.person_id.label("user_id"), _day_of(transactions.c.created_at).label("day"),
                 transactions.c.created_at.label("happened"))
          .select_from(transactions.join(books, books.c.id == transactions.c.book_id))
          .where(books.c.person_id.in_(user_ids_subquery), transactions.c.created_at >= since))
    chat = (select(chat_sessions.c.user_id.label("user_id"), _day_of(chat_messages.c.timestamp).label("day"),
                   chat_messages.c.timestamp.label("happened"))
            .select_from(chat_messages.join(chat_sessions, chat_sessions.c.id == chat_messages.c.session_id))
            .where(chat_sessions.c.user_id.in_(user_ids_subquery), chat_messages.c.timestamp >= since,
                   chat_messages.c.role == "user"))
    if until is not None:
        tx = tx.where(transactions.c.created_at < until)
        chat = chat.where(chat_messages.c.timestamp < until)
    return union(tx, chat).subquery("pairs")


async def _ids(stmt) -> set:
    return {r["user_id"] for r in await fetch_all(stmt)}


async def funnel_steps(start: datetime, end: datetime, now: datetime) -> List[Dict]:
    """[{id, count, counted}] in growth.STEP_IDS order for the current accounts created in [start, end). The two timed
    steps count only people who have had the time (created at least 7 / 30 days before `now`), and `counted` is those
    people."""
    cohort = _cohort(start, end)
    members = await fetch_all(select(cohort.c.id, cohort.c.created_at, cohort.c.is_verified))
    ids = select(cohort.c.id)
    first_entry = await _ids(select(books.c.person_id.label("user_id")).distinct()
                             .select_from(transactions.join(books, books.c.id == transactions.c.book_id))
                             .where(books.c.person_id.in_(ids)))
    budget_or_goal = await _ids(union(
        select(books.c.person_id.label("user_id")).select_from(budgets.join(books, books.c.id == budgets.c.book_id))
        .where(books.c.person_id.in_(ids)),
        select(books.c.person_id.label("user_id")).select_from(goals.join(books, books.c.id == goals.c.book_id))
        .where(books.c.person_id.in_(ids))).subquery("owners").select())
    pairs = _active_pairs_for(ids, start)
    joined = pairs.join(cohort, cohort.c.id == pairs.c.user_id)
    week1 = await _ids(select(pairs.c.user_id).select_from(joined)
                       .where(pairs.c.happened >= cohort.c.created_at,
                              pairs.c.happened < cohort.c.created_at + timedelta(days=7))
                       .group_by(pairs.c.user_id).having(func.count(distinct(pairs.c.day)) >= 3))
    after30 = await _ids(select(pairs.c.user_id).distinct().select_from(joined)
                         .where(pairs.c.happened >= cohort.c.created_at + timedelta(days=30)))
    all_ids = {m["id"] for m in members}
    had_week = {m["id"] for m in members if m["created_at"] <= now - timedelta(days=7)}
    had_30 = {m["id"] for m in members if m["created_at"] <= now - timedelta(days=30)}
    counts = {
        "signed_up": (len(all_ids), len(all_ids)),
        "verified": (sum(1 for m in members if m["is_verified"]), len(all_ids)),
        "first_entry": (len(first_entry & all_ids), len(all_ids)),
        "budget_or_goal": (len(budget_or_goal & all_ids), len(all_ids)),
        "active_week1": (len(week1 & had_week), len(had_week)),
        "active_after_30": (len(after30 & had_30), len(had_30)),
    }
    return [{"id": step, "count": counts[step][0], "counted": counts[step][1]} for step in growth.STEP_IDS]


async def first_entry_median_minutes(start: datetime, end: datetime) -> Optional[int]:
    """The median minutes from signing up to the first entry in the personal book, over the people of the cohort who
    have one; None when nobody does."""
    cohort = _cohort(start, end)
    first = (select(books.c.person_id.label("user_id"), func.min(transactions.c.created_at).label("first_at"))
             .select_from(transactions.join(books, books.c.id == transactions.c.book_id))
             .where(books.c.person_id.in_(select(cohort.c.id))).group_by(books.c.person_id).subquery("first"))
    minutes = func.greatest(func.extract("epoch", first.c.first_at - cohort.c.created_at) / 60, 0)
    row = await fetch_one(select(func.percentile_cont(0.5).within_group(minutes).label("median"))
                          .select_from(first.join(cohort, cohort.c.id == first.c.user_id)))
    median = row["median"] if row else None
    return None if median is None else int(round(float(median)))


async def week_groups(starts: List[date], now: datetime) -> List[Dict]:
    """[{week_start, people, shares}] for each Monday in `starts`: the current accounts created in that Yangon week and,
    for weeks 1-4, the share of them active on any day in the 7 days that start 7(k-1) days after their own sign-up.
    A share is None until growth.week_share_ready says everyone has finished that week (and for a group of nobody)."""
    out = []
    for monday in starts:
        start, end = _start_instant(monday), _start_instant(monday + timedelta(days=7))
        cohort = _cohort(start, end)
        people = (await fetch_one(select(func.count().label("n")).select_from(cohort)))["n"]
        shares: List[Optional[float]] = [None] * 4
        if people:
            pairs = _active_pairs_for(select(cohort.c.id), start)
            created = cohort.c.created_at
            filters = [func.count(distinct(pairs.c.user_id)).filter(
                (pairs.c.happened >= created + timedelta(days=7 * (k - 1)))
                & (pairs.c.happened < created + timedelta(days=7 * k))).label(f"w{k}") for k in range(1, 5)]
            row = await fetch_one(select(*filters).select_from(pairs.join(cohort, cohort.c.id == pairs.c.user_id)))
            shares = [growth.share(row[f"w{k}"], people) if growth.week_share_ready(monday, k, now) else None
                      for k in range(1, 5)]
        out.append({"week_start": monday.isoformat(), "people": people, "shares": shares})
    return out
