"""The in-flight sign-in secrets: verification codes and links, password-reset codes, reset tokens and lockouts (people and admins).

Only hashes are stored, never a token or code. Using one is a single-use DELETE ... RETURNING plus the account update,
in one transaction(): a second request with the same secret waits on the row lock, finds nothing, and changes nothing.
"""
import logging
from datetime import UTC, datetime
from typing import Any, Dict, Literal, Optional
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import func

from sql.db import execute, fetch_one, transaction, write_returning
from sql.docs import row_to_doc
from sql.notifications import FOREIGN_KEY_VIOLATION
from sql.tables import admins, email_verifications, password_resets, users

logger = logging.getLogger(__name__)


async def store_verification_code(user_id: str, code_hash: str, expires_at: datetime,
                                  new_window_at: Optional[datetime]) -> bool:
    """Make the person's verification code (a new one replaces the old; a link that is out stays). The attempt window,
    the lockout, the answer and the IntegrityError are those of store_code."""
    stmt = pg_insert(email_verifications).values(
        user_id=user_id, code_hash=code_hash, code_expires_at=expires_at, attempts=0, attempts_since=new_window_at)
    set_: Dict[str, Any] = {"code_hash": stmt.excluded.code_hash, "code_expires_at": stmt.excluded.code_expires_at}
    if new_window_at is not None:
        set_.update(attempts=0, attempts_since=new_window_at, locked_until=None)
    stmt = stmt.on_conflict_do_update(
        index_elements=[email_verifications.c.user_id], set_=set_,
        where=email_verifications.c.locked_until.is_(None) | (email_verifications.c.locked_until <= func.now()))
    return await write_returning(stmt.returning(email_verifications.c.user_id)) is not None


async def consume_verification_attempt(user_id: str, now: datetime, max_attempts: int) -> Optional[Dict[str, Any]]:
    """Count one try of the verification code (see consume_attempt)."""
    return await write_returning(
        update(email_verifications).where(
            email_verifications.c.user_id == user_id,
            email_verifications.c.code_hash.is_not(None),
            email_verifications.c.code_expires_at > now,
            email_verifications.c.attempts < max_attempts,
            email_verifications.c.locked_until.is_(None) | (email_verifications.c.locked_until <= now),
        )
        .values(attempts=email_verifications.c.attempts + 1)
        .returning(*email_verifications.c))


async def lock_verification(user_id: str, until: datetime) -> None:
    """Start the lockout: no code works until `until`, and the code that was out is gone."""
    await execute(update(email_verifications).where(email_verifications.c.user_id == user_id)
                  .values(locked_until=until, code_hash=None, code_expires_at=None))


async def get_verification(user_id: str) -> Optional[Dict[str, Any]]:
    """The person's verification row, or None."""
    return await fetch_one(select(email_verifications).where(email_verifications.c.user_id == user_id))


async def use_verification(user_id: str, now: datetime, *, code_hash: Optional[str] = None,
                           token_hash: Optional[str] = None) -> bool:
    """Single use: delete the code or link if it is still this one, and only then verify the person. True when it
    verified."""
    if (code_hash is None) == (token_hash is None):
        raise ValueError("a code or a link")
    held = (email_verifications.c.code_hash == code_hash if code_hash is not None
            else email_verifications.c.token_hash == token_hash)
    async with transaction():
        gone = await write_returning(
            delete(email_verifications)
            .where(email_verifications.c.user_id == user_id, held)
            .returning(email_verifications.c.user_id))
        if gone is None:
            return False
        await execute(update(users).where(users.c.id == user_id).values(is_verified=True, verified_at=now))
        return True


# ------------------------------------------------------------------ password resets (people and admins)
Who = Literal["user", "admin"]


def _owner(who: Who):
    """The column naming whose row it is: password_resets.user_id for a person, .admin_id for an admin."""
    return password_resets.c.user_id if who == "user" else password_resets.c.admin_id


async def get_reset(who: Who, owner_id: str) -> Optional[Dict[str, Any]]:
    """The owner's password_resets row (otp_hash, otp_expires_at, attempts, attempts_since, locked_until, token_hash,
    token_expires_at, ...), or None."""
    return await fetch_one(select(password_resets).where(_owner(who) == owner_id))


def ignore_vanished_owner(e: IntegrityError, owner_id: str) -> None:
    """For the request paths that store a code or token for an owner read a moment ago: swallow the error when the
    owner was deleted meanwhile (foreign key violation: nothing to store, the answer stays as it was), logging only
    the owner id; re-raise anything else."""
    if getattr(e.orig, "sqlstate", None) != FOREIGN_KEY_VIOLATION:
        raise e
    logger.warning("Code for %s not stored: the owner no longer exists", owner_id)


async def store_code(who: Who, owner_id: str, otp_hash: str, otp_expires_at: datetime,
                     new_window_at: Optional[datetime]) -> bool:
    """Make the owner's reset code (a new one replaces the old). With new_window_at the attempt window starts afresh
    (attempts 0, since new_window_at, no lockout); without it the count, window and lockout stay. Never touches the
    reset token. A row whose lockout is still running is left untouched (a lockout that landed after the caller read
    the row must not be cleared): returns False then, True when a code was written. Raises IntegrityError when the
    owner no longer exists (the callers on a request path pass it to ignore_vanished_owner)."""
    owner = _owner(who)
    stmt = pg_insert(password_resets).values(
        id=str(uuid4()), **{owner.key: owner_id}, otp_hash=otp_hash, otp_expires_at=otp_expires_at, attempts=0,
        attempts_since=new_window_at)
    set_: Dict[str, Any] = {"otp_hash": stmt.excluded.otp_hash, "otp_expires_at": stmt.excluded.otp_expires_at}
    if new_window_at is not None:
        set_.update(attempts=0, attempts_since=new_window_at, locked_until=None)
    stmt = stmt.on_conflict_do_update(
        index_elements=[owner], set_=set_,
        where=password_resets.c.locked_until.is_(None) | (password_resets.c.locked_until <= func.now()))
    return await write_returning(stmt.returning(password_resets.c.id)) is not None


async def consume_attempt(who: Who, owner_id: str, now: datetime, max_attempts: int) -> Optional[Dict[str, Any]]:
    """Count one code attempt in a single UPDATE, only while an unexpired code exists, attempts remain and no lockout
    runs. Returns the updated row, or None when no attempt was allowed."""
    stmt = (
        update(password_resets).where(
            _owner(who) == owner_id,
            password_resets.c.otp_hash.is_not(None),
            password_resets.c.otp_expires_at > now,
            password_resets.c.attempts < max_attempts,
            (password_resets.c.locked_until.is_(None)) | (password_resets.c.locked_until <= now),
        )
        .values(attempts=password_resets.c.attempts + 1)
        .returning(*password_resets.c)
    )
    return await write_returning(stmt)


async def lock_resets(who: Who, owner_id: str, until: datetime) -> None:
    """Start the lockout: no code works until `until`, and the code that was out is gone."""
    await execute(update(password_resets).where(_owner(who) == owner_id)
                  .values(locked_until=until, otp_hash=None, otp_expires_at=None))


async def unlock_resets(user_id: str, now: datetime) -> bool:
    """Admin unlock: end a running lockout and clear the attempt count and window. True when a lockout was running."""
    return await write_returning(
        update(password_resets)
        .where(password_resets.c.user_id == user_id, password_resets.c.locked_until > now)
        .values(locked_until=None, attempts=0, attempts_since=None)
        .returning(password_resets.c.id)) is not None


async def store_reset_token(user_id: str, token_hash: str, expires_at: datetime) -> None:
    """The person's code was right: keep the reset token, drop the code, the attempt count and window, the lockout.
    Raises IntegrityError when the person no longer exists."""
    stmt = pg_insert(password_resets).values(
        id=str(uuid4()), user_id=user_id, token_hash=token_hash, token_expires_at=expires_at, attempts=0)
    await execute(stmt.on_conflict_do_update(
        index_elements=[password_resets.c.user_id],
        set_={"token_hash": stmt.excluded.token_hash, "token_expires_at": stmt.excluded.token_expires_at,
              "otp_hash": None, "otp_expires_at": None, "attempts": 0, "attempts_since": None,
              "locked_until": None}))


async def set_password_with_token(user_id: str, token_hash: str, password_hash: str, changed_at: datetime) -> bool:
    """Single use: delete the reset row if it still holds this token, and only then set the password (bumping
    password_version, which signs every device out). Completing a reset proves the person reads the inbox, so an
    unverified account is verified too (verified_at is kept when already verified), and its verification code is
    dropped. True when the password was set."""
    async with transaction():
        gone = await write_returning(
            delete(password_resets)
            .where(password_resets.c.user_id == user_id, password_resets.c.token_hash == token_hash)
            .returning(password_resets.c.id))
        if gone is None:
            return False
        await execute(update(users).where(users.c.id == user_id).values(
            password=password_hash, password_changed_at=changed_at, password_version=users.c.password_version + 1,
            is_verified=True, verified_at=func.coalesce(users.c.verified_at, changed_at)))
        await execute(delete(email_verifications).where(email_verifications.c.user_id == user_id))
        return True


async def set_admin_password_with_code(admin_id: str, otp_hash: str, password_hash: str) -> Optional[Dict[str, Any]]:
    """Single use: delete the admin's reset row if it still holds this code, and only then set the password
    (bumping password_version). Returns the updated admin, or None. Keep in step with admins.change_password: both
    set password, password_changed_at and password_version + 1."""
    async with transaction():
        gone = await write_returning(
            delete(password_resets)
            .where(password_resets.c.admin_id == admin_id, password_resets.c.otp_hash == otp_hash)
            .returning(password_resets.c.id))
        if gone is None:
            return None
        return row_to_doc(await write_returning(
            update(admins).where(admins.c.id == admin_id)
            .values(password=password_hash, password_changed_at=datetime.now(UTC),
                    password_version=admins.c.password_version + 1)
            .returning(*admins.c)))


async def forget_codes(user_id: str) -> None:
    """For a change of the address, in one transaction with it: drop the person's pending reset code and token with
    their attempt count and window, and the verification code and link. A running lockout stays."""
    await execute(update(password_resets).where(password_resets.c.user_id == user_id).values(
        otp_hash=None, otp_expires_at=None, token_hash=None, token_expires_at=None, attempts=0, attempts_since=None))
    await execute(update(email_verifications).where(email_verifications.c.user_id == user_id).values(
        code_hash=None, code_expires_at=None, token_hash=None, expires_at=None))
