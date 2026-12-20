"""Alert events (alert_events): each problem an alert message went out about. See the table's note in sql/tables.py and
docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, ruling R12.

Readers for the admin panel's Alerts & summary page and the Overview's Needs attention. The claims that open, remind
and resolve a row (each message sent once) come with the alert check.
"""
from decimal import Decimal
from typing import Any, Dict, List

from sqlalchemy import func, select

from sql.db import fetch_all, fetch_value
from sql.tables import alert_events as ae

RECENT = 30


def _row(row: Dict[str, Any]) -> Dict[str, Any]:
    value = row.get("value")
    return {**row, "value": float(value) if isinstance(value, Decimal) else value}


def _open():
    return ae.c.resolved_at.is_(None) & ~ae.c.once


async def recent(limit: int = RECENT) -> List[Dict[str, Any]]:
    """The newest alert events (open, fixed or one-off), newest opened first."""
    rows = await fetch_all(select(ae).order_by(ae.c.opened_at.desc(), ae.c.id).limit(max(1, int(limit))))
    return [_row(r) for r in rows]


async def open_events() -> List[Dict[str, Any]]:
    """The problems still open (not fixed; one-off rows are never open), oldest first."""
    rows = await fetch_all(select(ae).where(_open()).order_by(ae.c.opened_at, ae.c.id))
    return [_row(r) for r in rows]


async def open_count() -> int:
    return int(await fetch_value(select(func.count()).select_from(ae).where(_open())) or 0)
