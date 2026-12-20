"""Saved groups in the admin panel (spec section 4): everyone with panel access reads the groups and their counts;
write roles make, change, delete and preview them. Logs name the group and its rules as a sentence. Plan-time rulings
15, 20 and 21."""
from datetime import UTC, datetime
from typing import Any, Dict, List, Mapping

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy.exc import IntegrityError

import saved_groups
import saved_groups_service
from admin_utils import email_for, log_admin_action, require_admin_or_super, require_moderator_or_above
from sql import admin_tags as tags_db
from sql import saved_groups as groups_db

router = APIRouter(prefix="/api/admin/groups", tags=["admin", "groups"])


class GroupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    rules: List[Any]

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= saved_groups.NAME_MAX:
            raise ValueError(f"A group name is 1 to {saved_groups.NAME_MAX} characters")
        return v


class PreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: List[Any]


def _refuse(code_status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=code_status, detail={"code": code, "message": message})


def _group_exists() -> HTTPException:
    return _refuse(status.HTTP_409_CONFLICT, "group_exists", "A saved group with that name already exists.")


def _rules(raw: List[Any]) -> List[Dict[str, Any]]:
    try:
        return saved_groups.validate(raw)
    except ValueError as e:
        raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_rules", str(e))


def _iso(when) -> Any:
    return when.isoformat() if when is not None else None


async def _rule_text(rules: List[Mapping[str, Any]]) -> str:
    tag_ids = [r["value"] for r in rules if r.get("field") == "tag"]
    names = {t["id"]: t["name"] for t in await tags_db.get_many(tag_ids)}
    return saved_groups.rule_text(rules, names)


async def _item(row: Mapping[str, Any], now: datetime) -> Dict[str, Any]:
    return {"id": row["id"], "name": row["name"], "rules": row["rules"],
            "count": await groups_db.count(saved_groups.conditions(row["rules"], now)),
            "last_used_at": _iso(row["last_used_at"]), "created_by_name": row.get("created_by_name"),
            "updated_at": _iso(row["updated_at"]),
            "scheduled_broadcasts": await groups_db.scheduled_broadcasts(row["id"])}


async def _log(admin: dict, action: str, row: Mapping[str, Any]) -> None:
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action,
                           details=f"{row['name']}: {await _rule_text(row['rules'])}")


@router.get("")
async def list_groups(admin: dict = Depends(require_moderator_or_above)):
    """Every group with its live count (R12: worked out now, one count each)."""
    now = datetime.now(UTC)
    return {"items": [await _item(row, now) for row in await groups_db.list_groups()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(body: GroupBody, admin: dict = Depends(require_admin_or_super)):
    rules = _rules(body.rules)
    try:
        row = await groups_db.insert(body.name, rules, admin, max_groups=saved_groups.MAX_GROUPS)
    except IntegrityError:
        raise _group_exists()
    if row is None:
        raise _refuse(status.HTTP_409_CONFLICT, "too_many_groups",
                      f"There can be at most {saved_groups.MAX_GROUPS} saved groups. Delete one first.")
    await _log(admin, "group_created", row)
    return await _item(row, datetime.now(UTC))


@router.post("/preview")
async def preview_group(body: PreviewBody, admin: dict = Depends(require_admin_or_super)):
    """How many people the rules match now and the 20 newest of them (emails through email_for)."""
    conds = saved_groups.conditions(_rules(body.rules), datetime.now(UTC))
    role = admin.get("role")
    return {"count": await groups_db.count(conds),
            "sample": [{"id": p["id"], "name": p["name"], "email": email_for(role, p["email"])}
                       for p in await groups_db.sample(conds)]}


@router.put("/{group_id}")
async def update_group(group_id: str, body: GroupBody, admin: dict = Depends(require_admin_or_super)):
    rules = _rules(body.rules)
    try:
        row = await groups_db.update(group_id, body.name, rules, admin["email"])
    except IntegrityError:
        raise _group_exists()
    if row is None:
        raise saved_groups_service.not_found()
    await _log(admin, "group_updated", row)
    return await _item(row, datetime.now(UTC))


@router.delete("/{group_id}")
async def delete_group(group_id: str, admin: dict = Depends(require_admin_or_super)):
    """Delete the group. A broadcast already scheduled with it keeps the rules it copied (R10)."""
    row = await groups_db.get(group_id)
    if row is None or not await groups_db.delete(group_id):
        raise saved_groups_service.not_found()
    await _log(admin, "group_deleted", row)
    return {"deleted": True}


@router.get("/{group_id}/count")
async def count_group(group_id: str, admin: dict = Depends(require_moderator_or_above)):
    """{count, with_push} for Broadcast's "Reaches about"."""
    row = await groups_db.get(group_id)
    if row is None:
        raise saved_groups_service.not_found()
    return await saved_groups_service.group_counts(row)
