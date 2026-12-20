"""The AI providers' status as the admin panel reads it: configured, state, cool-offs, last error / success and backup
answers. One function for the AI page (`GET /api/admin/ai/status`), Server health and (later) attention and alerts.

It reads recorded state only (in-memory cool-offs, the stored last error / success, ai_usage counts): it never calls a
provider, so it costs nothing. Everything that returns provider text is redacted.

`async def` on purpose: health.snapshot() reads unlocked module state, which is only safe on the event loop.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from ai_providers import health
from ai_providers.clients.base import get_client
from ai_providers.errors import redact
from ai_providers.features import PROVIDERS
from sql import ai_settings as ai_settings_db
from sql import ai_usage as ai_usage_db

PROVIDER_LABELS = {"openai": "OpenAI", "gemini": "Gemini", "claude": "Claude"}


def _configured(provider: str) -> bool:
    return get_client(provider).configured()


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _epoch_iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()


def _state(cooling: bool, last_error_at: Optional[datetime], last_success_at: Optional[datetime]) -> str:
    if cooling:
        return "cooling"
    if last_error_at is not None and (last_success_at is None or last_error_at > last_success_at):
        return "failing"
    if last_success_at is not None:
        return "working"
    return "unused"


async def provider_status(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """One item per provider: id, label, configured, state, cooling_until, cooling_models, last_error, last_error_at,
    last_success_at, backup_answers_24h and backup_answers_1h. Times are ISO UTC."""
    now = now or datetime.now(timezone.utc)
    cooling = health.snapshot()
    stored = await ai_settings_db.get_provider_status()
    counts_24h = await ai_usage_db.backup_answer_counts(now - timedelta(hours=24))
    counts_1h = await ai_usage_db.backup_answer_counts(now - timedelta(hours=1))
    items = []
    for p in PROVIDERS:
        row = stored.get(p) or {}
        snap = cooling.get(p) or {}
        until = snap.get("cooling_until")
        models = snap.get("cooling_models") or {}
        last_error = row.get("last_error")
        items.append({
            "id": p,
            "label": PROVIDER_LABELS[p],
            "configured": _configured(p),
            "state": _state(until is not None, row.get("last_error_at"), row.get("last_success_at")),
            "cooling_until": None if until is None else _epoch_iso(until),
            "cooling_models": [{"model": m, "until": _epoch_iso(u)} for m, u in sorted(models.items())],
            "last_error": None if last_error is None else redact(last_error),
            "last_error_at": _iso(row.get("last_error_at")),
            "last_success_at": _iso(row.get("last_success_at")),
            "backup_answers_24h": counts_24h.get(p, 0),
            "backup_answers_1h": counts_1h.get(p, 0),
        })
    return items


def _as_time(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def failing(items: List[Dict[str, Any]], now: Optional[datetime] = None, recent_minutes: int = 15) -> List[Dict[str, Any]]:
    """The configured providers that are in trouble now: cooling, or failing with the last error within
    `recent_minutes`. (A provider that failed long ago and was not used since is not worth a page or an alert.)"""
    now = now or datetime.now(timezone.utc)
    out = []
    for item in items:
        if not item.get("configured"):
            continue
        if item.get("state") == "cooling":
            out.append(item)
        elif item.get("state") == "failing":
            at = _as_time(item.get("last_error_at"))
            if at is not None and now - at <= timedelta(minutes=recent_minutes):
                out.append(item)
    return out
