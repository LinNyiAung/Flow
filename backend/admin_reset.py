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
from starlette.concurrency import run_in_threadpool

from admin_utils import get_password_hash
from auth_routes import (
    OTP_LOCKOUT, OTP_MAX_ATTEMPTS, OTP_TTL, RECENT_WINDOW_S, ResetCodeResult, _SlidingWindowRateLimiter, _hash_otp,
    _normalize_email, _safe_equals,
)
from email_service import send_admin_reset_email
from sql import admins as admins_db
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
    locked_until = ensure_utc_datetime(admin.get("password_reset_locked_until"))
    if locked_until is not None and locked_until > now:
        return ResetCodeResult(False, "locked", locked_until)

    wait, full = _request_limiter.check_detail(_normalize_email(admin["email"]))
    if wait is not None:
        # the hour rule wins when both are full: its (longer) wait is what retry_at shows
        reason = "hourly_limit" if any(w > RECENT_WINDOW_S for w in full) else "recent"
        return ResetCodeResult(False, reason, now + timedelta(seconds=wait))

    code = str(secrets.randbelow(900000) + 100000)
    fields = {
        "password_reset_otp": _hash_otp(admin["_id"], code),
        "password_reset_otp_expiry": now + OTP_TTL,
    }
    window_start = ensure_utc_datetime(admin.get("password_reset_attempts_since"))
    if locked_until is not None or window_start is None or now - window_start > OTP_LOCKOUT:
        fields["password_reset_attempts"] = 0
        fields["password_reset_attempts_since"] = now
        fields["password_reset_locked_until"] = None
    await admins_db.set_reset_code(admin["_id"], **fields)

    background_tasks.add_task(send_admin_reset_email, admin["email"], code)
    return ResetCodeResult(True, "sent", None)


async def reset_admin_password(email: str, code: str, new_password: str) -> Optional[dict]:
    """Set `new_password` when `code` is the admin's current, unexpired code; returns the updated admin, or None for
    a wrong, expired or locked code (or an unknown address). The caller has already checked the password rules.
    Every try is counted in one UPDATE and the 5th wrong one locks; the final UPDATE only succeeds while the stored
    code is still the one that matched, so a correct code works once."""
    admin = await admins_db.get_admin_by_email(_normalize_email(email))
    if not admin:
        return None
    now = datetime.now(UTC)
    counted = await admins_db.consume_reset_attempt(admin["_id"], now, OTP_MAX_ATTEMPTS)
    if not counted:
        return None

    stored = counted.get("password_reset_otp")
    if not _safe_equals(stored, _hash_otp(counted["_id"], (code or "").strip())):
        if (counted.get("password_reset_attempts") or 0) >= OTP_MAX_ATTEMPTS:
            await admins_db.set_reset_code(
                counted["_id"], password_reset_locked_until=now + OTP_LOCKOUT,
                password_reset_otp=None, password_reset_otp_expiry=None)
        return None

    password_hash = await run_in_threadpool(get_password_hash, new_password)
    return await admins_db.reset_password_with_code(counted["_id"], stored, password_hash)
