"""User accounts: lookups, updates and the atomic (conditional) updates the auth flows need."""
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.sql import ColumnElement

from plans.catalog import PAID_PLANS
from sql import devices as devices_db
from sql.db import execute, fetch_all, fetch_one, fetch_value, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import ai_usage, books, chat_sessions, goals, transactions, user_devices, user_plan_now, users

_COLUMNS = {c.name for c in users.columns}

# A person's plan as every user document carries it: derived from plan_periods by the view user_plan_now (one row per
# user), never stored on users. Written only through sql.plan_periods.
PLAN_FIELDS = ("subscription_type", "subscription_expires_at", "trial_ends_at", "has_claimed_free_trial")
# The users columns a document takes from the users row (any old plan column of the same name is the view's instead).
_USER_COLUMNS = [c for c in users.c if c.name not in PLAN_FIELDS]
# users joined with their plan now: select(*_DOC_COLUMNS).select_from(_WITH_PLAN) gives a user document.
_DOC_COLUMNS = [*_USER_COLUMNS, *(user_plan_now.c[f] for f in PLAN_FIELDS)]
_WITH_PLAN = users.join(user_plan_now, user_plan_now.c.user_id == users.c.id)


def _values(fields: Dict[str, Any]) -> Dict[str, Any]:
    values = {("id" if k == "_id" else k): v for k, v in fields.items()}
    unknown = set(values) - _COLUMNS
    if unknown:
        raise KeyError(f"users has no column(s) {sorted(unknown)}")
    return values


# ------------------------------------------------------------------ subscription rule
def _plan_now(*conditions: Callable[[Any], ColumnElement]) -> ColumnElement:
    """EXISTS: the user's row of user_plan_now meets every condition (each a function of the view's alias). The alias
    is the subquery's own and only users is correlated, so a query that already joins the view can use it too."""
    v = user_plan_now.alias("plan_now")
    return exists(select(v.c.user_id).where(v.c.user_id == users.c.id, *(cond(v) for cond in conditions))
                  .correlate(users))


def _not_expired(now: datetime) -> Callable[[Any], ColumnElement]:
    return lambda v: or_(v.c.subscription_expires_at.is_(None), v.c.subscription_expires_at > now)


def active_plan(plan: str, now: datetime) -> ColumnElement:
    """On this plan ("plus" or "pro") and not expired (no expiry date = lifetime)."""
    return _plan_now(lambda v: v.c.subscription_type == plan, _not_expired(now))


def active_paid(now: datetime) -> ColumnElement:
    """On a paid plan (plus or pro) and not expired (no expiry date = lifetime)."""
    return _plan_now(lambda v: v.c.subscription_type.in_(PAID_PLANS), _not_expired(now))


def effectively_free(now: datetime) -> ColumnElement:
    """Free, or on a paid plan whose expiry has passed."""
    return ~active_paid(now)


def not_on_trial(now: datetime) -> ColumnElement:
    """No running free trial: the trial marker is unset or in the past (the SQL side of plans.access.is_trial)."""
    return ~_plan_now(lambda v: v.c.trial_ends_at > now)


def not_suspended() -> ColumnElement:
    """The person's account is not suspended (users.suspended_at is NULL; see account_guard)."""
    return users.c.suspended_at.is_(None)


HAS_DEVICE = devices_db.HAS_DEVICE  # at least one device row (sql.devices)


# ------------------------------------------------------------------ reads
async def get_user(user_id: str) -> Optional[Dict[str, Any]]:
    """The user's document: the users row plus the plan fields (PLAN_FIELDS) derived from their plan periods."""
    return row_to_doc(await fetch_one(select(*_DOC_COLUMNS).select_from(_WITH_PLAN).where(users.c.id == user_id)))


async def get_user_by_email(email: Optional[str]) -> Optional[Dict[str, Any]]:
    """Case-insensitive (e-mails are unique on lower(email))."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    return row_to_doc(await fetch_one(select(*_DOC_COLUMNS).select_from(_WITH_PLAN)
                                      .where(func.lower(users.c.email) == normalized)))


async def get_user_with_book_by_email(email: Optional[str]) -> Optional[Dict[str, Any]]:
    """get_user_by_email plus `personal_book_id`, the person's personal book (None when they have none yet), in one
    query (the per-request lookup of get_current_user)."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    stmt = (select(*_DOC_COLUMNS, books.c.id.label("personal_book_id"))
            .select_from(_WITH_PLAN.outerjoin(books, books.c.person_id == users.c.id))
            .where(func.lower(users.c.email) == normalized))
    return row_to_doc(await fetch_one(stmt))


async def count_users(*conditions: ColumnElement) -> int:
    stmt = select(func.count()).select_from(users)
    if conditions:
        stmt = stmt.where(*conditions)
    return await fetch_value(stmt)


async def user_ids(*conditions: ColumnElement) -> List[str]:
    stmt = select(users.c.id).order_by(users.c.created_at)
    if conditions:
        stmt = stmt.where(*conditions)
    return [r["id"] for r in await fetch_all(stmt)]


async def list_fields(columns: Iterable[str], *conditions: ColumnElement) -> List[Dict[str, Any]]:
    """Selected columns of the users matching the conditions, as documents ("_id" + fields)."""
    cols = [users.c.id] + [users.c[c] for c in columns if c != "id"]
    stmt = select(*cols).order_by(users.c.created_at)
    if conditions:
        stmt = stmt.where(*conditions)
    return rows_to_docs(await fetch_all(stmt))


ADMIN_SORTS = ("newest", "oldest", "last_active", "ai_cost")


async def admin_list(search: Optional[str], subscription_type: Optional[str], skip: int, limit: int,
                     now: Optional[datetime] = None, sort: str = "newest",
                     status: Optional[str] = None) -> List[Dict[str, Any]]:
    """Users for the admin list, one query: each row is the user plus total_transactions and total_goals (their
    personal book's), last_active (the later of their latest entry in it and their latest chat activity; None when
    neither), device_count and ai_cost_month (estimated AI spend since the start of the current UTC month, 0 when
    none), so the caller makes no per-user query.

    `subscription_type` filters by the plan a user has at `now` (an expired Plus is free); `status` is "active" or
    "suspended". `sort`: newest (default), oldest, last_active (never-active last) or ai_cost (highest first); ties go
    newest first, then by id."""
    now = now or datetime.now(timezone.utc)
    utc_now = now.astimezone(timezone.utc)
    month_start = datetime(utc_now.year, utc_now.month, 1, tzinfo=timezone.utc)
    mine = books.c.person_id == users.c.id  # their personal book (never their family's)
    entries = transactions.join(books, books.c.id == transactions.c.book_id)
    tx_count = select(func.count()).select_from(entries).where(mine).correlate(users).scalar_subquery()
    tx_last = select(func.max(transactions.c.created_at)).select_from(entries).where(mine).correlate(users).scalar_subquery()
    goal_count = (select(func.count()).select_from(goals.join(books, books.c.id == goals.c.book_id)).where(mine)
                  .correlate(users).scalar_subquery())
    chat_last = (select(func.max(chat_sessions.c.updated_at)).where(chat_sessions.c.user_id == users.c.id)
                 .correlate(users).scalar_subquery())
    devices = (select(func.count()).select_from(user_devices).where(user_devices.c.user_id == users.c.id)
               .correlate(users).scalar_subquery())
    ai_cost = (select(func.coalesce(func.sum(ai_usage.c.estimated_cost_usd), 0))
               .where(ai_usage.c.user_id == users.c.id, ai_usage.c.created_at >= month_start)
               .correlate(users).scalar_subquery())
    last_active = func.greatest(tx_last, chat_last)  # GREATEST skips NULLs: NULL only when both are
    stmt = (select(*_DOC_COLUMNS, tx_count.label("total_transactions"), goal_count.label("total_goals"),
                   last_active.label("last_active"), devices.label("device_count"), ai_cost.label("ai_cost_month"))
            .select_from(_WITH_PLAN))
    if status:
        stmt = stmt.where(users.c.suspended_at.is_not(None) if status == "suspended" else not_suspended())
    if search and search.strip():
        # Literal (not pattern) substring match, case-insensitive.
        needle = search.strip().lower()
        stmt = stmt.where(or_(func.strpos(func.lower(users.c.name), needle) > 0,
                              func.strpos(func.lower(users.c.email), needle) > 0))
    if subscription_type:
        stmt = stmt.where(effectively_free(now) if subscription_type == "free" else active_plan(subscription_type, now))
    lead = {"newest": [], "oldest": [users.c.created_at.asc()],
            "last_active": [last_active.desc().nulls_last()], "ai_cost": [ai_cost.desc()]}[sort]
    stmt = stmt.order_by(*lead, users.c.created_at.desc(), users.c.id).offset(skip).limit(limit)
    return rows_to_docs(await fetch_all(stmt))


# ------------------------------------------------------------------ writes
async def insert_user(doc: Dict[str, Any]) -> None:
    """Raises sqlalchemy.exc.IntegrityError if the e-mail is taken (case-insensitively)."""
    await execute(insert(users).values(**_values(doc)))


async def update_user(user_id: str, *conditions: ColumnElement, **fields: Any) -> int:
    """UPDATE users SET fields WHERE id = user_id AND conditions; returns the row count.

    Values may be SQL expressions (e.g. users.c.password_version + 1); None clears a field.
    """
    stmt = update(users).where(users.c.id == user_id, *conditions).values(**_values(fields))
    return await execute(stmt)


async def update_user_returning(user_id: str, *conditions: ColumnElement, **fields: Any) -> Optional[Dict[str, Any]]:
    """update_user, returning the updated user's document (the plan fields too, as get_user has them)."""
    v = user_plan_now.alias("plan_now")
    plan = [select(v.c[f]).where(v.c.user_id == users.c.id).correlate(users).scalar_subquery().label(f)
            for f in PLAN_FIELDS]
    stmt = (update(users).where(users.c.id == user_id, *conditions).values(**_values(fields))
            .returning(*_USER_COLUMNS, *plan))
    return row_to_doc(await write_returning(stmt))


async def set_timezone(user_id: str, name: str, now: datetime, last_change_before: datetime) -> bool:
    """Save the person's IANA zone name (validated by the caller, user_zones.remember_timezone) and when it changed
    (timezone_changed_at = now), only while it may change: no zone saved yet, or the last change was at or before
    `last_change_before`. In one statement, so two requests racing with different zones save at most one. True when
    saved."""
    return await update_user(user_id, or_(users.c.timezone.is_(None), users.c.timezone_changed_at.is_(None),
                                          users.c.timezone_changed_at <= last_change_before),
                             timezone=name, timezone_changed_at=now) > 0


async def timezone_of(user_id: str) -> Optional[str]:
    """The person's saved zone name (None: none saved, or no such person)."""
    return await fetch_value(select(users.c.timezone).where(users.c.id == user_id))


async def lock_user(user_id: str) -> bool:
    """SELECT ... FOR UPDATE on the user row (inside transaction()); False when there is none. Until the transaction
    ends, nothing can point a new row at this user (a foreign-key check waits for the lock)."""
    return await fetch_value(select(users.c.id).where(users.c.id == user_id).with_for_update()) is not None


async def delete_user(user_id: str) -> int:
    """Deletes the user; every PostgreSQL table holding their data cascades."""
    return await execute(delete(users).where(users.c.id == user_id))


# ------------------------------------------------------------------ atomic flows
async def mark_verified(user_id: str, token: str, now: datetime) -> bool:
    """Verify only if the stored token is still the one that was checked."""
    return await update_user(user_id, users.c.verification_token == token, is_verified=True, verified_at=now,
                             verification_token=None, verification_token_expires_at=None) > 0


async def consume_reset_attempt(user_id: str, now: datetime, max_attempts: int) -> Optional[Dict[str, Any]]:
    """Count one OTP attempt, only while an unexpired OTP exists, attempts remain and the
    account isn't locked. Returns the updated user, or None if no attempt was allowed."""
    return await update_user_returning(
        user_id,
        users.c.password_reset_otp.isnot(None),
        users.c.password_reset_otp_expiry > now,
        or_(users.c.password_reset_attempts.is_(None), users.c.password_reset_attempts < max_attempts),
        or_(users.c.password_reset_locked_until.is_(None), users.c.password_reset_locked_until <= now),
        password_reset_attempts=func.coalesce(users.c.password_reset_attempts, 0) + 1,
    )


async def reset_password_with_token(user_id: str, token_hash: str, password_hash: str, changed_at: datetime) -> bool:
    """Single use: succeeds only if the reset token is still the validated one. Completing a reset proves the person
    reads the e-mail's inbox, so an unverified account is verified too (verified_at is kept when already verified)."""
    return await update_user(user_id, users.c.password_reset_token == token_hash,
                             password=password_hash, password_changed_at=changed_at,
                             password_version=users.c.password_version + 1,
                             is_verified=True,
                             verified_at=func.coalesce(users.c.verified_at, changed_at),
                             password_reset_token=None, password_reset_token_expiry=None) > 0


async def suspend(user_id: str, reason: str, admin_id: str, now: datetime) -> bool:
    """Suspend the account (one conditional UPDATE); False when it is already suspended or does not exist."""
    return await update_user(user_id, users.c.suspended_at.is_(None), suspended_at=now,
                             suspended_reason=reason, suspended_by=admin_id) > 0


async def unsuspend(user_id: str) -> bool:
    """Lift the suspension; False when the account is not suspended."""
    return await update_user(user_id, users.c.suspended_at.isnot(None), suspended_at=None, suspended_reason=None,
                             suspended_by=None) > 0


async def sign_out_everywhere(user_id: str) -> None:
    """End every session: bump password_version (every issued token stops working) and forget the push devices."""
    from utils import password_changed_now  # utils imports this module

    await update_user(user_id, password_version=users.c.password_version + 1, password_changed_at=password_changed_now())
    await devices_db.remove_all(user_id)


async def change_password(user_id: str, password_hash: str, changed_at: datetime) -> Optional[Dict[str, Any]]:
    """Store the new hash and bump password_version (revokes older tokens)."""
    return await update_user_returning(user_id, password=password_hash, password_changed_at=changed_at,
                                       password_version=users.c.password_version + 1)
