"""Records of scheduled job runs (job_runs), written by the scheduler's listener (job_events.py).

A run is inserted `running` when the scheduler submits it and finished when it ends: `ok`, `problem` (it reported
problems without raising), `failed` (it raised), `missed` (too late to run). A run skipped because the previous one was
still running is written finished at once (`skipped`). Runs a restart cut short are marked `interrupted` at the next
start. Kept 14 days (tidy.tidy_records).

Every reader answers rows with `duration_ms`: for a run that ran to an end (ok, problem, failed) the listener's
monotonic measure (detail.duration_ms) when it has one, else the gap between started_at and finished_at; None for
every other status (running, skipped, missed, interrupted).
"""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set

from sqlalchemy import case, delete, func, insert, select, union_all, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql.db import execute, fetch_all
from sql.tables import job_runs as jr

SUMMARY_MAX = 200
ERROR_MAX = 500
LOCAL_TICKS = ("local_jobs_tick", "local_insights_tick")
INTERRUPTED_SUMMARY = "The server restarted during this run"
TIMED = ("ok", "problem", "failed")  # the statuses of a run that ran to an end: only these have a duration


def _cut(text: Optional[str], limit: int) -> Optional[str]:
    return None if text is None else str(text)[:limit]


def _row(row: Dict[str, Any]) -> Dict[str, Any]:
    if row.get("status") not in TIMED:  # it didn't run to an end: a skipped, missed, cut or running run has no time
        return {**row, "duration_ms": None}
    detail = row.get("detail") if isinstance(row.get("detail"), dict) else None
    duration = detail.get("duration_ms") if detail else None
    if not isinstance(duration, int) and row.get("finished_at") and row.get("started_at"):
        duration = max(0, int((row["finished_at"] - row["started_at"]).total_seconds() * 1000))
    return {**row, "duration_ms": duration if isinstance(duration, int) else None}


async def start(run_id: str, job_id: str, started_at: datetime, trigger: str, triggered_by: Optional[str]) -> None:
    """A run began: insert it `running`. Writing the same run again does nothing (a retry after a lost answer)."""
    await execute(pg_insert(jr).values(id=run_id, job_id=job_id, started_at=started_at, status="running",
                                       trigger=trigger, triggered_by=triggered_by)
                  .on_conflict_do_nothing(index_elements=[jr.c.id]))


async def finish(run_id: str, finished_at: datetime, status: str, summary: Optional[str], problems: int,
                 error: Optional[str], detail: Optional[Dict[str, Any]]) -> None:
    """A run ended: its status, summary (cut to 200 characters), problems, error (cut to 500) and detail."""
    await execute(update(jr).where(jr.c.id == run_id).values(
        finished_at=finished_at, status=status, summary=_cut(summary, SUMMARY_MAX), problems=max(0, int(problems)),
        error=_cut(error, ERROR_MAX), detail=detail))


async def insert_finished(job_id: str, at: datetime, status: str, summary: Optional[str]) -> str:
    """A run that never started (skipped, or missed with no start seen), written finished at `at`; its id."""
    run_id = uuid.uuid4().hex
    await execute(insert(jr).values(id=run_id, job_id=job_id, started_at=at, finished_at=at, status=status,
                                    summary=_cut(summary, SUMMARY_MAX)))
    return run_id


async def mark_interrupted(before: datetime) -> int:
    """Runs still `running` that started before `before` (this process's start) were cut by a restart: mark them
    `interrupted`, finished now. How many."""
    return await execute(update(jr).where(jr.c.status == "running", jr.c.started_at < before).values(
        status="interrupted", finished_at=func.now(), summary=INTERRUPTED_SUMMARY))


async def _newest_per_job(job_ids: Sequence[str], limit: int, finished_only: bool) -> Dict[str, List[Dict[str, Any]]]:
    """{job id: its newest `limit` runs, newest first} for each of `job_ids` that has any (`finished_only`: runs that
    ran to an end). One short read per job on ix_job_runs_job_started (job_id, started_at DESC), joined by UNION ALL:
    never a scan of the 14 days of runs."""
    ids = list(dict.fromkeys(job_ids))
    if not ids or limit < 1:
        return {}
    parts = []
    for job_id in ids:
        one = select(jr).where(jr.c.job_id == job_id)
        if finished_only:
            one = one.where(jr.c.status.in_(TIMED))
        parts.append(select(one.order_by(jr.c.started_at.desc(), jr.c.id).limit(limit).subquery()))
    rows = await fetch_all(parts[0] if len(parts) == 1 else union_all(*parts))
    out: Dict[str, List[Dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: r["id"]):  # newest first, ties by id (as each part's ORDER BY)
        out.setdefault(row["job_id"], []).append(row)
    return {job_id: [_row(r) for r in sorted(runs, key=lambda r: r["started_at"], reverse=True)]
            for job_id, runs in out.items()}


async def latest_per_job(job_ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """The newest run (any status) of each of `job_ids` that has one, by job id."""
    return {job_id: runs[0] for job_id, runs in (await _newest_per_job(job_ids, 1, False)).items()}


async def ran_since(job_ids: Sequence[str], since: datetime) -> Set[str]:
    """Which of `job_ids` have a run started since `since`."""
    ids = list(dict.fromkeys(job_ids))
    if not ids:
        return set()
    rows = await fetch_all(select(jr.c.job_id).distinct().where(jr.c.job_id.in_(ids), jr.c.started_at >= since))
    return {row["job_id"] for row in rows}


async def counts_since(since: datetime) -> Dict[str, Dict[str, int]]:
    """{job id: {"runs", "failed"}} of the runs started since `since`; failed = status failed or problem."""
    failed = func.count(case((jr.c.status.in_(("failed", "problem")), 1)))
    rows = await fetch_all(select(jr.c.job_id, func.count().label("runs"), failed.label("failed"))
                           .where(jr.c.started_at >= since).group_by(jr.c.job_id))
    return {row["job_id"]: {"runs": int(row["runs"]), "failed": int(row["failed"])} for row in rows}


async def runs(job_id: str, limit: int) -> List[Dict[str, Any]]:
    """The job's newest `limit` runs, newest first."""
    rows = await fetch_all(select(jr).where(jr.c.job_id == job_id)
                           .order_by(jr.c.started_at.desc(), jr.c.id).limit(limit))
    return [_row(row) for row in rows]


async def local_failures_since(since: datetime) -> Dict[str, int]:
    """{local job id: subjects that failed} summed over the two local ticks' runs since `since` (their detail.failed)."""
    rows = await fetch_all(select(jr.c.detail).where(jr.c.job_id.in_(LOCAL_TICKS), jr.c.started_at >= since,
                                                     jr.c.detail.isnot(None)))
    out: Dict[str, int] = {}
    for row in rows:
        failed = (row["detail"] or {}).get("failed") if isinstance(row["detail"], dict) else None
        if not isinstance(failed, dict):
            continue
        for job, n in failed.items():
            if isinstance(n, int) and not isinstance(n, bool):
                out[job] = out.get(job, 0) + n
    return out


async def prune(before: datetime) -> int:
    """Delete the runs started before `before`; how many."""
    return await execute(delete(jr).where(jr.c.started_at < before))


async def recent_finished(job_ids: Sequence[str], limit: int) -> Dict[str, List[Dict[str, Any]]]:
    """For each of `job_ids`, its newest `limit` runs that ran to an end (ok, problem, failed), newest first. Running,
    skipped, missed and interrupted runs are not counted. Jobs with none are left out. Bounded: `limit` rows per job
    from the (job_id, started_at) index (each alert check, health load and Overview load reads it)."""
    return await _newest_per_job(job_ids, limit, True)