import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from typing import Dict, Literal, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status, Depends
from fastapi.concurrency import run_in_threadpool
import currency_list
from sqlalchemy.exc import IntegrityError

from email_service import send_otp_email, send_verification_email
import verify_page
from utils import (
    create_access_token,
    ensure_utc_datetime,
    get_current_user,
    get_password_hash,
    password_changed_now,
    verify_password,
)
from models import (
    CurrencyUpdate,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LanguageUpdate,
    PasswordChange,
    ProfileUpdate,
    ResendVerificationRequest,
    VerifyEmailCodeRequest,
    ResetPasswordRequest,
    SubscriptionType,
    UserCreate,
    UserLogin,
    UserResponse,
    Token,
    VerifyOTPRequest,
)
from config import settings
import account_guard
import app_control
import tunables
from plans.access import effective_plan, is_trial, user_language
from plans.catalog import PAID_PLANS
from sql import auth_codes as auth_codes_db
from sql import books as books_db
from sql import devices as devices_db
from sql import plan_periods as periods_db
from sql import users as users_db
from sql.db import transaction
from families import service as families_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


# ==================== CONSTANTS ====================

VERIFICATION_CODE_TTL = timedelta(minutes=30)
CODE_NEARLY_OVER = timedelta(minutes=5)  # too little left to count as a code that still works
OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
OTP_LOCKOUT = timedelta(minutes=30)
RESET_TOKEN_TTL = timedelta(minutes=10)

GENERIC_OTP_ERROR = "Invalid or expired OTP. Please request a new one."
GENERIC_RESET_ERROR = "Invalid or expired reset session. Please start over."
GENERIC_VERIFY_ERROR = "Invalid or expired verification link. Please request a new one."
# What the code check answers: {"code", "message"}. The app shows its own text for each code.
VERIFY_CODE_ERRORS = {
    "wrong_code": (status.HTTP_400_BAD_REQUEST, "That code is not right."),
    "code_expired": (status.HTTP_400_BAD_REQUEST, "That code no longer works. Please ask for a new one."),
    "code_locked": (status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong codes. Please try again in 30 minutes."),
}
VERIFIED_MESSAGE = "Email verified successfully! Your account is now active."
ALREADY_VERIFIED_MESSAGE = "Email is already verified. You can log in."


# ==================== HELPERS ====================

class _SlidingWindowRateLimiter:
    """
    Tiny in-memory per-key rate limiter (single uvicorn worker assumed).
    rules: list of (max_hits, window_seconds).
    """

    def __init__(self, rules: list[tuple[int, int]]):
        self._rules = rules
        self._max_window = max(w for _, w in rules)
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def check(self, key: str, now: Optional[float] = None) -> Optional[float]:
        """None when allowed (the hit is recorded); else the seconds until every full rule has freed up (no hit)."""
        return self.check_detail(key, now)[0]

    def check_detail(self, key: str, now: Optional[float] = None) -> tuple[Optional[float], list[int]]:
        """Like check, plus the windows of the rules that are full (empty when allowed)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > 10_000:
                self._purge(now)
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._max_window:
                hits.popleft()
            wait, full = 0.0, []
            for max_hits, window in self._rules:
                inside = [t for t in hits if now - t < window]
                if len(inside) >= max_hits:
                    full.append(window)
                    wait = max(wait, inside[len(inside) - max_hits] + window - now)
            if full:
                return max(wait, 0.0), full
            hits.append(now)
            return None, []

    def allow(self, key: str) -> bool:
        return self.check(key) is None

    def forget(self, key: str) -> None:
        """Drop everything remembered about the key (its next hit is allowed)."""
        with self._lock:
            self._hits.pop(key, None)

    def _purge(self, now: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or now - v[-1] >= self._max_window]
        for k in stale:
            del self._hits[k]


# 1 per minute, 5 per hour per e-mail address
_otp_request_limiter = _SlidingWindowRateLimiter([(1, 60), (5, 3600)])
_verification_email_limiter = _SlidingWindowRateLimiter([(1, 60), (5, 3600)])


def _normalize_email(email: Optional[str]) -> str:
    return (email or "").strip().lower()


def forget_reset_requests(email: str) -> None:
    """Forget the reset-code requests counted for this address (the admin unlock: a new code may go out at once)."""
    _otp_request_limiter.forget(_normalize_email(email))


async def find_user_by_email(email: Optional[str]) -> Optional[dict]:
    """
    Find a user by e-mail, case-insensitively. New accounts are stored lowercase, so
    the exact match hits first; legacy mixed-case accounts fall back to an anchored,
    escaped case-insensitive regex.
    """
    return await users_db.get_user_by_email(email)


def build_user_response(user: dict) -> UserResponse:
    """Single place that turns a users-collection document into a UserResponse."""
    return UserResponse(
        id=user["_id"],
        name=user["name"],
        email=user["email"],
        created_at=user["created_at"],
        subscription_type=SubscriptionType(user.get("subscription_type") or "free"),
        subscription_expires_at=ensure_utc_datetime(user.get("subscription_expires_at")),
        default_currency=user.get("default_currency") or currency_list.SIGNUP_CURRENCY,
        is_verified=bool(user.get("is_verified", False)),
        has_claimed_free_trial=bool(user.get("has_claimed_free_trial", False)),
        language=user.get("language"),
        welcome_done=user.get("welcome_done_at") is not None,
    )


def _issue_token(user: dict) -> str:
    return create_access_token(
        data={"sub": user["email"], "uid": user["_id"], "pwv": int(user.get("password_version", 0) or 0)},
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def _hash_otp(user_id: str, otp: str) -> str:
    key = (settings.SECRET_KEY or "").encode()
    return hmac.new(key, f"{user_id}:{otp}".encode(), hashlib.sha256).hexdigest()


def _hash_verification_code(user: dict, code: str) -> str:
    """Bound to the address it was sent to: after a change of the address it proves nothing."""
    return _hash_otp(f"{user['_id']}:verify:{_normalize_email(user['email'])}", code)


def _new_code() -> str:
    return str(secrets.randbelow(900000) + 100000)


def _hash_token(token: str) -> str:
    """sha256 (lowercase hex) of a link or reset token: what the database keeps instead of the token."""
    return hashlib.sha256(token.encode()).hexdigest()


def _safe_equals(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


# ==================== AUTHENTICATION ====================

@router.post("/register", response_model=Token)
async def register(user_data: UserCreate, background_tasks: BackgroundTasks):
    """
    Register new user. The returned token is NOT usable for authenticated endpoints
    until the e-mail address is verified (they return 403 "Email not verified").
    """
    if app_control.is_paused("signups"):  # first, before anything is looked up or written; no language yet: both
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"code": "feature_paused", "feature": "signups",
                                                        "message": app_control.both_languages("signups")})
    email = _normalize_email(user_data.email)
    if await find_user_by_email(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    hashed_password = await run_in_threadpool(get_password_hash, user_data.password)

    now = datetime.now(UTC)
    user_id = str(uuid.uuid4())
    code = _new_code()

    new_user = {
        "_id": user_id,
        "name": user_data.name,
        "email": email,
        "password": hashed_password,
        "default_currency": currency_list.SIGNUP_CURRENCY,
        "language": "en",
        "created_at": now,
        "is_verified": False,
    }

    try:
        async with transaction():  # the person, their personal book and their code, or none
            await users_db.insert_user(new_user)
            await books_db.create_personal_book(user_id)
            await auth_codes_db.store_verification_code(
                user_id, _hash_verification_code(new_user, code), now + VERIFICATION_CODE_TTL, now)
    except IntegrityError:
        # Lost a race with a concurrent registration of the same address (unique
        # case-insensitive index email_unique_ci).
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    # The registration e-mail does NOT count against the resend limiter, so the user can
    # press "Resend" right away (explicit resends stay limited to 1/min and 5/hour).
    background_tasks.add_task(send_verification_email, email, code)

    return Token(
        access_token=_issue_token(new_user),
        token_type="bearer",
        user=build_user_response(new_user),
    )


@router.get("/verify-email")
async def verify_email(email: str, token: str, request: Request = None, response: Response = None):
    """Verify user's email address using the token from the e-mail link. Emails now hold a code instead (see
    verify_email_code): this answers the links that were sent before, which end 48 hours after they were sent.

    A browser (verify_page.wants_html) gets a styled page (verify_page) with the same status code: 200 verified or
    already verified, 400 for a link that cannot be used (also for a blank email or token, and, through
    verify_email_validation_answer, for a link missing one). Every other caller, and an in-process call with only
    (email, token), gets the JSON answer / HTTPException exactly as before. Over HTTP both carry Vary: Accept."""
    if not verify_page.wants_html(request):
        if response is not None:
            response.headers.update(verify_page.VARY)
        try:
            return await _verify_email(email, token)
        except HTTPException as e:
            if request is not None:
                e.headers = {**(e.headers or {}), **verify_page.VARY}
            raise
    if not email.strip() or not token.strip():
        return verify_page.page_response("invalid")
    try:
        result = await _verify_email(email, token)
    except HTTPException as e:
        if e.status_code == status.HTTP_400_BAD_REQUEST:
            return verify_page.page_response("invalid")
        raise
    return verify_page.page_response("already" if result["message"] == ALREADY_VERIFIED_MESSAGE else "verified")


def verify_email_validation_answer(request: Request) -> Tuple[Optional[Response], Dict[str, str]]:
    """For main.py's RequestValidationError handler. A request to verify_email that failed validation (its link was
    cut off: email or token missing) -> (the "invalid" page, {}) for a browser; for any other caller (None, the extra
    headers for FastAPI's usual 422: Vary: Accept), so its body stays exactly as before. Any other route: (None, {})."""
    if request.scope.get("endpoint") is not verify_email:
        return None, {}
    if verify_page.wants_html(request):
        return verify_page.page_response("invalid"), {}
    return None, dict(verify_page.VARY)


async def _verify_email(email: str, token: str) -> dict:
    """The verification itself: {"message": ...} on success, HTTPException 400 GENERIC_VERIFY_ERROR otherwise."""
    user = await find_user_by_email(email)

    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_VERIFY_ERROR)

    if user.get("is_verified") is True:
        return {"message": ALREADY_VERIFIED_MESSAGE}

    token_hash = _hash_token(token)
    row = await auth_codes_db.get_verification(user["_id"])
    if row is None or not _safe_equals(row["token_hash"], token_hash):
        # The same link clicked twice at once: the other request may have verified the person since the first read.
        again = await users_db.get_user(user["_id"])
        if again and again.get("is_verified") is True:
            return {"message": ALREADY_VERIFIED_MESSAGE}
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_VERIFY_ERROR)

    if datetime.now(UTC) > ensure_utc_datetime(row["expires_at"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_VERIFY_ERROR)

    if not await auth_codes_db.use_verification(user["_id"], datetime.now(UTC), token_hash=token_hash):
        # The person was verified between the check and the use: nothing was verified by this request.
        again = await users_db.get_user(user["_id"])
        if again and again.get("is_verified") is True:
            return {"message": ALREADY_VERIFIED_MESSAGE}
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_VERIFY_ERROR)

    return {"message": VERIFIED_MESSAGE}


def _verify_code_error(code: str) -> HTTPException:
    status_code, message = VERIFY_CODE_ERRORS[code]
    return HTTPException(status_code, {"code": code, "message": message})


@router.post("/verify-email-code", response_model=Token)
async def verify_email_code(request: VerifyEmailCodeRequest):
    """
    Verify the address with the code from the e-mail, and sign in. The password is asked for as well, so nobody but
    the person can try codes or use up their tries. After 5 wrong codes there is a lockout of 30 minutes (also
    across new codes). Someone verified already is simply signed in: their first answer may have been lost.
    """
    user = await _user_with_password(request.email, request.password)
    if user.get("is_verified") is True:
        return await _signed_in(user)

    now = datetime.now(UTC)
    row = await auth_codes_db.consume_verification_attempt(user["_id"], now, OTP_MAX_ATTEMPTS)
    if row is None:
        row = await auth_codes_db.get_verification(user["_id"])
        locked_until = ensure_utc_datetime(row["locked_until"]) if row else None
        if locked_until is not None and locked_until > now:
            raise _verify_code_error("code_locked")
    elif not _safe_equals(row["code_hash"], _hash_verification_code(user, request.code.strip())):
        if row["attempts"] >= OTP_MAX_ATTEMPTS:
            await auth_codes_db.lock_verification(user["_id"], now + OTP_LOCKOUT)
            raise _verify_code_error("code_locked")
        raise _verify_code_error("wrong_code")
    else:
        await auth_codes_db.use_verification(user["_id"], now, code_hash=row["code_hash"])

    # Also when this request verified nothing: the same code sent twice at once may have.
    again = await users_db.get_user(user["_id"])
    if not again or again.get("is_verified") is not True:
        raise _verify_code_error("code_expired")
    # Verified by a password reset meanwhile: the password checked above may be that of a stranger who signed up with
    # this address.
    if again.get("password_version") != user.get("password_version"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    return await _signed_in(again)


@router.post("/resend-verification")
async def resend_verification_email(request: ResendVerificationRequest, background_tasks: BackgroundTasks):
    """
    E-mail a fresh verification code (30 minutes).
    Always returns 200 with the same message (no account enumeration); silently
    rate-limited to 1/minute and 5/hour per address, and suppressed during a lockout.
    """
    email = _normalize_email(request.email)
    generic = {"message": "If that email is registered and not yet verified, a new code has been sent."}

    now = datetime.now(UTC)
    user = await find_user_by_email(email)
    waiting = user and user.get("is_verified") is not True and not account_guard.is_suspended(user)
    row = await auth_codes_db.get_verification(user["_id"]) if waiting else None
    if row:
        locked_until, code_until = (ensure_utc_datetime(row[k]) for k in ("locked_until", "code_expires_at"))
        if locked_until and locked_until > now:
            return generic  # before the limiter: asking during a lockout must not use up the codes for after it
        if request.only_if_needed and code_until and code_until > now + CODE_NEARLY_OVER:
            return generic

    if not _verification_email_limiter.allow(email) or not waiting:
        return generic

    # The wrong tries are counted across new codes: a fresh window only once the last one has passed.
    since = ensure_utc_datetime(row["attempts_since"]) if row else None
    fresh = since is None or now - since > OTP_LOCKOUT
    code = _new_code()
    try:
        written = await auth_codes_db.store_verification_code(
            user["_id"], _hash_verification_code(user, code), now + VERIFICATION_CODE_TTL, now if fresh else None)
    except IntegrityError as e:
        auth_codes_db.ignore_vanished_owner(e, user["_id"])  # deleted meanwhile: the answer stays the generic one
        written = False
    if written:
        background_tasks.add_task(send_verification_email, user["email"], code)
    return generic


@router.put("/language", response_model=UserResponse)
async def update_language(
    language_data: LanguageUpdate,
    current_user: dict = Depends(get_current_user)
):
    """Update user's preferred language (validated by the model: 'en' or 'my')"""
    updated_user = await users_db.update_user_returning(current_user["_id"], language=language_data.language)
    return build_user_response(updated_user)


async def _user_with_password(email: str, password: str) -> dict:
    """The person with this address and password. 401 for anyone else, 423 while they are suspended."""
    user = await find_user_by_email(email)
    if (
        not user
        or not user.get("password")
        or not await run_in_threadpool(verify_password, password, user["password"])
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    if account_guard.is_suspended(user):
        raise account_guard.suspended_error(user)
    return user


async def _signed_in(user: dict) -> Token:
    try:
        await users_db.update_user(user["_id"], last_sign_in_at=datetime.now(UTC))
    except Exception:  # a bookkeeping field: never block a correct sign-in
        logging.getLogger(__name__).warning("Could not record the sign-in time for %s", user["_id"], exc_info=True)
    return Token(
        access_token=_issue_token(user),
        token_type="bearer",
        user=build_user_response(user),
    )


@router.post("/login", response_model=Token)
async def login(user_credentials: UserLogin):
    """Login user"""
    user = await _user_with_password(user_credentials.email, user_credentials.password)

    if not user.get("is_verified", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before logging in. Check your inbox."
        )

    return await _signed_in(user)


# ── 1. Request OTP ────────────────────────────────────────────────────────────
@router.post("/forgot-password/request-otp")
async def request_password_reset_otp(request: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    """
    Generate a secure 6-digit OTP (10-minute expiry) and e-mail it in the background.
    Always returns 200 with the same message to avoid enumeration. Silently
    rate-limited (1/minute, 5/hour per address) and suppressed while the account is
    locked out or suspended (see issue_reset_code).
    """
    generic = {"message": "If that email is registered, you will receive an OTP shortly."}
    email = _normalize_email(request.email)

    user = await find_user_by_email(email)
    if not user:
        _otp_request_limiter.allow(email)  # unknown addresses use up the same budget: the answer never differs
        return generic
    await issue_reset_code(user, background_tasks)
    return generic


RECENT_WINDOW_S = 60  # the "one code a minute" rule of _otp_request_limiter


@dataclass
class ResetCodeResult:
    sent: bool
    reason: Literal["sent", "recent", "hourly_limit", "locked", "suspended"]
    retry_at: Optional[datetime] = None


async def issue_reset_code(user: dict, background_tasks: BackgroundTasks) -> ResetCodeResult:
    """
    Store a fresh reset code for `user` and schedule its e-mail, unless the person is suspended, locked out after
    wrong codes, or has had a code too recently (1/minute, 5/hour per address). Used by the person's own request
    and by the admin panel; the code leaves only in the e-mail. Re-requesting does NOT reset the failed-attempt
    counter inside the 30-minute window.
    """
    if account_guard.is_suspended(user):
        return ResetCodeResult(False, "suspended", None)  # a suspended person gets no code

    now = datetime.now(UTC)
    row = await auth_codes_db.get_reset("user", user["_id"])
    locked_until = ensure_utc_datetime(row.get("locked_until")) if row else None
    if locked_until is not None and locked_until > now:
        return ResetCodeResult(False, "locked", locked_until)

    wait, full = _otp_request_limiter.check_detail(_normalize_email(user["email"]))
    if wait is not None:
        # the hour rule wins when both are full: its (longer) wait is what retry_at shows
        reason = "hourly_limit" if any(w > RECENT_WINDOW_S for w in full) else "recent"
        return ResetCodeResult(False, reason, now + timedelta(seconds=wait))

    otp = _new_code()

    # Start a fresh attempt window only if the previous one has elapsed (or a lock expired)
    window_start = ensure_utc_datetime(row.get("attempts_since")) if row else None
    fresh = locked_until is not None or window_start is None or now - window_start > OTP_LOCKOUT
    try:
        written = await auth_codes_db.store_code("user", user["_id"], _hash_otp(user["_id"], otp), now + OTP_TTL,
                                                 now if fresh else None)
    except IntegrityError as e:
        auth_codes_db.ignore_vanished_owner(e, user["_id"])  # the person was deleted meanwhile: nothing to store;
        written = True                                       # the e-mail and the answer stay as they were
    if not written:  # a lockout landed since the read above: it stands, no code, no e-mail
        row = await auth_codes_db.get_reset("user", user["_id"])
        return ResetCodeResult(False, "locked", ensure_utc_datetime(row.get("locked_until")) if row else None)

    background_tasks.add_task(send_otp_email, user["email"], otp, user_language(user))
    return ResetCodeResult(True, "sent", None)


# ── 2. Verify OTP ─────────────────────────────────────────────────────────────
@router.post("/forgot-password/verify-otp")
async def verify_password_reset_otp(request: VerifyOTPRequest):
    """
    Check the OTP. Every attempt is counted atomically; after 5 failed attempts the
    account is locked for 30 minutes (also across new OTP requests). All failure
    cases return the same 400 error text.
    Returns a short-lived reset_token for /reset-password.
    """
    user = await find_user_by_email(request.email)
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_OTP_ERROR)

    now = datetime.now(UTC)

    # Atomically consume one attempt, only if an unexpired OTP exists, the attempt
    # budget isn't exhausted and the account isn't locked.
    updated = await auth_codes_db.consume_attempt("user", user["_id"], now, OTP_MAX_ATTEMPTS)

    if not updated:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_OTP_ERROR)

    submitted = (request.otp or "").strip()
    if not _safe_equals(updated["otp_hash"], _hash_otp(user["_id"], submitted)):
        if updated["attempts"] >= OTP_MAX_ATTEMPTS:
            await auth_codes_db.lock_resets("user", user["_id"], now + OTP_LOCKOUT)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_OTP_ERROR)

    # OTP is valid – issue a single-use reset token (10-min window)
    reset_token = secrets.token_urlsafe(32)
    hashed_reset_token = _hash_token(reset_token)

    try:
        await auth_codes_db.store_reset_token(user["_id"], hashed_reset_token, now + RESET_TOKEN_TTL)
    except IntegrityError as e:
        auth_codes_db.ignore_vanished_owner(e, user["_id"])  # the person was deleted meanwhile: the answer stays

    return {"message": "OTP verified successfully.", "reset_token": reset_token}


# ── 3. Reset Password ─────────────────────────────────────────────────────────
@router.post("/forgot-password/reset-password")
async def reset_password(request: ResetPasswordRequest):
    """Accept the reset_token from step 2 and set a new password."""
    user = await find_user_by_email(request.email)
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_RESET_ERROR)

    row = await auth_codes_db.get_reset("user", user["_id"])
    stored_token_hash = row.get("token_hash") if row else None
    token_expiry = ensure_utc_datetime(row.get("token_expires_at")) if row else None

    if not stored_token_hash or not token_expiry or datetime.now(UTC) > token_expiry:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_RESET_ERROR)

    incoming_token_hash = _hash_token(request.reset_token)
    if not _safe_equals(stored_token_hash, incoming_token_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_RESET_ERROR)

    if len(request.new_password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters"
        )

    if request.new_password != request.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match"
        )

    hashed_pw = await run_in_threadpool(get_password_hash, request.new_password)

    # Only consume the token if it is still the one we validated (single use)
    if not await auth_codes_db.set_password_with_token(
            user["_id"], stored_token_hash, hashed_pw, password_changed_now()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=GENERIC_RESET_ERROR)

    # Every device is signed out by the reset (its tokens are revoked), so none of them should be pushed to or reminded.
    await devices_db.remove_all(user["_id"])

    return {"message": "Password reset successfully. You can now log in."}


@router.post("/renew-session")
async def renew_session(current_user: dict = Depends(get_current_user)):
    """Issue a fresh token with the full lifetime. get_current_user has already refused an expired or revoked token;
    the new token carries the account's current password version. The device row is untouched: the app registers its
    device again after renewing."""
    return {"access_token": _issue_token(current_user), "token_type": "bearer"}

@router.get("/me", response_model=UserResponse)
async def get_current_user_info(current_user: dict = Depends(get_current_user)):
    """Get current user info"""
    return build_user_response(current_user)


@router.post("/welcome-done", response_model=UserResponse)
async def mark_welcome_done(current_user: dict = Depends(get_current_user)):
    """The person has seen (or skipped) the app's welcome guide: it isn't shown to them again. Safe to repeat: the first
    time stays."""
    await users_db.update_user(current_user["_id"], users_db.users.c.welcome_done_at.is_(None),
                               welcome_done_at=datetime.now(UTC))
    return build_user_response(await users_db.get_user(current_user["_id"]))


async def apply_profile_name(user_id: str, raw_name: str) -> str:
    """The app's name rule, shared with the admin API: strip, at least 2 characters (else 400), then the new name and
    the person's name in their family in one transaction. Returns the stored name."""
    name = raw_name.strip()
    if len(name) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Name must be at least 2 characters"
        )

    async with transaction():
        await users_db.update_user(user_id, name=name)
        await families_service.follow_profile_name(user_id, name)
    return name


@router.put("/profile", response_model=UserResponse)
async def update_profile(
    profile_data: ProfileUpdate,
    current_user: dict = Depends(get_current_user)
):
    """Update user profile (name only). Name is stripped and validated by the model."""
    await apply_profile_name(current_user["_id"], profile_data.name)
    return build_user_response(await users_db.get_user(current_user["_id"]))


@router.put("/currency", response_model=UserResponse)
async def update_default_currency(
    currency_data: CurrencyUpdate,
    current_user: dict = Depends(get_current_user)
):
    """Update user's default currency (it has to be a switched-on currency)"""
    currency_list.require_active(currency_data.default_currency, current_user)
    updated_user = await users_db.update_user_returning(
        current_user["_id"], default_currency=currency_data.default_currency
    )
    return build_user_response(updated_user)


@router.put("/change-password")
async def change_password(
    password_data: PasswordChange,
    current_user: dict = Depends(get_current_user)
):
    """
    Change user password. All previously issued tokens are revoked; the response
    contains a fresh access_token the client must store.
    """
    is_correct = await run_in_threadpool(verify_password, password_data.current_password, current_user["password"])

    if not is_correct:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect"
        )

    if len(password_data.new_password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 6 characters"
        )

    if password_data.new_password != password_data.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New passwords do not match"
        )

    hashed_password = await run_in_threadpool(get_password_hash, password_data.new_password)

    updated_user = await users_db.change_password(current_user["_id"], hashed_password, password_changed_now())

    # The change signs out every other device; the one making it (its push token, if sent) stays registered.
    await devices_db.remove_all(current_user["_id"], keep_token=(password_data.fcm_token or "").strip() or None)

    return {
        "message": "Password changed successfully",
        "access_token": _issue_token(updated_user or current_user),
        "token_type": "bearer",
    }


@router.delete("/delete-account")
async def delete_account(
    body: DeleteAccountRequest,
    current_user: dict = Depends(get_current_user)
):
    """Delete user account and all associated data. Requires the current password."""
    if not body.password or not await run_in_threadpool(verify_password, body.password, current_user["password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect"
        )

    try:
        user_id = current_user["_id"]

        # Every table cascades from users (ON DELETE CASCADE). The family steps (become former, hand over ownership,
        # or delete a family left with nobody) run in the same transaction, so both happen or neither.
        async with transaction():
            handover = await families_service.before_account_delete(user_id)
            if await users_db.delete_user(user_id) == 0:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to delete account"
                )
        await families_service.announce_new_owner(handover)

        return {"message": "Account deleted successfully"}

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error deleting account: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete account"
        )


@router.get("/subscription-status")
async def get_subscription_status(current_user: dict = Depends(get_current_user)):
    """The user's plan right now: `plan` is the effective one (an expired Plus/Pro is "free"), `subscription_type`
    is what is stored, `is_trial` is true while a Plus trial is running."""
    subscription_type = current_user.get("subscription_type") or "free"
    try:
        expires_at = ensure_utc_datetime(current_user.get("subscription_expires_at"))
    except (TypeError, ValueError, AttributeError):
        expires_at = None

    now = datetime.now(UTC)
    plan = effective_plan(current_user, now)
    is_paid = plan in PAID_PLANS
    is_expired = subscription_type in PAID_PLANS and not is_paid

    return {
        "subscription_type": subscription_type,
        "plan": plan,
        "is_paid": is_paid,
        "is_trial": is_paid and is_trial(current_user, now),
        "expires_at": expires_at,
        "is_expired": is_expired
    }


@router.post("/claim-free-trial", response_model=UserResponse)
async def claim_free_trial(current_user: dict = Depends(get_current_user)):
    """
    Grants the authenticated user the admin-set trial length (30 days by default) of the Plus plan, marked as a trial (trial_ends_at).
    Can only be claimed once per account.
    """
    app_control.require_on("free_trial", user_language(current_user))
    now = datetime.now(UTC)
    # Prevent double-claiming
    if current_user.get("has_claimed_free_trial", False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You have already claimed your free trial."
        )

    # Prevent claiming if already on a paid plan (admin-granted, lifetime or still active)
    if current_user.get("subscription_type") in PAID_PLANS:
        existing_expiry = ensure_utc_datetime(current_user.get("subscription_expires_at"))
        if existing_expiry is None or existing_expiry > now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You already have an active paid plan."
            )

    trial_expiry = now + timedelta(days=tunables.get("trial_days"))

    # Atomic guard against concurrent double-claims (one trial period per person, ever: a unique index)
    if not await periods_db.claim_trial(current_user["_id"], now, trial_expiry):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You have already claimed your free trial."
        )

    updated_user = await users_db.get_user(current_user["_id"])
    return build_user_response(updated_user)
