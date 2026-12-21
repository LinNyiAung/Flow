"""The hold after an admin's delete (docs/superpowers/specs/2026-12-19-admin-step2-round-b-design.md, "Recently
deleted"): a super admin's delete hides the account for HOLD_DAYS (users.deleted_at / deleted_by / deleted_reason) and
keeps everything of it; it can be restored, or removed for good (now, or by the purge after HOLD_DAYS).

This module is the only caller that opts in to seeing held accounts (users_db.get_user(..., include_deleted=True));
every other lookup hides them (sql.users.not_deleted). Hold, restore and remove each take the person's row lock
(users_db.lock_user) inside one transaction() and re-read the row under it, so two of them at once, or one racing a
plan change, see each other's result. A person deleting their own account in the app is not held: that stays
immediate and permanent (auth_routes.delete_account).

Errors are HTTPException with {"detail": {"code", "message"}}: 404 not_found, 409 already_deleted or not_deleted.
"""
import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from admin_utils import log_admin_action
from families import service as families_service
from sql import users as users_db
from sql.db import transaction
from tz_utils import DEFAULT_APP_TIMEZONE

logger = logging.getLogger(__name__)

HOLD_DAYS = 30


def yangon_day(when: datetime) -> str:
    """The Yangon calendar day (YYYY-MM-DD) of an instant: the day the panel shows and the Activity log names. The
    instants themselves (deleted_at, removal_at, removed_on) stay UTC."""
    return when.astimezone(ZoneInfo(DEFAULT_APP_TIMEZONE)).date().isoformat()


def removal_at(deleted_at: datetime) -> datetime:
    """When a held account is removed for good (the purge runs hourly, so within the hour after)."""
    return deleted_at + timedelta(days=HOLD_DAYS)


def days_left(deleted_at: datetime, now: datetime) -> int:
    """Whole days until removal, rounded up (held a moment ago: HOLD_DAYS), never below 0."""
    return max(0, math.ceil((removal_at(deleted_at) - now).total_seconds() / 86400))


def _error(code: int, name: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": name, "message": message})


def _not_found() -> HTTPException:
    return _error(status.HTTP_404_NOT_FOUND, "not_found", "Person not found.")


def _not_deleted() -> HTTPException:
    return _error(status.HTTP_409_CONFLICT, "not_deleted", "This person is not in Recently deleted.")


async def held_person(user_id: str) -> Dict[str, Any]:
    """The held person's document (with deleted_at, deleted_by, deleted_reason). 404 not_found when there is no such
    row, 409 not_deleted when it is not held. A read without the lock: the writers below re-check under it."""
    user = await users_db.get_user(user_id, include_deleted=True)
    if user is None:
        raise _not_found()
    if user.get("deleted_at") is None:
        raise _not_deleted()
    return user


async def held_people(limit: int = 500) -> List[Dict[str, Any]]:
    """Every held account, newest deletion first (users_db.held_list)."""
    return await users_db.held_list(limit)


async def hold_account(admin: dict, user_id: str, reason: Optional[str], now: Optional[datetime] = None) -> datetime:
    """Hold the account for HOLD_DAYS: under the row lock, re-read; 404 not_found when it is gone, 409
    already_deleted when it is held already; set the three columns, end every session and forget the devices
    (users_db.sign_out_everywhere), all in one transaction. Returns the removal time. Nothing else is touched: books,
    entries, plan periods, notes, tags and family membership all stay."""
    now = now or datetime.now(UTC)
    async with transaction():
        if not await users_db.lock_user(user_id):
            raise _not_found()
        user = await users_db.get_user(user_id, include_deleted=True)
        if user is None:
            raise _not_found()
        if user.get("deleted_at") is not None or not await users_db.hold(user_id, admin["_id"], reason, now):
            raise _error(status.HTTP_409_CONFLICT, "already_deleted", "This person is already deleted.")
        await users_db.sign_out_everywhere(user_id)
    return removal_at(now)


async def restore(user_id: str) -> Dict[str, Any]:
    """End the hold: under the row lock, re-read; 404 not_found, 409 not_deleted; clear the three columns. Returns the
    person's document as it was while held (deleted_at included). Their sessions stay ended: they sign in again."""
    async with transaction():
        if not await users_db.lock_user(user_id):
            raise _not_found()
        user = await users_db.get_user(user_id, include_deleted=True)
        if user is None:
            raise _not_found()
        if user.get("deleted_at") is None or not await users_db.release(user_id):
            raise _not_deleted()
    return user


async def remove_for_good(user_id: str, *, due_before: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Remove a held account for good: under the row lock, re-read; do nothing (None) when the row is gone, is not
    held, or was held after `due_before` (the purge's re-check). Else, in the same transaction, the family steps
    (families_service.before_account_delete: former member, handover, or the family deleted with nobody left) and the
    delete (every table cascades), then the new owner is told after the commit. Returns {id, email, deleted_at} of
    the removed person. Not logged here: the caller logs (a super admin's remove, or the purge as "system")."""
    async with transaction():
        if not await users_db.lock_user(user_id):
            return None
        user = await users_db.get_user(user_id, include_deleted=True)
        deleted_at = user.get("deleted_at") if user else None
        if deleted_at is None or (due_before is not None and deleted_at > due_before):
            return None
        handover = await families_service.before_account_delete(user_id)
        if await users_db.delete_user(user_id) == 0:
            raise RuntimeError(f"held account {user_id} could not be deleted")
    await families_service.announce_new_owner(handover)
    return {"id": user_id, "email": user["email"], "deleted_at": deleted_at}


async def purge_due(now: Optional[datetime] = None) -> int:
    """The hourly job: remove for good every account held HOLD_DAYS or more. Each account is its own transaction
    (remove_for_good locks the row and re-checks it is still held and due, so a restore, a "Remove now" or a person's
    own delete racing it wins cleanly: the row is skipped). Each removal is logged with admin_id NULL and admin_email
    "system". An error on one account is logged and the next continues. Returns how many were removed."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=HOLD_DAYS)
    removed = 0
    for user_id in await users_db.due_for_removal(cutoff):
        try:
            gone = await remove_for_good(user_id, due_before=cutoff)
            if gone is None:
                continue
            removed += 1
            await log_admin_action(admin_id=None, admin_email="system", action="user_removed_for_good",
                                   target_user_id=user_id, target_user_email=gone["email"],
                                   details="30 days after it was deleted")
        except Exception:  # noqa: BLE001 - one account must not stop the others
            logger.exception("Could not remove held account %s", user_id)
    return removed
