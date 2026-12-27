"""The local-time jobs' day claims (local_job_runs) and their subjects (local_jobs).

A job runs for a subject (a person or a book) at most once per local date: the tick claims (job, subject_id,
local_date) before it runs the job, records done_at when the run finishes, and releases the claim when the run fails,
so the next tick retries it. A claim never finished and older than STALE_AFTER was left by a process that died
mid-run: a later tick that day claims it again (each job's own duplicate guards make a re-run safe).
"""
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import Date, Text, and_, delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql import users as users_db
from sql.db import execute, fetch_all, given_rows
from sql.tables import books, family_members as fm, local_job_runs as r, users

# An unfinished claim this old is taken as left by a dead process. Longer than any run (an insight's AI call takes
# minutes); a tick group runs one tick at a time, so a live run is never older than its own tick.
STALE_AFTER = timedelta(minutes=30)


def _key(job: str, subject_id: str, local_date: date):
    return and_(r.c.job == job, r.c.subject_id == subject_id, r.c.local_date == local_date)


def _stale():
    return and_(r.c.done_at.is_(None), r.c.claimed_at < func.now() - STALE_AFTER)


async def claim(job: str, subject_id: str, local_date: date) -> bool:
    """Claim the job's run for the subject on its local date; True if this call claimed it: it wasn't claimed yet, or
    its claim was left unfinished for longer than STALE_AFTER (taken over, claimed_at reset)."""
    stmt = (pg_insert(r).values(job=job, subject_id=subject_id, local_date=local_date)
            .on_conflict_do_nothing(index_elements=[r.c.job, r.c.subject_id, r.c.local_date]))
    if await execute(stmt) > 0:
        return True
    retake = update(r).where(_key(job, subject_id, local_date), _stale()).values(claimed_at=func.now())
    return await execute(retake) > 0


async def finish(job: str, subject_id: str, local_date: date) -> None:
    """The claimed run finished: record done_at, so it is never taken for a dead one."""
    await execute(update(r).where(_key(job, subject_id, local_date)).values(done_at=func.now()))


async def finish_unrun(job: str, subjects: Sequence[Tuple[str, date]]) -> None:
    """Record the job's day as done for these (subject_id, local_date), which had nothing to be done: claimed and
    finished in one statement."""
    if subjects:
        who = given_rows("who", {"subject_id": Text, "local_date": Date}, subjects)
        rows = select(literal(job), who.c.subject_id, who.c.local_date, func.now())
        await execute(pg_insert(r).from_select([r.c.job, r.c.subject_id, r.c.local_date, r.c.done_at], rows)
                      .on_conflict_do_update(index_elements=[r.c.job, r.c.subject_id, r.c.local_date],
                                             set_={"done_at": func.now()}, where=r.c.done_at.is_(None)))


async def release(job: str, subject_id: str, local_date: date) -> None:
    """Drop a claim (its run failed): the next tick claims and runs it again."""
    await execute(delete(r).where(_key(job, subject_id, local_date)))


async def claimed_for(job: str, local_dates: Set[date]) -> Set[Tuple[str, date]]:
    """Every live claim (subject_id, local_date) of this job on these local dates, done or still running (a tick skips
    these without trying to claim). A stale unfinished claim is left out, so the tick tries to take it over."""
    if not local_dates:
        return set()
    rows = await fetch_all(select(r.c.subject_id, r.c.local_date)
                           .where(r.c.job == job, r.c.local_date.in_(sorted(local_dates)), ~_stale()))
    return {(row["subject_id"], row["local_date"]) for row in rows}


async def done_since(since: datetime) -> Dict[str, int]:
    """{job: runs finished (done_at) since `since`} (the Background jobs page's "Done in 24 h")."""
    rows = await fetch_all(select(r.c.job, func.count().label("n")).where(r.c.done_at >= since).group_by(r.c.job))
    return {row["job"]: int(row["n"]) for row in rows}


async def forget_before(first: date) -> int:
    """Delete the claims of local dates before `first` (long past: no subject's today can be that date again)."""
    return await execute(delete(r).where(r.c.local_date < first))


async def person_subjects() -> List[Tuple[str, Optional[str]]]:
    """(person id, saved zone name or None) of every person with a personal book; never a held account."""
    rows = await fetch_all(select(users.c.id, users.c.timezone)
                           .select_from(users.join(books, books.c.person_id == users.c.id))
                           .where(users_db.not_deleted())
                           .order_by(users.c.created_at, users.c.id))
    return [(row["id"], row["timezone"]) for row in rows]


async def daily_reminder_times() -> Dict[str, Tuple[time, datetime]]:
    """{person id: (the time of their daily reminder, when they set it)} of everybody who has it on; never a suspended or
    held account."""
    rows = await fetch_all(select(users.c.id, users.c.daily_reminder_time, users.c.daily_reminder_set_at)
                           .where(users.c.daily_reminder_time.is_not(None), users.c.suspended_at.is_(None),
                                  users_db.not_deleted()))
    return {row["id"]: (row["daily_reminder_time"], row["daily_reminder_set_at"]) for row in rows}


async def book_subjects() -> List[Tuple[str, Optional[str]]]:
    """(book id, zone name of the book or None) of every personal book (its person's zone) and every family book with
    an active owner (the owner's zone, user_zones.book_zone). A family book without an active owner is left out. A
    held account's personal book is left out; a family book is kept even when its owner is held (the family is not
    deleted: its jobs run)."""
    personal = (select(books.c.id, users.c.timezone).select_from(books.join(users, users.c.id == books.c.person_id))
                .where(books.c.kind == "personal", users_db.not_deleted()))
    family = (select(books.c.id, users.c.timezone)
              .select_from(books.join(fm, and_(fm.c.family_id == books.c.family_id, fm.c.role == "owner",
                                               fm.c.status == "active"))
                           .join(users, users.c.id == fm.c.user_id))
              .where(books.c.kind == "family"))
    rows = await fetch_all(personal.union_all(family).order_by("id"))
    return [(row["id"], row["timezone"]) for row in rows]
