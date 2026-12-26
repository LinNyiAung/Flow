"""Background jobs (admin panel, Owner group): every scheduled job with its last run, next run and 24 h counts, the
people's local jobs, a job's last runs, and Run now. Super admin only; Run now is logged (`job_run_now`).
See docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 1.

Run now (spec rulings R4, R5) moves the job's next run to now inside the scheduler: it runs through the scheduler's
own executor, so max_instances (one run at a time), coalescing and the run record apply exactly as for a scheduled run,
and the regular schedule resumes after it. It is refused:
- 404 job_not_found: not a catalogue job;
- 409 job_not_runnable: the catalogue doesn't offer Run now (purge_held_accounts removes accounts for good;
  local_insights_tick calls the paid AI). Refused here, not only hidden in the panel;
- 503 scheduler_off: no scheduler running in this process, or it doesn't have the job, or moving the run failed;
- 409 job_running: the listener has a run of the job in progress, or a Run now of it was asked for and its run hasn't
  started yet (a second press never queues a second run). Should the scheduler's own run start at the same moment
  anyway, max_instances refuses the second one (recorded `skipped`), so the job never runs twice at once.
"""
import contextvars
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from apscheduler.schedulers.base import STATE_RUNNING
from fastapi import APIRouter, Depends, HTTPException, Query, status

import job_catalog
import job_events
import local_jobs
import scheduler
import server_info
from admin_utils import log_admin_action, require_super_admin
from sql import job_runs
from sql import local_job_runs
from tz_utils import default_zone

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/jobs", tags=["admin", "jobs"])

DAY = timedelta(hours=24)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
RUN_KEYS = ("id", "job_id", "started_at", "finished_at", "status", "trigger", "triggered_by", "summary", "problems",
            "duration_ms", "error")


def _refuse(code: int, key: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": key, "message": message})


def _not_found() -> HTTPException:
    return _refuse(status.HTTP_404_NOT_FOUND, "job_not_found", "There is no job with that id")


def _ts(value: Optional[datetime]) -> Optional[str]:
    return value.astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else None


def _run(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A job_runs row as the panel reads it (times in ISO UTC); None for none."""
    if not row:
        return None
    out = {key: row.get(key) for key in RUN_KEYS}
    for key in ("started_at", "finished_at"):
        out[key] = _ts(row.get(key))
    return out


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _scheduler_on(sched: Any) -> bool:
    return sched is not None and getattr(sched, "state", None) == STATE_RUNNING


def _next_run(sched: Any, job_id: str) -> Optional[str]:
    if sched is None:
        return None
    try:
        job = sched.get_job(job_id)
    except Exception:  # noqa: BLE001 - a fact for the panel only
        logger.exception(f"Could not read the next run of {job_id}")
        return None
    return _ts(getattr(job, "next_run_time", None)) if job is not None else None


def run_now(job_id: str, admin: dict, sched: Any) -> None:
    """Ask the scheduler `sched` to run `job_id` now for `admin`, or raise the refusal (see the module docstring).
    The listener records the run as manual, by the admin."""
    job = job_catalog.by_id(job_id)
    if job is None:
        raise _not_found()
    if not job.run_now:
        raise _refuse(status.HTTP_409_CONFLICT, "job_not_runnable", "This job only runs on its own schedule")
    if not _scheduler_on(sched) or sched.get_job(job_id) is None:
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "scheduler_off", "The scheduler is not running this job")
    if job_events.running(job_id) or job_events.manual_pending(job_id):
        raise _refuse(status.HTTP_409_CONFLICT, "job_running", "The job is running right now")
    job_events.request_manual(job_id, admin["_id"])
    try:
        # From an empty context: modify_job wakes the scheduler with call_soon_threadsafe, which copies the current
        # context into the job's run and every later wakeup; the request's context (a transaction) must not go along.
        contextvars.Context().run(sched.modify_job, job_id, next_run_time=datetime.now(default_zone()))
    except Exception:  # noqa: BLE001 - e.g. the job was removed meanwhile
        job_events.cancel_manual(job_id)
        logger.exception(f"Could not move the next run of {job_id} to now")
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "scheduler_off", "The scheduler is not running this job")


@router.get("")
async def list_jobs(current_admin: dict = Depends(require_super_admin)):
    sched = scheduler.current()
    since = datetime.now(timezone.utc) - DAY
    latest = await job_runs.latest_per_job([job.id for job in job_catalog.JOBS])
    counts = await job_runs.counts_since(since)
    done = await local_job_runs.done_since(since)
    failed = await job_runs.local_failures_since(since)
    # The alert rule's own test (job_catalog.failing_jobs), so the page's red banner and the alerts never disagree.
    failing = {job.id for job, _ in await job_catalog.failing_jobs()}
    jobs = []
    for job in job_catalog.JOBS:
        n = counts.get(job.id, {})
        jobs.append({
            "id": job.id, "name": job.name, "schedule": job.schedule, "run_now": job.run_now,
            "running": job_events.running(job.id), "next_run_at": _next_run(sched, job.id),
            "last_run": _run(latest.get(job.id)), "runs_24h": n.get("runs", 0), "failed_24h": n.get("failed", 0),
            "failing": job.id in failing,
        })
    local = []
    for lj in local_jobs.LOCAL_JOBS:
        day = WEEKDAYS[lj.weekday] if lj.weekday is not None else _ordinal(lj.day) if lj.day is not None else None
        local.append({
            "id": lj.id, "name": job_catalog.LOCAL_NAMES.get(lj.id, lj.id),
            "time": lj.at.strftime("%H:%M") if lj.own_times is None else None,  # None: everybody has their own
            "day": day, "done_24h": done.get(lj.id, 0), "failed_24h": failed.get(lj.id, 0),
        })
    server = {"started_at": _ts(server_info.STARTED_AT), "commit": server_info.commit(),
              "scheduler_running": _scheduler_on(sched)}
    return {"server": server, "jobs": jobs, "local_jobs": local}


@router.get("/{job_id}/runs")
async def list_runs(job_id: str, limit: int = Query(24, ge=1, le=100),
                    current_admin: dict = Depends(require_super_admin)):
    if job_catalog.by_id(job_id) is None:
        raise _not_found()
    return {"items": [_run(row) for row in await job_runs.runs(job_id, limit)]}


@router.post("/{job_id}/run", status_code=status.HTTP_202_ACCEPTED)
async def run_job_now(job_id: str, current_admin: dict = Depends(require_super_admin)):
    run_now(job_id, current_admin, scheduler.current())
    job = job_catalog.by_id(job_id)
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"], action="job_run_now",
                           details=job.name if job else job_id)
    return {"started": True}
