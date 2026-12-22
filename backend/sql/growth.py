"""Growth counts for the admin panel: the sign-up funnel and the weekly groups; renewals, trial to paid, the ending and
lapsed lists and paid people over time. Every count is of current accounts (users_db.not_deleted(): held accounts are
left out) and every day, week and month is Asia/Yangon.

Active is the Overview's definition (sql/trends.py): on a day the person added an entry to their personal book (by the
entry's created_at) or sent Ko Toe Pwar a message (role 'user'). Here it is read for a cohort, with the instant of each
event kept so a window counted from each person's own sign-up can be cut.

The plan definitions (spec section 1) live here once each: paid_period (R7), real_end, covers, due_clause and renews
(R8)."""
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import DateTime, and_, column, distinct, exists, func, not_, or_, select, union, values

import growth
from sql import users as users_db
from sql.db import fetch_all, fetch_one
from sql.tables import (books, budgets, chat_messages, chat_sessions, goals, payments, plan_periods, plan_settings,
                        transactions, upgrade_requests, users)
from sql.trends import day_of, start_instant

_GRACE = timedelta(days=growth.GRACE_DAYS)
_EARLY = timedelta(days=growth.EARLY_DAYS)


def _cohort(start: datetime, end: datetime):
    """Subquery of the current accounts created in [start, end): id, created_at, is_verified."""
    return (select(users.c.id, users.c.created_at, users.c.is_verified)
            .where(users_db.not_deleted(), users.c.created_at >= start, users.c.created_at < end).subquery("cohort"))


def _active_pairs_for(user_ids_subquery, since: datetime, until: Optional[datetime] = None):
    """Subquery of the distinct (user_id, Yangon day, instant) of activity of the people `user_ids_subquery` selects,
    from `since` up to `until` (open-ended when None). The sql/trends.py definition restricted to a cohort."""
    tx = (select(books.c.person_id.label("user_id"), day_of(transactions.c.created_at).label("day"),
                 transactions.c.created_at.label("happened"))
          .select_from(transactions.join(books, books.c.id == transactions.c.book_id))
          .where(books.c.person_id.in_(user_ids_subquery), transactions.c.created_at >= since))
    chat = (select(chat_sessions.c.user_id.label("user_id"), day_of(chat_messages.c.timestamp).label("day"),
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
    # EXISTS per cohort member instead of a distinct read of every cohort entry.
    first_entry = await _ids(select(cohort.c.id.label("user_id")).where(exists(
        select(1).select_from(transactions.join(books, books.c.id == transactions.c.book_id))
        .where(books.c.person_id == cohort.c.id))))
    budget_or_goal = await _ids(select(cohort.c.id.label("user_id")).where(or_(
        exists(select(1).select_from(budgets.join(books, books.c.id == budgets.c.book_id))
               .where(books.c.person_id == cohort.c.id)),
        exists(select(1).select_from(goals.join(books, books.c.id == goals.c.book_id))
               .where(books.c.person_id == cohort.c.id)))))
    # Week 1 needs only the first 7 days of each person's activity. The read stops a day later than that: this bound is
    # exact hours, the per-person filter below adds calendar days in the database's time zone. The filter decides.
    pairs = _active_pairs_for(ids, start, end + timedelta(days=8))
    joined = pairs.join(cohort, cohort.c.id == pairs.c.user_id)
    week1 = await _ids(select(pairs.c.user_id).select_from(joined)
                       .where(pairs.c.happened >= cohort.c.created_at,
                              pairs.c.happened < cohort.c.created_at + timedelta(days=7))
                       .group_by(pairs.c.user_id).having(func.count(distinct(pairs.c.day)) >= 3))
    # After 30 days: any entry in their personal book or any message they sent from that instant on (EXISTS, no pairs).
    after = cohort.c.created_at + timedelta(days=30)
    after30 = await _ids(select(cohort.c.id.label("user_id")).where(or_(
        exists(select(1).select_from(transactions.join(books, books.c.id == transactions.c.book_id))
               .where(books.c.person_id == cohort.c.id, transactions.c.created_at >= after)),
        exists(select(1).select_from(chat_messages.join(chat_sessions, chat_sessions.c.id == chat_messages.c.session_id))
               .where(chat_sessions.c.user_id == cohort.c.id, chat_messages.c.role == "user",
                      chat_messages.c.timestamp >= after)))))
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
        start, end = start_instant(monday), start_instant(monday + timedelta(days=7))
        cohort = _cohort(start, end)
        people = (await fetch_one(select(func.count().label("n")).select_from(cohort)))["n"]
        shares: List[Optional[float]] = [None] * 4
        if people:
            # The weeks end at sign-up + 28 days; the read stops a day later (see funnel_steps), the filters decide.
            pairs = _active_pairs_for(select(cohort.c.id), start, end + timedelta(days=29))
            created = cohort.c.created_at
            filters = [func.count(distinct(pairs.c.user_id)).filter(
                (pairs.c.happened >= created + timedelta(days=7 * (k - 1)))
                & (pairs.c.happened < created + timedelta(days=7 * k))).label(f"w{k}") for k in range(1, 5)]
            row = await fetch_one(select(*filters).select_from(pairs.join(cohort, cohort.c.id == pairs.c.user_id)))
            shares = [growth.share(row[f"w{k}"], people) if growth.week_share_ready(monday, k, now) else None
                      for k in range(1, 5)]
        out.append({"week_start": monday.isoformat(), "people": people, "shares": shares})
    return out


# ------------------------------------------------------------------------------- the plan definitions (spec section 1)
def paid_period(pp=plan_periods):
    """A paid period (R7): not the free trial, and not a recorded gift (its payment_id points to a payment of 0 Ks).
    A period with no payment row (migrated, lifetime, a change without an amount) counts as paid."""
    gift = exists().where(payments.c.id == pp.c.payment_id, payments.c.amount_mmk == 0)
    return and_(pp.c.source != "trial", not_(gift))


def real_end(pp=plan_periods):
    """A period's real end: the earlier of ended_at and ends_at (LEAST ignores NULL; NULL when both are: it is running
    with no end)."""
    return func.least(pp.c.ended_at, pp.c.ends_at)


def covers(pp, at):
    """The period covers the instant `at`: started at or before it, and its real end is NULL or after it."""
    return and_(pp.c.starts_at <= at, or_(real_end(pp).is_(None), real_end(pp) > at))


def _current_account(pp=plan_periods):
    """The period's person is a current account (not held by an admin's delete)."""
    return exists().where(users.c.id == pp.c.user_id, users_db.not_deleted())


def renews(q, p):
    """Paid period `q` renews period `p` (R8): the same person, started after p's start, from EARLY_DAYS before p's
    ends_at to GRACE_DAYS after it, and reaching past p's end (no end, or a later one): a plan change that keeps the end
    date (plan_periods.change_plan) is not a renewal."""
    return and_(q.c.user_id == p.c.user_id, q.c.id != p.c.id, paid_period(q),
                q.c.starts_at > p.c.starts_at, q.c.starts_at >= p.c.ends_at - _EARLY,
                q.c.starts_at <= p.c.ends_at + _GRACE, or_(q.c.ends_at.is_(None), q.c.ends_at > p.c.ends_at))


def due_clause(start: datetime, end: datetime, pp=plan_periods):
    """Up for renewal in [start, end) (R8): a paid period whose ends_at falls in the range, of a current account, unless
    - an admin took it away before its end;
    - it was replaced more than growth.EARLY_DAYS before its end (a plan change);
    - it was replaced by a paid period of the same person starting at that moment and ending no later (a plan change
      that keeps the end date): that successor carries the renewal question, so the plan is counted once.
    (end_reason is NULL on an open period: IS DISTINCT FROM keeps those.)"""
    succ = plan_periods.alias("succ")
    same_end_change = exists().where(succ.c.user_id == pp.c.user_id, succ.c.id != pp.c.id, paid_period(succ),
                                     succ.c.starts_at == pp.c.ended_at, succ.c.ends_at.is_not(None),
                                     succ.c.ends_at <= pp.c.ends_at)
    return and_(
        paid_period(pp), pp.c.ends_at >= start, pp.c.ends_at < end,
        or_(pp.c.end_reason.is_distinct_from("ended_by_admin"), pp.c.ended_at >= pp.c.ends_at),
        or_(pp.c.end_reason.is_distinct_from("replaced"), pp.c.ended_at >= pp.c.ends_at - _EARLY),
        or_(pp.c.end_reason.is_distinct_from("replaced"), not_(same_end_change)),
        _current_account(pp))


def _due_flags(start: datetime, end: datetime, now: datetime):
    """Subquery of the periods up for renewal in [start, end), each with: renewed (another paid period renews it:
    see renews), in_grace (now is before ends_at + GRACE_DAYS) and its two reminder stamps as booleans."""
    p, q = plan_periods.alias("p"), plan_periods.alias("q")
    renewed = exists().where(renews(q, p))
    return (select(p.c.id, renewed.label("renewed"), (p.c.ends_at > now - _GRACE).label("in_grace"),
                   p.c.reminder_soon_at.is_not(None).label("stamp_soon"),
                   p.c.reminder_last_at.is_not(None).label("stamp_last"))
            .where(due_clause(start, end, p)).subquery("due"))


def _waiting(d):
    return and_(not_(d.c.renewed), d.c.in_grace)


def _lapsed(d):
    return and_(not_(d.c.renewed), not_(d.c.in_grace))


async def renewal_counts(start: datetime, end: datetime, now: datetime) -> Dict[str, Any]:
    """{due, renewed, waiting, lapsed, rate} for the periods up for renewal in [start, end). Waiting: not renewed and
    still in the grace; lapsed: the rest. The rate leaves the waiting ones out."""
    d = _due_flags(start, end, now)
    row = await fetch_one(select(func.count().label("due"), func.count().filter(d.c.renewed).label("renewed"),
                                 func.count().filter(_waiting(d)).label("waiting"),
                                 func.count().filter(_lapsed(d)).label("lapsed")).select_from(d))
    return {"due": row["due"], "renewed": row["renewed"], "waiting": row["waiting"], "lapsed": row["lapsed"],
            "rate": growth.renewal_rate(row["renewed"], row["lapsed"])}


async def reminder_counts(start: datetime, end: datetime, now: datetime) -> List[Dict[str, Any]]:
    """[{kind, sent, renewed, lapsed}] for soon (an ends-soon stamp), last (a last-day stamp) and none (neither) over the
    periods up for renewal in [start, end); a period can be in both soon and last. Waiting ones count in sent only."""
    d = _due_flags(start, end, now)
    groups = (("soon", d.c.stamp_soon), ("last", d.c.stamp_last),
              ("none", and_(not_(d.c.stamp_soon), not_(d.c.stamp_last))))
    cols = []
    for kind, cond in groups:
        cols += [func.count().filter(cond).label(f"{kind}_sent"),
                 func.count().filter(and_(cond, d.c.renewed)).label(f"{kind}_renewed"),
                 func.count().filter(and_(cond, _lapsed(d))).label(f"{kind}_lapsed")]
    row = await fetch_one(select(*cols).select_from(d))
    return [{"kind": kind, "sent": row[f"{kind}_sent"], "renewed": row[f"{kind}_renewed"],
             "lapsed": row[f"{kind}_lapsed"]} for kind, _ in groups]


async def trial_to_paid(start: datetime, end: datetime, now: datetime) -> Dict[str, int]:
    """For the current accounts created in [start, end): joined; trial (has a trial period); asked (sent an upgrade
    request, any status); paid (has a paid period started by now); paid_after_asking (paid and asked); trials_running
    (their trial period is open and ends after now)."""
    c = _cohort(start, end)
    pp = plan_periods
    trial = exists().where(pp.c.user_id == c.c.id, pp.c.source == "trial")
    running = exists().where(pp.c.user_id == c.c.id, pp.c.source == "trial", pp.c.ended_at.is_(None), pp.c.ends_at > now)
    asked = exists().where(upgrade_requests.c.user_id == c.c.id)
    paid = exists().where(pp.c.user_id == c.c.id, paid_period(pp), pp.c.starts_at <= now)
    f = (select(trial.label("trial"), running.label("running"), asked.label("asked"), paid.label("paid"))
         .select_from(c).subquery("flags"))
    row = await fetch_one(select(
        func.count().label("joined"), func.count().filter(f.c.trial).label("trial"),
        func.count().filter(f.c.asked).label("asked"), func.count().filter(f.c.paid).label("paid"),
        func.count().filter(and_(f.c.paid, f.c.asked)).label("paid_after_asking"),
        func.count().filter(f.c.running).label("trials_running")).select_from(f))
    return {k: row[k] for k in ("joined", "trial", "asked", "paid", "paid_after_asking", "trials_running")}


# -------------------------------------------------------------------------------------------- the ending and lapsed lists
def _ending_where(now: datetime, until: datetime) -> list:
    """Open paid periods of current accounts ending after now and before `until` (growth.ending_until: a Yangon day
    start)."""
    pp = plan_periods
    return [pp.c.ended_at.is_(None), pp.c.ends_at > now, pp.c.ends_at < until, paid_period(pp), users_db.not_deleted()]


def _ending_from():
    return plan_periods.join(users, users.c.id == plan_periods.c.user_id)


async def ending(now: datetime, until: datetime, skip: int, limit: int) -> Tuple[List[Dict[str, Any]], int]:
    """The open paid periods of current accounts with ends_at in (now, until), soonest first, each {user_id, name,
    email, plan, ends_at, reminder_soon_at, reminder_last_at, pending_plan (the plan of a pending upgrade request, at most
    one per person), price_monthly_mmk (the plan's monthly price today, None when unset)}; and how many there are."""
    pp, ur = plan_periods, upgrade_requests
    where = _ending_where(now, until)
    rows = await fetch_all(
        select(pp.c.user_id, users.c.name, users.c.email, pp.c.plan, pp.c.ends_at, pp.c.reminder_soon_at,
               pp.c.reminder_last_at, ur.c.plan.label("pending_plan"), plan_settings.c.price_monthly_mmk)
        .select_from(_ending_from().outerjoin(ur, and_(ur.c.user_id == pp.c.user_id, ur.c.status == "pending"))
                     .outerjoin(plan_settings, plan_settings.c.plan == pp.c.plan))
        .where(*where).order_by(pp.c.ends_at, pp.c.id).offset(skip).limit(limit))
    total = (await fetch_one(select(func.count().label("n")).select_from(_ending_from()).where(*where)))["n"]
    return rows, total


async def ending_monthly_mmk(now: datetime, until: datetime) -> int:
    """The sum of each ending plan's monthly listed price today (R20; a plan with no price counts 0)."""
    row = await fetch_one(
        select(func.coalesce(func.sum(plan_settings.c.price_monthly_mmk), 0).label("mmk"))
        .select_from(_ending_from().outerjoin(plan_settings, plan_settings.c.plan == plan_periods.c.plan))
        .where(*_ending_where(now, until)))
    return int(row["mmk"])


async def lapsed(since: datetime, now: datetime, skip: int, limit: int) -> Tuple[List[Dict[str, Any]], int]:
    """Back on Free: current accounts with no period (of any kind) covering now whose latest paid period (by start)
    really ended in [since, now] (since: growth.lapsed_since, a Yangon day start), newest end first, each {user_id,
    name, email, was_on (that period's plan), ended_at (its real end), paid_months (the sum of their payments' months
    over 0 Ks; 0 when none)}; and how many there are."""
    pp, cover = plan_periods, plan_periods.alias("cover")
    # Only people with some paid period that really ended in [since, now] can have a latest one that did: narrowing to
    # them first keeps the DISTINCT ON from sorting every paid period there is.
    ended = plan_periods.alias("ended")
    could_be = (select(ended.c.user_id)
                .where(paid_period(ended), ended.c.starts_at <= now, real_end(ended) >= since, real_end(ended) <= now))
    latest = (select(pp.c.user_id, pp.c.plan, real_end(pp).label("ended_at"))
              .where(paid_period(pp), pp.c.starts_at <= now, pp.c.user_id.in_(could_be))
              .distinct(pp.c.user_id).order_by(pp.c.user_id, pp.c.starts_at.desc(), pp.c.id.desc()).subquery("latest"))
    covering = exists().where(cover.c.user_id == latest.c.user_id, covers(cover, now))
    paid_months = (select(func.coalesce(func.sum(payments.c.months), 0))
                   .where(payments.c.user_id == latest.c.user_id, payments.c.amount_mmk > 0).scalar_subquery())
    frm = latest.join(users, users.c.id == latest.c.user_id)
    where = [users_db.not_deleted(), latest.c.ended_at >= since, latest.c.ended_at <= now, not_(covering)]
    rows = await fetch_all(
        select(latest.c.user_id, users.c.name, users.c.email, latest.c.plan.label("was_on"), latest.c.ended_at,
               paid_months.label("paid_months"))
        .select_from(frm).where(*where).order_by(latest.c.ended_at.desc(), latest.c.user_id).offset(skip).limit(limit))
    total = (await fetch_one(select(func.count().label("n")).select_from(frm).where(*where)))["n"]
    return [{**r, "paid_months": int(r["paid_months"])} for r in rows], total


# ------------------------------------------------------------------------------------------------ paid people over time
async def history_start() -> Optional[datetime]:
    """When the plan history began: the earliest plan_periods.created_at (None when there is no period)."""
    row = await fetch_one(select(func.min(plan_periods.c.created_at).label("t")))
    return row["t"] if row else None


async def paid_counts_at(instants: List[datetime]) -> List[Dict[str, int]]:
    """For each instant t, the current accounts with a paid period covering it (started at or before t, real end NULL
    or after t), by plan: [{plus, pro}]. One query for every instant."""
    if not instants:
        return []
    pp = plan_periods
    at = values(column("t", DateTime(timezone=True)), name="instants").data([(t,) for t in sorted(set(instants))])
    rows = await fetch_all(
        select(at.c.t,
               func.count(distinct(pp.c.user_id)).filter(pp.c.plan == "plus").label("plus"),
               func.count(distinct(pp.c.user_id)).filter(pp.c.plan == "pro").label("pro"))
        .select_from(at.outerjoin(pp, and_(paid_period(pp), _current_account(pp), covers(pp, at.c.t))))
        .group_by(at.c.t))
    by_instant = {r["t"]: {"plus": r["plus"], "pro": r["pro"]} for r in rows}
    return [dict(by_instant[t]) for t in instants]
