"""An admin's forgotten-password reset: an e-mailed 6-digit code, the way the people's reset works (auth_routes).

The code is valid 10 minutes and stored hashed. 5 wrong codes lock resets for that admin for 30 minutes. A code is
sent at most once a minute and 5 times an hour per address (in memory, its own counters, separate from the people's).
Used by the public "Forgot password?" routes and the super admin's "Send reset code". Nothing here returns or logs a
code or a password; the code leaves only in the e-mail.
"""
import secrets
from datetime import UTC, datetime, timedelta
from typing import Optional

from fastapi import BackgroundTasks
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from admin_utils import get_password_hash
from auth_routes import (
    OTP_LOCKOUT, OTP_MAX_ATTEMPTS, OTP_TTL, RECENT_WINDOW_S, ResetCodeResult, _SlidingWindowRateLimiter, _hash_otp,
    _normalize_email, _safe_equals,
)
from email_service import send_admin_reset_email
from sql import admins as admins_db
from sql import auth_codes as auth_codes_db
from utils import ensure_utc_datetime

# 1 per minute, 5 per hour per e-mail address (the people's rule, its own counters)
_request_limiter = _SlidingWindowRateLimiter([(1, 60), (5, 3600)])

# What the super admin's button shows when no code was sent (the same words as the people's).
NOT_SENT = {
    "recent": "A code was sent less than a minute ago.",
    "hourly_limit": "Too many codes this hour.",
    "locked": "Too many wrong codes; the account is locked for now.",
}


def use_up_request_budget(email: str) -> None:
    """An unknown address takes from the same budget, so the answer never tells it apart from an admin's."""
    _request_limiter.allow(_normalize_email(email))


async def issue_admin_reset_code(admin: dict, background_tasks: BackgroundTasks) -> ResetCodeResult:
    """Store a fresh code for `admin` and schedule its e-mail, unless the admin is locked out after wrong codes or
    had a code too recently. Requesting again does NOT reset the failed-attempt count inside the 30-minute window."""
    now = datetime.now(UTC)
    row = await auth_codes_db.get_reset("admin", admin["_id"])
    locked_until = ensure_utc_datetime(row.get("locked_until")) if row else None
    if locked_until is not None and locked_until > now:
        return ResetCodeResult(False, "locked", locked_until)

    wait, full = _request_limiter.check_detail(_normalize_email(admin["email"]))
    if wait is not None:
        # the hour rule wins when both are full: its (longer) wait is what retry_at shows
        reason = "hourly_limit" if any(w > RECENT_WINDOW_S for w in full) else "recent"
        return ResetCodeResult(False, reason, now + timedelta(seconds=wait))

    code = str(secrets.randbelow(900000) + 100000)
    window_start = ensure_utc_datetime(row.get("attempts_since")) if row else None
    fresh = locked_until is not None or window_start is None or now - window_start > OTP_LOCKOUT
    try:
        written = await auth_codes_db.store_code("admin", admin["_id"], _hash_otp(admin["_id"], code), now + OTP_TTL,
                                                 now if fresh else None)
    except IntegrityError as e:
        auth_codes_db.ignore_vanished_owner(e, admin["_id"])  # the admin was deleted meanwhile: nothing to store;
        written = True                                        # the e-mail and the answer stay as they were
    if not written:  # a lockout landed since the read above: it stands, no code, no e-mail
        row = await auth_codes_db.get_reset("admin", admin["_id"])
        return ResetCodeResult(False, "locked", ensure_utc_datetime(row.get("locked_until")) if row else None)

    background_tasks.add_task(send_admin_reset_email, admin["email"], code)
    return ResetCodeResult(True, "sent", None)


async def reset_admin_password(email: str, code: str, new_password: str) -> Optional[dict]:
    """Set `new_password` when `code` is the admin's current, unexpired code; returns the updated admin, or None for
    a wrong, expired or locked code (or an unknown address). The caller has already checked the password rules.
    Every try is counted in one UPDATE and the 5th wrong one locks; a correct code then DELETEs the reset row (only
    while it still holds the code that matched) and sets the password in the same transaction, so it works once."""
    admin = await admins_db.get_admin_by_email(_normalize_email(email))
    if not admin:
        return None
    now = datetime.now(UTC)
    counted = await auth_codes_db.consume_attempt("admin", admin["_id"], now, OTP_MAX_ATTEMPTS)
    if not counted:
        return None

    stored = counted["otp_hash"]
    if not _safe_equals(stored, _hash_otp(admin["_id"], (code or "").strip())):
        if counted["attempts"] >= OTP_MAX_ATTEMPTS:
            await auth_codes_db.lock_resets("admin", admin["_id"], now + OTP_LOCKOUT)
        return None

    password_hash = await run_in_threadpool(get_password_hash, new_password)
    return await auth_codes_db.set_admin_password_with_code(admin["_id"], stored, password_hash)
