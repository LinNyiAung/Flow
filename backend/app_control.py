"""App control: the owner's switches (pause a feature for everyone) and maintenance mode.

One settings document, stored as JSON text in app_settings under SETTINGS_KEY, cached in this process and reloaded
every 60 s (like plans.store). Routes call `require_on(key, lang)` before doing any work; the admin API never calls it.
"""
import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from fastapi import HTTPException, status

from notification_service import translate
from plans.catalog import PLANS
from sql import app_control as app_control_db

logger = logging.getLogger(__name__)

SWITCHES = ("chat", "voice", "receipts", "budget_ideas", "reports", "custom_reports", "translation",
            "signups", "free_trial", "family_new")
SETTINGS_KEY = app_control_db.SETTINGS_KEY
MAX_MESSAGE = 300
MAX_TESTERS = 50

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _default() -> Dict[str, Any]:
    return {
        "switches": {k: {"paused": False, "message_en": "", "message_my": ""} for k in SWITCHES},
        "maintenance": {"on": False, "message_en": "", "message_my": "", "back_by": None, "testers": []},
    }


_doc: Dict[str, Any] = _default()
_testers: frozenset = frozenset()


# ---- validation ----

def _text(value: Any, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text")
    value = value.strip()
    if len(value) > MAX_MESSAGE:
        raise ValueError(f"{label} is longer than {MAX_MESSAGE} characters")
    return value


def validate(doc: Mapping) -> dict:
    """The document with every switch present and values cleaned; ValueError (one readable message) if invalid."""
    if not isinstance(doc, Mapping):
        raise ValueError("The settings must be an object")
    out = _default()
    switches = doc.get("switches") or {}
    if not isinstance(switches, Mapping):
        raise ValueError("switches must be an object")
    for key, sw in switches.items():
        if key not in SWITCHES:
            raise ValueError(f"Unknown switch: {key}")
        if not isinstance(sw, Mapping):
            raise ValueError(f"Switch {key} must be an object")
        paused = sw.get("paused", False)
        if not isinstance(paused, bool):
            raise ValueError(f"Switch {key}: paused must be true or false")
        out["switches"][key] = {"paused": paused,
                                "message_en": _text(sw.get("message_en"), f"Switch {key}: the English message"),
                                "message_my": _text(sw.get("message_my"), f"Switch {key}: the Myanmar message")}
    m = doc.get("maintenance") or {}
    if not isinstance(m, Mapping):
        raise ValueError("maintenance must be an object")
    on = m.get("on", False)
    if not isinstance(on, bool):
        raise ValueError("Maintenance: on must be true or false")
    back_by = m.get("back_by")
    if back_by is not None and back_by != "":
        if not isinstance(back_by, str):
            raise ValueError("Maintenance: back_by must be a date and time")
        try:
            when = datetime.fromisoformat(back_by.strip())
        except ValueError:
            raise ValueError("Maintenance: back_by is not a valid date and time")
        if when.tzinfo is None or when.utcoffset() is None:
            raise ValueError("Maintenance: back_by needs a time zone (for example +06:30 or Z)")
        back_by = when.isoformat()
    else:
        back_by = None
    testers = m.get("testers") or []
    if not isinstance(testers, (list, tuple)):
        raise ValueError("Maintenance: testers must be a list of emails")
    clean: List[str] = []
    for t in testers:
        if not isinstance(t, str):
            raise ValueError("Maintenance: each tester must be an email")
        e = t.strip().lower()
        if not _EMAIL.match(e):
            raise ValueError(f"Maintenance: {t.strip() or '(empty)'} is not an email address")
        if e not in clean:
            clean.append(e)
    if len(clean) > MAX_TESTERS:
        raise ValueError(f"Maintenance: at most {MAX_TESTERS} testers")
    out["maintenance"] = {"on": on, "message_en": _text(m.get("message_en"), "Maintenance: the English message"),
                          "message_my": _text(m.get("message_my"), "Maintenance: the Myanmar message"),
                          "back_by": back_by, "testers": clean}
    return out


# ---- the cache ----

def _set_cache(doc: Dict[str, Any]) -> None:
    global _doc, _testers
    _doc = doc
    _testers = frozenset(doc["maintenance"]["testers"])


def snapshot() -> dict:
    """A copy of the cached document."""
    return json.loads(json.dumps(_doc))


# Bumped by every save (before the write and after the cache changes): a load whose read overlapped a save drops its
# possibly stale result.
_write_gen = 0


def _parse_stored(text: Optional[str]) -> Dict[str, Any]:
    """The stored text as a document: unknown switch keys are dropped, missing ones default, anything unreadable
    leaves nothing paused (logged)."""
    if text is None:
        return _default()
    try:
        raw = json.loads(text)
        if not isinstance(raw, Mapping):
            raise ValueError("not an object")
        known = dict(raw)
        sw = known.get("switches")
        if isinstance(sw, Mapping):
            for k in [k for k in sw if k not in SWITCHES]:
                logger.warning("Ignoring the stored app switch %r: unknown", k)
            known["switches"] = {k: v for k, v in sw.items() if k in SWITCHES}
        return validate(known)
    except Exception as e:  # noqa: BLE001 - a bad stored document must never stop the app
        logger.warning("Ignoring the stored app control settings (%s: %s); nothing is paused", type(e).__name__, e)
        return _default()


async def load() -> None:
    gen = _write_gen
    text = await app_control_db.read_settings()
    doc = _parse_stored(text)
    if _write_gen != gen:
        logger.debug("Discarding a stale app control snapshot: a save happened while it was being read")
        return
    _set_cache(doc)


# ---- one save, in steps (ruling 27): the change-history service reads, prepares and writes inside its own
# transaction, and refreshes the cache only after the commit ----

async def stored_document() -> dict:
    """The document the database holds (not the cache), read the way load() reads it; joins an open transaction."""
    return _parse_stored(await app_control_db.read_settings())


def prepare(doc: Mapping) -> dict:
    """The validated, cleaned document ready to store; ValueError (one readable message) if invalid."""
    return validate(doc)


async def write_prepared(clean: Mapping) -> None:
    """Store a prepared document (joins an open transaction); the cache is untouched until cache_prepared."""
    global _write_gen
    _write_gen += 1
    await app_control_db.write_settings(json.dumps(clean, ensure_ascii=False))


def cache_prepared(clean: Mapping) -> None:
    """Put a prepared document in this process's cache (after it was committed)."""
    global _write_gen
    _set_cache(json.loads(json.dumps(clean)))
    _write_gen += 1


async def save(doc: Mapping, admin_id: str) -> dict:
    """Validate, store and cache the document; returns the saved document. ValueError when invalid (nothing written)."""
    clean = prepare(doc)
    await write_prepared(clean)
    cache_prepared(clean)
    logger.info("App control saved by admin %s", admin_id)
    return snapshot()


_refresh_task: asyncio.Task | None = None


async def _refresh_forever(interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await load()
        except Exception:  # noqa: BLE001 - keep the last good cache and try again next round
            logger.exception("Could not refresh the app control settings from the database")


def start_refresh_loop(interval: float = 60.0) -> asyncio.Task:
    """Reload the cache every `interval` seconds on the running event loop (call once from app startup)."""
    global _refresh_task
    loop = asyncio.get_running_loop()
    if _refresh_task is not None and not _refresh_task.done() and _refresh_task.get_loop() is loop:
        return _refresh_task
    _refresh_task = loop.create_task(_refresh_forever(interval), name="app-control-refresh")
    return _refresh_task


# ---- switches ----

def _lang(lang: str) -> str:
    return "my" if lang == "my" else "en"


def paused_message(key: str, lang: str) -> str:
    lang = _lang(lang)
    own = _doc["switches"].get(key, {}).get(f"message_{lang}", "")
    return own or translate("feature_paused_msg", lang, feature=translate(f"app_switch_{key}", lang))


def both_languages(key: str) -> str:
    """The paused text in both languages (a signed-out refusal doesn't know the language)."""
    return paused_message(key, "en") + "\n\n" + paused_message(key, "my")


def paused_detail(key: str, lang: str) -> dict:
    return {"code": "feature_paused", "feature": key, "resets_at": None, "upgrade_available": False,
            "message": paused_message(key, lang)}


class FeaturePaused(HTTPException):
    def __init__(self, key: str, lang: str):
        detail = {k: v for k, v in paused_detail(key, lang).items() if k not in ("resets_at", "upgrade_available")}
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def is_paused(key: str) -> bool:
    return bool(_doc["switches"].get(key, {}).get("paused", False))


def require_on(key: str, lang: str = "en") -> None:
    if is_paused(key):
        raise FeaturePaused(key, lang)


# ---- maintenance ----

def maintenance_on() -> bool:
    return bool(_doc["maintenance"]["on"])


def maintenance_message(lang: str) -> str:
    lang = _lang(lang)
    return _doc["maintenance"].get(f"message_{lang}", "") or translate("maintenance_msg", lang)


def maintenance_back_by() -> Optional[datetime]:
    value = _doc["maintenance"].get("back_by")
    return datetime.fromisoformat(value) if value else None


def is_tester(email: Optional[str]) -> bool:
    return bool(email) and email.strip().lower() in _testers


MAINTENANCE_OPEN_PREFIXES = (
    "/api/admin/", "/api/app/config", "/api/app/check-version", "/api/app/latest-android", "/api/plan/public",
    "/api/auth/login", "/api/auth/verify-email", "/api/auth/resend-verification", "/api/auth/forgot-password/",
)
MAINTENANCE_OPEN_GETS = ("/api/auth/me", "/api/opening")


def open_in_maintenance(method: Optional[str], path: str) -> bool:
    """Whether this address answers everyone during maintenance (testers get in everywhere)."""
    if not path.startswith("/api/") or method == "OPTIONS":
        return True
    return path.startswith(MAINTENANCE_OPEN_PREFIXES) or (method == "GET" and path.rstrip("/") in MAINTENANCE_OPEN_GETS)


def _bearer_email(scope) -> Optional[str]:
    """The email in the request's user token, or None for no token or one that doesn't decode. No DB lookup."""
    for name, value in scope.get("headers") or ():
        if name == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                return None
            try:
                import utils
                return utils._decode_user_token(token.strip()).get("sub")
            except Exception:  # noqa: BLE001 - any failure is "not a tester"
                return None
    return None


class MaintenanceGate:
    """
    ASGI middleware: while maintenance is on, the app API (/api/...) answers 503 with the owner's message in both
    languages. Left open: the admin API, the config/version/plan endpoints, sign-in and email steps, GET
    /api/auth/me (older apps reach their home screen and show the message on the next action), GET /api/opening (it
    answers only the parts whose own address is open, see opening_routes), CORS preflights, anything outside /api/,
    and testers (by the email in the bearer token). Register it before CORSMiddleware so CORS wraps it and the 503
    carries CORS headers.
    """

    def __init__(self, app):
        self.app = app

    def _open(self, scope) -> bool:
        return open_in_maintenance(scope.get("method"), scope.get("path", "")) or is_tester(_bearer_email(scope))

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and maintenance_on() and not self._open(scope):
            back_by = maintenance_back_by()
            detail = {"code": "maintenance",
                      "message": maintenance_message("en") + "\n\n" + maintenance_message("my"),
                      "back_by": back_by.isoformat() if back_by else None}
            from fastapi.responses import JSONResponse
            await JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                               content={"detail": detail})(scope, receive, send)
            return
        await self.app(scope, receive, send)


# ---- announcements ----

MAX_ANNOUNCEMENT = 500
MAX_LINK = 500
MAX_LINK_LABEL = 40
STYLES = ("info", "warning")


def _required_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is required")
    value = value.strip()
    if len(value) > MAX_ANNOUNCEMENT:
        raise ValueError(f"{label} is longer than {MAX_ANNOUNCEMENT} characters")
    return value


def _optional_text(value: Any, label: str, limit: int) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{label} is longer than {limit} characters")
    return value or None


def _aware(value: Any, label: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            raise ValueError(f"{label} is not a valid date and time")
    if not isinstance(value, datetime):
        raise ValueError(f"{label} must be a date and time")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} needs a time zone (for example +06:30 or Z)")
    return value


def validate_announcement(body: Mapping) -> dict:
    """The announcement fields cleaned (datetimes aware); ValueError (one readable message) if invalid."""
    if not isinstance(body, Mapping):
        raise ValueError("The announcement must be an object")
    style = body.get("style")
    if style not in STYLES:
        raise ValueError("The style must be info or warning")
    plans = body.get("plans")
    if not isinstance(plans, (list, tuple)) or not plans:
        raise ValueError("Choose at least one plan")
    clean_plans: List[str] = []
    for p in plans:
        if p not in PLANS:
            raise ValueError(f"Unknown plan: {p}")
        if p not in clean_plans:
            clean_plans.append(p)
    link_url = _optional_text(body.get("link_url"), "The link", MAX_LINK)
    if link_url is not None and (not re.match(r"^https?://\S+$", link_url, re.IGNORECASE)):
        raise ValueError("The link must start with http:// or https://")
    label_en = _optional_text(body.get("link_label_en"), "The English link label", MAX_LINK_LABEL)
    label_my = _optional_text(body.get("link_label_my"), "The Myanmar link label", MAX_LINK_LABEL)
    if link_url is None and (label_en or label_my):
        raise ValueError("A link label needs a link")
    if body.get("starts_at") in (None, ""):
        raise ValueError("The start time is required")
    starts_at = _aware(body.get("starts_at"), "The start time")
    ends_at = None
    if body.get("ends_at") not in (None, ""):
        ends_at = _aware(body.get("ends_at"), "The end time")
        if ends_at <= starts_at:
            raise ValueError("The end time must be after the start time")
    return {"text_en": _required_text(body.get("text_en"), "The English text"),
            "text_my": _required_text(body.get("text_my"), "The Myanmar text"),
            "style": style, "link_url": link_url, "link_label_en": label_en, "link_label_my": label_my,
            "plans": clean_plans, "starts_at": starts_at, "ends_at": ends_at}
