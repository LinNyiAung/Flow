"""Alert and daily summary settings (admin panel, Alerts & summary), and the email channel's sender.
See docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 3.

Stored as JSON text in app_settings under SETTINGS_KEY:
    {"rules": {<rule id>: {"on", "telegram", "email"}}, "summary": {"on", "time", "telegram", "email", "include"}}
Read over the code's defaults (load): unknown keys and values of the wrong kind are dropped and missing ones take the
default, so a rule added later arrives switched on. `email_failing` never goes by email (ruling R11: email is what is
broken), whatever is stored.

Who gets email is not stored here: each super admin ticks "Email me alerts" / "Email me the daily summary" (admins
columns, sql/admins.py alert_recipients; ruling R10, off by default). email_admins sends to them.

Alert and summary texts carry counts, job names and provider names only, never a person's name, email or money
(ruling R17): the email channel adds nothing to the text it is given.
"""
import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import email_service
from sql import admins as admins_db
from sql.db import execute, fetch_value
from sql.tables import app_settings

logger = logging.getLogger(__name__)

SETTINGS_KEY = "alerts"
SWITCHES = ("on", "telegram", "email")
TIME_RE = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")  # used with fullmatch only; ASCII digits only
TIME_STEP_MIN = 15


class SettingsError(ValueError):
    """A save the settings can't take; its text is the 422 answer."""


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    when: str
    on: bool = True
    telegram: bool = True
    email: bool = True
    email_allowed: bool = True


# The spec's rules table, in the panel's order. `when` is the plain sentence the panel shows.
RULES = (
    Rule("job_failed", "A background job failed",
         "A background job raised an error, or reported items it couldn't do — for jobs that run every 15 minutes or "
         "more often, 3 runs in a row"),
    Rule("ai_provider_failing", "An AI provider is failing",
         "An AI provider is cooling off after errors, or its last request failed in the last 15 minutes (configured "
         "providers only)"),
    Rule("email_failing", "Emails are failing", "The last 3 emails the server tried to send failed",
         email=False, email_allowed=False),
    Rule("disk_low", "The server's disk is nearly full", "90% or more of the server's disk is used"),
    Rule("backup_late", "The nightly backup didn't run",
         "The last good backup outside the server is more than 30 hours old (once backups are set up)"),
    Rule("broadcast_failed", "A scheduled broadcast didn't go out",
         "A scheduled broadcast was missed or failed (last 24 h)"),
    Rule("ai_cost_high", "Unusual AI cost",
         "Today's AI cost is more than twice the daily average of the last 7 days, and at least $1"),
    Rule("cost_cap_reached", "Someone hit their AI cost cap",
         "Someone new was stopped by their plan's AI cost cap today"),
)
RULES_BY_ID = {r.id: r for r in RULES}


@dataclass(frozen=True)
class IncludeOption:
    id: str
    label: str
    default: bool = True


# What the daily summary may include. Money in is off by default (ruling R22: revenue would go to Telegram too).
SUMMARY_INCLUDE = (
    IncludeOption("new_people", "New people"),
    IncludeOption("requests_waiting", "Requests waiting"),
    IncludeOption("failed_jobs", "Failed jobs"),
    IncludeOption("ai_cost", "AI cost"),
    IncludeOption("new_feedback", "New feedback"),
    IncludeOption("plans_ending", "Plans ending this week"),
    IncludeOption("money_in", "Money in", default=False),
)
INCLUDE_IDS = tuple(o.id for o in SUMMARY_INCLUDE)
SUMMARY_DEFAULTS = {"on": True, "time": "08:30", "telegram": True, "email": True}


def defaults() -> Dict[str, Any]:
    return {"rules": {r.id: {"on": r.on, "telegram": r.telegram, "email": r.email} for r in RULES},
            "summary": {**SUMMARY_DEFAULTS, "include": [o.id for o in SUMMARY_INCLUDE if o.default]}}


def valid_time(value: Any) -> bool:
    """HH:MM (24-hour) on a 15-minute step, nothing before or after (fullmatch: "$" would let "08:30\\n" through)."""
    found = TIME_RE.fullmatch(value) if isinstance(value, str) else None
    return bool(found) and int(found.group(2)) % TIME_STEP_MIN == 0


def _ordered_include(ids) -> List[str]:
    chosen = set(ids)
    return [i for i in INCLUDE_IDS if i in chosen]


def _enforce(cfg: Dict[str, Any]) -> Dict[str, Any]:
    for rule in RULES:
        if not rule.email_allowed:
            cfg["rules"][rule.id]["email"] = False
    return cfg


def merge(stored: Any) -> Dict[str, Any]:
    """The stored JSON read over the defaults: anything unknown or of the wrong kind is dropped."""
    cfg = defaults()
    if not isinstance(stored, dict):
        return cfg
    rules = stored.get("rules")
    if isinstance(rules, dict):
        for rule_id, current in cfg["rules"].items():
            item = rules.get(rule_id)
            if isinstance(item, dict):
                current.update({k: item[k] for k in SWITCHES if isinstance(item.get(k), bool)})
    summary = stored.get("summary")
    if isinstance(summary, dict):
        s = cfg["summary"]
        s.update({k: summary[k] for k in ("on", "telegram", "email") if isinstance(summary.get(k), bool)})
        if valid_time(summary.get("time")):
            s["time"] = summary["time"]
        if isinstance(summary.get("include"), list):
            s["include"] = _ordered_include(i for i in summary["include"] if isinstance(i, str))
    return _enforce(cfg)


async def _read() -> Optional[str]:
    return await fetch_value(select(app_settings.c.value).where(app_settings.c.key == SETTINGS_KEY))


async def _write(cfg: Dict[str, Any]) -> None:
    value = json.dumps({"rules": cfg["rules"], "summary": cfg["summary"]}, sort_keys=True)
    stmt = pg_insert(app_settings).values(key=SETTINGS_KEY, value=value)
    await execute(stmt.on_conflict_do_update(index_elements=[app_settings.c.key],
                                             set_={"value": stmt.excluded.value, "updated_at": func.now()}))


async def load() -> Dict[str, Any]:
    """The settings in use: the stored JSON over the defaults (the defaults when nothing or nothing readable is stored)."""
    text = await _read()
    try:
        stored = json.loads(text) if text else None
    except ValueError:
        logger.error("Alert settings: the stored settings aren't JSON; the defaults are used")
        stored = None
    return merge(stored)


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise SettingsError(f"{what} must be true or false")
    return value


def _rule_items(rules: Any) -> List[tuple]:
    """(rule id, its fields) from the panel's list ([{id, on, telegram, email, ...}]) or a map keyed by rule id."""
    if isinstance(rules, list):
        items = []
        for item in rules:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise SettingsError("Each rule needs an id")
            items.append((item["id"], item))
        return items
    if isinstance(rules, dict):
        for rule_id, item in rules.items():
            if not isinstance(item, dict):
                raise SettingsError(f"Rule {rule_id} must be an object")
        return list(rules.items())
    raise SettingsError("rules must be a list or an object")


def validate(body: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """`body` ({rules?, summary?}, only what changes or all of it) applied over `base` (the defaults when None): the
    new settings. Raises SettingsError for an unknown rule, a switch that isn't true or false, email on for a rule that
    can't go by email, a time not HH:MM on a 15-minute step, or an unknown include id. Other keys (the panel's
    title, when, email_allowed) are ignored."""
    if not isinstance(body, dict):
        raise SettingsError("The settings must be an object")
    cfg = json.loads(json.dumps(base if base is not None else defaults()))  # a deep copy
    if body.get("rules") is not None:
        for rule_id, item in _rule_items(body["rules"]):
            rule = RULES_BY_ID.get(rule_id)
            if rule is None:
                raise SettingsError(f"Unknown alert rule: {rule_id}")
            for switch in SWITCHES:
                if switch in item:
                    cfg["rules"][rule_id][switch] = _bool(item[switch], f"{rule_id}: {switch}")
            if cfg["rules"][rule_id]["email"] and not rule.email_allowed:
                raise SettingsError(f"{rule.title} alerts go by Telegram only: email is what is broken")
    summary = body.get("summary")
    if summary is not None:
        if not isinstance(summary, dict):
            raise SettingsError("summary must be an object")
        s = cfg["summary"]
        for switch in ("on", "telegram", "email"):
            if switch in summary:
                s[switch] = _bool(summary[switch], f"summary: {switch}")
        if "time" in summary:
            if not valid_time(summary["time"]):
                raise SettingsError("The summary time must be HH:MM on a 15-minute step, e.g. 08:30")
            s["time"] = summary["time"]
        if "include" in summary:
            include = summary["include"]
            if not isinstance(include, list) or not all(isinstance(i, str) for i in include):
                raise SettingsError("summary: include must be a list of item ids")
            unknown = [i for i in include if i not in INCLUDE_IDS]
            if unknown:
                raise SettingsError(f"Unknown summary item: {unknown[0]}")
            s["include"] = _ordered_include(include)
    return _enforce(cfg)


def _on_off(value: bool) -> str:
    return "on" if value else "off"


def changes(before: Dict[str, Any], after: Dict[str, Any]) -> List[str]:
    """What changed, one line each, naming rule and item ids (for the log)."""
    lines = []
    names = {"on": "", "telegram": "Telegram ", "email": "email "}
    for rule in RULES:
        b, a = before["rules"][rule.id], after["rules"][rule.id]
        lines += [f"{rule.id}: {names[k]}{_on_off(a[k])}" for k in SWITCHES if b[k] != a[k]]
    b, a = before["summary"], after["summary"]
    lines += [f"summary: {names[k]}{_on_off(a[k])}" for k in ("on", "telegram", "email") if b[k] != a[k]]
    if b["time"] != a["time"]:
        lines.append(f"summary time: {b['time']} to {a['time']}")
    lines += [f"summary: {i} added" for i in a["include"] if i not in b["include"]]
    lines += [f"summary: {i} removed" for i in b["include"] if i not in a["include"]]
    return lines


async def save(cfg: Dict[str, Any]) -> List[str]:
    """Stores `cfg` (from validate) when it differs from the settings in use; returns the change lines ([] when
    nothing changed, and then nothing is written)."""
    lines = changes(await load(), cfg)
    if lines:
        await _write(cfg)
    return lines


def rules_view(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each rule as the panel shows it: id, title, when, on, telegram, email, email_allowed."""
    return [{"id": r.id, "title": r.title, "when": r.when, **cfg["rules"][r.id], "email_allowed": r.email_allowed}
            for r in RULES]


def include_options() -> List[Dict[str, Any]]:
    return [{"id": o.id, "label": o.label, "default": o.default} for o in SUMMARY_INCLUDE]


# ---- the email channel ----
_FOOTERS = {
    "alert": "You get this email because you ticked \"Email me alerts\" on the admin panel's Alerts & summary page.",
    "summary": "You get this email because you ticked \"Email me the daily summary\" on the admin panel's Alerts & "
               "summary page.",
}


def email_html(kind: Literal["alert", "summary"], heading: str, text: str) -> str:
    """The existing email layout with a heading and the message's text (English)."""
    content = "\n".join([email_service._heading(heading), email_service._intro(text)])
    return email_service._card(content, email_service._footer(_FOOTERS[kind]))


def _send_one(to: str, subject: str, text: str, html: Optional[str], kind: str) -> bool:
    try:
        email_service.send_plain_email(to, subject, text, html, kind)
        return True
    except Exception as e:  # noqa: BLE001 - one failed address doesn't stop the others
        logger.warning(f"Alert email ({kind}) not sent: {email_service.error_text(e)}")
        return False


async def email_admins(kind: Literal["alert", "summary"], subject: str, text: str,
                       html: Optional[str] = None) -> Optional[Dict[str, int]]:
    """Emails the super admins who chose this kind (sql/admins.alert_recipients), each in a thread at the same time;
    {sent, failed}, or None when nobody chose it. Never raises for a failed send (it is counted)."""
    recipients = await admins_db.alert_recipients(kind)
    if not recipients:
        return None
    results = await asyncio.gather(*(asyncio.to_thread(_send_one, r["email"], subject, text, html, kind)
                                     for r in recipients))
    sent = sum(1 for ok in results if ok)
    return {"sent": sent, "failed": len(results) - sent}
