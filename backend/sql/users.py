"""User accounts: lookups, updates and the atomic (conditional) updates the auth flows need."""
from datetime import datetime, time, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.sql import ColumnElement

from plans.catalog import PAID_PLANS
from sql import devices as devices_db
from sql.db import execute, fetch_all, fetch_one, fetch_value, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import (admins, ai_usage, books, chat_sessions, goals, transactions, user_devices, user_plan_now,
                        user_tags, users)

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


def on_trial(now: datetime) -> ColumnElement:
    """On a free trial that is still running (the view's trial_ends_at is set only on an open trial period)."""
    return _plan_now(lambda v: v.c.trial_ends_at > now)


def paid_ending(now: datetime, until: datetime) -> ColumnElement:
    """On a paid plan or a trial whose end date is after `now` and before `until` (a lifetime plan has none)."""
    return _plan_now(lambda v: v.c.subscription_type.in_(PAID_PLANS), lambda v: v.c.subscription_expires_at > now,
                     lambda v: v.c.subscription_expires_at < until)


def not_suspended() -> ColumnElement:
    """The person's account is not suspended (users.suspended_at is NULL; see account_guard)."""
    return users.c.suspended_at.is_(None)


def not_deleted() -> ColumnElement:
    """The account is not held after an admin's delete (users.deleted_at is NULL; see account_hold). A held account
    is hidden everywhere: every lookup and list here adds this, unless the caller is the hold module itself
    (include_deleted=True)."""
    return users.c.deleted_at.is_(None)


def _visible(include_deleted: bool) -> list:
    return [] if include_deleted else [not_deleted()]


HAS_DEVICE = devices_db.HAS_DEVICE  # at least one device row (sql.devices)


# ------------------------------------------------------------------ reads
async def get_user(user_id: str, *, include_deleted: bool = False) -> Optional[Dict[str, Any]]:
    """The user's document: the users row plus the plan fields (PLAN_FIELDS) derived from their plan periods. None
    for a held account (not_deleted) unless `include_deleted`, which only the hold module passes."""
    return row_to_doc(await fetch_one(select(*_DOC_COLUMNS).select_from(_WITH_PLAN)
                                      .where(users.c.id == user_id, *_visible(include_deleted))))


async def get_user_by_email(email: Optional[str], *, include_deleted: bool = False) -> Optional[Dict[str, Any]]:
    """Case-insensitive (e-mails are unique on lower(email)). None for a held account unless `include_deleted`
    (only the hold module): sign-in, reset codes and invites then answer as for an unknown address."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    return row_to_doc(await fetch_one(select(*_DOC_COLUMNS).select_from(_WITH_PLAN)
                                      .where(func.lower(users.c.email) == normalized, *_visible(include_deleted))))


async def get_user_with_book_by_email(email: Optional[str]) -> Optional[Dict[str, Any]]:
    """get_user_by_email plus `personal_book_id`, the person's personal book (None when they have none yet), in one
    query (the per-request lookup of get_current_user). Never a held account: its tokens stop working."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    stmt = (select(*_DOC_COLUMNS, books.c.id.label("personal_book_id"))
            .select_from(_WITH_PLAN.outerjoin(books, books.c.person_id == users.c.id))
            .where(func.lower(users.c.email) == normalized, not_deleted()))
    return row_to_doc(await fetch_one(stmt))


async def count_users(*conditions: ColumnElement) -> int:
    """How many people match the conditions; held accounts are never counted."""
    return await fetch_value(select(func.count()).select_from(users).where(not_deleted(), *conditions))


async def count_users_by(named: Dict[str, ColumnElement], *conditions: ColumnElement) -> Dict[str, int]:
    """Several counts in one pass over users: for each name, how many people match `conditions` and that name's own
    condition. The same numbers as one count_users per name; held accounts are never counted."""
    stmt = (select(*(func.count().filter(cond).label(name) for name, cond in named.items()))
            .select_from(users).where(not_deleted(), *conditions))
    row = await fetch_one(stmt)
    return {name: int(row[name] or 0) for name in named}


async def user_ids(*conditions: ColumnElement) -> List[str]:
    """The ids of the people matching the conditions, oldest first; never a held account."""
    stmt = select(users.c.id).where(not_deleted(), *conditions).order_by(users.c.created_at)
    return [r["id"] for r in await fetch_all(stmt)]


async def list_fields(columns: Iterable[str], *conditions: ColumnElement) -> List[Dict[str, Any]]:
    """Selected columns of the users matching the conditions, as documents ("_id" + fields); never a held account."""
    cols = [users.c.id] + [users.c[c] for c in columns if c != "id"]
    stmt = select(*cols).where(not_deleted(), *conditions).order_by(users.c.created_at)
    return rows_to_docs(await fetch_all(stmt))


ADMIN_SORTS = ("newest", "oldest", "last_active", "ai_cost")


def _personal_entries():
    """(the FROM of a person's personal-book entries, the clause tying it to users): their personal book, never their
    family's."""
    return transactions.join(books, books.c.id == transactions.c.book_id), books.c.person_id == users.c.id


def entry_count_expr() -> ColumnElement:
    """How many entries the person (users row) has in their personal book (a correlated subquery)."""
    entries, mine = _personal_entries()
    return select(func.count()).select_from(entries).where(mine).correlate(users).scalar_subquery()


def last_active_expr() -> ColumnElement:
    """The Users list's "last active" of the person (users row): the later of their latest entry in their personal book
    (by created_at) and their latest chat activity (chat_sessions.updated_at); NULL when neither (GREATEST skips
    NULLs). Saved groups read the same expression, so a group matches what the list shows."""
    entries, mine = _personal_entries()
    tx_last = select(func.max(transactions.c.created_at)).select_from(entries).where(mine).correlate(users).scalar_subquery()
    chat_last = (select(func.max(chat_sessions.c.updated_at)).where(chat_sessions.c.user_id == users.c.id)
                 .correlate(users).scalar_subquery())
    return func.greatest(tx_last, chat_last)


def _admin_conditions(search: Optional[str], subscription_type: Optional[str], status: Optional[str],
                      now: datetime, exact_email: bool = False, tag: Optional[str] = None,
                      extra: Sequence[ColumnElement] = ()) -> list:
    """The WHERE clauses of the admin users list. `search` is a literal, case-insensitive substring of the name and,
    unless `exact_email`, of the e-mail; with `exact_email` (moderators) an e-mail matches only when it equals the
    whole search text, so the list can't be used to probe addresses. `extra`: more conditions, all of which must match
    too (a saved group's, saved_groups_service.filter_conditions). Held accounts are never included."""
    conditions: list = [not_deleted(), *extra]
    if status:
        conditions.append(users.c.suspended_at.is_not(None) if status == "suspended" else not_suspended())
    if search and search.strip():
        needle = search.strip().lower()
        by_email = (func.lower(users.c.email) == needle if exact_email
                    else func.strpos(func.lower(users.c.email), needle) > 0)
        conditions.append(or_(func.strpos(func.lower(users.c.name), needle) > 0, by_email))
    if subscription_type:
        conditions.append(effectively_free(now) if subscription_type == "free" else active_plan(subscription_type, now))
    if tag:
        conditions.append(exists(select(user_tags.c.user_id).where(user_tags.c.user_id == users.c.id,
                                                                    user_tags.c.tag_id == tag)))
    return conditions


async def admin_list(search: Optional[str], subscription_type: Optional[str], skip: int, limit: int,
                     now: Optional[datetime] = None, sort: str = "newest",
                     status: Optional[str] = None, *, exact_email: bool = False,
                     tag: Optional[str] = None, extra: Sequence[ColumnElement] = ()) -> List[Dict[str, Any]]:
    """Users for the admin list, one query: each row is the user plus total_transactions and total_goals (their
    personal book's), last_active (the later of their latest entry in it and their latest chat activity; None when
    neither), device_count and ai_cost_month (estimated AI spend since the start of the current UTC month, 0 when
    none), so the caller makes no per-user query.

    `subscription_type` filters by the plan a user has at `now` (an expired Plus is free); `status` is "active" or
    "suspended"; `exact_email`: see _admin_conditions; `tag`: only people with the tag of that id; `extra`: more
    conditions (a saved group's). `sort`: newest (default), oldest, last_active (never-active last) or ai_cost
    (highest first); ties go newest first, then by id."""
    now = now or datetime.now(timezone.utc)
    utc_now = now.astimezone(timezone.utc)
    month_start = datetime(utc_now.year, utc_now.month, 1, tzinfo=timezone.utc)
    mine = books.c.person_id == users.c.id  # their personal book (never their family's)
    tx_count = entry_count_expr()
    goal_count = (select(func.count()).select_from(goals.join(books, books.c.id == goals.c.book_id)).where(mine)
                  .correlate(users).scalar_subquery())
    devices = (select(func.count()).select_from(user_devices).where(user_devices.c.user_id == users.c.id)
               .correlate(users).scalar_subquery())
    ai_cost = (select(func.coalesce(func.sum(ai_usage.c.estimated_cost_usd), 0))
               .where(ai_usage.c.user_id == users.c.id, ai_usage.c.created_at >= month_start)
               .correlate(users).scalar_subquery())
    last_active = last_active_expr()
    stmt = (select(*_DOC_COLUMNS, tx_count.label("total_transactions"), goal_count.label("total_goals"),
                   last_active.label("last_active"), devices.label("device_count"), ai_cost.label("ai_cost_month"))
            .select_from(_WITH_PLAN))
    conditions = _admin_conditions(search, subscription_type, status, now, exact_email, tag, extra)
    if conditions:
        stmt = stmt.where(*conditions)
    lead = {"newest": [], "oldest": [users.c.created_at.asc()],
            "last_active": [last_active.desc().nulls_last()], "ai_cost": [ai_cost.desc()]}[sort]
    stmt = stmt.order_by(*lead, users.c.created_at.desc(), users.c.id).offset(skip).limit(limit)
    return rows_to_docs(await fetch_all(stmt))


async def admin_count(search: Optional[str], subscription_type: Optional[str], status: Optional[str],
                      tag: Optional[str], now: Optional[datetime] = None,
                      extra: Sequence[ColumnElement] = ()) -> int:
    """How many people admin_list would return without its page limit, with the same filters (the same
    _admin_conditions). Substring e-mail search: only for the roles that may export."""
    now = now or datetime.now(timezone.utc)
    stmt = select(func.count()).select_from(_WITH_PLAN)
    conditions = _admin_conditions(search, subscription_type, status, now, False, tag, extra)
    if conditions:
        stmt = stmt.where(*conditions)
    return int(await fetch_value(stmt) or 0)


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


async def suspend(user_id: str, reason: str, admin_id: str, now: datetime) -> bool:
    """Suspend the account (one conditional UPDATE); False when it is already suspended or does not exist."""
    return await update_user(user_id, users.c.suspended_at.is_(None), suspended_at=now,
                             suspended_reason=reason, suspended_by=admin_id) > 0


async def unsuspend(user_id: str) -> bool:
    """Lift the suspension; False when the account is not suspended."""
    return await update_user(user_id, users.c.suspended_at.isnot(None), suspended_at=None, suspended_reason=None,
                             suspended_by=None) > 0


# ------------------------------------------------------------------ the hold (an admin's delete; see account_hold)
async def hold(user_id: str, admin_id: str, reason: Optional[str], now: datetime) -> bool:
    """Hold the account (one conditional UPDATE): deleted_at = now, by `admin_id`, with the reason. False when it is
    already held or does not exist."""
    return await update_user(user_id, users.c.deleted_at.is_(None), deleted_at=now, deleted_by=admin_id,
                             deleted_reason=reason) > 0


async def release(user_id: str) -> bool:
    """End the hold (clears the three columns); False when the account is not held."""
    return await update_user(user_id, users.c.deleted_at.is_not(None), deleted_at=None, deleted_by=None,
                             deleted_reason=None) > 0


async def held_list(limit: int = 500) -> List[Dict[str, Any]]:
    """Held accounts, newest deletion first: each a user document (plan fields included) plus `deleted_by_name` and
    `deleted_by_email` of the admin who deleted (None when that admin is gone)."""
    stmt = (select(*_DOC_COLUMNS, admins.c.name.label("deleted_by_name"), admins.c.email.label("deleted_by_email"))
            .select_from(_WITH_PLAN.outerjoin(admins, admins.c.id == users.c.deleted_by))
            .where(users.c.deleted_at.is_not(None))
            .order_by(users.c.deleted_at.desc(), users.c.id).limit(limit))
    return rows_to_docs(await fetch_all(stmt))


async def set_daily_reminder(user_id: str, at: Optional[time], now: datetime) -> None:
    """Set the time of the person's daily reminder (None: off). The same time again changes nothing: the reminder that is
    due today still is."""
    await update_user(user_id, users.c.daily_reminder_time.is_distinct_from(at), daily_reminder_time=at,
                      daily_reminder_set_at=now if at is not None else None)


async def due_for_removal(cutoff: datetime) -> List[str]:
    """Ids of the accounts held since `cutoff` or earlier, oldest hold first."""
    stmt = (select(users.c.id).where(users.c.deleted_at.is_not(None), users.c.deleted_at <= cutoff)
            .order_by(users.c.deleted_at, users.c.id))
    return [r["id"] for r in await fetch_all(stmt)]


async def sign_out_everywhere(user_id: str) -> None:
    """End every session: bump password_version (every issued token stops working) and forget the push devices."""
    from utils import password_changed_now  # utils imports this module

    await update_user(user_id, password_version=users.c.password_version + 1, password_changed_at=password_changed_now())
    await devices_db.remove_all(user_id)


async def change_password(user_id: str, password_hash: str, changed_at: datetime) -> Optional[Dict[str, Any]]:
    """Store the new hash and bump password_version (revokes older tokens)."""
    return await update_user_returning(user_id, password=password_hash, password_changed_at=changed_at,
                                       password_version=users.c.password_version + 1)
