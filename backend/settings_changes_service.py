"""Every save of Plans, App control and announcements, its change row, Undo and the change lists (spec section 6,
R15-R19; rulings 26-34).

Each save or undo runs in ONE transaction: the area's advisory lock, the current values read from the database (never
the 60-second cache), the checks, the new values and the change row. The process cache is refreshed only after the
commit, so it never shows a value a rolled-back transaction didn't keep. A save that changes nothing writes no row.
The functions raise HTTPException (404, 409, 422) with the spec's codes; the routes write the Activity log of a save,
undo() writes its own.
"""
import copy
import inspect
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, List, Literal, Mapping, Optional, Sequence, Tuple, Union
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

import app_control
import settings_history as hist
from admin_utils import WRITE_ROLES, email_for, log_admin_action
from plans import store
from sql import app_control as app_control_db
from sql import settings_changes as changes_db
from sql.db import transaction

_YANGON = ZoneInfo("Asia/Yangon")
AREA_LABELS = {"plans": "Plans", "app_control": "App control", "announcements": "the announcements"}
UNDONE_ACTIONS = {"plans": "plans_change_undone", "app_control": "app_control_change_undone",
                  "announcements": "announcement_change_undone"}
# A schedule_start change can't be undone from the list while its schedule is still on (409 use_end_now).
SCHEDULE_ON = ("scheduled", "running")


# ---- the two settings documents, behind one shape ----

@dataclass(frozen=True)
class _Doc:
    read: Callable        # async () -> the stored document
    prepare: Callable     # document -> prepared values (ValueError)
    view: Callable        # prepared -> document
    write: Callable       # async (prepared) -> None, inside the transaction
    cache: Callable       # (prepared) -> None, after the commit
    flatten: Callable
    unflatten: Callable
    summary: Callable


def _doc(area: str) -> _Doc:
    if area == "plans":
        return _Doc(store.stored_snapshot, store.prepare, store.snapshot_of, store.write_prepared, store.cache_prepared,
                    hist.flatten_plans, hist.unflatten_plans, hist.plans_summary)
    return _Doc(app_control.stored_document, app_control.prepare, lambda p: copy.deepcopy(dict(p)),
                app_control.write_prepared, app_control.cache_prepared, hist.flatten_app_control,
                hist.unflatten_app_control, hist.app_control_summary)


# ---- answers ----

def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _unprocessable(e: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


def _change_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Change not found")


def _who(row: Mapping) -> str:
    return row.get("admin_name") or row.get("admin_email") or "someone"


def _yangon_hm(at: datetime) -> str:
    t = at.astimezone(_YANGON)
    return f"{t.hour}:{t.minute:02d}"


def _stale(area: str, head: Mapping) -> HTTPException:
    """R17: a save from a page opened before the area's newest change is refused (409 changed_since)."""
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
        "code": "changed_since",
        "message": f"Someone saved {AREA_LABELS[area]} since you opened it ({_who(head)}, "
                   f"{_yangon_hm(head['created_at'])}). Reload to see it, then make your change again."})


def _admin_label(name: Optional[str], email: Optional[str], role: Optional[str]) -> Optional[str]:
    """An admin's name, else their email as `role` may see it (masked for a moderator)."""
    return name or email_for(role, email)


def has_price(items: Sequence[Mapping]) -> bool:
    """Whether a change touches a plan price (undoing it needs a super admin, like scheduling one: ruling 36)."""
    return any(it["key"].endswith((".price_monthly_mmk", ".price_yearly_mmk")) for it in items or ())


def _may_undo(role: Optional[str], items: Sequence[Mapping]) -> bool:
    return role == "super_admin" if has_price(items) else role in WRITE_ROLES


async def _refuse_if_changed(change: Mapping, current: Mapping[str, Any], role: Optional[str]) -> None:
    """R16: undo only while every field still holds what the change set; else 409 with the fields (ruling 32)."""
    keys = hist.still_holds(change["items"], current)
    if not keys:
        return
    later = await changes_db.later_touching(change["area"], change["created_at"], keys)
    fields = [{"key": k, "now": current.get(k),
               "changed_by": (_admin_label(later[k]["changed_by_name"], later[k]["changed_by_email"], role)
                              if k in later else None),
               "changed_at": _iso(later.get(k, {}).get("changed_at"))} for k in keys]
    what = "its setting was" if len(keys) == 1 else f"{len(keys)} of its settings were"
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
        "code": "changed_since",
        "message": f"This change can't be undone: {what} changed again since. Change it by hand.",
        "fields": fields})


def _nothing_to_undo() -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
        "code": "nothing_to_undo", "message": "This change has nothing left to undo."})


def change_item(row: Mapping, role: Optional[str], can_undo: bool) -> dict:
    """A change as the lists show it. For a moderator every email goes through email_for: tester emails (R19), the
    admin's email and an email shown in place of a gone admin's name (Global Constraints)."""
    undone = row.get("undone_by")
    return {"id": row["id"], "area": row["area"], "kind": row["kind"], "items": hist.mask_items(row["items"], role),
            "summary": row["summary"], "admin_name": row.get("admin_name"),
            "admin_email": email_for(role, row["admin_email"]),
            "created_at": _iso(row["created_at"]), "undoes_id": row.get("undoes_id"),
            "undone_by": ({"id": undone["id"], "admin_name": _admin_label(undone["admin_name"], undone["admin_email"], role),
                           "created_at": _iso(undone["created_at"])} if undone else None),
            "can_undo": can_undo}


async def refuse_if_stale(area: str, base_change_id: Optional[str]) -> None:
    """R17 for a write that isn't a save of the area itself (a plan schedule built from the Plans page): inside the
    area's transaction, after its lock, 409 changed_since (the PUT's shape) when the area's newest change isn't
    `base_change_id` (None: the page saw no change yet). The caller skips it when the base was left out."""
    head = await changes_db.head(area)
    if head is not None and head["id"] != base_change_id:
        raise _stale(area, head)


async def head_id(area: str) -> Optional[str]:
    """The id of the area's newest change (the page's base_change_id), or None."""
    head = await changes_db.head(area)
    return head["id"] if head else None


# ---- Plans and App control ----

async def _write_doc(area: str, before: Mapping, target: Mapping, admin: Mapping, kind: str,
                     undoes_id: Optional[str] = None, schedule_id: Optional[str] = None,
                     summary_suffix: Union[str, Callable[[], str]] = ""):
    """Inside the area's transaction: validate `target`, and when it differs from `before` store it and add the change
    row -> (prepared, the document after, the change row or None). `summary_suffix` may be a function, read after the
    target was built."""
    d = _doc(area)
    try:
        prepared = d.prepare(target)
    except ValueError as e:
        raise _unprocessable(e)
    after = d.view(prepared)
    items = hist.diff(d.flatten(before), d.flatten(after))
    row = None
    if items:
        await d.write(prepared)
        suffix = summary_suffix() if callable(summary_suffix) else summary_suffix
        row = await changes_db.insert(area, kind, items, d.summary(before, after) + suffix, admin.get("_id"),
                                      admin["email"], undoes_id=undoes_id, schedule_id=schedule_id)
    return prepared, after, row


async def _save_doc(area: str, after_fn: Callable[[dict], Any], admin: Mapping, *, base_change_id, check_base,
                    kind, undoes_id=None, schedule_id=None, summary_suffix="",
                    written: Optional[Callable[[Optional[dict]], Awaitable[None]]] = None,
                    ) -> Tuple[dict, Optional[dict], Optional[str]]:
    if check_base is None:
        check_base = base_change_id is not None
    d = _doc(area)
    async with transaction():
        await changes_db.lock(area)
        # The head under which the values are read (and written): the answer pairs them, so a page that saves with it
        # as its base can never pass the check with values older than a change made after this one.
        head = await changes_db.head(area)
        if check_base and head is not None and head["id"] != base_change_id:
            raise _stale(area, head)
        before = await d.read()
        try:
            target = after_fn(copy.deepcopy(before))
            if inspect.isawaitable(target):
                target = await target
        except ValueError as e:
            raise _unprocessable(e)
        prepared, after, row = await _write_doc(area, before, target, admin, kind, undoes_id, schedule_id,
                                                summary_suffix)
        if written is not None:
            await written(row)
    d.cache(prepared)  # committed (or unchanged): the cache now holds what the database holds
    return after, row, (row["id"] if row is not None else head["id"] if head is not None else None)


async def save_plans(body_after_fn: Callable[[dict], Any], admin: Mapping, *, base_change_id: Optional[str] = None,
                     check_base: Optional[bool] = None, kind: str = "edit", undoes_id: Optional[str] = None,
                     schedule_id: Optional[str] = None, summary_suffix: Union[str, Callable[[], str]] = "",
                     written: Optional[Callable[[Optional[dict]], Awaitable[None]]] = None,
                     ) -> Tuple[dict, Optional[dict], Optional[str]]:
    """Save Plans: `body_after_fn(stored snapshot) -> the whole snapshot to store` -> (the snapshot now, the change row
    or None when nothing changed, head_change_id: the area's newest change when those values were read or written,
    taken under the lock). check_base (default: when base_change_id is given) refuses with 409 changed_since
    when the area's newest change isn't base_change_id; an explicit null base with check_base=True means "the page saw
    no change yet". 422 with the validation message.

    For the plan schedules (plan_schedules_service): `body_after_fn` may be async (it claims the schedule row inside
    this transaction, under the lock; an exception it raises rolls everything back), `summary_suffix` may be a function
    read after it ran, and `written(change row or None)` runs inside the transaction after the write. Call it outside
    any open transaction(): inside one it is only a savepoint, and the cache would show values before their commit."""
    return await _save_doc("plans", body_after_fn, admin, base_change_id=base_change_id, check_base=check_base,
                           kind=kind, undoes_id=undoes_id, schedule_id=schedule_id, summary_suffix=summary_suffix,
                           written=written)


async def save_app_control(doc: Mapping, admin: Mapping, *, base_change_id: Optional[str] = None,
                           check_base: Optional[bool] = None, kind: str = "edit",
                           undoes_id: Optional[str] = None) -> Tuple[dict, Optional[dict], Optional[str]]:
    """Save the App control document (switches, maintenance) -> (the document now, the change row or None,
    head_change_id as save_plans). The base check uses App control's own changes only (ruling 29)."""
    return await _save_doc("app_control", lambda _stored: doc, admin, base_change_id=base_change_id,
                           check_base=check_base, kind=kind, undoes_id=undoes_id)


# ---- announcements ----

async def _write_announcement(op: str, announcement_id: Optional[str], current: Optional[Mapping],
                              fields: Optional[Mapping], admin: Mapping, kind: str, undoes_id: Optional[str],
                              created_by: Optional[str] = None) -> Tuple[Optional[dict], Optional[dict]]:
    """Inside the announcements transaction: create / restore (insert with its id) / update / delete, and the change
    row -> (the announcement now or None, the change row or None when an update changed nothing)."""
    before = hist.announcement_value(current)
    if op == "create":
        row = await app_control_db.create_announcement({**fields, "created_by": admin["email"]})
    elif op == "restore":
        row = await app_control_db.insert_announcement_with_id(announcement_id, {**fields, "created_by": created_by})
    elif op == "update":
        if hist.announcement_value({**current, **fields}) == before:
            return dict(current), None
        row = await app_control_db.update_announcement(announcement_id, fields)
    else:
        await app_control_db.delete_announcement(announcement_id)
        row = None
    after = hist.announcement_value(row)
    the_id = (row or current)["id"]
    summary = hist.announcement_summary(row) if row is not None else the_id
    change = await changes_db.insert("announcements", kind,
                                     [{"key": hist.announcement_key(the_id), "before": before, "after": after}],
                                     summary, admin.get("_id"), admin["email"], undoes_id=undoes_id)
    return row, change


async def save_announcement(op: Literal["create", "update", "delete"], announcement_id: Optional[str],
                            fields: Optional[Mapping], admin: Mapping, *, kind: str = "edit",
                            undoes_id: Optional[str] = None) -> Tuple[Optional[dict], Optional[dict]]:
    """Create, update or delete an announcement with its change row (area announcements, one item
    "announcement:<id>") -> (the announcement row now, None after a delete; the change row or None when an update
    changed nothing). 404 when it's gone; 422 with the validation message."""
    clean = None
    if op != "delete":
        try:
            clean = app_control.validate_announcement(fields)
        except ValueError as e:
            raise _unprocessable(e)
    async with transaction():
        await changes_db.lock("announcements")
        current = None
        if op != "create":
            current = await app_control_db.get_announcement(announcement_id, lock=True)
            if current is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
        return await _write_announcement(op, announcement_id, current, clean, admin, kind, undoes_id)


async def _undo_announcement(change: Mapping, admin: Mapping) -> dict:
    items = change["items"] or []
    the_id = hist.announcement_id_of(items[0]["key"]) if len(items) == 1 else None
    if not the_id:
        raise _unprocessable(ValueError("This change is not about one announcement"))
    item = items[0]
    current = await app_control_db.get_announcement(the_id, lock=True)
    await _refuse_if_changed(change, {item["key"]: hist.announcement_value(current)}, admin.get("role"))
    before = item["before"]
    fields = None
    if before is None:
        op = "delete"
    else:
        try:
            fields = app_control.validate_announcement(before)
        except ValueError as e:
            raise _unprocessable(e)
        op = "restore" if current is None else "update"
    _, row = await _write_announcement(op, the_id, current, fields, admin, "undo", change["id"],
                                       created_by=before.get("created_by") if before else None)
    if row is None:
        raise _nothing_to_undo()
    return row


# ---- undo ----

async def undo(change_id: str, admin: Mapping, *, areas: Sequence[str] = changes_db.AREAS) -> dict:
    """Put a change's earlier values back as a new change (kind undo, undoes_id) -> that row as the lists show it.
    404 when it's gone or of another area; 409 already_undone when a later undo points at it; 409 use_end_now for the start of a schedule that is still on; 422 when a
    key or the restored values no longer pass validation; 409 changed_since (with the fields) unless every field still
    holds the value the change set; 403 price_needs_super_admin when the change touches a price and the caller is not a
    super admin (as for schedules, ruling 36). Logged plans_change_undone / app_control_change_undone /
    announcement_change_undone with the new row's summary."""
    change = await changes_db.get(change_id)
    if change is None or change["area"] not in areas:
        raise _change_not_found()
    if not _may_undo(admin.get("role"), change["items"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={
            "code": "price_needs_super_admin", "message": "Only a super admin can undo a price change."})
    area = change["area"]
    d, prepared = None, None
    async with transaction():
        await changes_db.lock(area)
        if await changes_db.is_undone(change["id"]):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "already_undone", "message": "This change was already undone."})
        if change["kind"] == "schedule_start" and change.get("schedule_id") \
                and await changes_db.schedule_status(change["schedule_id"]) in SCHEDULE_ON:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": "use_end_now",
                "message": "This change is running as a schedule. Use End now on it."})
        if area == "announcements":
            row = await _undo_announcement(change, admin)
        else:
            d = _doc(area)
            current = await d.read()
            try:
                target = d.unflatten(current, {it["key"]: it["before"] for it in change["items"]})
            except ValueError as e:
                raise _unprocessable(e)
            await _refuse_if_changed(change, d.flatten(current), admin.get("role"))
            prepared, _after, row = await _write_doc(area, current, target, admin, "undo", undoes_id=change["id"])
            if row is None:
                raise _nothing_to_undo()
    if d is not None:
        d.cache(prepared)
    await log_admin_action(admin_id=admin.get("_id"), admin_email=admin["email"], action=UNDONE_ACTIONS[area],
                           details=row["summary"])
    return change_item(row, admin.get("role"), can_undo=True)


# ---- the lists ----

async def change_list(areas: Sequence[str], role: Optional[str], skip: int, limit: int) -> dict:
    """{items (newest first, change_item with can_undo), total, head_change_id, history_start}. head_change_id is
    Plans' newest change for the Plans list and App control's own for the App control list (ruling 29)."""
    rows, total = await changes_db.list_changes(areas, skip, limit)
    head = await changes_db.head("plans" if "plans" in areas else "app_control")
    start = await changes_db.history_start(areas)
    current: Dict[str, Any] = {}
    page_areas = {r["area"] for r in rows}
    for area in ("plans", "app_control"):
        if area in page_areas:
            d = _doc(area)
            current.update(d.flatten(await d.read()))
    running = set()
    for r in rows:
        for it in r["items"] if r["area"] == "announcements" else ():
            the_id = hist.announcement_id_of(it["key"])
            if the_id and it["key"] not in current:
                current[it["key"]] = hist.announcement_value(await app_control_db.get_announcement(the_id))
        if r["kind"] == "schedule_start" and r.get("schedule_id") \
                and await changes_db.schedule_status(r["schedule_id"]) in SCHEDULE_ON:
            running.add(r["id"])
    items: List[dict] = [change_item(r, role, can_undo=_may_undo(role, r["items"]) and r["id"] not in running
                                     and not hist.still_holds(r["items"], current)) for r in rows]
    return {"items": items, "total": total, "head_change_id": head["id"] if head else None,
            "history_start": _iso(start)}
