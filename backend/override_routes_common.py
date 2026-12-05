"""Shared save/reset logic for the admin routes that edit `text_overrides` rows (the Texts tab and Ko Toe Pwar's texts).

Each router supplies its target lookup, validator and log labels; the version handling, the save-equal-to-default rule,
the 409/422 answers and the admin log format live here once.
"""
from typing import Callable, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict

import text_overrides
from admin_utils import log_admin_action

MAX_LOG_DETAILS = 2000
CONFLICT = {"code": "text_conflict", "message": "This text was changed by someone else. Reload to see it."}


class OverrideBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    version: Optional[int] = None


def cut(text: str) -> str:
    return text if len(text) <= MAX_LOG_DETAILS else text[:MAX_LOG_DETAILS - 3] + "..."


def override_view(row: Optional[dict]) -> Optional[dict]:
    if row is None:
        return None
    out = {"text": row["text"], "version": row["version"], "default_changed": row["default_changed"],
           "updated_by": row.get("updated_by"), "updated_at": row.get("updated_at")}
    if row.get("invalid"):
        out["invalid"] = row["invalid"]
    return out


async def save_override(admin: dict, key: str, lang: str, text: str, version: Optional[int], default: str,
                        validate: Callable[[str], str], label: str, update_action: str, reset_action: str):
    """Save an override. `version` is the version the editor saw (null: no override). Saving text that equals the
    default is not an override: with a version it resets the override (logged as a reset, answer null); without one it
    stores nothing and answers null (409 if an override exists after all). A stored row that no longer fits the text
    is shown with `invalid`; saving or resetting it works at its stored version."""
    old = text_overrides.rows().get((key, lang))
    try:
        clean = validate(text)
        if clean == default:
            if version is None:
                if old is not None:
                    raise text_overrides.TextConflict(f"{key}/{lang}")
                return None
            done = await text_overrides.reset(key, lang, version, admin["email"])
            if done:
                await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=reset_action,
                                       details=cut(f"{label}: {old['text'] if old else '(override)'} -> default"))
            return None
        row = await text_overrides.save(key, lang, clean, version, admin["email"])
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except text_overrides.TextConflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=CONFLICT)
    row = {**row, "default_changed": row["replaced_default"] != default}
    before = old["text"] if old else default
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=update_action,
                           details=cut(f"{label}: {before} -> {row['text']}"))
    return override_view(row)


async def reset_override(admin: dict, key: str, lang: str, version: int, label: str, reset_action: str) -> dict:
    old = text_overrides.rows().get((key, lang))
    try:
        done = await text_overrides.reset(key, lang, version, admin["email"])
    except text_overrides.TextConflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=CONFLICT)
    if not done:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No override for this text")
    shown = old["text"] if old else "(override)"
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=reset_action,
                           details=cut(f"{label}: {shown} -> default"))
    return {"reset": True}
