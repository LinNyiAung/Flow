"""Facts about this server process: the checkout's commit and this start (Server health and Background jobs).

commit() reads the short hash from the checkout's .git files (spec ruling R7: no git process; a worktree's .git file,
its commondir, loose refs and packed-refs), once, and answers "unknown" when it can't. record_start() notes this start
in server_starts with the commit and the database's migration, and sets STARTED_AT.
"""
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from sql import server_starts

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
