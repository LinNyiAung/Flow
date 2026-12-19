"""Tags on people: admins read the tag list, write roles make, change and delete tags and set a person's tags.
Logs say which tags were made, changed, deleted, added or removed. Never touches a person's data beyond the tag rows.
See docs/superpowers/specs/2026-12-19-admin-step2-round-a-design.md (section 6).
"""
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.exc import IntegrityError

from admin_models import TagRef
from admin_utils import log_admin_action, require_admin_or_super, require_moderator_or_above
from sql import admin_tags as tags_db
from sql import users as users_db

router = APIRouter(prefix="/api/admin", tags=["admin"])

TAG_NAME_MAX = 24
Tone = Literal["jade", "gold", "blue", "red", "grey"]


def _clean_name(v: str) -> str:
    v = v.strip()
    if not 1 <= len(v) <= TAG_NAME_MAX:
        raise ValueError(f"A tag name is 1 to {TAG_NAME_MAX} characters")
    return v


class TagBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    tone: Tone

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _clean_name(v)


class TagPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = None
    tone: Optional[Tone] = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else _clean_name(v)

    @model_validator(mode="after")
    def _something(self):
        if self.name is None and self.tone is None:
            raise ValueError("Give a name or a tone")
        return self


class UserTagsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tag_ids: List[str] = Field(..., max_length=50)


def _out(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {"id": row["id"], "name": row["name"], "tone": row["tone"],
           "created_at": row["created_at"].isoformat() if row.get("created_at") else None}
    if "count" in row:
        out["count"] = int(row["count"])
    return out


def _exists() -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT,
                         detail={"code": "tag_exists", "message": "A tag with that name already exists"})


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                         detail={"code": "tag_not_found", "message": "Tag not found"})


async def _log(admin: dict, action: str, details: str, user: Optional[dict] = None):
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action,
                           target_user_id=user["_id"] if user else None,
                           target_user_email=user["email"] if user else None, details=details)


async def add_user_tag(admin: dict, user: dict, tag: dict) -> bool:
    """Put `tag` on `user`; True (and a `user_tag_added` log row) only when they didn't have it."""
    changed = await tags_db.add(user["_id"], tag["id"], admin["_id"])
    if changed:
        await _log(admin, "user_tag_added", tag["name"], user)
    return changed


async def remove_user_tag(admin: dict, user: dict, tag: dict) -> bool:
    """Take `tag` off `user`; True (and a `user_tag_removed` log row) only when they had it."""
    changed = await tags_db.remove(user["_id"], tag["id"])
    if changed:
        await _log(admin, "user_tag_removed", tag["name"], user)
    return changed


@router.get("/tags")
async def list_tags(admin: dict = Depends(require_moderator_or_above)):
    return {"items": [_out(r) for r in await tags_db.list_with_counts()]}


@router.post("/tags", status_code=status.HTTP_201_CREATED)
async def create_tag(body: TagBody, admin: dict = Depends(require_admin_or_super)):
    try:
        row = await tags_db.create(body.name, body.tone)
    except IntegrityError:
        raise _exists()
    await _log(admin, "tag_created", f"{row['name']}, {row['tone']}")
    return _out(row)


@router.patch("/tags/{tag_id}")
async def update_tag(tag_id: str, body: TagPatch, admin: dict = Depends(require_admin_or_super)):
    try:
        row = await tags_db.update(tag_id, body.name, body.tone)
    except IntegrityError:
        raise _exists()
    if row is None:
        raise _not_found()
    await _log(admin, "tag_updated", row["name"])
    return _out(row)


@router.delete("/tags/{tag_id}")
async def delete_tag(tag_id: str, admin: dict = Depends(require_admin_or_super)):
    tag = await tags_db.get(tag_id)
    n = await tags_db.delete(tag_id) if tag else None
    if n is None:
        raise _not_found()
    await _log(admin, "tag_deleted", f"{tag['name']}, on {n} people")
    return {"removed_from": n}


@router.put("/users/{user_id}/tags")
async def set_user_tags(user_id: str, body: UserTagsBody, admin: dict = Depends(require_admin_or_super)):
    user = await users_db.get_user(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    ids = list(dict.fromkeys(body.tag_ids))  # duplicates ignored
    found = {t["id"]: t for t in await tags_db.get_many(ids)}
    if len(found) != len(ids):
        raise _not_found()  # nothing has been changed
    added, removed = await tags_db.set_for_user(user_id, ids, admin["_id"])
    if added or removed:
        # Names for the log: the ones added are known; the removed ones may be tags we didn't list.
        gone = {t["id"]: t for t in await tags_db.get_many(removed)}
        parts = []
        if added:
            parts.append("added: " + ", ".join(sorted((found[i]["name"] for i in added), key=str.lower)))
        if removed:
            parts.append("removed: " + ", ".join(sorted((gone[i]["name"] for i in removed if i in gone), key=str.lower)))
        await _log(admin, "user_tags_changed", "; ".join(parts), user)
    mine = (await tags_db.tags_for_users([user_id])).get(user_id, [])
    return {"tags": [TagRef(**t).model_dump() for t in mine]}
