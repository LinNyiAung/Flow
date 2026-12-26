import asyncio
import weakref
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import AsyncIterator, Awaitable, Callable, Iterable, Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi import security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import account_guard
from ai_chatbot import financial_chatbot
from plans.access import LOCKED, PlanError, effective_plan, user_language
from plans.catalog import PAID_PLANS
from sql import accounts as accounts_db
from sql import books as books_db
from sql import goals as goals_db
from sql import transactions as transactions_db
from sql import users as users_db
from sql.db import transaction
from user_zones import TIMEZONE_HEADER, remember_timezone
import jwt  # PyJWT (replaces python-jose; same HS256 tokens)
from passlib.context import CryptContext


from config import settings


security = HTTPBearer()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash"""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Hash a password"""
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    Create a user JWT access token.

    Callers should pass {"sub": <email>, "uid": <user _id>}. "iat" (issued-at, whole
    seconds) is always added so tokens can be revoked by password_changed_at.
    """
    to_encode = data.copy()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire, "iat": int(now.timestamp())})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def password_changed_now() -> datetime:
    """
    Timestamp to store as users.password_changed_at. Truncated to whole seconds so a
    token issued right after the change (iat is whole seconds) is not rejected.
    """
    return datetime.now(UTC).replace(microsecond=0)


def _decode_user_token(token: str) -> dict:
    """Decode and validate a *user* JWT; returns the payload."""
    try:
        # PyJWT verifies the signature (HS256 only), exp and iat (numeric) with leeway 0.
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials: Token invalid or expired"
        )
    if payload.get("sub") is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials: Subject not found"
        )
    # Admin tokens are signed with the same key — never accept them as user tokens.
    if payload.get("type") == "admin":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type"
        )
    return payload


def verify_token(token: str) -> str:
    """Verify JWT token and return email"""
    return _decode_user_token(token)["sub"]


async def get_token_expiry(credentials: HTTPAuthorizationCredentials = Depends(security)) -> datetime:
    """The expiry (exp) of the request's user token, as an aware UTC datetime. Use next to get_current_user, which
    does the account checks; this only decodes the token."""
    exp = _decode_user_token(credentials.credentials).get("exp")
    if not isinstance(exp, (int, float)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Could not validate credentials")
    return datetime.fromtimestamp(exp, UTC)


async def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Get current authenticated (and e-mail verified) user: the users row plus `personal_book_id`, the id of the
    person's personal book (loaded in the same query; a person row without one, e.g. written by older code, gets it
    here). The phone's X-Timezone header, when valid, is saved and used as the person's `timezone`
    (user_zones.remember_timezone; a bad or missing header is ignored)."""
    payload = _decode_user_token(credentials.credentials)
    email = payload["sub"]
    user = await users_db.get_user_with_book_by_email(email)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    # Token must belong to this exact account (e.g. not a deleted + re-registered one).
    # Legacy tokens without "uid" are still accepted for backward compatibility.
    uid = payload.get("uid")
    if uid is not None and uid != user["_id"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Could not validate credentials")

    # Revoke tokens issued before the last password change. Tokens carry the account's
    # password_version ("pwv"), bumped on every change/reset — exact, unlike timestamps,
    # which can't separate a token issued in the same second as the change.
    pwv = payload.get("pwv")
    if pwv is not None:
        if pwv != int(user.get("password_version", 0) or 0):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired, please log in again"
            )
    # Tokens issued before password versions existed: fall back to the timestamp check.
    elif (password_changed_at := user.get("password_changed_at")) is not None:
        if isinstance(password_changed_at, datetime) and password_changed_at.tzinfo is None:
            password_changed_at = password_changed_at.replace(tzinfo=UTC)
        iat = payload.get("iat")
        # Legacy tokens (no iat) can't prove they were issued after the change.
        if (
            not isinstance(iat, (int, float))
            or (isinstance(password_changed_at, datetime) and iat < int(password_changed_at.timestamp()))
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired, please log in again"
            )

    if account_guard.is_suspended(user):
        raise account_guard.suspended_error(user)
    if user.get("is_verified") is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Email not verified")
    if user.get("personal_book_id") is None:
        user["personal_book_id"] = await books_db.ensure_personal_book(user["_id"])
    return await remember_timezone(user, request.headers.get(TIMEZONE_HEADER))


def ensure_utc_datetime(dt) -> datetime:
    """Ensure datetime is timezone-aware UTC"""
    if dt is None:
        return None

    # If it's a string, parse it
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))

    # If naive (no timezone), make it UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    # If has timezone but not UTC, convert to UTC
    elif dt.tzinfo != UTC:
        dt = dt.astimezone(UTC)

    return dt


async def get_book_balance(book_id: str, currency: Optional[str] = None) -> dict:
    """
    Per-currency balance of a book, computed live (exact SQL sums over indexed rows; nothing cached,
    so it can never be stale): balance = the sum of the book's accounts in that currency (each its opening balance plus
    every entry on it, moves' legs included), available = balance - goals. total_inflow / total_outflow are income and
    spending only (moves between accounts are neither). A currency with an account but no entries is listed. A book
    with no entries shows its settings person's default currency (books_db.book_profile: a family book's owner); no
    such book: {"balances": {}}.
    """
    tx_map = {res["currency"]: res for res in await transactions_db.currency_totals(book_id)}
    allocated_map = {g["_id"]: g["total_allocated"] for g in await goals_db.allocated_by_currency(book_id)}
    account_map = await accounts_db.currency_balances(book_id)

    all_currencies = set(tx_map) | set(allocated_map) | set(account_map)
    if not all_currencies:  # nothing recorded (rows always belong to a book, so only now can it be no book at all)
        if await books_db.get_book_row(book_id) is None:
            return {"balances": {}}
        profile = await books_db.book_profile(book_id) or {}
        all_currencies = {profile.get("default_currency") or "usd"}

    balances = {}
    for curr in all_currencies:
        tx_data = tx_map.get(curr, {})
        allocated = allocated_map.get(curr, 0)
        total_inflow = tx_data.get("total_inflow", 0)
        total_outflow = tx_data.get("total_outflow", 0)
        balance = float(account_map.get(curr, 0))
        balances[curr] = {
            "currency": curr,
            "balance": balance,
            "available_balance": balance - allocated,
            "allocated_to_goals": allocated,
            "total_inflow": total_inflow,
            "total_outflow": total_outflow
        }

    if currency:
        return balances.get(currency, {
            "currency": currency, "balance": 0, "available_balance": 0,
            "allocated_to_goals": 0, "total_inflow": 0, "total_outflow": 0
        })
    return {"balances": balances}


# Per-book lock serializing operations that move money between "available balance"
# and goals (goal contributions, goal creation with initial contribution, editing /
# deleting inflows, transfers). The database row lock (on the books row) works across all
# server processes; the in-process lock in front of it just queues same-book requests of
# one process in memory instead of each holding a pooled connection while it waits.
_book_money_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def _process_money_lock(book_id: str) -> asyncio.Lock:
    """The in-process lock of this book (held strongly by whoever is using it)."""
    lock = _book_money_locks.get(book_id)
    if lock is None:
        lock = asyncio.Lock()
        _book_money_locks[book_id] = lock
    return lock


@asynccontextmanager
async def get_book_money_lock(book_id: str, claim: Optional[Callable[[], Awaitable[None]]] = None) -> AsyncIterator[None]:
    """`async with get_book_money_lock(book_id):` - the block is serialized per book and its
    database writes commit (or roll back) together. `claim`: see get_books_money_locks."""
    if claim is not None:
        async with get_books_money_locks((book_id,), claim):
            yield
        return
    async with _process_money_lock(book_id):
        async with books_db.money_lock(book_id):
            yield


@asynccontextmanager
async def get_books_money_locks(book_ids: Iterable[str],
                                claim: Optional[Callable[[], Awaitable[None]]] = None) -> AsyncIterator[None]:
    """`async with get_books_money_locks(ids):` - several books' money locks for one block whose database writes
    commit (or roll back) together, in the same order as get_book_money_lock: every in-process lock first (sorted id
    order, so two blocks over the same books can't deadlock), only then one transaction (a pooled connection), and the
    row locks in the same sorted order inside it.

    `claim` (SaveOnce.claim) takes the key of the save written in the block: the transaction's first statement, before
    any row lock, as deleting an account locks its person before its books (see save_once)."""
    ids = sorted(set(book_ids))
    async with AsyncExitStack() as process_locks:
        for book_id in ids:
            await process_locks.enter_async_context(_process_money_lock(book_id))
        async with transaction(), AsyncExitStack() as row_locks:  # the row locks end before the transaction does
            if claim is not None:
                await claim()
            for book_id in ids:
                await row_locks.enter_async_context(books_db.money_lock(book_id))
            yield


def ensure_paid(user: dict, feature: Optional[str] = None) -> None:
    """Raise the plan_feature_locked 403 unless the user is on a paid plan (Plus or Pro) right now.

    An expired paid plan counts as free at once (plans.access.effective_plan), without waiting for the hourly
    expiry job. Free users get the same 403 as a locked quota feature: code plan_feature_locked,
    upgrade_available true and a message in their language. `feature` is the route's quota feature key, or None.
    """
    if effective_plan(user) not in PAID_PLANS:
        raise PlanError(LOCKED, feature, upgrade_available=True, lang=user_language(user))



