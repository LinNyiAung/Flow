"""The scheduled jobs as the admin panel shows them (Background jobs): each job's plain name, schedule text, whether
Run now is offered, how many problem runs in a row raise an alert, and how its result reads.

`describe(retval) -> (summary, problems)` turns what a job returned into the run record's summary and the number of
problems it reported without raising: a scheduled broadcast that was missed, stuck or failed, or a local job that failed
for a subject. Every other job reports a count and no problems. Never raises (describe_for answers ("Done", 0) for an
unknown job or a result it can't read).

Run now (spec ruling R4) is offered for the jobs that only do what their next scheduled run would do and can't remove
data for good; not for purge_held_accounts (removes accounts for good) or local_insights_tick (calls the paid AI).
"""
import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DONE = ("Done", 0)


@dataclass
class CatalogJob:
    id: str
    name: str
    schedule: str
    run_now: bool
    # problem runs in a row before an alert: 3 for jobs running every 15 minutes or more often (one bad run that the
    # next run puts right, such as one person's reminder failing once, sends no Problem / Fixed pair), else 1
    alert_after: int
    describe: Callable[[Any], Tuple[str, int]]


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _count(word: str) -> Callable[[Any], Tuple[str, int]]:
    """A job that returns how many things it did: "Nothing due" for 0, else "<n> <word>"."""
    def describe(retval: Any) -> Tuple[str, int]:
        if not _is_count(retval):
            return DONE
        return ("Nothing due", 0) if retval == 0 else (f"{retval} {word}", 0)
    return describe


def _broadcasts(retval: Any) -> Tuple[str, int]:
    """run_due_broadcasts: {"missed", "stuck", "sent", "failed"}; missed, stuck and failed rows are problems."""
    if not isinstance(retval, dict):
        return DONE
    n = {k: retval.get(k, 0) if _is_count(retval.get(k, 0)) else 0 for k in ("missed", "stuck", "sent", "failed")}
    problems = n["missed"] + n["stuck"] + n["failed"]
    if problems == 0 and n["sent"] == 0:
        return "Nothing due", 0
    text = f"Sent {n['sent']}, missed {n['missed']}, failed {n['failed']}"
    if n["stuck"]:
        text += f", {n['stuck']} stuck"
    return text, problems


def _schedules(retval: Any) -> Tuple[str, int]:
    """plan_schedules_service.run_due: {"started", "ended", "missed", "failed"}; missed and failed are problems."""
    if not isinstance(retval, dict):
        return DONE
    n = {k: retval.get(k, 0) if _is_count(retval.get(k, 0)) else 0 for k in ("started", "ended", "missed", "failed")}
    if not any(n.values()):
        return "Nothing due", 0
    return (f"Started {n['started']}, ended {n['ended']}, missed {n['missed']}, failed {n['failed']}",
            n["missed"] + n["failed"])


def _tick(retval: Any) -> Tuple[str, int]:
    """run_due_local_jobs: runs per local job (a dict); its `.failed` counts the subjects that failed (problems)."""
    if not isinstance(retval, dict):
        return DONE
    runs = sum(v for v in retval.values() if _is_count(v))
    failed_map = getattr(retval, "failed", None)
    failed = sum(v for v in failed_map.values() if _is_count(v)) if isinstance(failed_map, dict) else 0
    return f"{runs} runs, {failed} failed", failed


def _alert_checks(retval: Any) -> Tuple[str, int]:
    """alert_rules.run_checks: {"opened", "reminded", "resolved", "sent", "summary", "rule_errors"} -> "<opened> new,
    <resolved> fixed", plus ", <n> rules failed" when a rule couldn't be checked; those are its problems (the run is
    recorded `problem`, so a rule that keeps failing shows on Background jobs and in Server health)."""
    if not isinstance(retval, dict):
        return DONE
    opened, resolved = retval.get("opened", 0), retval.get("resolved", 0)
    errors = retval.get("rule_errors", 0)
    if not (_is_count(opened) and _is_count(resolved)):
        return DONE
    errors = errors if _is_count(errors) and errors > 0 else 0
    text = f"{opened} new, {resolved} fixed"
    if errors:
        text += f", {errors} {'rule' if errors == 1 else 'rules'} failed"
    return text, errors


JOBS: List[CatalogJob] = [
    CatalogJob("due_broadcasts", "Send scheduled broadcasts", "Every minute", True, 3, _broadcasts),
    CatalogJob("custom_insight_sweeper", "Fail stuck custom reports", "Every 5 minutes", True, 3, _count("stuck")),
    CatalogJob("local_jobs_tick", "People's local jobs (reminders, unusual spending, rollovers, repeats)",
               "Every 15 minutes",
               True, 3, _tick),
    CatalogJob("local_insights_tick", "People's weekly and monthly insights", "Every 15 minutes", False, 3, _tick),
    CatalogJob("expire_paid_plans", "Downgrade expired Plus and Pro plans", "Hourly at :05", True, 1,
               _count("moved to Free")),
    CatalogJob("send_trial_reminders", "Send trial reminders", "Hourly at :20", True, 1, _count("sent")),
    CatalogJob("send_plan_renewal_reminders", "Send plan renewal reminders", "Hourly at :20", True, 1,
               _count("sent")),
    CatalogJob("sign_in_reminders", "Sign-in reminders to signed-out devices", "Hourly at :35", True, 1,
               _count("sent")),
    CatalogJob("purge_held_accounts", "Remove accounts held for 30 days", "Hourly at :50", False, 1,
               _count("removed")),
    CatalogJob("stale_devices", "Delete stale devices", "Daily at 3:15 AM", True, 1, _count("removed")),
    CatalogJob("tidy_records", "Tidy old job records, alerts, notifications and failed sign-ins", "Daily at 3:25 AM",
               True, 1, _count("removed")),
    CatalogJob("alert_checks", "Check for problems and send alerts", "Every 5 minutes", True, 3, _alert_checks),
    CatalogJob("plan_schedules", "Start and end scheduled plan changes", "Every minute", True, 3, _schedules),
]

_BY_ID: Dict[str, CatalogJob] = {job.id: job for job in JOBS}

# The plain names of the daily jobs run for each person or book (local_jobs.LOCAL_JOBS), for the "People's local jobs"
# card; a local job missing here shows its id.
LOCAL_NAMES: Dict[str, str] = {
    "goal_deadline_reminders": "Goal deadline reminders",
    "budget_ending_reminders": "Budget ending reminders",
    "payment_reminders": "Payment reminders",
    "unusual_spending": "Unusual spending check",
    "daily_reminder": "Daily reminder, at each person's own time",
    "budget_now_active": "Budget now active notices",
    "budget_rollovers": "Self-renewing budgets",
    "recurring_transactions": "Repeating entries",
    "weekly_insights": "Weekly insight",
    "monthly_insights": "Monthly insight",
}


def by_id(job_id: str) -> Optional[CatalogJob]:
    return _BY_ID.get(job_id)


def describe_for(job_id: str, retval: Any) -> Tuple[str, int]:
    """(summary, problems) of a finished run of `job_id` that returned `retval`; ("Done", 0) for an unknown job or a
    result its describer can't read."""
    job = _BY_ID.get(job_id)
    if job is None:
        return DONE
    try:
        summary, problems = job.describe(retval)
        return str(summary)[:200], max(0, int(problems))
    except Exception:  # noqa: BLE001 - a describer must never stop the run from being recorded
        logger.exception(f"Could not describe a run of {job_id}")
        return DONE


async def failing_jobs(jobs: Optional[List[CatalogJob]] = None) -> List[Tuple[CatalogJob, Dict[str, Any]]]:
    """The catalogue jobs whose newest `alert_after` finished runs all failed or reported problems, each with its
    latest run. The one rule for "this job is failing": Server health counts these, and the alert check
    (alert_rules, rule job_failed) raises an alert for these. Uncatalogued job ids are never looked at; a running,
    skipped, missed or interrupted run is not a finished run, so it can neither hide a failure nor make one (a deploy
    never makes a job failing). `jobs` replaces the catalogue (tests' own job ids only)."""
    from sql import job_runs
    jobs = JOBS if jobs is None else jobs
    if not jobs:
        return []
    need = max(job.alert_after for job in jobs)
    return failing_from(await job_runs.recent_finished([job.id for job in jobs], need), jobs)


def failing_from(finished: Dict[str, List[Dict[str, Any]]],
                 jobs: Optional[List[CatalogJob]] = None) -> List[Tuple[CatalogJob, Dict[str, Any]]]:
    """failing_jobs() on runs already read: {job id: its finished runs, newest first}."""
    out = []
    for job in (JOBS if jobs is None else jobs):
        runs = (finished.get(job.id) or [])[:job.alert_after]
        if len(runs) == job.alert_after and all(r.get("status") in ("failed", "problem") for r in runs):
            out.append((job, runs[0]))
    return out