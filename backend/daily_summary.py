"""The daily summary (admin panel, Alerts & summary; the DailySummaryEmail design). See
docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 3.

Sent by the alert check (alert_rules.check -> maybe_send) once the Yangon time has passed the set time, claimed per
Yangon day in app_settings (sql/alerts.claim_summary_day, a conditional update), so a restart, a late tick, two checks
or a manual Run now never send it twice, and a missed morning sends it at the next check that day.

Counts only (ruling R17): requests waiting and the oldest's age, jobs that failed in 24 h by name, paid plans ending
in 7 days, new bug reports, new people, AI cost, new feedback; never a person's name or email. Money in (yesterday's
payments in Ks) only when the owner includes it (ruling R22, off by default); it then goes to Telegram too.

The summary time is read defensively (send_time): a stored value that isn't HH:MM falls back to 08:30 with a warning,
so a bad value can never stop the check.
"""
import asyncio
import logging
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select

import alert_settings
import email_service
import job_catalog
import telegram_alerts
from sql import alerts as alerts_db
from sql import job_runs
from sql import upgrade_requests as upgrade_requests_db
from sql.db import fetch_value
from sql.tables import ai_usage, feedback, payments, plan_periods, users

logger = logging.getLogger(__name__)

YANGON = timezone(timedelta(hours=6, minutes=30))
DEFAULT_TIME = time(8, 30)
DOT = "\u00b7"
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
NEEDS = ("requests_waiting", "failed_jobs", "plans_ending", "new_feedback")


def send_time(summary: Any) -> time:
    """The summary's send time (Yangon); DEFAULT_TIME with a warning when the stored value isn't HH:MM on a 15-minute
    step. Never raises."""
    value = summary.get("time") if isinstance(summary, dict) else None
    if alert_settings.valid_time(value):
        hours, minutes = value.split(":")
        return time(int(hours), int(minutes))
    logger.warning(f"Daily summary: the stored time {value!r} isn't HH:MM on a 15-minute step; "
                   f"{DEFAULT_TIME:%H:%M} is used")
    return DEFAULT_TIME


def _clock(t: time) -> str:
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def _day_text(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()]} {day.day} {_MONTHS[day.month - 1]}"


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=YANGON)


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


async def _count(stmt) -> int:
    return int(await fetch_value(stmt) or 0)


async def gather(day: date, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The figures for the summary of Yangon `day` (counts only): "yesterday" is the Yangon day before it, "7 days" the
    seven days before it; requests waiting (a held account's left out, as on the Overview), failed jobs and plans
    ending are as of `now`."""
    now = now or datetime.now(timezone.utc)
    end = _midnight(day)
    start, week = end - timedelta(days=1), end - timedelta(days=7)
    # As the Overview tile counts them: a held (deleted, 30-day hold) account's request is left out.
    waiting = int(await upgrade_requests_db.count_pending() or 0)
    oldest = await upgrade_requests_db.oldest_pending()
    counts = await job_runs.counts_since(now - timedelta(hours=24))
    failed_jobs = [{"name": job.name, "failed": counts[job.id]["failed"]}
                   for job in job_catalog.JOBS if counts.get(job.id, {}).get("failed")]
    pp, u, fb, au, pay = plan_periods.c, users.c, feedback.c, ai_usage.c, payments.c
    ending = (select(func.count()).select_from(plan_periods.join(users, users.c.id == pp.user_id))
              .where(pp.ended_at.is_(None), pp.source != "trial", pp.ends_at > now,
                     pp.ends_at <= now + timedelta(days=7), u.deleted_at.is_(None)))

    def people(since: datetime):
        return select(func.count()).select_from(users).where(u.created_at >= since, u.created_at < end,
                                                              u.deleted_at.is_(None))
    feedback_since = select(func.count()).select_from(feedback).where(fb.created_at >= start, fb.created_at < end)
    cost = await fetch_value(select(func.coalesce(func.sum(au.estimated_cost_usd), 0))
                             .where(au.created_at >= start, au.created_at < end))
    money = await fetch_value(select(func.coalesce(func.sum(pay.amount_mmk), 0))
                              .where(pay.paid_at >= start, pay.paid_at < end))
    return {
        "day": day.isoformat(),
        "requests_waiting": waiting,
        "oldest_request_days": max(0, (now - oldest).days) if oldest else None,
        "failed_jobs": failed_jobs,
        "plans_ending": await _count(ending),
        "new_bugs": await _count(feedback_since.where(fb.category == "bug")),
        "new_people_yesterday": await _count(people(start)),
        "new_people_7d": await _count(people(week)),
        "ai_cost_yesterday": round(float(cost or 0), 2),
        "new_feedback": await _count(feedback_since),
        "money_in": int(money or 0),
    }


def _needs(data: Dict[str, Any], include: set) -> List[str]:
    out = []
    waiting = int(data.get("requests_waiting") or 0)
    if "requests_waiting" in include and waiting:
        oldest = data.get("oldest_request_days")
        age = "" if oldest is None else (" for less than a day" if oldest < 1 else f" for {_n(oldest, 'day', 'days')}")
        if age and waiting > 1:
            age = ", the oldest" + age
        elif age:
            age = "," + age
        out.append(f"{_n(waiting, 'upgrade request', 'upgrade requests')} waiting{age}.")
    if "failed_jobs" in include:
        for job in data.get("failed_jobs") or []:
            out.append(f"{job['name']} failed {_n(int(job['failed']), 'time', 'times')} in the last 24 hours.")
    ending = int(data.get("plans_ending") or 0)
    if "plans_ending" in include and ending:
        out.append(f"{_n(ending, 'paid plan ends', 'paid plans end')} in the next 7 days.")
    bugs = int(data.get("new_bugs") or 0)
    if "new_feedback" in include and bugs:
        out.append(f"{_n(bugs, 'new bug report', 'new bug reports')} yesterday.")
    return out


def _figures(data: Dict[str, Any], include: set) -> List[Tuple[str, str]]:
    out = []
    if "new_people" in include:
        out.append(("New people", f"{int(data.get('new_people_yesterday') or 0)} yesterday, "
                                  f"{int(data.get('new_people_7d') or 0)} in the last 7 days"))
    if "ai_cost" in include:
        out.append(("AI cost", f"${float(data.get('ai_cost_yesterday') or 0):.2f} yesterday"))
    if "new_feedback" in include:
        out.append(("New feedback", f"{int(data.get('new_feedback') or 0)} yesterday"))
    if "money_in" in include:  # off unless the owner includes it (R22)
        out.append(("Money in", f"{int(data.get('money_in') or 0):,} Ks yesterday"))
    return out


def build(data: Dict[str, Any], include: Sequence[str], at: Optional[time] = None) -> Tuple[str, str, str]:
    """(subject, text, html) of the summary: only the included items (Money in only when included). English; the html
    is the existing email layout. `at`: the send time named in the footer."""
    chosen = set(include)
    day = date.fromisoformat(str(data["day"]))
    day_text = _day_text(day)
    needs = _needs(data, chosen)
    figures = _figures(data, chosen)
    heading = ("Nothing needs you today" if not needs
               else f"{_n(len(needs), 'thing needs', 'things need')} you today")
    footer = (f"You get this every day at {_clock(at)}. " if at else "") + "Change it in Alerts & summary."
    subject = f"Toe Pwar daily summary: {day_text}"
    lines = [f"Toe Pwar {DOT} Daily summary", day_text, "", heading]
    lines += [f"- {item}" for item in needs]
    if figures:
        lines += ["", "Yesterday"] + [f"- {label}: {value}" for label, value in figures]
    lines += ["", footer]
    text = "\n".join(lines)

    ink, muted, divider = email_service.INK, email_service.INK_MUTED, email_service.DIVIDER
    items = "".join(f'<li style="padding:6px 0; border-bottom:1px solid {divider}; font-size:15px; line-height:1.5; '
                    f'color:{muted};">{escape(item)}</li>' for item in needs)
    rows = "".join(f'<tr><td style="padding:6px 12px 6px 0; font-size:14px; font-weight:700; color:{muted};">'
                   f'{escape(label)}</td><td style="padding:6px 0; font-size:14px; color:{ink};">{escape(value)}'
                   f'</td></tr>' for label, value in figures)
    parts = [email_service._intro(f"Daily summary {DOT} {day_text}"),
             email_service._heading(heading, tag="h2")]
    if items:
        parts.append(f'<ul style="list-style:none; margin:0; padding:0;">{items}</ul>')
    if rows:
        parts += [email_service._divider(),
                  f'<p style="margin:0 0 6px; font-size:13px; font-weight:700; color:{muted};">Yesterday</p>',
                  f'<table role="presentation" cellpadding="0" cellspacing="0" border="0">{rows}</table>']
    html = email_service._card("\n".join(parts),
                               email_service._footer(footer + "\n" + alert_settings._FOOTERS["summary"]))
    return subject, text, html


async def _deliver(summary: Dict[str, Any], subject: str, text: str, html: str) -> Dict[str, Any]:
    """Telegram (when on and chosen) and email to the super admins who chose it, each on its own; never raises."""
    async def by_telegram() -> str:
        if not summary.get("telegram"):
            return "off"
        try:
            return await telegram_alerts.send(text)
        except Exception as e:  # noqa: BLE001 - class only: an error could hold the token
            logger.warning(f"Daily summary not sent by Telegram: {type(e).__name__}")
            return "failed"

    async def by_email() -> Optional[Dict[str, int]]:
        if not summary.get("email"):
            return None
        try:
            return await alert_settings.email_admins("summary", subject, text, html)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Daily summary not sent by email: {type(e).__name__}")
            return {"sent": 0, "failed": 1}

    tg, em = await asyncio.gather(by_telegram(), by_email())
    return {"telegram": tg, "email": em}


async def _claim_and_send(day: date, cfg: Dict[str, Any], now: datetime) -> Optional[Dict[str, Any]]:
    """Builds the summary first (a failing read claims nothing), then claims the day and sends; None when another
    send already claimed it."""
    summary = cfg["summary"]
    subject, text, html = build(await gather(day, now), summary.get("include") or [], send_time(summary))
    if not await alerts_db.claim_summary_day(day.isoformat()):
        return None
    return await _deliver(summary, subject, text, html)


async def maybe_send(now: Optional[datetime] = None) -> bool:
    """Called by every alert check: sends today's summary when it is on, the Yangon time has passed the set time and
    this call claims the day. True when it sent."""
    now = now or datetime.now(timezone.utc)
    cfg = await alert_settings.load()
    summary = cfg["summary"]
    if not summary.get("on"):
        return False
    local = now.astimezone(YANGON)
    if local.time().replace(tzinfo=None) < send_time(summary):
        return False
    today = local.date().isoformat()
    last = await alerts_db.summary_day()
    if last is not None and last >= today:  # sent already: no figures read
        return False
    return await _claim_and_send(local.date(), cfg, now) is not None


async def send_for(day: date, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Claims and sends the summary of an explicit day (tests use a past day): {"sent": False} when the day (or a
    later one) was claimed already, else {"sent": True, "telegram", "email"}."""
    now = now or datetime.now(timezone.utc)
    result = await _claim_and_send(day, await alert_settings.load(), now)
    return {"sent": False} if result is None else {"sent": True, **result}


async def preview(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Today's summary as it would be sent with the saved settings; nothing is sent or claimed."""
    now = now or datetime.now(timezone.utc)
    cfg = await alert_settings.load()
    day = now.astimezone(YANGON).date()
    subject, text, html = build(await gather(day, now), cfg["summary"].get("include") or [],
                                send_time(cfg["summary"]))
    return {"day": day.isoformat(), "subject": subject, "text": text, "html": html}
