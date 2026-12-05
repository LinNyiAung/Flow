"""Admin API for Ko Toe Pwar's two editable texts: the personality and the Myanmar speaking style.

Moderators can view; admins and super admins can change. They are stored with the text overrides (keys
`persona_personality` and `persona_myanmar`, language "en") and follow the same rules as the Texts tab (the shared
logic is in override_routes_common): each save and reset names the version the editor saw (a mismatch is a 409),
saving text equal to the default stores nothing, and every change is written to the admin action log.
"""
import asyncio
import logging
import time
from collections import deque
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict

import persona
import persona_try
import text_overrides
from admin_utils import require_admin_or_super, require_moderator_or_above
from ai_providers.errors import AllProvidersFailed
from override_routes_common import OverrideBody, override_view, reset_override, save_override

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/persona", tags=["admin", "persona"])

TRY_LIMIT = 30                 # accepted tries per admin ...
TRY_WINDOW_SECONDS = 60 * 60   # ... in any rolling hour
MAX_QUESTION_CHARS = 500
REPORT_TRY_TIMEOUT = 90        # seconds for the whole report try (write + translate), well above a normal two-call chain
_tries: dict[str, deque] = {}  # admin id -> times of their accepted tries (in-process, like the server itself)


def _key(which: str) -> str:
    key = persona.KEYS.get(which)
    if key is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Text not found")
    return key


@router.get("")
async def get_persona(current_admin: dict = Depends(require_moderator_or_above)):
    stored = text_overrides.rows()
    return {
        "max": persona.MAX_CHARS,
        "texts": {which: {"default": persona.default(which),
                          "override": override_view(stored.get((key, persona.LANG)))}
                  for which, key in persona.KEYS.items()},
    }


class TryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["chat", "report"]
    question: Optional[str] = None
    personality: str
    myanmar: str


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message)


def _count_try(admin_id: str) -> None:
    """Count one accepted try for this admin; 429 when they already made TRY_LIMIT in the last hour."""
    now = time.monotonic()
    times = _tries.setdefault(admin_id, deque())
    while times and now - times[0] >= TRY_WINDOW_SECONDS:
        times.popleft()
    if len(times) >= TRY_LIMIT:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail={
            "code": "try_limit", "message": "That's 30 tries in the last hour. Try again later."})
    times.append(now)


@router.post("/try")
async def try_persona(body: TryBody, current_admin: dict = Depends(require_admin_or_super)):
    """Run draft texts on a made-up sample book. Reads no user's data, saves nothing; usage has no user and no book."""
    try:
        personality = persona.validate(body.personality)
    except ValueError as e:
        raise _unprocessable(f"Personality: {e}")
    try:
        myanmar = persona.validate(body.myanmar)
    except ValueError as e:
        raise _unprocessable(f"How he speaks Myanmar: {e}")
    question = (body.question or "").strip()
    if body.kind == "chat" and not 1 <= len(question) <= MAX_QUESTION_CHARS:
        raise _unprocessable(f"The question must be 1 to {MAX_QUESTION_CHARS} characters")
    _count_try(current_admin["_id"])
    try:
        if body.kind == "chat":
            return {"answer": await persona_try.try_chat(question, personality, myanmar)}
        return await asyncio.wait_for(persona_try.try_report(personality, myanmar), REPORT_TRY_TIMEOUT)
    except asyncio.TimeoutError:
        logger.warning("Try it: the report took longer than %s s", REPORT_TRY_TIMEOUT)
    except AllProvidersFailed:
        logger.warning("Try it: every AI provider failed")
    except Exception:
        logger.exception("Try it failed")
    raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail={
        "code": "ai_unavailable", "message": "Ko Toe Pwar couldn't answer just now. Try again in a moment."})


@router.put("/{which}")
async def put_persona(body: OverrideBody, which: str = Path(...),
                      current_admin: dict = Depends(require_admin_or_super)):
    key = _key(which)
    return await save_override(current_admin, key, persona.LANG, body.text, body.version, persona.default(which),
                               persona.validate, which, "persona_update", "persona_reset")


@router.delete("/{which}")
async def delete_persona(which: str = Path(...), version: int = Query(...),
                         current_admin: dict = Depends(require_admin_or_super)):
    return await reset_override(current_admin, _key(which), persona.LANG, version, which, "persona_reset")
