"""Alert events (alert_events): each problem an alert message went out about. See the table's note in sql/tables.py and
docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, ruling R12.

Readers for the admin panel's Alerts & summary page and the Overview's Needs attention, and the claims the alert check
(alert_rules.check) makes before it sends anything: each message is claimed by one conditional write, so two checks at
once (two workers, a restart, a manual Run now) send it once. A claim that loses answers None / False and the caller
sends nothing.
"""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql.db import execute, fetch_all, fetch_value, write_returning
from sql.tables import alert_events as ae
from sql.tables import app_settings

RECENT = 30
SUMMARY_DAY_KEY = "alerts_summary_day"


def _row(row: Dict[str, Any]) -> Dict[str, Any]:
    value = row.get("value")
    return {**row, "value": float(value) if isinstance(value, Decimal) else value}


def _open():
    return ae.c.resolved_at.is_(None) & ~ae.c.once


async def recent(limit: int = RECENT) -> List[Dict[str, Any]]:
    """The newest alert events (open, fixed, closed quietly or one-off), newest opened first."""
    rows = await fetch_all(select(ae).order_by(ae.c.opened_at.desc(), ae.c.id).limit(max(1, int(limit))))
    return [_row(r) for r in rows]


async def open_events() -> List[Dict[str, Any]]:
    """The problems still open (not fixed; one-off rows are never open), oldest first."""
    rows = await fetch_all(select(ae).where(_open()).order_by(ae.c.opened_at, ae.c.id))
    return [_row(r) for r in rows]


async def open_count() -> int:
    return int(await fetch_value(select(func.count()).select_from(ae).where(_open())) or 0)


async def open_for(rule: str) -> List[Dict[str, Any]]:
    """The rule's open (not once, not resolved) rows."""
    rows = await fetch_all(select(ae).where(ae.c.rule == rule, _open()).order_by(ae.c.opened_at, ae.c.id))
    return [_row(r) for r in rows]


async def open_once(rule: str, key: str, label: str, value: Optional[float], now: datetime) -> Optional[str]:
    """A problem starts: insert its open row, claimed as sent now (sent_count 1). The new row's id when this call
    inserted it; None when an open row for (rule, key) already exists (another check opened it and sends)."""
    stmt = pg_insert(ae).values(id=uuid.uuid4().hex, rule=rule, key=key, label=label[:200], once=False, opened_at=now,
                                last_sent_at=now, sent_count=1, value=value)
    stmt = stmt.on_conflict_do_nothing(index_elements=[ae.c.rule, ae.c.key],
                                       index_where=text("resolved_at IS NULL AND NOT once")).returning(ae.c.id)
    row = await write_returning(stmt)
    return row["id"] if row else None


async def insert_once(rule: str, key: str, label: str, now: datetime) -> bool:
    """A one-off problem (a failed broadcast, a day's unusual AI cost): its row is written closed (resolved_at = now),
    once per (rule, key) for good. True when this call wrote it (and so sends)."""
    stmt = pg_insert(ae).values(id=uuid.uuid4().hex, rule=rule, key=key, label=label[:200], once=True, opened_at=now,
                                last_sent_at=now, sent_count=1, resolved_at=now)
    stmt = stmt.on_conflict_do_nothing(index_elements=[ae.c.rule, ae.c.key], index_where=text("once")).returning(ae.c.id)
    return await write_returning(stmt) is not None


async def claim_reminder(event_id: str, seen_last_sent_at: Optional[datetime], now: datetime) -> bool:
    """A "Still" reminder: moves last_sent_at to now only if it is still what this check read (one sender)."""
    seen = ae.c.last_sent_at.is_(None) if seen_last_sent_at is None else ae.c.last_sent_at == seen_last_sent_at
    return await execute(update(ae).where(ae.c.id == event_id, ae.c.resolved_at.is_(None), seen)
                         .values(last_sent_at=now, sent_count=ae.c.sent_count + 1)) == 1


async def claim_value_resend(event_id: str, seen_value: Optional[float], new_value: float,
                             seen_last_sent_at: Optional[datetime], now: datetime) -> bool:
    """A resend for a higher count (cost_cap_reached): moves value and last_sent_at only if both are still what this
    check read (one sender)."""
    seen_v = ae.c.value.is_(None) if seen_value is None else ae.c.value == seen_value
    seen_t = ae.c.last_sent_at.is_(None) if seen_last_sent_at is None else ae.c.last_sent_at == seen_last_sent_at
    return await execute(update(ae).where(ae.c.id == event_id, ae.c.resolved_at.is_(None), seen_v, seen_t)
                         .values(value=new_value, last_sent_at=now, sent_count=ae.c.sent_count + 1)) == 1


async def resolve(event_id: str, now: datetime, quiet: bool = False) -> bool:
    """The problem is over: close the row if it is still open. True for the one call that closed it (it sends
    "Fixed"; or, with `quiet`, it closes it without a message and marks it closed_quietly)."""
    return await execute(update(ae).where(ae.c.id == event_id, ae.c.resolved_at.is_(None))
                         .values(resolved_at=now, closed_quietly=bool(quiet))) == 1


async def close_quietly_rules(off: Sequence[str], known: Optional[Sequence[str]], now: datetime) -> int:
    """Close, without a message (closed_quietly), every open row of the rules in `off` (switched off) and, when `known`
    is given, of every rule not in `known` (a rule the code no longer has). How many."""
    which = []
    if off:
        which.append(ae.c.rule.in_(tuple(off)))
    if known is not None:
        which.append(ae.c.rule.notin_(tuple(known)))
    if not which:
        return 0
    return await execute(update(ae).where(_open(), or_(*which)).values(resolved_at=now, closed_quietly=True))


async def summary_day() -> Optional[str]:
    """The Yangon day (YYYY-MM-DD) the daily summary was last claimed for, or None."""
    return await fetch_value(select(app_settings.c.value).where(app_settings.c.key == SUMMARY_DAY_KEY))


async def claim_summary_day(day: str) -> bool:
    """Claims the daily summary for `day` (YYYY-MM-DD): inserts the key when missing, else moves it forward only from
    an earlier day. True when this call moved it (and so sends); a later or equal stored day answers False."""
    stmt = pg_insert(app_settings).values(key=SUMMARY_DAY_KEY, value=day)
    stmt = stmt.on_conflict_do_update(index_elements=[app_settings.c.key],
                                      set_={"value": stmt.excluded.value, "updated_at": func.now()},
                                      where=app_settings.c.value < stmt.excluded.value).returning(app_settings.c.key)
    return await write_returning(stmt) is not None
