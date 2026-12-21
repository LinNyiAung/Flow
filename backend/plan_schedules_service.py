"""Scheduled plan changes (spec section 7, R20-R27; rulings 35-37): create, cancel, End now, and the minute job that
starts and ends them.

A start or an end writes the stored Plans values through settings_changes_service.save_plans, the same path as a
person's save: one top-level transaction takes the plans lock, claims the schedule row by a conditional status update,
reads the stored values, writes the new ones with the change row (schedule_start / schedule_end, the creator's id and
email, ruling 37) and the schedule's own columns; the process cache is refreshed only after the commit. A claim that
misses (another run, a Cancel or an End now came first) changes nothing, so the job, Run now and End now never apply a
schedule twice. A start or an end the price rules refuse changes no plan value: the row becomes `failed` with the
reason.
"""
import logging
from datetime import UTC, date, datetime
from typing import Any, Dict, List, Mapping, Optional

from fastapi import HTTPException, status

import plan_schedules as rules
import settings_changes_service
import settings_history as hist
from admin_utils import email_for, log_admin_action
from plans import store
from sql import plan_schedules as schedules_db
from sql import settings_changes as changes_db
from sql.db import transaction

logger = logging.getLogger(__name__)

MAX_ERROR = 500


class _Missed(Exception):
    """The row's claim missed inside the save: nothing is written."""


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def _refuse(code: int, key: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": key, "message": message, **extra})


def _price_guard(admin: Mapping, with_price: bool, verb: str) -> None:
    """R25 / ruling 36: a schedule with a price is created, cancelled and ended by a super admin only."""
    if with_price and admin.get("role") != "super_admin":
        raise _refuse(status.HTTP_403_FORBIDDEN, "price_needs_super_admin",
                      f"Only a super admin can {verb} a price change.")


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")


def _clip(text: str, n: int = MAX_ERROR) -> str:
    return text if len(text) <= n else text[:n - 3] + "..."


def _creator(row: Mapping) -> Dict[str, Any]:
    """The admin a schedule's start and end are written as (ruling 37)."""
    return {"_id": row.get("created_by_id"), "email": row["created_by_email"]}


def _log_text(row: Mapping, extra: str = "") -> str:
    return _clip(f"{row['name']}: {rules.items_text(row['items'])}" + (f". {extra}" if extra else ""), 2000)


async def _log(admin: Mapping, action: str, row: Mapping, extra: str = "") -> None:
    """The Activity log line. Never raises: it runs after a change was committed, so a logging failure must not make
    the run count it as failed or End now answer an error for a change that was applied."""
    try:
        await log_admin_action(admin_id=admin.get("_id"), admin_email=admin["email"], action=action,
                               details=_log_text(row, extra))
    except Exception:  # noqa: BLE001
        logger.exception("Plan schedule %s: could not write the %s log line", row.get("id"), action)


def item_out(row: Mapping, role: Optional[str]) -> dict:
    """A schedule as GET /plans/schedules shows it; emails through email_for (masked for a moderator)."""
    return {
        "id": row["id"], "name": row["name"], "items": row["items"], "before": row.get("before"),
        "starts_at": _iso(row["starts_at"]), "ends_at": _iso(row.get("ends_at")),
        "last_day": _iso(rules.last_day_of(row.get("ends_at"))), "has_price": row["has_price"],
        "status": row["status"], "error": row.get("error"),
        "created_by_email": email_for(role, row["created_by_email"]), "created_by_name": row.get("created_by_name"),
        "created_at": _iso(row.get("created_at")), "cancelled_at": _iso(row.get("cancelled_at")),
        "cancelled_by_email": email_for(role, row.get("cancelled_by_email")),
        "started_at": _iso(row.get("started_at")), "finished_at": _iso(row.get("finished_at")),
        "start_change_id": row.get("start_change_id"), "end_change_id": row.get("end_change_id"),
    }


async def list_items(role: Optional[str], now: Optional[datetime] = None) -> dict:
    return {"items": [item_out(r, role) for r in await schedules_db.list_recent(now or datetime.now(UTC))]}


# ---- create, cancel, End now ----

async def create(name: str, starts_at: datetime, last_day: Optional[date], after_fn, admin: Mapping,
                 now: Optional[datetime] = None, *, check_base: bool = False,
                 base_change_id: Optional[str] = None) -> dict:
    """A new `scheduled` schedule of the fields the edited form changes (`after_fn(stored snapshot) -> the whole
    snapshot`, ruling 35). 422 for the dates (R21), not_schedulable (a contact, R27), no_changes, or a result the
    store refuses against the values stored now; 409 changed_since when `check_base` and the newest Plans change isn't
    `base_change_id` (the page's form is older than a save: its differences would not be the admin's edits, R17);
    409 schedule_overlap {with: name} (R23); 403 price_needs_super_admin (ruling 36). Logged plan_schedule_created."""
    now = now or datetime.now(UTC)
    try:
        starts_at, ends_at = rules.window(starts_at, last_day, now)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    async with transaction():
        await changes_db.lock("plans")  # one at a time with saves and other creates: the overlap check holds
        if check_base:
            await settings_changes_service.refuse_if_stale("plans", base_change_id)
        stored = await store.stored_snapshot()
        try:
            after = after_fn(stored)
            items = rules.items_from(hist.flatten_plans(stored), hist.flatten_plans(after))
        except ValueError as e:
            code = str(e)
            if code == "not_schedulable":
                raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, code,
                              "Only a plan's limits, AI cost cap, prices and family limits can be scheduled. "
                              "Save contact changes directly.")
            if code == "no_changes":
                raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, code,
                              "Nothing differs from the values saved now, so there is nothing to schedule.")
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=code)
        for other in await schedules_db.active():
            if rules.overlaps(items, starts_at, ends_at, other["items"], other["starts_at"], other["ends_at"]):
                raise _refuse(status.HTTP_409_CONFLICT, "schedule_overlap",
                              f"“{other['name']}” changes the same setting at the same time. Pick other dates or "
                              f"cancel it first.", **{"with": other["name"]})
        with_price = rules.has_price(items)
        _price_guard(admin, with_price, "schedule")
        try:
            store.prepare(hist.unflatten_plans(stored, {it["key"]: it["value"] for it in items}))
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
        row = await schedules_db.insert(name, items, starts_at, ends_at, with_price, admin.get("_id"), admin["email"])
    await _log(admin, "plan_schedule_created", row, _when_text(row))
    return row


def _when_text(row: Mapping) -> str:
    start = row["starts_at"].astimezone(rules.YANGON)
    text = f"from {start:%d %b %Y %H:%M} Yangon"
    last = rules.last_day_of(row.get("ends_at"))
    return text + (f" to {last:%d %b %Y}" if last else ", no end")


async def cancel(schedule_id: str, admin: Mapping, now: Optional[datetime] = None) -> dict:
    """A `scheduled` schedule -> `cancelled` (nothing changes). 404; 409 not_scheduled; 403 for a price change from
    an admin. Logged plan_schedule_cancelled."""
    now = now or datetime.now(UTC)
    row = await schedules_db.get(schedule_id)
    if row is None:
        raise _not_found()
    _price_guard(admin, row["has_price"], "cancel")
    done = await schedules_db.claim(schedule_id, "scheduled", "cancelled", cancelled_at=now,
                                    cancelled_by_email=admin["email"])
    if done is None:
        raise _refuse(status.HTTP_409_CONFLICT, "not_scheduled",
                      "This schedule has already started or finished, so it can't be cancelled.")
    await _log(admin, "plan_schedule_cancelled", row)
    return await schedules_db.get(schedule_id)


async def end_now(schedule_id: str, admin: Mapping, now: Optional[datetime] = None) -> dict:
    """A `running` schedule: the end step at once (written and logged as the admin who pressed it, ruling R-b). 404;
    409 not_running; 403 for a price change from an admin; 422 with the reason when putting back only some fields
    would break the price rules (nothing is put back and it stays running, R-a)."""
    now = now or datetime.now(UTC)
    row = await schedules_db.get(schedule_id)
    if row is None:
        raise _not_found()
    _price_guard(admin, row["has_price"], "end")
    outcome = await end(row, now, by=admin) if row["status"] == "running" else None
    if outcome is None:
        raise _refuse(status.HTTP_409_CONFLICT, "not_running", "This schedule isn't running, so it can't be ended.")
    if outcome == "failed":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=(await schedules_db.get(schedule_id) or {}).get("error") or "It couldn't end")
    return await schedules_db.get(schedule_id)


# ---- the start and the end ----

async def _fail(row: Mapping, from_status: str, error: str, now: datetime, by: Mapping) -> Optional[str]:
    """Mark a row `failed` with the reason (nothing was changed) and log plan_schedule_failed -> "failed", or None when
    another run moved it first."""
    error = _clip(error)
    if await schedules_db.claim(row["id"], from_status, "failed", error=error, finished_at=now) is None:
        return None
    await _log(by, "plan_schedule_failed", row, error)
    return "failed"


async def start(row: Mapping, now: Optional[datetime] = None) -> Optional[str]:
    """Apply a due `scheduled` row: "started" (running, or done when it has no end), "failed" (the price rules refuse
    the values against what is stored now: nothing changes), or None when its claim missed."""
    now = now or datetime.now(UTC)
    to = "running" if row.get("ends_at") is not None else "done"
    values = {it["key"]: it["value"] for it in row["items"]}
    taken: Dict[str, Any] = {}

    async def target(stored: dict) -> dict:
        extra = {"finished_at": now} if to == "done" else {}
        if await schedules_db.claim(row["id"], "scheduled", to, started_at=now, error=None, **extra) is None:
            raise _Missed()
        flat = hist.flatten_plans(stored)
        taken["before"] = {k: flat.get(k) for k in values}  # R22: the values in force just before the start
        return hist.unflatten_plans(stored, values)

    async def written(change: Optional[dict]) -> None:
        await schedules_db.set_values(row["id"], before=taken["before"],
                                      start_change_id=change["id"] if change else None)

    creator = _creator(row)
    try:
        await settings_changes_service.save_plans(target, creator, kind="schedule_start", schedule_id=row["id"],
                                                  summary_suffix=" (by schedule)", written=written)
    except _Missed:
        return None
    except HTTPException as e:
        if e.status_code != status.HTTP_422_UNPROCESSABLE_ENTITY:
            raise
        return await _fail(row, "scheduled", f"Didn't start: {e.detail}", now, creator)
    await _log(creator, "plan_schedule_started", row)
    return "started"


async def end(row: Mapping, now: Optional[datetime] = None, by: Optional[Mapping] = None) -> Optional[str]:
    """End a `running` row: put back each field still at its scheduled value; a field changed by hand keeps its value
    and is named in the end's change row (R22). "ended", "failed" (putting back only some fields breaks the price
    rules: nothing is put back and the row stays running with the reason, R-a), or None when its claim missed.
    Written and logged as `by` (default: the creator)."""
    now = now or datetime.now(UTC)
    by = by or _creator(row)
    before = row.get("before") or {}
    kept_note: Dict[str, str] = {}

    async def target(stored: dict) -> dict:
        if await schedules_db.claim(row["id"], "running", "ended", finished_at=now, error=None) is None:
            raise _Missed()
        flat = hist.flatten_plans(stored)
        put_back, kept = rules.end_plan(row["items"], before, flat)
        kept_note["text"] = rules.kept_text(kept, flat)
        return hist.unflatten_plans(stored, put_back)

    async def written(change: Optional[dict]) -> None:
        await schedules_db.set_values(row["id"], end_change_id=change["id"] if change else None)

    def suffix() -> str:
        return " (by schedule)" + (f". {kept_note['text']}" if kept_note.get("text") else "")

    try:
        await settings_changes_service.save_plans(target, by, kind="schedule_end", schedule_id=row["id"],
                                                  summary_suffix=suffix, written=written)
    except _Missed:
        return None
    except HTTPException as e:
        if e.status_code != status.HTTP_422_UNPROCESSABLE_ENTITY:
            raise
        return await _end_failed(row, f"Didn't end by itself: {e.detail}. Change the prices by hand.", by)
    await _log(by, "plan_schedule_ended", row, kept_note.get("text", ""))
    return "ended"


async def _end_failed(row: Mapping, error: str, by: Mapping) -> Optional[str]:
    """R-a: an end the price rules refuse puts nothing back and leaves the row `running` with the reason in `error`, so
    every run tries it again (each a problem run, so the job's alert fires) and the offer price is never left live
    without a trace. Logged plan_schedule_failed when the reason is new. "failed", or None when another run or an End
    now moved the row first."""
    error = _clip(error)
    if await schedules_db.claim(row["id"], "running", "running", error=error) is None:
        return None
    if row.get("error") != error:
        await _log(by, "plan_schedule_failed", row, error)
    return "failed"


async def _wait(row: Mapping, blockers: List[str]) -> None:
    """A due start that waits for a schedule that couldn't end: say so in its `error` (the row stays `scheduled`, by a
    conditional scheduled -> scheduled claim) and log it only when the reason changes. start() clears it; a start that
    then becomes `missed` keeps it as its reason. Never raises: the next run tries again."""
    names = " and ".join(f"'{n}'" for n in blockers)
    reason = _clip(f"Waiting for {names} to finish putting its old values back" if len(blockers) == 1
                   else f"Waiting for {names} to finish putting their old values back")
    if row.get("error") == reason:
        return
    try:
        if await schedules_db.claim(row["id"], "scheduled", "scheduled", error=reason) is not None:
            logger.warning("Plan schedule %s waits: %s", row["id"], reason)
    except Exception:  # noqa: BLE001
        logger.exception("Plan schedule %s: could not record why it waits", row["id"])


async def run_due(now: Optional[datetime] = None) -> dict:
    """Every minute: the missed rows first (their end passed before they started: nothing changes), then the due ends,
    then the due starts -- ends before starts, so a schedule that starts when another on the same field ends captures
    the value from before the first one, not its offer value; each row on its own -> {started, ended, missed, failed}.
    A start waits while a schedule past its end that couldn't end (R-a) still holds one of its fields. A row that breaks
    for another reason (the database) is counted failed for this run and left as it was, for the next run."""
    now = now or datetime.now(UTC)
    result = {"started": 0, "ended": 0, "missed": 0, "failed": 0}
    try:
        missed = await schedules_db.missed(now)
    except Exception:  # noqa: BLE001 - a database outage must not kill the scheduler; the next run tries again
        logger.exception("Plan schedules: could not read the missed schedules")
        missed = []
        result["failed"] += 1
    for row in missed:
        try:
            # A start that was waiting (S1) keeps its reason: that is why it never started, not a server outage.
            reason = row.get("error") or "The server wasn't running between its start and its end, so nothing changed"
            kept = {"error": row["error"]} if row.get("error") else {}
            if await schedules_db.claim(row["id"], "scheduled", "missed", finished_at=now, **kept) is not None:
                result["missed"] += 1
                await _log(_creator(row), "plan_schedule_missed", row, reason)
        except Exception:  # noqa: BLE001
            logger.exception("Plan schedule %s: could not mark it missed", row["id"])
            result["failed"] += 1
    for reader, step, done_key in ((schedules_db.due_ends, end, "ended"),
                                   (schedules_db.due_starts, start, "started")):
        try:
            rows: List[dict] = await reader(now)
            held: Dict[str, str] = {}
            if step is start:  # the fields of schedules still running past their end (their end failed) -> its name
                held = {it["key"]: r["name"] for r in await schedules_db.due_ends(now) for it in r["items"]}
        except Exception:  # noqa: BLE001
            logger.exception("Plan schedules: could not read the due rows")
            result["failed"] += 1
            continue
        for row in rows:
            blockers = sorted({held[it["key"]] for it in row["items"] if it["key"] in held})
            if blockers:
                await _wait(row, blockers)
                continue
            try:
                outcome = await step(row, now)
            except Exception:  # noqa: BLE001
                logger.exception("Plan schedule %s: the %s step broke", row["id"], done_key)
                result["failed"] += 1
                continue
            if outcome == "failed":
                result["failed"] += 1
            elif outcome is not None:
                result[done_key] += 1
    return result
