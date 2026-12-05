"""Admin API for Ko Toe Pwar's two editable texts: the personality and the Myanmar speaking style.

Moderators can view; admins and super admins can change. They are stored with the text overrides (keys
`persona_personality` and `persona_myanmar`, language "en") and follow the same rules as the Texts tab: each save and
reset names the version the editor saw (a mismatch is a 409), saving text equal to the default stores nothing, and
every change is written to the admin action log.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict

import persona
import text_overrides
from admin_utils import log_admin_action, require_admin_or_super, require_moderator_or_above

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/persona", tags=["admin", "persona"])

MAX_LOG_DETAILS = 2000
_CONFLICT = {"code": "text_conflict", "message": "This text was changed by someone else. Reload to see it."}


class PersonaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    version: Optional[int] = None


def _cut(text: str) -> str:
    return text if len(text) <= MAX_LOG_DETAILS else text[:MAX_LOG_DETAILS - 3] + "..."


def _key(which: str) -> str:
    key = persona.KEYS.get(which)
    if key is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Text not found")
    return key


def _override(row: Optional[dict]) -> Optional[dict]:
    if row is None:
        return None
    out = {"text": row["text"], "version": row["version"], "default_changed": row["default_changed"],
           "updated_by": row.get("updated_by"), "updated_at": row.get("updated_at")}
    if row.get("invalid"):
        out["invalid"] = row["invalid"]
    return out


@router.get("")
async def get_persona(current_admin: dict = Depends(require_moderator_or_above)):
    stored = text_overrides.rows()
    return {
        "max": persona.MAX_CHARS,
        "texts": {which: {"default": persona.default(which),
                          "override": _override(stored.get((key, persona.LANG)))}
                  for which, key in persona.KEYS.items()},
    }


@router.put("/{which}")
async def put_persona(body: PersonaBody, which: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """Save an override. `version` is the version the editor saw (null: no override). Saving text that equals the
    default is not an override: with a version it resets the override (logged as a reset, answer null); without one it
    stores nothing and answers null (409 if an override exists after all)."""
    key = _key(which)
    default = persona.default(which)
    old = text_overrides.rows().get((key, persona.LANG))
    try:
        clean = persona.validate(body.text)
        if clean == default:
            if body.version is None:
                if old is not None:
                    raise text_overrides.TextConflict(f"{key}/{persona.LANG}")
                return None
            done = await text_overrides.reset(key, persona.LANG, body.version, current_admin["email"])
            if done:
                await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                                       action="persona_reset",
                                       details=_cut(f"{which}: {old['text'] if old else '(override)'} -> default"))
            return None
        row = await text_overrides.save(key, persona.LANG, clean, body.version, current_admin["email"])
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except text_overrides.TextConflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_CONFLICT)
    row = {**row, "default_changed": row["replaced_default"] != default}
    before = old["text"] if old else default
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"], action="persona_update",
                           details=_cut(f"{which}: {before} -> {row['text']}"))
    return _override(row)


@router.delete("/{which}")
async def delete_persona(which: str = Path(...), version: int = Query(...),
                         current_admin: dict = Depends(require_admin_or_super)):
    key = _key(which)
    old = text_overrides.rows().get((key, persona.LANG))
    try:
        done = await text_overrides.reset(key, persona.LANG, version, current_admin["email"])
    except text_overrides.TextConflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_CONFLICT)
    if not done:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No override for this text")
    shown = old["text"] if old else "(override)"
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"], action="persona_reset",
                           details=_cut(f"{which}: {shown} -> default"))
    return {"reset": True}
