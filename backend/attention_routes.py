"""Overview "Needs attention" (admin panel): what is waiting for a person. Moderators and up; the jobs and alerts parts
are for super admins only (null for everyone else). Counts, times and names of jobs and providers only: no email or name
of anyone. See docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 4.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends

import job_catalog
from admin_utils import require_moderator_or_above
from ai_providers import status as ai_status
from sql import alerts as alerts_db
from sql import broadcasts as broadcasts_db
from sql import feedback as feedback_db
from sql import job_runs
from sql import upgrade_requests as upgrade_requests_db

router = APIRouter(prefix="/api/admin/attention", tags=["admin", "attention"])

DAY = timedelta(hours=24)


def _ts(value: Any) -> Optional[str]:
    return value.astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else None


async def _jobs() -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    counts = await job_runs.counts_since(now - DAY)
    failing = await job_catalog.failing_jobs()  # the one rule for "failing" (health, alerts and this)
    return {"failed_24h": sum(c.get("failed", 0) for job_id, c in counts.items() if job_catalog.by_id(job_id) is not None),
            "failing": [{"id": job.id, "name": job.name} for job, _run in failing]}


@router.get("")
async def get_attention(current_admin: dict = Depends(require_moderator_or_above)):
    is_super = current_admin.get("role") == "super_admin"
    oldest = await upgrade_requests_db.oldest_pending()
    pending = await upgrade_requests_db.count_pending()
    feedback = await feedback_db.pending_counts()
    providers = ai_status.failing(await ai_status.provider_status())
    scheduled = await broadcasts_db.scheduled_summary()
    return {
        "upgrade_requests": {"pending": pending, "oldest_at": _ts(oldest)},
        "feedback": feedback,
        "ai": {"failing": [{"id": p["id"], "label": p["label"], "backup_answers_1h": p.get("backup_answers_1h", 0)}
                           for p in providers]},
        "broadcasts": {"scheduled": scheduled["scheduled"], "next_at": _ts(scheduled["next_at"])},
        "jobs": await _jobs() if is_super else None,
        "alerts": {"open": await alerts_db.open_count()} if is_super else None,
    }
