"""Recording every run of a scheduled job (job_runs) from the scheduler's own events (spec ruling R1).

scheduler.start_scheduler registers on_event for MASK, so no job function is wrapped (job.func stays each job's own
function) and a job added later is recorded too. What each event writes:
- submitted: a `running` row (trigger "manual" with the admin id when request_manual asked for this job since its last
  submission, else "schedule"); the run and a monotonic start are kept per job (one run at a time: max_instances 1).
- executed: `ok`, or `problem` when the job's describer (job_catalog) counts problems; its summary; detail
  {"duration_ms"} and, for the local ticks, {"ran", "failed"} per local job.
- error: `failed`, with clean_error(exception): its class and a redacted, email-masked message of at most 200
  characters (ruling R2: a record keeps the kind of failure, not data). A run the scheduler's shutdown cancelled (a
  restart, a deploy) is `interrupted`, not failed.
- missed: the started row becomes `missed` (a finished `missed` row when no start was seen).
- max instances: a finished `skipped` row, "Still running from before".

The listener runs on the event loop (AsyncIOScheduler) and never blocks it or raises: each write is a task kept in a
module set until done, a finish waits for its start, and any failure is logged and swallowed. A run whose start write
failed is written whole when it finishes.
"""
import asyncio
import contextvars
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Dict, Optional, Set

from apscheduler.events import (EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MAX_INSTANCES, EVENT_JOB_MISSED,
                                EVENT_JOB_SUBMITTED)

import job_catalog
from ai_providers.errors import redact
from sql import job_runs

logger = logging.getLogger(__name__)

MASK = EVENT_JOB_SUBMITTED | EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES

ERROR_MAX = 200
SKIPPED_SUMMARY = "Still running from before"
MISSED_SUMMARY = "Too late to run; the next run is on schedule"
FAILED_SUMMARY = "Stopped with an error"
FINISH_RETRY_PAUSES = (1.0, 5.0)  # seconds before each new try of a failed finish write
_EMAIL = re.compile(r"[^\s@<>()\[\]\"',;:]+@[^\s@<>()\[\]\"',;:]+")


@dataclass
class _Run:
    id: str
    started_at: datetime
    started: float  # time.monotonic() at submission
    trigger: str
    admin_id: Optional[str]
    start_task: Optional["asyncio.Task[bool]"] = None


MANUAL_WAIT = 120.0  # seconds a Run now request waits for its submission before it is dropped

_manual: Dict[str, str] = {}  # job id -> the admin id of a Run now not yet submitted
_manual_at: Dict[str, float] = {}  # job id -> time.monotonic() of that request
_current: Dict[str, _Run] = {}  # job id -> its run in progress
_pending: Set["asyncio.Task[Any]"] = set()


def request_manual(job_id: str, admin_id: str) -> None:
    """The next submission of `job_id` is a Run now by `admin_id` (call before moving its next run to now). The
    request is used up by that submission, dropped when the scheduler skips or misses the run, and ignored once it
    is MANUAL_WAIT old (then the next run is recorded as scheduled)."""
    _manual[job_id] = admin_id
    _manual_at[job_id] = time.monotonic()


def manual_pending(job_id: str) -> bool:
    """True while a Run now of `job_id` was asked for and its run has not been submitted yet (at most MANUAL_WAIT)."""
    asked = _manual_at.get(job_id)
    return job_id in _manual and asked is not None and time.monotonic() - asked < MANUAL_WAIT


def cancel_manual(job_id: str) -> None:
    """Drop a Run now request of `job_id` (moving its run failed)."""
    _manual.pop(job_id, None)
    _manual_at.pop(job_id, None)


def _take_manual(job_id: str) -> Optional[str]:
    """The admin id of a live Run now request of `job_id`, used up; None when there is none (or it is too old)."""
    live = manual_pending(job_id)
    admin_id = _manual.get(job_id)
    cancel_manual(job_id)
    return admin_id if live else None


def running(job_id: str) -> bool:
    """True while a run of `job_id` was submitted and has not finished (as far as this process saw)."""
    return job_id in _current


async def drain() -> None:
    """Wait until every pending record write is done (tests; a shutdown)."""
    while _pending:
        await asyncio.gather(*list(_pending), return_exceptions=True)


async def settle(wait_runs: float = 2.0) -> None:
    """At shutdown, after scheduler.shutdown(): let the queued shutdown run and the runs it cancels report back (they
    are recorded `interrupted`), for at most `wait_runs` seconds, then wait for every pending record write."""
    deadline = time.monotonic() + wait_runs
    await asyncio.sleep(0)  # AsyncIOScheduler.shutdown is only queued on the loop: let it run
    while _current and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    await drain()


def clean_error(exc: BaseException) -> str:
    """'<class>: <message>' with email addresses masked and anything like an API key redacted, at most 200 characters."""
    message = _EMAIL.sub("•••@•••", str(exc) or "")
    message = redact(message).strip()
    text = f"{type(exc).__name__}: {message}" if message else type(exc).__name__
    return text[:ERROR_MAX]


def on_event(event: Any) -> None:
    """The scheduler's listener (sync, on the event loop). Never raises."""
    try:
        _handle(event)
    except Exception:  # noqa: BLE001 - recording must never stop the scheduler or a job
        logger.exception("Could not record a scheduled job event")


def _handle(event: Any) -> None:
    code, job_id = event.code, event.job_id
    now = datetime.now(timezone.utc)
    if code == EVENT_JOB_SUBMITTED:
        admin_id = _take_manual(job_id)
        run = _Run(uuid.uuid4().hex, now, time.monotonic(), "manual" if admin_id else "schedule", admin_id)
        run.start_task = _spawn(_guard(job_runs.start(run.id, job_id, now, run.trigger, admin_id), "start", job_id))
        _current[job_id] = run
    elif code == EVENT_JOB_MAX_INSTANCES:
        cancel_manual(job_id)  # a Run now the scheduler skipped: the next scheduled run is not a manual one
        _spawn(_guard(job_runs.insert_finished(job_id, now, "skipped", SKIPPED_SUMMARY), "skipped", job_id))
    elif code in (EVENT_JOB_EXECUTED, EVENT_JOB_ERROR, EVENT_JOB_MISSED):
        run = _current.pop(job_id, None)
        if code == EVENT_JOB_MISSED:
            cancel_manual(job_id)  # a missed Run now is not carried over to the next scheduled run
            status, summary, problems, error, detail = "missed", MISSED_SUMMARY, 0, None, None
        elif code == EVENT_JOB_ERROR and isinstance(event.exception, asyncio.CancelledError):
            # The scheduler's shutdown (a restart, a deploy) cancelled the run: it was cut, it did not fail.
            status, summary, problems, error, detail = "interrupted", job_runs.INTERRUPTED_SUMMARY, 0, None, None
        elif code == EVENT_JOB_ERROR:
            status, summary, problems = "failed", FAILED_SUMMARY, 0
            error, detail = clean_error(event.exception), None
        else:
            summary, problems = job_catalog.describe_for(job_id, event.retval)
            status, error, detail = ("problem" if problems else "ok"), None, _detail(event.retval)
        if run is not None:
            duration = max(0, int((time.monotonic() - run.started) * 1000))
            if status in ("ok", "problem", "failed"):
                detail = {**(detail or {}), "duration_ms": duration}
            _spawn(_finish(run, job_id, now, status, summary, problems, error, detail))
        elif code == EVENT_JOB_MISSED:
            _spawn(_guard(job_runs.insert_finished(job_id, now, "missed", MISSED_SUMMARY), "missed", job_id))
        else:
            _spawn(_whole(job_id, now, status, summary, problems, error, detail))


def _detail(retval: Any) -> Optional[Dict[str, Any]]:
    """The local ticks' per-job runs and failures (their TickResult); None for other jobs."""
    failed = getattr(retval, "failed", None)
    if isinstance(retval, dict) and isinstance(failed, dict):
        return {"ran": {str(k): v for k, v in retval.items()}, "failed": {str(k): v for k, v in failed.items()}}
    return None


async def _finish(run: _Run, job_id: str, now: datetime, status: str, summary: Optional[str], problems: int,
                  error: Optional[str], detail: Optional[Dict[str, Any]]) -> None:
    started_ok = await run.start_task if run.start_task is not None else False
    if not started_ok:  # the start write failed (or its answer was lost): write it again; start ignores a repeat
        await _guard(job_runs.start(run.id, job_id, run.started_at, run.trigger, run.admin_id), "start (retry)",
                     job_id)
    # A finish that fails is tried again, so a short database blip doesn't leave the run `running` (the next start
    # would label it as cut by the restart).
    for attempt, pause in enumerate(FINISH_RETRY_PAUSES + (None,)):
        what = "finish" if attempt == 0 else f"finish (retry {attempt})"
        if await _guard(job_runs.finish(run.id, now, status, summary, problems, error, detail), what, job_id):
            return
        if pause is not None:
            await asyncio.sleep(pause)


async def _whole(job_id: str, now: datetime, status: str, summary: Optional[str], problems: int,
                 error: Optional[str], detail: Optional[Dict[str, Any]]) -> None:
    """A run that finished with no submission seen (the listener came in late): write it whole."""
    run_id = uuid.uuid4().hex
    if await _guard(job_runs.start(run_id, job_id, now, "schedule", None), "start", job_id):
        await _guard(job_runs.finish(run_id, now, status, summary, problems, error, detail), "finish", job_id)


async def _guard(write: Awaitable[Any], what: str, job_id: str) -> bool:
    """Await a record write; True when it worked. A failure is logged, never raised."""
    try:
        await write
        return True
    except Exception:  # noqa: BLE001
        logger.exception(f"Could not record the {what} of a run of {job_id}")
        return False


def _spawn(coro: Awaitable[Any]) -> Optional["asyncio.Task[Any]"]:
    """Run a record write as a task kept in _pending until done. It starts from an empty context, so it never joins a
    database transaction the code that triggered the event (a Run now request) may hold."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        logger.warning("A scheduled job event came with no running event loop; not recorded")
        return None
    task = loop.create_task(coro, context=contextvars.Context())
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task
