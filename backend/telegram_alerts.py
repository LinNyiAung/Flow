"""Telegram alerts: one chat, set up only in the server's environment (docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md,
section 3 "Channels").

On only when both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set (non-blank). They are read from the environment at
each use and never cached, stored, returned, logged or printed: the admin panel sees only whether Telegram is on and
the chat id with all but its last 3 characters hidden (masked_chat).

The token is part of the API address (https://api.telegram.org/bot<token>/sendMessage), so an error from a send may
carry it (urllib's InvalidURL quotes the address; an HTTPError holds it in .url / .filename). An error is therefore never
re-raised, printed or kept: only its class name and HTTP status are kept (last_error), and even that short text goes
through _scrub(text, token) first.

Standard library only, so the e2e stub (e2e/stubenv.py) can import it early and replace _post with a recorder. send()
calls _post through the module's globals at each call, so that replacement is seen.
"""
import asyncio
import json
import logging
import os
import re
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
CHAT_ENV = "TELEGRAM_CHAT_ID"
TIMEOUT_S = 10      # each connect / read of the HTTP request
SEND_LIMIT_S = 15   # the whole send, name lookup included (urllib's timeout doesn't cover DNS)
MAX_CHARS = 4000    # Telegram takes 4 096; the rest of a longer message is cut
MASK = "\u2022"

_lock = threading.Lock()
_state: Dict[str, Optional[Dict[str, Any]]] = {"last_error": None, "last_sent_at": None}
_STATUS_IN_TEXT = re.compile(r"HTTP Error (\d{3})")


def _read(name: str) -> Optional[str]:
    value = (os.environ.get(name) or "").strip()
    return value or None


def settings() -> Optional[Tuple[str, str]]:
    """(token, chat id) from the environment when both are set, else None. Never keep what this returns."""
    token, chat = _read(TOKEN_ENV), _read(CHAT_ENV)
    return (token, chat) if token and chat else None


def configured() -> bool:
    return settings() is not None


def masked_chat() -> Optional[str]:
    """The chat id with every character but the last 3 shown as a dot (all dots when it is 3 long or shorter); None
    when Telegram is off."""
    s = settings()
    if s is None:
        return None
    chat = s[1]
    if len(chat) <= 3:
        return MASK * len(chat)
    return MASK * (len(chat) - 3) + chat[-3:]


def _scrub(text: str, token: Optional[str]) -> str:
    """`text` with the token (and its URL-quoted form) cut out."""
    if not token:
        return text
    for form in {token, urllib.parse.quote(token, safe=""), urllib.parse.quote(token)}:
        if form:
            text = text.replace(form, "***")
    return text


def _error_text(exc: BaseException, token: Optional[str]) -> str:
    """'<class> (<HTTP status>)' or '<class>': never the error's message, which may quote the address."""
    status = getattr(exc, "code", None)
    if not isinstance(status, int):
        found = _STATUS_IN_TEXT.search(_scrub(str(exc), token))
        status = int(found.group(1)) if found else None
    name = type(exc).__name__
    return _scrub(f"{name} ({status})" if isinstance(status, int) else name, token)


class TelegramRefused(Exception):
    """Telegram answered without "ok": true (it normally answers an HTTP error status instead)."""


def _post(token: str, chat_id: str, text: str) -> None:
    """Sends one plain-text message (link previews off). Raises on a refusal or a network error. Runs in a thread."""
    body = json.dumps({"chat_id": chat_id, "text": text, "disable_web_page_preview": True}).encode("utf-8")
    req = urllib.request.Request(f"{API_BASE}/bot{token}/sendMessage", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # an HTTP error status raises HTTPError
        answer = json.loads(resp.read() or b"{}")
    if not (isinstance(answer, dict) and answer.get("ok") is True):
        raise TelegramRefused()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def send(text: str) -> str:
    """Sends `text` (cut to 4 000 characters) to the configured chat: "sent", "failed" (the reason kept by
    last_error) or "off" when Telegram isn't set up. Never raises and never blocks the event loop."""
    s = settings()
    if s is None:
        return "off"
    token, chat = s
    try:
        await asyncio.wait_for(asyncio.to_thread(_post, token, chat, str(text)[:MAX_CHARS]), SEND_LIMIT_S)
    except Exception as e:  # noqa: BLE001 - a failed alert must never stop the caller (the timeout included)
        error = _error_text(e, token)  # the exception itself is dropped at the end of this block, never kept
        with _lock:
            _state["last_error"] = {"at": _now_iso(), "error": error}
        logger.warning("Telegram alert not sent: %s", error)
        return "failed"
    with _lock:
        _state["last_sent_at"] = _now_iso()
    return "sent"


def last_error() -> Optional[Dict[str, str]]:
    """The latest failed send since the server started: {at, error} (class and HTTP status only), or None."""
    with _lock:
        return dict(_state["last_error"]) if _state["last_error"] else None


def last_sent_at() -> Optional[str]:
    """When a message last went out since the server started (ISO UTC), or None."""
    with _lock:
        return _state["last_sent_at"]


def view() -> Dict[str, Any]:
    """What the admin panel may see: {configured, chat (masked), last_error, last_sent_at}. Never the token."""
    return {"configured": configured(), "chat": masked_chat(), "last_error": last_error(),
            "last_sent_at": last_sent_at()}
