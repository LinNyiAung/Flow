"""The alert rules and the 5-minute check (scheduled job alert_checks). See
docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 3, and its ruling R12.

Each rule has an evaluator `async (now, ctx) -> Evaluation`: the problems it finds now (Findings) and the keys it is
sure about, so an open problem whose key it looked at and didn't find again is over ("Fixed"). Keys a rule didn't look
at (an unknown job id, the disk when it can't be read) are never resolved by it.

Each message is claimed in alert_events before it is sent (sql/alerts.py), so two checks at once, a restart or a
manual Run now send it once:
- a problem starts -> the open row is inserted (ON CONFLICT DO NOTHING); only the inserter sends "Problem: ...";
- it lasts -> a "Still: ..." reminder when the last message is 6 hours old (conditional update on last_sent_at);
- it is over -> one "Fixed: ..." (conditional update on resolved_at);
- broadcast_failed and ai_cost_high are one-off ("once") rows: one message per broadcast / per Yangon day;
- cost_cap_reached is resent the same day only when the count rose and the last message is over an hour old; it and
  ai_cost_high are keyed by the Yangon date and close silently when the day changes;
- closed silently (closed_quietly, no "Fixed", the panel shows "Ended"): a day's row once the day is over, the open
  rows of a rule switched off (close_switched_off, also called when the settings are saved) or no longer in the code,
  and a job_failed row whose job left the catalogue and hasn't run for a day;
- at most 10 messages a check; the rest go as one "And n more problems" message.
A message is claimed before it is sent: a channel that fails at that moment is not retried (the 6-hour reminder is the
next try). No quiet hours (spec ruling).

Privacy (ruling R17): texts carry counts, job names, provider names and broadcast titles only, never a person's name,
email or money. A job's error is shown as its class only.

Isolation: a rule that fails is logged and skipped (the others still run); a channel that fails is logged and doesn't
stop the other channel or the check; within one check a channel that failed isn't tried again. The email_failing alert
goes by Telegram only (ruling R11), so a broken mail setup can't loop alerts about itself.
"""
import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from sqlalchemy import func, select

import alert_settings
import daily_summary
import email_service
import job_catalog
import server_info
import telegram_alerts
from ai_providers import status as ai_status
from plans import quota
from sql import alerts as alerts_db
from sql import job_runs
from sql.db import fetch_all, fetch_value
from sql.tables import ai_usage, broadcasts

logger = logging.getLogger(__name__)

YANGON = timezone(timedelta(hours=6, minutes=30))  # Myanmar has no daylight saving
REMIND_AFTER = timedelta(hours=6)
RESEND_AFTER = timedelta(hours=1)
MAX_MESSAGES = 10
BROADCAST_WINDOW = timedelta(hours=24)
DISK_PCT = 90  # a problem at 90% or more used
DISK_FIXED_PCT = 85  # fixed only below 85%: usage moving around 90% doesn't send a Problem / Fixed pair each time
BACKUP_LATE = timedelta(hours=30)  # one a night, with room for a slow night and a server restart
EMAIL_FAILURES = 3
WELL_STATES = ("working", "unused")  # AI provider states that mean "not broken" (an aged-out error is not news)
COST_MIN_USD = 1.0
COST_FACTOR = 2.0
COST_DAYS = 7
GONE_AFTER = timedelta(hours=24)  # a job_failed key in no catalogue and with no run this long is closed quietly

ONCE_RULES = {"broadcast_failed", "ai_cost_high"}
DATE_KEYED = {"ai_cost_high", "cost_cap_reached"}
COUNT_RULES = {"cost_cap_reached"}  # resent on a higher count (after an hour) instead of reminded every 6 hours

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_CLASS = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,80}")


@dataclass
class Finding:
    rule: str
    key: str
    label: str  # what the problem is about, shown in "Fixed" and the overflow message: a job, provider or title
    text: str  # the detail line(s) of the message
    value: Optional[float] = None


@dataclass
class Evaluation:
    findings: List[Finding]
    keys: Optional[Set[str]] = None  # the keys this evaluation looked at; None: resolve nothing
    gone: Optional[Set[str]] = None  # keys that can no longer come up (a job left the catalogue): closed quietly


@dataclass
class _Message:
    rule: str
    kind: str  # Problem, Still, Fixed
    label: str
    text: str


def yangon_day(now: datetime) -> str:
    return now.astimezone(YANGON).date().isoformat()


def yangon_time(at: datetime) -> str:
    """'20 Dec 2026, 8:30 AM Yangon time'."""
    t = at.astimezone(YANGON)
    return (f"{t.day} {_MONTHS[t.month - 1]} {t.year}, {t.hour % 12 or 12}:{t.minute:02d} "
            f"{'AM' if t.hour < 12 else 'PM'} Yangon time")


def _yangon_midnight(now: datetime) -> datetime:
    local = now.astimezone(YANGON)
    return datetime(local.year, local.month, local.day, tzinfo=YANGON)


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


# ---- the rules ----
def _error_class(error: Optional[str]) -> Optional[str]:
    """The class name at the start of a recorded error ('RuntimeError: ...'); never its message (R17)."""
    found = _CLASS.match((error or "").strip())
    return found.group(0) if found else None


def _job_text(job: job_catalog.CatalogJob, run: Dict[str, Any]) -> str:
    if run.get("status") == "failed":
        cls = _error_class(run.get("error"))
        what = "stopped with an error" + (f" ({cls})" if cls else "")
    else:
        what = f"reported {_n(int(run.get('problems') or 0), 'item', 'items')} it couldn't do"
    runs = "The last run" if job.alert_after == 1 else f"The last {job.alert_after} runs went wrong; the newest"
    return f"{job.name}\n{runs} {what}."


async def _gone_jobs(known: Set[str], now: datetime) -> Set[str]:
    """Open job_failed keys of jobs in no catalogue (`known`) that haven't run for GONE_AFTER: a job a later round
    removed. Its row would otherwise stay open for ever (its key is never evaluated again). A job id that still runs
    is left alone (a test's own job ids, say)."""
    unknown = {row["key"] for row in await alerts_db.open_for("job_failed")} - known
    if not unknown:
        return set()
    return unknown - await job_runs.ran_since(sorted(unknown), now - GONE_AFTER)


async def _job_failed(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    jobs = ctx.get("jobs")
    jobs = job_catalog.JOBS if jobs is None else jobs
    failing = await job_catalog.failing_jobs(jobs)
    known = {job.id for job in job_catalog.JOBS} | {job.id for job in jobs}
    return Evaluation([Finding("job_failed", job.id, job.name, _job_text(job, run)) for job, run in failing],
                      {job.id for job in jobs}, await _gone_jobs(known, now))


async def _ai_provider_failing(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    items = await ai_status.provider_status(now)
    findings = []
    for item in ai_status.failing(items, now):
        state = "is cooling off after errors" if item.get("state") == "cooling" else "failed its last request"
        backup = int(item.get("backup_answers_1h") or 0)
        extra = f"; {_n(backup, 'answer', 'answers')} came from a backup in the last hour" if backup else ""
        findings.append(Finding("ai_provider_failing", item["id"], item["label"], f"{item['label']} {state}{extra}."))
    # Fixed only when the provider is known to be well (working or unused) or no longer configured. A provider still
    # failing whose last error is merely older than 15 minutes (nobody asked it since) stays open, silently.
    well = {item["id"] for item in items if not item.get("configured") or item.get("state") in WELL_STATES}
    return Evaluation(findings, well)


async def _email_failing(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    stats = email_service.mail_stats()
    failures = int(stats.get("consecutive_failures") or 0)
    if failures >= EMAIL_FAILURES:
        return Evaluation([Finding("email_failing", "email", "Sending email",
                                   f"The last {failures} emails the server tried to send failed.")])
    # Over only once an email went (the counters restart with the server: no news is not good news).
    if failures == 0 and stats.get("last_success_at"):
        return Evaluation([], {"email"})
    return Evaluation([])


async def _disk_low(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    disk = server_info.disk()
    if not disk:
        return Evaluation([])
    if disk["pct"] >= DISK_PCT:
        free_gb = disk["free"] / 1024 ** 3
        return Evaluation([Finding("disk_low", "disk", "Server disk",
                                   f"{disk['pct']}% of the server's disk is used ({free_gb:.1f} GB free).")], {"disk"})
    if disk["pct"] < DISK_FIXED_PCT:
        return Evaluation([], {"disk"})
    return Evaluation([])  # between 85% and 90%: an open problem stays open, silently (hysteresis)


async def _backup_late(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    last = server_info.last_backup()
    since = last or server_info.backups_set_up()
    if since is None:  # not set up here (docs/backups.md)
        return Evaluation([])
    if now - since > BACKUP_LATE:
        detail = (f"The last good backup outside the server is from {yangon_time(last)}." if last else
                  f"Backups were set up on {yangon_time(since)}, but no good backup is on record.")
        return Evaluation([Finding("backup_late", "backup", "Nightly backup", detail)], {"backup"})
    return Evaluation([], {"backup"})


async def _broadcast_failed(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    b = broadcasts.c
    rows = await fetch_all(select(b.id, b.title, b.status, b.send_at)
                           .where(b.status.in_(("missed", "failed")), b.send_at >= now - BROADCAST_WINDOW)
                           .order_by(b.send_at, b.id))
    findings = []
    for row in rows:
        title = " ".join(str(row["title"] or "").split())[:100]
        what = "was missed" if row["status"] == "missed" else "failed"
        findings.append(Finding("broadcast_failed", row["id"], title,
                                f"The broadcast \"{title}\" {what} (due {yangon_time(row['send_at'])})."))
    return Evaluation(findings)


async def _ai_cost_high(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    start = _yangon_midnight(now)
    cost = func.coalesce(func.sum(ai_usage.c.estimated_cost_usd), 0)
    today = float(await fetch_value(select(cost).where(ai_usage.c.created_at >= start,
                                                       ai_usage.c.created_at <= now)) or 0)
    before = float(await fetch_value(select(cost).where(ai_usage.c.created_at >= start - timedelta(days=COST_DAYS),
                                                        ai_usage.c.created_at < start)) or 0)
    mean = before / COST_DAYS
    if today >= COST_MIN_USD and today > COST_FACTOR * mean:
        return Evaluation([Finding("ai_cost_high", yangon_day(now), "AI cost today",
                                   f"Today's AI cost so far is ${today:.2f}, more than twice the daily average of the "
                                   f"last {COST_DAYS} days (${mean:.2f}).")])
    return Evaluation([])


async def _cost_cap_reached(now: datetime, ctx: Dict[str, Any]) -> Evaluation:
    hits = int(quota.cap_hits_today(now) or 0)
    if hits <= 0:
        return Evaluation([])
    who = _n(hits, "person was", "people were")
    return Evaluation([Finding("cost_cap_reached", yangon_day(now), "AI cost cap",
                               f"{who} stopped by their plan's AI cost cap today (since the server started).",
                               value=hits)])


EVALUATORS: Dict[str, Callable[[datetime, Dict[str, Any]], Awaitable[Evaluation]]] = {
    "job_failed": _job_failed,
    "ai_provider_failing": _ai_provider_failing,
    "email_failing": _email_failing,
    "disk_low": _disk_low,
    "backup_late": _backup_late,
    "broadcast_failed": _broadcast_failed,
    "ai_cost_high": _ai_cost_high,
    "cost_cap_reached": _cost_cap_reached,
}


# ---- claims ----
def _message(rule: alert_settings.Rule, kind: str, finding: Finding, now: datetime) -> _Message:
    return _Message(rule.id, kind, finding.label, f"{kind}: {rule.title}\n{finding.text}\n{yangon_time(now)}")


async def _apply(rule: alert_settings.Rule, ev: Evaluation, now: datetime, counts: Dict[str, int],
                 out: List[_Message]) -> None:
    """Claims what this evaluation calls for and queues the messages this check won."""
    if rule.id in ONCE_RULES:
        for f in ev.findings:
            if await alerts_db.insert_once(rule.id, f.key, f.label, now):
                counts["opened"] += 1
                out.append(_message(rule, "Problem", f, now))
        return
    existing = {row["key"]: row for row in await alerts_db.open_for(rule.id)}
    found = set()
    for f in ev.findings:
        found.add(f.key)
        row = existing.get(f.key)
        if row is None:
            if await alerts_db.open_once(rule.id, f.key, f.label, f.value, now):
                counts["opened"] += 1
                out.append(_message(rule, "Problem", f, now))
            continue
        last = row.get("last_sent_at")
        if rule.id in COUNT_RULES:
            higher = f.value is not None and (row.get("value") is None or f.value > row["value"])
            if higher and (last is None or now - last >= RESEND_AFTER) and await alerts_db.claim_value_resend(
                    row["id"], row.get("value"), f.value, last, now):
                counts["reminded"] += 1
                out.append(_message(rule, "Still", f, now))
        elif (last is None or now - last >= REMIND_AFTER) and await alerts_db.claim_reminder(row["id"], last, now):
            counts["reminded"] += 1
            out.append(_message(rule, "Still", f, now))
    today = yangon_day(now)
    for key, row in existing.items():
        if key in found:
            continue
        if rule.id in DATE_KEYED:  # a day's row closes silently once that day is over
            if key < today and await alerts_db.resolve(row["id"], now, quiet=True):
                counts["ended"] += 1
            continue
        if ev.gone and key in ev.gone:  # its job left the catalogue: nothing to fix, nothing to tell
            if await alerts_db.resolve(row["id"], now, quiet=True):
                counts["ended"] += 1
            continue
        if ev.keys is not None and key in ev.keys and await alerts_db.resolve(row["id"], now):
            counts["resolved"] += 1
            out.append(_Message(rule.id, "Fixed", row["label"], f"Fixed: {rule.title}\n{row['label']}"))


# ---- sending ----
async def _send(text: str, subject: str, telegram: bool, email: bool, state: Dict[str, bool]) -> Dict[str, Any]:
    """Telegram and email at once, each on its own: a failure of one never stops the other, and never raises."""
    async def by_telegram() -> str:
        if not telegram:
            return "off"
        if state.get("telegram_down"):
            return "skipped"
        try:
            result = await telegram_alerts.send(text)
        except Exception as e:  # noqa: BLE001 - send() doesn't raise; belt and braces (class only: no token)
            logger.warning(f"Alert not sent by Telegram: {type(e).__name__}")
            result = "failed"
        if result == "failed":
            state["telegram_down"] = True
        return result

    async def by_email() -> Optional[Dict[str, int]]:
        if not email or state.get("email_down"):
            return None
        heading = text.split("\n", 1)[0]
        try:
            result = await alert_settings.email_admins("alert", subject, text,
                                                       alert_settings.email_html("alert", heading, text))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Alert not sent by email: {type(e).__name__}")
            state["email_down"] = True
            return {"sent": 0, "failed": 1}
        if result and result["failed"] and not result["sent"]:
            state["email_down"] = True
        return result

    tg, em = await asyncio.gather(by_telegram(), by_email())
    return {"telegram": tg, "email": em}


def _channels(rule_id: str, cfg: Dict[str, Any]) -> Dict[str, bool]:
    rule = alert_settings.RULES_BY_ID[rule_id]
    chosen = cfg["rules"][rule_id]
    return {"telegram": bool(chosen["telegram"]), "email": bool(chosen["email"]) and rule.email_allowed}


async def deliver(rule_id: str, text: str, cfg: Optional[Dict[str, Any]] = None,
                  state: Optional[Dict[str, bool]] = None) -> Dict[str, Any]:
    """Sends one alert message on the rule's channels: Telegram when on and chosen; email to the super admins who
    chose alert emails when the rule's email is on (never for email_failing, R11). {telegram, email}."""
    cfg = cfg or await alert_settings.load()
    rule = alert_settings.RULES_BY_ID[rule_id]
    return await _send(text, f"Toe Pwar alert: {rule.title}", state=state if state is not None else {},
                       **_channels(rule_id, cfg))


def _went(result: Dict[str, Any]) -> bool:
    """True when a message went to at least one channel (tried: sent or failed). Not when every channel was off,
    not chosen, Telegram not configured or nobody chose alert emails."""
    return result.get("telegram") not in (None, "off") or result.get("email") is not None


async def _send_all(messages: List[_Message], cfg: Dict[str, Any]) -> int:
    """The first MAX_MESSAGES one by one, the rest in one "And n more problem(s)" message; how many went to at least
    one channel."""
    state: Dict[str, bool] = {}
    sent = 0
    for m in messages[:MAX_MESSAGES]:
        if _went(await deliver(m.rule, m.text, cfg, state)):
            sent += 1
    rest = messages[MAX_MESSAGES:]
    if rest:
        lines = [f"{m.kind}: {alert_settings.RULES_BY_ID[m.rule].title} ({m.label})" for m in rest]
        channels = [_channels(m.rule, cfg) for m in rest]
        head = f"And {_n(len(rest), 'more problem', 'more problems')}:"
        if _went(await _send("\n".join([head] + lines), "Toe Pwar alert: more problems",
                             any(c["telegram"] for c in channels), any(c["email"] for c in channels), state)):
            sent += 1
    return sent


# ---- the check ----
async def close_switched_off(cfg: Dict[str, Any], now: Optional[datetime] = None,
                             rules: Optional[Set[str]] = None) -> int:
    """Close, without a message (closed_quietly), the open problems of every rule switched off in `cfg` (only those in
    `rules` when given) and of any rule the code no longer has. Nobody is told "Fixed" (nothing was fixed); Open
    problems and the Overview stop counting them; if the rule comes back on and the problem is still there it opens
    as a new Problem. Called by each check and when the settings are saved. How many it closed."""
    off = [r.id for r in alert_settings.RULES
           if (rules is None or r.id in rules) and not cfg["rules"][r.id]["on"]]
    return await alerts_db.close_quietly_rules(off, [r.id for r in alert_settings.RULES], now or datetime.now(timezone.utc))


async def check(now: Optional[datetime] = None, jobs: Optional[List[job_catalog.CatalogJob]] = None,
                rules: Optional[Set[str]] = None) -> Dict[str, int]:
    """One alert check: the open problems of switched-off rules close quietly; every switched-on rule is evaluated,
    claimed and sent; then the daily summary when it is due. `jobs` adds to the catalogue for job_failed (and replaces
    it for what is evaluated) and `rules` limits the rules (tests); a limited check sends no summary. {"opened",
    "reminded", "resolved", "ended", "sent", "summary", "rule_errors"}: `resolved` counts the "Fixed" messages, `ended`
    the rows closed quietly; rule_errors counts the rules that raised; the job's record then reads `problem`
    (job_catalog), so a rule that keeps failing shows on Background jobs and, 3 checks in a row, raises job_failed for
    alert_checks."""
    now = now or datetime.now(timezone.utc)
    counts = {"opened": 0, "reminded": 0, "resolved": 0, "ended": 0, "sent": 0, "summary": 0, "rule_errors": 0}
    cfg = await alert_settings.load()
    try:
        counts["ended"] += await close_switched_off(cfg, now, rules)
    except Exception:  # noqa: BLE001 - the rules still run
        counts["rule_errors"] += 1
        logger.exception("Alert check: the problems of switched-off rules could not be closed")
    ctx = {"jobs": jobs}
    messages: List[_Message] = []
    for rule in alert_settings.RULES:
        if (rules is not None and rule.id not in rules) or not cfg["rules"][rule.id]["on"]:
            continue
        try:
            ev = await EVALUATORS[rule.id](now, ctx)
            await _apply(rule, ev, now, counts, messages)
        except Exception:  # noqa: BLE001 - one rule failing never stops the others
            counts["rule_errors"] += 1
            logger.exception(f"Alert check: the rule {rule.id} could not be checked")
    try:
        counts["sent"] = await _send_all(messages, cfg)
    except Exception:  # noqa: BLE001 - claimed messages are not retried; the check still finishes
        logger.exception("Alert check: sending the messages failed")
    if jobs is None and rules is None:
        try:
            counts["summary"] = 1 if await daily_summary.maybe_send(now) else 0
        except Exception:  # noqa: BLE001
            logger.exception("Alert check: the daily summary could not be sent")
    return counts


async def run_checks() -> Dict[str, int]:
    """The scheduled job alert_checks (every 5 minutes, UTC)."""
    return await check()
