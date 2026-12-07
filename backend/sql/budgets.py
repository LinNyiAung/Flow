"""Budgets and their per-category allocations (the old embedded "category_budgets" list).

Documents keep the shape the budget code was written for: a budget dict with a
"category_budgets" list. Writing "category_budgets" replaces the allocation rows in the
same transaction as the budget row.
"""
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import case, delete, exists, func, insert, or_, select, update

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction
from sql.docs import allocation_rows, budget_doc, budget_row
from sql.tables import budget_allocations as a, budgets as b, categories
from tz_utils import as_calendar_date

_ANY = object()
RUNNING_OR_UPCOMING = ("upcoming", "active", "exceeded")

# A line is stored with its category's id (a main for a main-only line, else a sub); the names (English and Myanmar)
# are read from the category list, so a rename shows on every line at once. The stored name columns are only a
# fallback for a row with no category_id.
_cat = categories.alias("al_cat")
_par = categories.alias("al_par")
_FROM = a.outerjoin(_cat, _cat.c.id == a.c.category_id).outerjoin(_par, _par.c.id == _cat.c.parent_id)
_IS_SUB = _cat.c.parent_id.isnot(None)


def _select_allocations():
    """SELECT of a budget's lines: their columns, with the names, the Myanmar names and the main's id from the join (a
    main-only line has no sub)."""
    columns = [c for c in a.c if c.name not in ("main_category", "sub_category")]
    columns += [
        func.coalesce(_par.c.name, _cat.c.name, a.c.main_category).label("main_category"),
        case((_cat.c.id.is_(None), a.c.sub_category), (_IS_SUB, _cat.c.name), else_=None).label("sub_category"),
        func.coalesce(_par.c.id, _cat.c.id).label("main_category_id"),
        func.coalesce(_par.c.name_my, _cat.c.name_my).label("main_category_my"),
        case((_IS_SUB, _cat.c.name_my), else_=None).label("sub_category_my"),
    ]
    return select(*columns).select_from(_FROM)


def _values(fields: Dict[str, Any]) -> Dict[str, Any]:
    values = budget_row({k: getattr(v, "value", v) for k, v in fields.items()})
    values.pop("id", None)
    return values


async def _docs(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach allocations to budget rows (one query for all of them)."""
    if not rows:
        return []
    allocations: Dict[str, List[Dict[str, Any]]] = {r["id"]: [] for r in rows}
    for alloc in await fetch_all(_select_allocations().where(a.c.budget_id.in_(list(allocations)))):
        allocations[alloc["budget_id"]].append(alloc)
    return [budget_doc(r, allocations[r["id"]]) for r in rows]


async def _list(stmt) -> List[Dict[str, Any]]:
    return await _docs(await fetch_all(stmt))


# ------------------------------------------------------------------ reads
async def get_budget(budget_id: str, book_id: str) -> Optional[Dict[str, Any]]:
    """The budget, only if it is in `book_id` (always given: a budget is read through its book)."""
    stmt = select(b).where(b.c.id == budget_id, b.c.book_id == book_id)
    docs = await _list(stmt)
    return docs[0] if docs else None


async def budget_currency(budget_id: str) -> Optional[str]:
    return await fetch_value(select(b.c.currency).where(b.c.id == budget_id))


async def list_budgets(book_id: str, *, currency: Optional[str] = None,
                       period: Optional[str] = None) -> List[Dict[str, Any]]:
    """The book's budgets, newest first."""
    stmt = select(b).where(b.c.book_id == book_id)
    if currency is not None:
        stmt = stmt.where(b.c.currency == currency)
    if period is not None:
        stmt = stmt.where(b.c.period == period)
    return await _list(stmt.order_by(b.c.created_at.desc(), b.c.id))


async def budgets_overlapping(book_id: str, start: date, end: date,
                              currency: Optional[str] = None) -> List[Dict[str, Any]]:
    """Budgets whose days overlap the days [start, end] (start == end: budgets running on that day), newest first. A
    datetime counts as its date."""
    start, end = as_calendar_date(start), as_calendar_date(end)
    stmt = select(b).where(b.c.book_id == book_id, b.c.start_date <= end, b.c.end_date >= start)
    if currency is not None:
        stmt = stmt.where(b.c.currency == currency)
    return await _list(stmt.order_by(b.c.created_at.desc(), b.c.id))


async def created_since(book_id: str, start: date, end: date, since: datetime) -> bool:
    """True when a budget whose days overlap [start, end] was created after the instant `since`. updated_at is not used:
    every spend recompute (budget_service.update_budget_spent_amounts, also run by the chatbot) moves it, so it does
    not tell a user's edit. A deleted budget leaves no trace."""
    start, end = as_calendar_date(start), as_calendar_date(end)
    return bool(await fetch_value(select(exists().where(
        b.c.book_id == book_id, b.c.start_date <= end, b.c.end_date >= start, b.c.created_at > since))))


async def has_budget_containing(book_id: str, day: date) -> bool:
    """True when one of the book's budgets runs on `day` (a datetime counts as its date)."""
    day = as_calendar_date(day)
    return bool(await fetch_value(select(exists().where(
        b.c.book_id == book_id, b.c.start_date <= day, b.c.end_date >= day))))


async def count_budgets(book_id: Optional[str]) -> int:
    """Budgets in `book_id`; None counts every book's (admin totals), and must be passed explicitly."""
    stmt = select(func.count()).select_from(b)
    if book_id is not None:
        stmt = stmt.where(b.c.book_id == book_id)
    return await fetch_value(stmt)


async def find_child(book_id: str, parent_id: str) -> Optional[Dict[str, Any]]:
    """{"_id": ...} of a budget auto-created from parent_id, or None."""
    row = await fetch_one(select(b.c.id).where(b.c.book_id == book_id, b.c.parent_budget_id == parent_id).limit(1))
    return {"_id": row["id"]} if row else None


async def find_existing_next(book_id: str, parent_id: str, name: str, period: str, currency: str,
                             start_date: date) -> Optional[Dict[str, Any]]:
    """A child of parent_id, or a same name/period/currency budget starting on start_date."""
    row = await fetch_one(select(b.c.id, b.c.parent_budget_id).where(
        b.c.book_id == book_id,
        or_(b.c.parent_budget_id == parent_id,
            (b.c.name == name) & (b.c.period == period) & (b.c.currency == currency)
            & (b.c.start_date == as_calendar_date(start_date))),
    ).limit(1))
    return {"_id": row["id"], "parent_budget_id": row["parent_budget_id"]} if row else None


async def rollover_candidates(book_id: str, today: date) -> List[Dict[str, Any]]:
    """The book's auto-create budgets whose last day is before `today` and that have no next budget yet."""
    return await _list(select(b).where(b.c.book_id == book_id, b.c.auto_create_enabled.is_(True),
                                       b.c.end_date < as_calendar_date(today),
                                       b.c.rolled_over_to.is_(None)).order_by(b.c.end_date, b.c.id))


async def ending_soon_candidates(book_ids: Sequence[str], today: date, window_start: date,
                                 window_end: date) -> List[Dict[str, Any]]:
    """The books' budgets that have started by `today` and whose last day is in [window_start, window_end], whatever
    their stored status: that is kept on the book's clock (a family's owner), so a member behind the owner can still be
    on a budget's last day when it already reads "completed" (the caller checks the dates on the person's calendar)."""
    if not book_ids:
        return []
    return await _list(select(b).where(
        b.c.book_id.in_(list(book_ids)),
        b.c.start_date <= as_calendar_date(today), b.c.end_date >= as_calendar_date(window_start), b.c.end_date <= as_calendar_date(window_end),
    ).order_by(b.c.end_date, b.c.id))


async def now_active_candidates(book_id: str, lookback_start: date, today: date) -> List[Dict[str, Any]]:
    """The book's not yet announced budgets that started in [lookback_start, today] and are still running today."""
    today = as_calendar_date(today)
    return await _list(select(b).where(
        b.c.book_id == book_id, b.c.status.in_(RUNNING_OR_UPCOMING), b.c.started_notified.is_(False),
        b.c.start_date >= as_calendar_date(lookback_start), b.c.start_date <= today, b.c.end_date >= today,
    ).order_by(b.c.start_date, b.c.id))


# ------------------------------------------------------------------ writes
async def insert_budget(doc: Dict[str, Any]) -> None:
    """Budget + allocations, all-or-nothing. A second child of the same parent for the same
    start date violates uq_budgets_rollover_child (sqlalchemy IntegrityError)."""
    row = budget_row({k: getattr(v, "value", v) for k, v in doc.items()})
    async with transaction() as conn:
        await conn.execute(insert(b).values(**row))
        allocations = allocation_rows(row["id"], doc.get("category_budgets") or [])
        if allocations:
            await conn.execute(insert(a), allocations)


async def update_budget(budget_id: str, fields: Dict[str, Any], *, book_id: str,
                        expected_updated_at: Any = _ANY) -> int:
    """Apply fields (incl. "category_budgets", which replaces the allocations) to the budget if it is in `book_id`. With
    expected_updated_at, only writes if the budget was not modified since (optimistic lock).
    Returns the number of budgets updated (0 or 1)."""
    fields = dict(fields)
    categories = fields.pop("category_budgets", None)
    stmt = update(b).where(b.c.id == budget_id, b.c.book_id == book_id)
    if expected_updated_at is not _ANY:
        stmt = stmt.where(b.c.updated_at == expected_updated_at)
    values = _values(fields)
    if not values:
        raise ValueError("update_budget needs at least one budget field (e.g. updated_at)")
    async with transaction() as conn:
        updated = (await conn.execute(stmt.values(**values))).rowcount
        if updated and categories is not None:
            await conn.execute(delete(a).where(a.c.budget_id == budget_id))
            allocations = allocation_rows(budget_id, categories)
            if allocations:
                await conn.execute(insert(a), allocations)
    return updated


async def delete_budget(budget_id: str, book_id: str) -> int:
    """Delete a budget (its allocations cascade; a parent's rolled_over_to pointing at it is cleared)."""
    return await execute(delete(b).where(b.c.id == budget_id, b.c.book_id == book_id))


# The one-time notification flag claimed per budget ("ending soon" is guarded per person by its notice).
_FLAGS = {"started_notified"}


async def claim_flag(budget_id: str, flag: str, now: datetime) -> bool:
    """Atomically set a one-time notification flag; False if it was already set."""
    assert flag in _FLAGS
    stmt = update(b).where(b.c.id == budget_id, b.c[flag].is_(False)).values({flag: True, f"{flag}_at": now})
    return await execute(stmt) > 0


async def claim_auto_create(budget_id: str, now: datetime, stale_before: datetime) -> bool:
    """Claim the right to create budget_id's next budget (stale claims expire)."""
    stmt = update(b).where(b.c.id == budget_id, or_(b.c.auto_create_claimed_at.is_(None),
                                                     b.c.auto_create_claimed_at < stale_before))
    return await execute(stmt.values(auto_create_claimed_at=now)) > 0


async def release_auto_create(budget_id: str) -> None:
    await execute(update(b).where(b.c.id == budget_id).values(auto_create_claimed_at=None))


async def set_rolled_over(budget_id: str, child_id: str) -> None:
    await execute(update(b).where(b.c.id == budget_id).values(rolled_over_to=child_id))
