"""Server health (admin panel, Owner group): is the server healthy, and did anything get stuck? Super admin only.
See docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 2.

Computed on request, every part on its own: a part that fails or takes too long answers {"error": "unavailable"} (and the
failure is logged) while the rest still answer. Nothing here calls a paid service: the AI providers are read from
recorded state (ai_providers.status), the mail server is not contacted (its settings and counters are shown), and no
connection string, key or password is ever part of an answer.

Timeouts: each part that reads the database 6 s (they run at the same time); each file, /proc or memory reading 3 s
(run in a thread, so a stuck disk can't block the event loop).
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Optional

from apscheduler.schedulers.base import STATE_RUNNING
from fastapi import APIRouter, Depends

import email_service
import job_catalog
import scheduler
import server_info
import telegram_alerts
from admin_utils import require_super_admin
from ai_providers import status as ai_status
from plans import quota
from sql import broadcasts as broadcasts_db
from sql import custom_insights as custom_insights_db
from sql import job_runs, server_starts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/health", tags=["admin", "health"])

DB_TIMEOUT = 6.0     # seconds for a part that reads the database (the size reading waits at most 3 of them)
LOCAL_TIMEOUT = 3.0  # seconds for a part that reads files, /proc or memory
DAY = timedelta(hours=24)
STUCK_AFTER = timedelta(minutes=20)  # a custom insight pending longer than this is stuck
RESTARTS = 10
UNAVAILABLE = {"error": "unavailable"}


def _ts(value: Any) -> Optional[str]:
    return value.astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else None


async def _part(name: str, make: Callable[[], Awaitable[Any]], timeout: float) -> Any:
    """One part of the answer: its value, or {"error": "unavailable"} when it raised or ran past `timeout`."""
    try:
        return await asyncio.wait_for(make(), timeout)
    except Exception as e:  # noqa: BLE001 - one part never takes the page down (includes the timeout)
        # The class only: an error's own text could hold a connection string or a key.
        logger.error(f"Server health: the {name} part is unavailable ({type(e).__name__})")
        return dict(UNAVAILABLE)


async def _sync_part(name: str, fn: Callable[[], Any]) -> Any:
    async def run():
        return await asyncio.to_thread(fn)
    return await _part(name, run, LOCAL_TIMEOUT)


def telegram_view() -> Dict[str, Any]:
    """Whether Telegram alerts are set up, the chat (masked), the last send error (class and status) and the last
    send. Never the token (telegram_alerts.view)."""
    return telegram_alerts.view()


async def _server() -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    started = server_info.STARTED_AT
    rows = await server_starts.recent(RESTARTS)
    return {
        "started_at": _ts(started),
        "uptime_s": max(0, int((now - started).total_seconds())) if started else None,
        "commit": server_info.commit(),
        "restarts": [{"started_at": _ts(r.get("started_at")), "commit": r.get("commit"),
                      "migration": r.get("migration")} for r in rows],
    }


async def _scheduler() -> Dict[str, Any]:
    sched = scheduler.current()
    running = sched is not None and getattr(sched, "state", None) == STATE_RUNNING
    heartbeat = None
    for run in await job_runs.runs("due_broadcasts", 5):  # the newest one that ended is the heartbeat
        if run.get("finished_at") is not None and run.get("status") in ("ok", "problem"):
            heartbeat = run["finished_at"]
            break
    failing = len(await job_catalog.failing_jobs())  # the same rule the alert check uses
    return {"running": running, "minute_job_last_at": _ts(heartbeat), "jobs_failing": failing}


def _email() -> Dict[str, Any]:
    return {**email_service.public_mail_view(), "stats": email_service.mail_stats()}


async def _ai() -> Dict[str, Any]:
    return {"providers": await ai_status.provider_status(), "cost_cap_hits_today": quota.cap_hits_today()}


async def _things() -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    broken = await broadcasts_db.count_by_status_since(("missed", "failed"), now - DAY)
    stuck = await custom_insights_db.count_pending_older_than(now - STUCK_AFTER)
    counts = await job_runs.counts_since(now - DAY)
    return {"broadcasts_missed_24h": broken.get("missed", 0), "broadcasts_failed_24h": broken.get("failed", 0),
            "reports_stuck": stuck, "jobs_failed_24h": sum(c.get("failed", 0) for job_id, c in counts.items()
                                   if job_catalog.by_id(job_id) is not None)}


def _disk() -> Optional[Dict[str, Any]]:
    reading = server_info.disk()
    return None if reading is None else {**reading, "tone": server_info.tone("disk", reading["pct"])}


def _memory() -> Optional[Dict[str, Any]]:
    reading = server_info.memory()
    if reading is None:
        return None
    if reading["available"] is None:  # unknown, not a problem
        return {**reading, "tone": None}
    return {**reading, "tone": server_info.tone("memory", reading["available"] / reading["total"])}


@router.get("")
async def get_health(current_admin: dict = Depends(require_super_admin)):
    server, database, sched, ai, things, disk, memory, load, email, telegram = await asyncio.gather(
        _part("server", _server, DB_TIMEOUT),
        _part("database", server_info.database, DB_TIMEOUT),
        _part("scheduler", _scheduler, DB_TIMEOUT),
        _part("ai", _ai, DB_TIMEOUT),
        _part("things", _things, DB_TIMEOUT),
        _sync_part("disk", _disk),
        _sync_part("memory", _memory),
        _sync_part("load", server_info.load),
        _sync_part("email", _email),
        _sync_part("telegram", telegram_view),
    )
    return {"server": server, "database": database, "disk": disk, "memory": memory, "load": load,
            "scheduler": sched, "email": email, "telegram": telegram, "ai": ai, "things": things,
            "checked_at": datetime.now(timezone.utc).isoformat()}
