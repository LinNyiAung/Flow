"""Transaction categories (table `categories`: mains and subs in one table, each with a permanent id).

`get_categories_doc` still returns the document shape callers use until they move to ids:
{"_id": "outflow", "categories": [{"main_category": ..., "sub_categories": [...]}, ...]}, visible categories only.

The admin editor's writes (add, change, reorder) live here too. Each runs in one transaction under an advisory lock, so
two editors never both pass a name check and write clashing names; the name rules are checked against every category
of the type, hidden ones included (a later unhide can't collide), and an unhide against the visible ones.
"""
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, insert, select, update

from category_index import Category, CategoryIndex
from category_defaults import (DEFAULT_ICON, DEFAULT_TREE, ICON_KEYS, OWN_MOVE_KEYS, OWN_MOVE_SUB_NAME,
                               OWN_MOVE_SUB_NAME_MY, PROTECTED_KEYS, TRANSFER_ICON, TRANSFER_KEYS, TRANSFER_MAIN_NAME,
                               TRANSFER_MAIN_NAME_MY, TRANSFER_SUB_NAME, TRANSFER_SUB_NAME_MY)
from sql.db import execute, fetch_all, fetch_value, transaction
from sql.docs import categories_docs, category_rows
from sql.tables import categories

MAX_NAME = 60
_EDITOR_LOCK = 7_243_201  # held (transaction-level) by every editor write


async def load_index() -> CategoryIndex:
    """The whole category list in one query. Never cached across requests: an admin change shows at once everywhere."""
    return CategoryIndex(await fetch_all(select(categories)))


async def get_categories_doc(tx_type: str) -> Optional[Dict[str, Any]]:
    rows = await fetch_all(select(categories).where(categories.c.type == tx_type))
    return categories_docs(rows).get(tx_type)


def _transfer_rows(type_: str, main_position: int) -> list:
    """The built-in "Transfer" main of a type with its two subs: "Family wallet" and "Between my accounts"."""
    main_id = str(uuid.uuid4())
    main_key = TRANSFER_KEYS[type_].split("/")[0]
    return [
        {"id": main_id, "type": type_, "parent_id": None, "name": TRANSFER_MAIN_NAME, "name_my": TRANSFER_MAIN_NAME_MY,
         "position": main_position, "icon": TRANSFER_ICON, "key": main_key},
        {"id": str(uuid.uuid4()), "type": type_, "parent_id": main_id, "name": TRANSFER_SUB_NAME,
         "name_my": TRANSFER_SUB_NAME_MY, "position": 0, "icon": None, "key": TRANSFER_KEYS[type_]},
        {"id": str(uuid.uuid4()), "type": type_, "parent_id": main_id, "name": OWN_MOVE_SUB_NAME,
         "name_my": OWN_MOVE_SUB_NAME_MY, "position": 1, "icon": None, "key": OWN_MOVE_KEYS[type_]},
    ]


async def seed_default_categories() -> bool:
    """Insert the default tree and the transfer categories if the table is empty. Never changes existing rows.
    Returns True if seeded."""
    if await fetch_value(select(func.count()).select_from(categories)):
        return False
    rows = []
    for type_, mains in DEFAULT_TREE.items():
        rows += category_rows(type_, mains)
        rows += _transfer_rows(type_, len(mains))
    async with transaction() as conn:
        await conn.execute(insert(categories), rows)
    return True


# ------------------------------------------------------------------------------------------------- the admin editor
class CategoryEditError(Exception):
    """A refused editor write: `code` is the API's error code (not_found, name_taken, protected, bad_name, bad_icon,
    bad_parent, bad_order)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _not_found() -> CategoryEditError:
    return CategoryEditError("not_found", "This category doesn't exist.")


def _bad_parent() -> CategoryEditError:
    return CategoryEditError("bad_parent", "A sub-category's parent must be a main category of the same type.")


def is_protected(c: Category) -> bool:
    return c.key in PROTECTED_KEYS


def _clean(value: Any, field: str) -> str:
    """A name after trimming, or bad_name: 1-60 characters, no " - " or " > " (they separate labels)."""
    what = "Myanmar name" if field == "name_my" else "name"
    if not isinstance(value, str):
        raise CategoryEditError("bad_name", f"The {what} must be text.")
    v = value.strip()
    if not 1 <= len(v) <= MAX_NAME:
        raise CategoryEditError("bad_name", f"The {what} must be 1 to {MAX_NAME} characters.")
    if " - " in v or " > " in v:
        raise CategoryEditError("bad_name", f'The {what} can\'t contain " - " or " > ".')
    return v


def _clean_my(value: Any) -> Optional[str]:
    """A Myanmar name: empty or null clears it (None), otherwise the name rules' format."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _clean(value, "name_my")


def _check_unique(index: CategoryIndex, type_: str, field: str, value: Optional[str], parent_id: Optional[str],
                  self_id: Optional[str], visible_only: bool = False) -> None:
    """name_taken if `value` (a name or Myanmar name of a category at `parent_id`'s level) clashes, case-insensitively:
    a main with another main, a sub with any other sub of the type, or a name at the other level, except a sub sharing
    its own main's name. Every category of the type counts (transfer and hidden ones too), or only the visible ones
    (own flag) for an unhide."""
    if not value:
        return
    want = value.strip().lower()
    is_main = parent_id is None
    for c in index.all_of(type_):
        if c.id == self_id or (visible_only and c.hidden):
            continue
        other = getattr(c, field)
        if not other or other.strip().lower() != want:
            continue
        other_is_main = c.parent_id is None
        if other_is_main != is_main:
            if is_main and c.parent_id is not None and c.parent_id == self_id:
                continue  # one of this main's own subs
            if not is_main and c.id == parent_id:
                continue  # this sub's own main
        what = "Myanmar name" if field == "name_my" else "name"
        level = "main category" if other_is_main else "sub-category"
        raise CategoryEditError("name_taken", f'Another {level} already has the {what} "{other}".')


async def _locked_index() -> CategoryIndex:
    await execute(select(func.pg_advisory_xact_lock(_EDITOR_LOCK)))
    return await load_index()


def _editable(index: CategoryIndex, category_id: Optional[str]) -> Category:
    """The category, or not_found (unknown, or a built-in transfer category, which the editor never sees)."""
    c = index.get(category_id)
    if c is None or index.is_transfer(c.id):
        raise _not_found()
    return c


def _main_parent(index: CategoryIndex, type_: str, parent_id: str) -> Category:
    p = _editable(index, parent_id)
    if p.parent_id is not None or p.type != type_:
        raise _bad_parent()
    return p


async def create_category(type_: str, parent_id: Optional[str], name: Any, name_my: Any = None,
                          icon: Any = None) -> Tuple[CategoryIndex, Category]:
    """Add a main (parent_id None) or a sub at the end of its siblings. Returns the index after the write and the new
    category. Editor-added categories have no key."""
    async with transaction():
        index = await _locked_index()
        if parent_id is not None:
            _main_parent(index, type_, parent_id)
            if icon is not None:
                raise CategoryEditError("bad_icon", "Only main categories have an icon.")
            siblings = index.subs_of(parent_id, include_hidden=True)
        else:
            icon = DEFAULT_ICON if icon is None else icon
            if icon not in ICON_KEYS:
                raise CategoryEditError("bad_icon", "Pick one of the category icons.")
            siblings = [c for c in index.all_of(type_) if c.parent_id is None]  # the transfer main too
        name, name_my = _clean(name, "name"), _clean_my(name_my)
        _check_unique(index, type_, "name", name, parent_id, None)
        _check_unique(index, type_, "name_my", name_my, parent_id, None)
        new_id = str(uuid.uuid4())
        await execute(insert(categories).values(
            id=new_id, type=type_, parent_id=parent_id, name=name, name_my=name_my,
            position=max((c.position for c in siblings), default=-1) + 1, hidden=False, icon=icon, key=None))
        after = await load_index()
    return after, after.get(new_id)


async def update_category(category_id: str, changes: Dict[str, Any]) -> Tuple[Category, CategoryIndex, Category]:
    """Change a category's name, Myanmar name, icon or hidden flag (only the keys in `changes`; hidden None is ignored,
    name_my None or empty clears it). Returns (before, the index after the write, after); nothing is written when
    nothing changes. A protected category can't be hidden; an unhide is refused when its name clashes with a visible
    category."""
    async with transaction():
        index = await _locked_index()
        c = _editable(index, category_id)
        values: Dict[str, Any] = {}
        if "name" in changes:
            name = _clean(changes["name"], "name")
            if name != c.name:
                _check_unique(index, c.type, "name", name, c.parent_id, c.id)
                values["name"] = name
        if "name_my" in changes:
            name_my = _clean_my(changes["name_my"])
            if name_my != c.name_my:
                _check_unique(index, c.type, "name_my", name_my, c.parent_id, c.id)
                values["name_my"] = name_my
        if "icon" in changes:
            icon = changes["icon"]
            if c.parent_id is not None:
                raise CategoryEditError("bad_icon", "Only main categories have an icon.")
            if icon not in ICON_KEYS:
                raise CategoryEditError("bad_icon", "Pick one of the category icons.")
            if icon != c.icon:
                values["icon"] = icon
        hidden = changes.get("hidden")
        if hidden is True and is_protected(c):
            raise CategoryEditError("protected", "This category is built in and can't be hidden.")
        if hidden is not None and hidden != c.hidden:
            if not hidden:
                _check_unique(index, c.type, "name", values.get("name", c.name), c.parent_id, c.id, visible_only=True)
                _check_unique(index, c.type, "name_my", values.get("name_my", c.name_my), c.parent_id, c.id,
                              visible_only=True)
            values["hidden"] = hidden
        if not values:
            return c, index, c
        await execute(update(categories).where(categories.c.id == c.id).values(**values))
        after = await load_index()
    return c, after, after.get(c.id)


async def reorder_categories(type_: str, parent_id: Optional[str], ids: List[str]) -> Tuple[CategoryIndex, List[Category]]:
    """Put the siblings (the type's mains, or one main's subs; hidden ones included, never the transfer ones) in the
    order of `ids`, which must list each of them exactly once (bad_order). Returns the index after the write and the
    siblings in their old order (nothing is written when the order is unchanged)."""
    async with transaction():
        index = await _locked_index()
        if parent_id is None:
            siblings = index.tree(type_, include_hidden=True)
        else:
            _main_parent(index, type_, parent_id)
            siblings = index.subs_of(parent_id, include_hidden=True)
        if len(ids) != len(set(ids)) or set(ids) != {s.id for s in siblings}:
            raise CategoryEditError("bad_order", "The order must list every category at this level exactly once.")
        if [s.id for s in siblings] == ids:
            return index, siblings  # already in this order: nothing to write
        for position, cid in enumerate(ids):
            await execute(update(categories).where(categories.c.id == cid).values(position=position))
        after = await load_index()
    return after, siblings
