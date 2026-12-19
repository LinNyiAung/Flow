"""A person's plan as periods (plan_periods): the only writer of that table.

One row per stretch of Plus or Pro. The open row (ended_at NULL) is the current one, at most one per person; ends_at NULL
is a lifetime plan. Every function joins the caller's transaction() when inside one.

Closing rule, for every writer: a current period whose ends_at has passed closes 'expired' at its own ends_at with no
admin; any other closes at `now` with the writer's reason and admin. Only the expiry job sends the expiry notice.
"""
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import Text, and_, case, insert, literal, null, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from sql import users as users_db
from sql.db import execute, fetch_all, fetch_one, transaction, write_returning
from sql.tables import TS, admins, plan_periods as pp, users

_STAMPS = {"soon": pp.c.reminder_soon_at, "last": pp.c.reminder_last_at}


async def current(user_id: str, *, lock: bool = False) -> Optional[Dict[str, Any]]:
    """The open period (FOR UPDATE when `lock`), or None."""
    stmt = select(pp).where(pp.c.user_id == user_id, pp.c.ended_at.is_(None))
    return await fetch_one(stmt.with_for_update() if lock else stmt)


async def extend_trial(user_id: str, days: int, now: datetime) -> Optional[Tuple[datetime, datetime]]:
    """Give a running trial `days` more days: (old end, new end), or None unless the open period is a trial that has not
    ended. The same row is moved (no payment, no new period) under the person's row lock. Both reminder stamps are cleared
    so the trial reminders (de-duplicated by those columns) can go out again for the new end. LookupError when, under
    the lock, the person is gone or held by an admin's delete (account_hold): nothing is moved."""
    async with transaction():
        if not await users_db.lock_user(user_id) or await users_db.get_user(user_id) is None:
            raise LookupError(user_id)
        period = await current(user_id, lock=True)
        if not period or period["source"] != "trial" or period["ends_at"] is None or period["ends_at"] <= now:
            return None
        old_end = period["ends_at"]
        new_end = old_end + timedelta(days=days)
        await execute(update(pp).where(pp.c.id == period["id"])
                      .values(ends_at=new_end, reminder_soon_at=None, reminder_last_at=None))
        return old_end, new_end


async def history(user_id: str) -> List[Dict[str, Any]]:
    """Every period, newest first (the order user_plan_now uses to pick the latest), each with the names and e-mails of
    the admin who granted it and the one who ended it (None when that admin is gone)."""
    granter, ender = aliased(admins), aliased(admins)
    stmt = (
        select(pp, granter.c.name.label("granted_by_name"), granter.c.email.label("granted_by_email"),
               ender.c.name.label("ended_by_name"), ender.c.email.label("ended_by_email"))
        .select_from(pp.outerjoin(granter, granter.c.id == pp.c.granted_by).outerjoin(ender, ender.c.id == pp.c.ended_by))
        .where(pp.c.user_id == user_id)
        .order_by(pp.c.ended_at.desc().nulls_first(), pp.c.starts_at.desc(), pp.c.id.desc())
    )
    return await fetch_all(stmt)


async def close_current(user_id: str, now: datetime, reason: str, admin_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Close the current period by the closing rule; returns the closed row, or None when there is no current period.
    One statement, so a period another writer closed first is left alone (None)."""
    lapsed = and_(pp.c.ends_at.is_not(None), pp.c.ends_at <= now)
    stmt = (
        update(pp).where(pp.c.user_id == user_id, pp.c.ended_at.is_(None))
        .values(ended_at=case((lapsed, pp.c.ends_at), else_=literal(now, TS)),
                end_reason=case((lapsed, "expired"), else_=literal(reason, Text)),
                ended_by=case((lapsed, null()), else_=literal(admin_id, Text)))
        .returning(pp)
    )
    return await write_returning(stmt)


async def open_period(user_id: str, plan: str, source: str, starts_at: datetime, ends_at: Optional[datetime], *,
                      granted_by: Optional[str] = None, upgrade_request_id: Optional[str] = None,
                      payment_id: Optional[str] = None, reminder_soon_at: Optional[datetime] = None,
                      reminder_last_at: Optional[datetime] = None) -> Dict[str, Any]:
    """Insert one open period. A second open period, or a second trial, raises sqlalchemy IntegrityError."""
    stmt = insert(pp).values(
        id=str(uuid.uuid4()), user_id=user_id, plan=plan, source=source, starts_at=starts_at, ends_at=ends_at,
        granted_by=granted_by, upgrade_request_id=upgrade_request_id, payment_id=payment_id,
        reminder_soon_at=reminder_soon_at, reminder_last_at=reminder_last_at).returning(pp)
    return await write_returning(stmt)


async def change_plan(user_id: str, plan: str, ends_at: Optional[datetime], now: datetime, admin_id: str, *,
                      source: str = "admin", upgrade_request_id: Optional[str] = None,
                      payment_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """An admin sets the plan: closes the current period and, for Plus/Pro, opens the new one (returned); Free returns None.
    A paid plan needs an end date in the future (ValueError otherwise; ends_at None is a lifetime plan). The new period
    keeps the old one's reminder stamps only when that was a replaced, non-trial period with the same end date, so a
    reminder that went out is not sent twice for the same end. Callers must already hold the user row lock
    (users_db.lock_user, SELECT ... FOR UPDATE on the users row) inside their transaction."""
    paid = plan != "free"
    if paid and ends_at is not None and ends_at <= now:
        raise ValueError("The end date must be in the future")
    async with transaction():
        closed = await close_current(user_id, now, "replaced" if paid else "ended_by_admin", admin_id)
        if not paid:
            return None
        keep = bool(closed) and closed["end_reason"] == "replaced" and closed["source"] != "trial" \
            and closed["ends_at"] == ends_at
        return await open_period(
            user_id, plan, source, now, ends_at, granted_by=admin_id, upgrade_request_id=upgrade_request_id,
            payment_id=payment_id, reminder_soon_at=closed["reminder_soon_at"] if keep else None,
            reminder_last_at=closed["reminder_last_at"] if keep else None)


async def claim_trial(user_id: str, now: datetime, ends_at: datetime) -> bool:
    """Start the free trial (Plus until `ends_at`) once. False when the person has a running period or ever had a trial
    (also when two taps race: the unique index lets one trial row in). A lapsed period is closed by the closing rule."""
    try:
        async with transaction():
            if not await users_db.lock_user(user_id):
                return False
            running = await current(user_id, lock=True)
            if running and (running["ends_at"] is None or running["ends_at"] > now):
                return False
            if await fetch_one(select(pp.c.id).where(pp.c.user_id == user_id, pp.c.source == "trial")):
                return False
            if running:
                await close_current(user_id, now, "expired", None)
            await open_period(user_id, "plus", "trial", now, ends_at)
            return True
    except IntegrityError:
        return False


async def expire_if_unchanged(period_id: str, ends_at: datetime) -> bool:
    """The expiry job's close: only while the row is still open with that end date (an admin change in between wins)."""
    return await execute(
        update(pp).where(pp.c.id == period_id, pp.c.ended_at.is_(None), pp.c.ends_at == ends_at)
        .values(ended_at=ends_at, end_reason="expired")) > 0


def _job_rows(*conditions) -> Any:
    """The plan jobs' open periods. A held account's are left out: no expiry run or reminder while held (its plan
    still ends on its date: effective_plan reads ends_at; after a restore the next run closes an expired period)."""
    return (select(users.c.id.label("_id"), pp.c.id.label("period_id"), pp.c.plan, pp.c.source, pp.c.ends_at,
                   users.c.language, users.c.timezone)
            .select_from(pp.join(users, users.c.id == pp.c.user_id))
            .where(pp.c.ended_at.is_(None), users_db.not_deleted(), *conditions).order_by(pp.c.ends_at, pp.c.id))


async def due_to_expire(now: datetime) -> List[Dict[str, Any]]:
    """Open periods whose end date has passed."""
    return await fetch_all(_job_rows(pp.c.ends_at <= now))


async def ending_soon(now: datetime, until: datetime, *, trial: bool) -> List[Dict[str, Any]]:
    """Open periods ending in (now, until]: trials, or every other source."""
    return await fetch_all(_job_rows(pp.c.ends_at > now, pp.c.ends_at <= until,
                                     pp.c.source == "trial" if trial else pp.c.source != "trial"))


async def claim_reminder(period_id: str, kind: str, now: datetime) -> bool:
    """Stamp the 'soon' or 'last' reminder as sent; True for exactly one caller. Only while the period is open, still
    ends in the future and has no such stamp yet."""
    col = _STAMPS[kind]
    return await execute(
        update(pp).where(pp.c.id == period_id, pp.c.ended_at.is_(None), pp.c.ends_at > now, col.is_(None))
        .values({col.name: now})) > 0
