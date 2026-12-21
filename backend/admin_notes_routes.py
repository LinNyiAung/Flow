"""Private admin notes on a person: all admin roles read them, write roles add, the author edits, the author or any
super admin deletes. The logs say a note was added, edited or deleted, never what it said.
See docs/superpowers/specs/2026-12-19-admin-step2-round-a-design.md (section 5).
"""
from datetime import UTC, datetime
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from admin_utils import log_admin_action, require_admin_or_super, require_moderator_or_above
from sql import admin_notes as notes_db
from sql import users as users_db

router = APIRouter(prefix="/api/admin", tags=["admin"])

NOTE_MAX = 2000


class NoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(...)

    @field_validator("body")
    @classmethod
    def _trimmed(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= NOTE_MAX:
            raise ValueError(f"A note is 1 to {NOTE_MAX} characters")
        return v


def _out(row: Dict[str, Any], admin: dict) -> Dict[str, Any]:
    return {
        "id": row["id"], "user_id": row["user_id"], "admin_id": row["admin_id"], "admin_name": row.get("admin_name"),
        "admin_email": row["admin_email"], "body": row["body"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "edited_at": row["edited_at"].isoformat() if row["edited_at"] else None,
        "mine": row["admin_id"] is not None and row["admin_id"] == admin["_id"],
    }


async def _user(user_id: str) -> dict:
    user = await users_db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


async def _note(note_id: str) -> Tuple[dict, dict]:
    """The note and its person. 404 when either is missing: a held person's notes (an admin's delete, account_hold)
    are hidden like the person and kept as they are for a restore."""
    row = await notes_db.get(note_id)
    person = await users_db.get_user(row["user_id"]) if row is not None else None
    if row is None or person is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    return row, person


async def _log(admin: dict, action: str, user_id: str, note_id: str, user: Optional[dict] = None):
    # The person's real address, so the Activity log can show and find whose note it was (super admins only read it).
    person = user if user is not None else await users_db.get_user(user_id)
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action,
                           target_user_id=user_id, target_user_email=person["email"] if person else None,
                           details=f"note {note_id}")


@router.get("/users/{user_id}/notes")
async def list_notes(user_id: str, admin: dict = Depends(require_moderator_or_above)):
    await _user(user_id)
    return {"items": [_out(r, admin) for r in await notes_db.list_for(user_id)]}


@router.post("/users/{user_id}/notes", status_code=status.HTTP_201_CREATED)
async def add_note(user_id: str, body: NoteBody, admin: dict = Depends(require_admin_or_super)):
    person = await _user(user_id)
    row = await notes_db.insert({"user_id": user_id, "admin_id": admin["_id"], "admin_email": admin["email"],
                                 "body": body.body})
    await _log(admin, "user_note_added", user_id, row["id"], person)
    return _out(row, admin)


@router.patch("/notes/{note_id}")
async def edit_note(note_id: str, body: NoteBody, admin: dict = Depends(require_admin_or_super)):
    row, person = await _note(note_id)
    if row["admin_id"] != admin["_id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "not_author"})
    updated = await notes_db.update_body(note_id, body.body, datetime.now(UTC))
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    await _log(admin, "user_note_edited", row["user_id"], note_id, person)
    return _out(updated, admin)


@router.delete("/notes/{note_id}")
async def delete_note(note_id: str, admin: dict = Depends(require_admin_or_super)):
    row, person = await _note(note_id)
    if row["admin_id"] != admin["_id"] and admin.get("role") != "super_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "not_author"})
    if not await notes_db.delete(note_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    await _log(admin, "user_note_deleted", row["user_id"], note_id, person)
    return {"deleted": True}
