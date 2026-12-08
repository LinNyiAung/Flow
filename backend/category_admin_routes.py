"""Admin API for the category list (the editor in the admin panel).

Moderators can view; admins and super admins can add, rename, set Myanmar names and icons, hide and unhide, and
reorder. Every category but the built-in transfer ones is listed, hidden ones included; the transfer categories are
never listed and are always 404. A change shows at once in the app's category list and Ko Toe Pwar's prompts (category
reads are never cached). Every write is written to the admin action log. Errors are {"detail": {"code", "message"}}:
404 not_found, 409 name_taken or protected, 422 bad_name, bad_icon, bad_parent or bad_order.
"""
from typing import Any, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr
from sqlalchemy.exc import IntegrityError

from admin_utils import log_admin_action, require_admin_or_super, require_moderator_or_above
from category_index import Category, CategoryIndex
from sql import categories as categories_db
from sql.categories import CategoryEditError, is_protected

router = APIRouter(prefix="/api/admin/categories", tags=["admin", "categories"])

TYPES = ("inflow", "outflow")
MAX_LOG_DETAILS = 2000
_STATUS = {"not_found": status.HTTP_404_NOT_FOUND, "name_taken": status.HTTP_409_CONFLICT,
           "protected": status.HTTP_409_CONFLICT}
_RACE = CategoryEditError("name_taken", "Another category already has this name.")


class CategoryCreate(BaseModel):
    """The names and icon are checked by the name rules (so a missing or odd value is a bad_name / bad_icon)."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["inflow", "outflow"]
    parent_id: Optional[StrictStr] = None
    name: Any = None
    name_my: Any = None
    icon: Any = None


class CategoryUpdate(BaseModel):
    """Only the fields sent are changed. An empty or null name_my clears it."""
    model_config = ConfigDict(extra="forbid")
    name: Any = None
    name_my: Any = None
    icon: Any = None
    hidden: Optional[StrictBool] = None


class CategoryOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["inflow", "outflow"]
    parent_id: Optional[StrictStr] = None
    ids: List[StrictStr]


def _http(e: CategoryEditError) -> HTTPException:
    return HTTPException(status_code=_STATUS.get(e.code, status.HTTP_422_UNPROCESSABLE_ENTITY),
                         detail={"code": e.code, "message": e.message})


def _sub_view(s: Category) -> dict:
    return {"id": s.id, "name": s.name, "name_my": s.name_my, "hidden": s.hidden, "protected": is_protected(s)}


def _main_view(index: CategoryIndex, m: Category) -> dict:
    return {"id": m.id, "name": m.name, "name_my": m.name_my, "icon": m.icon, "hidden": m.hidden,
            "protected": is_protected(m), "subs": [_sub_view(s) for s in index.subs_of(m.id, include_hidden=True)]}


def _tree_view(index: CategoryIndex) -> dict:
    return {t: [_main_view(index, m) for m in index.tree(t, include_hidden=True)] for t in TYPES}


def _one_view(index: CategoryIndex, c: Category) -> dict:
    view = _main_view(index, c) if c.parent_id is None else _sub_view(c)
    return {**view, "type": c.type, "parent_id": c.parent_id}


def _label(index: CategoryIndex, c: Category) -> str:
    """"Main > Sub" (or the main's name) with this category's own name as given (before or after a rename)."""
    parent = index.get(c.parent_id)
    return f"{parent.name} > {c.name}" if parent else c.name


def _shown(value: Optional[str]) -> str:
    return value if value else "(none)"


async def _log(admin: dict, action: str, details: str) -> None:
    if len(details) > MAX_LOG_DETAILS:
        details = details[:MAX_LOG_DETAILS - 3] + "..."
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action, details=details)


@router.get("")
async def list_categories(current_admin: dict = Depends(require_moderator_or_above)):
    return _tree_view(await categories_db.load_index())


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_category(body: CategoryCreate, current_admin: dict = Depends(require_admin_or_super)):
    try:
        index, c = await categories_db.create_category(body.type, body.parent_id, body.name, body.name_my, body.icon)
    except CategoryEditError as e:
        raise _http(e)
    except IntegrityError:  # a unique name index (a write outside the editor raced this one)
        raise _http(_RACE)
    extra = (f" (Myanmar: {c.name_my})" if c.name_my else "") + (f" (icon {c.icon})" if c.parent_id is None else "")
    await _log(current_admin, "category_created", f"{c.type}: {_label(index, c)}{extra}")
    return _one_view(index, c)


@router.patch("/{category_id}")
async def update_category(body: CategoryUpdate, category_id: str = Path(...),
                          current_admin: dict = Depends(require_admin_or_super)):
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    try:
        before, index, after = await categories_db.update_category(category_id, changes)
    except CategoryEditError as e:
        raise _http(e)
    except IntegrityError:
        raise _http(_RACE)
    edits = [f"{what} {_shown(getattr(before, field))} -> {_shown(getattr(after, field))}"
             for field, what in (("name", "name"), ("name_my", "Myanmar name"), ("icon", "icon"))
             if getattr(before, field) != getattr(after, field)]
    if edits:
        await _log(current_admin, "category_updated", f"{after.type}: {_label(index, before)}: {'; '.join(edits)}")
    if before.hidden != after.hidden:
        await _log(current_admin, "category_hidden" if after.hidden else "category_unhidden",
                   f"{after.type}: {_label(index, after)}")
    return _one_view(index, after)


@router.put("/order")
async def reorder_categories(body: CategoryOrder, current_admin: dict = Depends(require_admin_or_super)):
    try:
        index, old = await categories_db.reorder_categories(body.type, body.parent_id, body.ids)
    except CategoryEditError as e:
        raise _http(e)
    where = index.get(body.parent_id).name if body.parent_id else "main categories"
    names = ", ".join(index.get(i).name for i in body.ids)
    if [c.id for c in old] != body.ids:  # an unchanged order writes nothing and logs nothing
        await _log(current_admin, "categories_reordered",
                   f"{body.type}: {where}: {', '.join(c.name for c in old)} -> {names}")
    return _tree_view(index)
