"""Daily jobs that run at a local time: each person's or each book's own clock (spec:
docs/superpowers/specs/2026-11-18-calendar-dates-design.md, "Scheduled jobs").

Two scheduler jobs (scheduler.py) call run_due_local_jobs every 15 minutes: one for DAILY_JOBS, one for INSIGHT_JOBS
(the AI calls), so a long insight run never delays the others. For every job and every subject it reads
the subject's wall clock; once the job's local time has passed today (and the date matches a weekly or monthly job's
day), it claims (job, subject, local date) in local_job_runs and runs the job's handler for that subject. The claim
makes the job run exactly once per local date, also when ticks are missed or late, when a person's zone changes during
the day (the new zone's date was already claimed, or is a new date) or a family changes owner. A handler that raises
releases its claim, so the next tick retries it; a finished run is recorded as done, and a claim a process that died
left unfinished is taken over by a later tick that day once stale (sql.local_job_runs.STALE_AFTER). Each handler's
own duplicate guards (a notice already sent, a recurring occurrence id, a rollover child, an insight for the period)
keep a retry from doing anything twice.

Subjects:
- "person": every person with a personal book, on their own zone (user_zones.user_zone); what is sent to a person.
- "book": every personal book (its person's zone) and every family book with an active owner (the owner's zone,
  user_zones.book_zone); work done once for a whole book.

A job with `own_times` (the daily reminder) has no time of its own: it is due from the time each subject set for
itself (OwnTime), and only for the subjects that set one. Everything else (claims, retries) is the same.

A job with `nothing_to_do` asks first, for many subjects in one or a few queries, who needs no run today: at 09:00
everybody's reminders are due at once, and nearly nobody has a goal or a budget about to end. Every daily job has one.
Its answer may only name a subject whose run would certainly do nothing (no notice, entry, budget or alert): whenever
that isn't sure, the subject is left to the handler, which decides as it always did. So the question's conditions follow
the handler's, on each subject's own today; a change to one belongs in the other too. The question is only a shortcut:
when it fails, the handler runs for everybody it was about, so every handler must be right without it.

The server has one small CPU and answers the app from the same process, so a tick leaves room for the people using it: a
job runs a few subjects at a time (`at_once`), and after each run and each question the tick rests as long as that took,
within a limit (_give_way). Runs that mostly wait for the AI (the insight jobs, `waits_for_ai`) go more at a time: they
hardly need the CPU, and one by one they would hold up the rest of the tick.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Awaitable, Callable, Dict, List, Literal, Optional, Sequence, Set, Tuple

import budget_service as bs
import insights_service as ins
import insight_schedule
import notification_service as ns
import recurring_transaction_service as rts
import tunables
from sql import local_job_runs as runs_db
from tz_utils import as_utc, local_now, utc_now, zone_for

logger = logging.getLogger(__name__)

AT_ONCE = 2  # handlers of one daily job running at once: they need the CPU and the database
AI_AT_ONCE = 5  # of an insight job, and of the runs a daily job names in waits_for_ai: they mostly wait for the AI
REST_AT_MOST = 0.1  # seconds: the longest pause after a run (_give_way)
REST_AT_MOST_BATCH = 1.0  # and after a question: there are few, but each is work for hundreds of subjects at once
LAST_TICK = time(23, 45)  # of a day, on every clock (scheduler.py: every 15 minutes, as every zone's offset is)
BATCH = 500  # subjects asked about in one `nothing_to_do` query
KEEP_CLAIMS_DAYS = 7  # claims of local dates this many days before the tick's UTC date are deleted

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class OwnTime:
    """The time a subject set for itself, and the instant it was set."""
    at: time
    since: datetime

    def is_due(self, now: datetime, tz: tzinfo) -> bool:
        """True when that time has come today, at the instant `now` on the clock of `tz`, and had not passed already when
        it was set (then it starts the next day). A time after the day's last tick counts as that tick's: later would be
        tomorrow, and never."""
        due = datetime.combine(local_now(tz, now).date(), min(self.at, LAST_TICK), tzinfo=tz)
        return as_utc(self.since) <= as_utc(due) <= as_utc(now)


@dataclass
class LocalJob:
    """A daily job run for each subject at `at` on the subject's clock; weekday (0 = Monday) or day (of the month)
    limit it to that day. `time_key` names the admin setting (tunables) that holds the job's time, read on every use
    (never cached); `default_at` is the time without one, and the time of a job with no `time_key`. `own_times` reads
    {subject id: (time, when it was set)} for a job each subject sets the time of: `default_at` then only orders it
    among the jobs of a tick. `nothing_to_do` takes [(subject id, its today, its zone)] and answers the ids that need no
    run today, only the certain ones: their day is recorded as done, and `handler` never sees them. `at_once`: how many
    of its handlers run at the same time. `waits_for_ai` takes the same as `nothing_to_do` and answers the ids whose run
    mostly waits for the AI: these run after the batch's others, AI_AT_ONCE at a time."""
    id: str
    default_at: time
    subject: Literal["person", "book"]
    handler: Callable[[str, date, tzinfo], Awaitable[None]]
    weekday: Optional[int] = None
    day: Optional[int] = None
    time_key: Optional[str] = None
    own_times: Optional[Callable[[], Awaitable[Dict[str, Tuple[time, datetime]]]]] = None
    nothing_to_do: Optional[Callable[[List[Tuple[str, date, tzinfo]]], Awaitable[Set[str]]]] = None
    at_once: int = AT_ONCE
    waits_for_ai: Optional[Callable[[List[Tuple[str, date, tzinfo]]], Awaitable[Set[str]]]] = None

    @property
    def at(self) -> time:
        """The local time the job is due from: the admin setting `time_key` now, else `default_at`."""
        return tunables.time_of(self.time_key) if self.time_key else self.default_at

    def is_due(self, wall: datetime) -> bool:
        """True when the job is due on the subject's wall clock `wall` (naive local date and time)."""
        if self.weekday is not None and wall.weekday() != self.weekday:
            return False
        if self.day is not None and wall.day != self.day:
            return False
        return wall.time() >= self.at


def _cron_job(job_id: str, insight_type: str, time_key: str, handler) -> LocalJob:
    """A book job on the day of an insight cron (insight_schedule) at the time setting `time_key`: the "Next insight"
    line reads the same day and the same setting."""
    cron = insight_schedule.cron_for(insight_type)
    weekday = _WEEKDAYS.index(cron["day_of_week"]) if "day_of_week" in cron else None
    default_at = next(s.default for s in tunables.CATALOGUE if s.key == time_key)  # the catalogue's default, "HH:MM"
    return LocalJob(job_id, time(int(default_at[:2]), int(default_at[3:])), "book", handler, weekday=weekday,
                    day=cron.get("day"), time_key=time_key, at_once=AI_AT_ONCE)


# Times: the reminders at reminders_time (default 09:00), unusual spending at unusual_spending_time (08:00), the weekly
# insight at weekly_report_time (Monday 05:00) and the monthly one at monthly_report_time (the 1st, 06:00) are admin
# settings (tunables); budget rollovers (00:30) and recurring transactions (06:00) are fixed.
LOCAL_JOBS: List[LocalJob] = [
    LocalJob("goal_deadline_reminders", time(9, 0), "person", ns.goal_deadline_reminders_for_person,
             time_key="reminders_time", nothing_to_do=ns.no_goal_reminder_due),
    LocalJob("budget_ending_reminders", time(9, 0), "person", ns.budget_ending_reminders_for_person,
             time_key="reminders_time", nothing_to_do=ns.no_budget_ending),
    LocalJob("payment_reminders", time(9, 0), "person", ns.payment_reminders_for_person, time_key="reminders_time",
             nothing_to_do=ns.no_payment_due),
    LocalJob("unusual_spending", time(8, 0), "person", ns.unusual_spending_for_person, time_key="unusual_spending_time",
             nothing_to_do=ns.no_unusual_week),
    # Read through the module on every tick, as the subjects are.
    LocalJob("daily_reminder", time(20, 0), "person", ns.daily_reminder_for_person,
             own_times=lambda: runs_db.daily_reminder_times(), nothing_to_do=ns.added_something_today),
    LocalJob("budget_now_active", time(9, 0), "book", ns.budget_now_active_for_book, time_key="reminders_time",
             nothing_to_do=ns.nothing_to_announce),
    LocalJob("budget_rollovers", time(0, 30), "book", bs.budget_rollovers_for_book,
             nothing_to_do=bs.nothing_to_roll_over, waits_for_ai=bs.rollovers_waiting_for_ai),
    LocalJob("recurring_transactions", time(6, 0), "book", rts.recurring_for_book,
             nothing_to_do=rts.no_copy_due),
    _cron_job("weekly_insights", "weekly", "weekly_report_time", ins.weekly_insight_for_book),
    _cron_job("monthly_insights", "monthly", "monthly_report_time", ins.monthly_insight_for_book),
]

# The insight jobs call the AI and can run for minutes, so they have a tick of their own (scheduler.py): a slow insight
# run never holds back a reminder, a rollover or a recurring transaction.
INSIGHT_JOB_IDS = frozenset({"weekly_insights", "monthly_insights"})
INSIGHT_JOBS: List[LocalJob] = [job for job in LOCAL_JOBS if job.id in INSIGHT_JOB_IDS]
DAILY_JOBS: List[LocalJob] = [job for job in LOCAL_JOBS if job.id not in INSIGHT_JOB_IDS]


class TickResult(dict):
    """What a tick returns: how many runs each job made (by job id), a plain dict that compares == to one, plus
    `failed`: how many subjects each job failed for this tick (every job id of the tick, 0 when none). The scheduler's
    listener (job_events) records the failures as the run's problems."""

    def __init__(self, ran: Optional[Dict[str, int]] = None, failed: Optional[Dict[str, int]] = None):
        super().__init__(ran or {})
        self.failed: Dict[str, int] = dict(failed or {})


RunOutcome = Literal["ran", "skipped", "failed"]


async def _give_way(since: float, at_most: float = REST_AT_MOST) -> None:
    """Rest as long as the work begun at `since` (the event loop's clock) took, up to `at_most` seconds: the requests waiting
    meanwhile get the CPU and the database. When the server is busy the work takes longer, and so does the rest."""
    await asyncio.sleep(min(asyncio.get_running_loop().time() - since, at_most))


async def _run(job: LocalJob, subject_id: str, today: date, tz: tzinfo) -> RunOutcome:
    """Claim the job's day for the subject and run it: "ran" when it ran (the claim is then recorded as done),
    "skipped" when it was claimed already, "failed" when the handler raised (logged, and its claim released, so the
    next tick runs it again). A claim that raises (a database error) is logged and runs nothing ("skipped"); nothing is
    released, and the next tick tries the claim again. A claim left unfinished by a process that died is taken over
    once stale (runs_db.STALE_AFTER)."""
    try:
        claimed = await runs_db.claim(job.id, subject_id, today)
    except Exception:  # noqa: BLE001 - one subject's failure must not stop the others
        logger.exception(f"Could not claim local job {job.id} for {subject_id} on {today}; the next tick tries again")
        return "skipped"
    if not claimed:
        return "skipped"
    try:
        await job.handler(subject_id, today, tz)
    except Exception:  # noqa: BLE001 - one subject's failure must not stop the others
        logger.exception(f"Local job {job.id} failed for {subject_id} on {today}; the next tick retries it")
        try:
            await runs_db.release(job.id, subject_id, today)
        except Exception:  # noqa: BLE001
            logger.exception(f"Could not release the claim of {job.id} for {subject_id} on {today}")
        return "failed"
    try:
        await runs_db.finish(job.id, subject_id, today)
    except Exception:  # noqa: BLE001 - it ran: at worst a stale claim is taken over later (guards stop repeats)
        logger.exception(f"Could not record {job.id} for {subject_id} on {today} as done")
    return "ran"


async def _run_in_turn(job: LocalJob, due: List[Tuple[str, date, tzinfo]], at_once: int) -> List[RunOutcome]:
    """_run for each of these, `at_once` at a time, giving way after each."""
    slots = asyncio.Semaphore(at_once)

    async def turn(subject: Tuple[str, date, tzinfo]) -> RunOutcome:
        async with slots:
            started = asyncio.get_running_loop().time()
            outcome = await _run(job, *subject)
            await _give_way(started)
            return outcome
    return await asyncio.gather(*(turn(subject) for subject in due))


async def _run_left_over(job: LocalJob, due: List[Tuple[str, date, tzinfo]]) -> List[RunOutcome]:
    """Run the job for these, those that wait for the AI apart from the others (`waits_for_ai`). When that can't be
    read (logged), all of them run as the others do."""
    slow: Set[str] = set()
    if job.waits_for_ai is not None and due:
        try:
            slow = await job.waits_for_ai(due)
        except Exception:  # noqa: BLE001 - it only says how many run at a time
            logger.exception(f"Could not ask which runs of local job {job.id} wait for the AI")
    return (await _run_in_turn(job, [subject for subject in due if subject[0] not in slow], job.at_once)
            + await _run_in_turn(job, [subject for subject in due if subject[0] in slow], AI_AT_ONCE))


async def _run_all(job: LocalJob, due: List[Tuple[str, date, tzinfo]]) -> List[RunOutcome]:
    """Run the job for these (subject id, its today, its zone). With `nothing_to_do` they are asked about in batches
    first. For a batch that can't be asked about (logged) the handler runs for everybody: slower, but nobody's day is
    lost to a fault in the shortcut."""
    if job.nothing_to_do is None:
        return await _run_left_over(job, due)
    outcomes: List[RunOutcome] = []
    for i in range(0, len(due), BATCH):
        batch = due[i:i + BATCH]
        started = asyncio.get_running_loop().time()
        needless: Set[str] = set()
        try:
            needless = await job.nothing_to_do(batch)
            await runs_db.finish_unrun(job.id, [(subject_id, today) for subject_id, today, _ in batch
                                                if subject_id in needless])
        except Exception:  # noqa: BLE001 - the shortcut failed, not the job
            logger.exception(f"Could not ask who local job {job.id} has nothing to do for; it runs for all {len(batch)}")
            needless = set()
        outcomes += ["ran"] * len(needless)
        await _give_way(started, REST_AT_MOST_BATCH)
        outcomes += await _run_left_over(job, [subject for subject in batch if subject[0] not in needless])
    return outcomes


async def run_due_local_jobs(now: Optional[datetime] = None, jobs: Optional[Sequence[LocalJob]] = None) -> TickResult:
    """The tick: run every job (of `jobs`, default all of LOCAL_JOBS) for every subject whose local time for it has
    passed today and whose local date it hasn't run for yet. `now`: the instant of the tick (default: now). Returns how
    many runs each job made (by job id), with the subjects each failed for as `.failed` (TickResult). Earlier local
    times run first (a catch-up tick rolls budgets over before it announces them)."""
    now = as_utc(now) if now is not None else utc_now()
    jobs = LOCAL_JOBS if jobs is None else list(jobs)
    needed = {job.subject for job in jobs}
    subjects = {
        "person": await runs_db.person_subjects() if "person" in needed else [],
        "book": await runs_db.book_subjects() if "book" in needed else [],
    }
    clocks: Dict[Optional[str], Tuple[tzinfo, datetime]] = {}  # each zone and its wall clock at `now`
    for _, zone_name in subjects["person"] + subjects["book"]:
        if zone_name not in clocks:
            tz = zone_for(zone_name)
            clocks[zone_name] = tz, local_now(tz, now)
    counts = {job.id: 0 for job in jobs}
    failed = {job.id: 0 for job in jobs}
    for job in sorted(jobs, key=lambda j: j.at):
        # The subjects the job is due for on their own clock; only then are the live claims of that job read (and only
        # of the local dates those subjects are on: the UTC date, the day before or the day after), not every job's.
        candidates = []
        own: Dict[str, OwnTime] = {}
        if job.own_times is not None:
            try:
                own = {subject_id: OwnTime(*set_) for subject_id, set_ in (await job.own_times()).items()}
            except Exception:  # noqa: BLE001 - the other jobs must run
                logger.exception(f"Could not read the times of local job {job.id}; the next tick tries again")
                failed[job.id] = 1
                continue
        due_zones = {name for name, (_, wall) in clocks.items() if job.is_due(wall)}  # not used with own_times
        for subject_id, zone_name in subjects[job.subject]:
            tz, wall = clocks[zone_name]
            if (zone_name in due_zones if job.own_times is None
                    else subject_id in own and own[subject_id].is_due(now, tz)):
                candidates.append((subject_id, tz, wall.date()))
        claimed = (await runs_db.claimed_for(job.id, {local_date for _, _, local_date in candidates})
                   if candidates else set())
        outcomes = await _run_all(job, [(subject_id, local_date, tz) for subject_id, tz, local_date in candidates
                                        if (subject_id, local_date) not in claimed])
        counts[job.id] = sum(1 for outcome in outcomes if outcome == "ran")
        failed[job.id] = sum(1 for outcome in outcomes if outcome == "failed")
    try:
        await runs_db.forget_before(now.date() - timedelta(days=KEEP_CLAIMS_DAYS))
    except Exception:  # noqa: BLE001 - old claims are only clutter
        logger.exception("Could not delete old local job claims")
    return TickResult(counts, failed)
