"""Admin API for the editable server texts (the notification texts and the two emails).

Moderators can view; admins and super admins can change. A change applies in this process at once and in other
workers within a minute. Every save and reset is written to the admin action log. Each save and reset names the
version the editor saw; a mismatch is a 409 so two admins never overwrite each other unseen. The save and reset logic
is shared with Ko Toe Pwar's texts (override_routes_common).
"""
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status

import text_overrides
from admin_utils import require_admin_or_super, require_moderator_or_above
from override_routes_common import OverrideBody, override_view, reset_override, save_override

router = APIRouter(prefix="/api/admin/texts", tags=["admin", "texts"])


def _check_target(key: str, lang: str) -> dict:
    known = text_overrides.defaults()
    if key not in known or lang not in text_overrides.LANGS or lang not in known[key]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Text not found")
    return known[key]


@router.get("")
async def list_texts(current_admin: dict = Depends(require_moderator_or_above)):
    stored = text_overrides.rows()
    out = []
    for key, default in text_overrides.defaults().items():
        out.append({
            "key": key,
            "area": text_overrides.area(key),
            "placeholders": sorted(text_overrides.placeholders(key)),
            "default": {lang: default.get(lang) for lang in text_overrides.LANGS},
            "override": {lang: override_view(stored.get((key, lang))) for lang in text_overrides.LANGS},
        })
    out.sort(key=lambda t: (t["area"], t["key"]))
    return {"texts": out}


@router.put("/{key}/{lang}")
async def put_text(body: OverrideBody, key: str = Path(...), lang: str = Path(...),
                   current_admin: dict = Depends(require_admin_or_super)):
    default = _check_target(key, lang)
    return await save_override(current_admin, key, lang, body.text, body.version, default[lang],
                               lambda text: text_overrides.validate(key, lang, text), f"{key}/{lang}",
                               "text_update", "text_reset")


@router.delete("/{key}/{lang}")
async def delete_text(key: str = Path(...), lang: str = Path(...), version: int = Query(...),
                      current_admin: dict = Depends(require_admin_or_super)):
    _check_target(key, lang)
    return await reset_override(current_admin, key, lang, version, f"{key}/{lang}", "text_reset")
