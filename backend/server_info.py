"""Facts about this server process: the checkout's commit and this start (Server health and Background jobs).

commit() reads the short hash from the checkout's .git files (spec ruling R7: no git process; a worktree's .git file,
its commondir, loose refs and packed-refs), once, and answers "unknown" when it can't. record_start() notes this start
in server_starts with the commit and the database's migration, and sets STARTED_AT.
"""
import asyncio
import logging
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text

from sql import server_starts
from sql.db import fetch_value

logger = logging.getLogger(__name__)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STARTED_AT: Optional[datetime] = None

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_commit: Optional[str] = None


def _read(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def _git_dirs(repo: str):
    """(this checkout's git dir, the common git dir), or None when `repo` has no .git."""
    dot_git = os.path.join(repo, ".git")
    if os.path.isdir(dot_git):
        git_dir = dot_git
    elif os.path.isfile(dot_git):
        line = _read(dot_git) or ""
        if not line.startswith("gitdir:"):
            return None
        git_dir = line[len("gitdir:"):].strip()
        if not os.path.isabs(git_dir):
            git_dir = os.path.normpath(os.path.join(repo, git_dir))
    else:
        return None
    common = _read(os.path.join(git_dir, "commondir"))
    if common:
        common = common if os.path.isabs(common) else os.path.normpath(os.path.join(git_dir, common))
    return git_dir, common or git_dir


def _resolve(ref: str, git_dir: str, common: str) -> Optional[str]:
    for base in (git_dir, common):
        value = _read(os.path.join(base, *ref.split("/")))
        if value:
            return value
    for base in (git_dir, common):
        packed = _read(os.path.join(base, "packed-refs"))
        for line in (packed or "").splitlines():
            if line and line[0] not in "#^":
                sha, _, name = line.partition(" ")
                if name.strip() == ref:
                    return sha
    return None


def _read_commit(repo: str = REPO) -> Optional[str]:
    dirs = _git_dirs(repo)
    if dirs is None:
        return None
    git_dir, common = dirs
    value = _read(os.path.join(git_dir, "HEAD"))
    for _ in range(5):  # a symbolic ref may point at another
        if not value or not value.startswith("ref:"):
            break
        value = _resolve(value[len("ref:"):].strip(), git_dir, common)
    return value[:7] if value and _SHA.fullmatch(value) else None


def commit() -> str:
    """The checkout's short commit hash, read once; "unknown" when it can't be read."""
    global _commit
    if _commit is None:
        try:
            _commit = _read_commit() or "unknown"
        except Exception:  # noqa: BLE001 - a fact for the panel only
            logger.exception("Could not read the checkout's commit")
            _commit = "unknown"
    return _commit


async def record_start(now: Optional[datetime] = None) -> None:
    """Note this start of the server (STARTED_AT, and a server_starts row with the commit and the database's
    migration). A database error is logged; the start goes on."""
    global STARTED_AT
    now = now or datetime.now(timezone.utc)
    STARTED_AT = now
    try:
        migration = await server_starts.current_migration()
    except Exception:  # noqa: BLE001
        logger.exception("Could not read the database's migration at startup")
        migration = None
    try:
        await server_starts.insert_start(uuid.uuid4().hex, now, commit(), migration)
    except Exception:  # noqa: BLE001
        logger.exception("Could not record this server start")


# ---- Server health readings (spec section 2; standard library only, ruling R8) ----
# Each one answers None when it can't be read, and holds no secret: sizes and counts only.
BACKEND = os.path.dirname(os.path.abspath(__file__))
WATCH = {"disk": 80.0, "memory": 0.15}      # disk: percent used at or over; memory: share available under
PROBLEM = {"disk": 90.0, "memory": 0.05}


def disk() -> Optional[dict]:
    """The backend folder's disk: total, used, free (bytes) and pct used (0 to 100, one decimal)."""
    try:
        usage = shutil.disk_usage(BACKEND)
    except OSError:
        return None
    if not usage.total:
        return None
    return {"total": usage.total, "used": usage.used, "free": usage.free,
            "pct": round(usage.used * 100.0 / usage.total, 1)}


# Written by deploy/server/backup.sh after a copy is on Google Drive and was compared with ours: "<unix time> <bytes> <name>"
BACKUP_STAMP = "/var/lib/toepwar-backup/last-ok"
# Written by its setup, before the first backup: "<unix time>"
BACKUP_SET_UP_STAMP = "/var/lib/toepwar-backup/set-up"


def last_backup() -> Optional[datetime]:
    """When the last good off-server backup was made (UTC); None when none was ever made here or it can't be read."""
    return _stamp(BACKUP_STAMP)


def backups_set_up() -> Optional[datetime]:
    """When the off-server backups were set up (UTC); None when they were not."""
    return _stamp(BACKUP_SET_UP_STAMP)


def _stamp(path: str) -> Optional[datetime]:
    try:
        with open(path, encoding="utf-8") as f:
            return datetime.fromtimestamp(int(f.read().split()[0]), timezone.utc)
    except (OSError, ValueError, IndexError, OverflowError):
        return None


def _meminfo(content: str) -> dict:
    out = {}
    for line in content.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            out[name.strip()] = int(parts[0]) * (1024 if len(parts) > 1 and parts[1].lower() == "kb" else 1)
    return out


def memory() -> Optional[dict]:
    """/proc/meminfo: total, available, swap_total, swap_used and this process's rss (bytes); None with no /proc."""
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            info = _meminfo(f.read())
    except OSError:
        return None
    total = info.get("MemTotal")
    if not total:
        return None
    available = info.get("MemAvailable")  # None when the kernel doesn't say: MemFree would understate it
    swap_total = info.get("SwapTotal", 0)
    rss = None
    try:
        with open("/proc/self/status", encoding="utf-8") as f:
            rss = _meminfo(f.read()).get("VmRSS")
    except OSError:
        pass
    return {"total": total, "available": available, "swap_total": swap_total,
            "swap_used": max(0, swap_total - info.get("SwapFree", swap_total)), "process_rss": rss}


def load() -> Optional[dict]:
    """The load average (one, five minutes) and the number of CPUs; None where the system has no load average."""
    try:
        one, five, _ = os.getloadavg()
    except (AttributeError, OSError):
        return None
    return {"one": round(one, 2), "five": round(five, 2), "cpus": os.cpu_count()}


def tone(kind: str, value: float) -> str:
    """"fine", "watch" or "problem" for a reading: disk by percent used (watch from 80, problem from 90), memory by
    the share available (watch under 0.15, problem under 0.05)."""
    if kind == "disk":
        return "problem" if value >= PROBLEM["disk"] else "watch" if value >= WATCH["disk"] else "fine"
    if kind == "memory":
        return "problem" if value < PROBLEM["memory"] else "watch" if value < WATCH["memory"] else "fine"
    raise ValueError(f"unknown reading: {kind}")


def migration_code() -> Optional[str]:
    """The newest Alembic revision in the code (the script directory's head); None when it can't be read."""
    from alembic.script import ScriptDirectory
    heads = ScriptDirectory(os.path.join(BACKEND, "alembic")).get_heads()
    return heads[0] if len(heads) == 1 else None


SIZE_TTL = 300.0   # seconds a database size reading is reused: pg_database_size walks every file and can be slow
SIZE_WAIT = 3.0    # seconds a request waits for a fresh reading before it answers the last one (or None)
_size: dict = {"value": None, "at": 0.0, "task": None}


async def _read_size() -> Optional[int]:
    value = await fetch_value(text("SELECT pg_database_size(current_database())"))
    _size["value"], _size["at"] = int(value or 0), time.monotonic()
    return _size["value"]


async def database_size() -> Optional[int]:
    """The database's size in bytes. A reading is reused for 5 minutes; a request waits up to 3 s for a new one and,
    if it is slower, answers the last reading (None when there is none yet) while the reading finishes in the
    background for the next request, so a slow size never holds the page."""
    if _size["value"] is not None and time.monotonic() - _size["at"] < SIZE_TTL:
        return _size["value"]
    task = _size["task"]
    if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
        task = _size["task"] = asyncio.ensure_future(_read_size())
    try:
        return await asyncio.wait_for(asyncio.shield(task), SIZE_WAIT)
    except asyncio.TimeoutError:
        task.add_done_callback(_retrieve)  # a failure after this wait is read here, not left unretrieved
        return _size["value"]
    except Exception as e:  # noqa: BLE001 - a size that can't be read is a null size, not a broken database part
        logger.error(f"Could not read the database size ({type(e).__name__})")
        return _size["value"]


def _retrieve(task: "asyncio.Future") -> None:
    if not task.cancelled() and task.exception() is not None:
        logger.error(f"Could not read the database size ({type(task.exception()).__name__})")


async def database() -> dict:
    """The database's answer time to SELECT 1 (ms), its size (bytes, None while a first reading is still running),
    connections to it, its migration, the code's migration and whether they match."""
    began = time.monotonic()
    await fetch_value(text("SELECT 1"))
    ping_ms = int((time.monotonic() - began) * 1000)
    size = await database_size()
    connections = await fetch_value(
        text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"))
    in_db = await server_starts.current_migration()
    try:
        in_code = await asyncio.to_thread(migration_code)
    except Exception:  # noqa: BLE001 - a fact for the panel only
        logger.exception("Could not read the code's migration head")
        in_code = None
    return {"ping_ms": ping_ms, "size_bytes": size, "connections": int(connections or 0),
            "migration_db": in_db, "migration_code": in_code,
            "migration_ok": in_db is not None and in_db == in_code}
