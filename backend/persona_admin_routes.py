"""Admin API for Ko Toe Pwar's two editable texts: the personality and the Myanmar speaking style.

Moderators can view; admins and super admins can change. They are stored with the text overrides (keys
`persona_personality` and `persona_myanmar`, language "en") and follow the same rules as the Texts tab (the shared
logic is in override_routes_common): each save and reset names the version the editor saw (a mismatch is a 409),
saving text equal to the default stores nothing, and every change is written to the admin action log.
"""
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status

import persona
import text_overrides
from admin_utils import require_admin_or_super, require_moderator_or_above
from override_routes_common import OverrideBody, override_view, reset_override, save_override

router = APIRouter(prefix="/api/admin/persona", tags=["admin", "persona"])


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
