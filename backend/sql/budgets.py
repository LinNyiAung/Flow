"""Budgets and their per-category allocations (the old embedded "category_budgets" list).

Documents keep the shape the budget code was written for: a budget dict with a
"category_budgets" list. Writing "category_budgets" replaces the allocation rows in the
same transaction as the budget row.
"""
from datetime import date, datetime, time, timezone, tzinfo
from typing import Any, Collection, Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import Date, Text, case, cast, delete, exists, func, insert, literal_column, null, or_, select, true, union_all, update

from sql.books import books_of
from sql.db import execute, fetch_all, fetch_one, fetch_value, given_rows, transaction
from sql.docs import allocation_rows, budget_doc, budget_row
from sql.tables import budget_allocations as a, budgets as b, categories, notifications as n, transactions as t
from tz_utils import as_calendar_date

_ANY = object()

# A line is stored with its category's id (a main for a main-only line, else a sub); the names (English and Myanmar)
# are read from the category list, so a rename shows on every line at once.
_cat = categories.alias("al_cat")
_par = categories.alias("al_par")
_FROM = a.join(_cat, _cat.c.id == a.c.category_id).outerjoin(_par, _par.c.id == _cat.c.parent_id)
_IS_SUB = _cat.c.parent_id.isnot(None)


def _select_allocations():
    """SELECT of a budget's lines: their columns, with the names, the Myanmar names and the main's id from the join (a
    main-only line has no sub)."""
    columns = [a.c.budget_id, a.c.position, a.c.category_id, a.c.allocated_amount]
    columns += [
        func.coalesce(_par.c.name, _cat.c.name).label("main_category"),
        case((_IS_SUB, _cat.c.name), else_=None).label("sub_category"),
        func.coalesce(_par.c.id, _cat.c.id).label("main_category_id"),
        func.coalesce(_par.c.name_my, _cat.c.name_my).label("main_category_my"),
        case((_IS_SUB, _cat.c.name_my), else_=None).label("sub_category_my"),
    ]
    return select(*columns).select_from(_FROM)


def _values(fields: Dict[str, Any]) -> Dict[str, Any]:
    values = budget_row({k: getattr(v, "value", v) for k, v in fields.items()})
    values.pop("id", None)
    return values


# What the figures count (docs/superpowers/specs/2026-12-13-budget-figures-design.md): the budget's book, outflows in
# its currency that are no move leg, dated within its days (the naive wall-clock range [start 00:00:00, end
# 23:59:59.999999], that is before the midnight after its last day).
_tx_cat = categories.alias("sp_cat")
_COUNTED = (
    (t.c.book_id == b.c.book_id) & (t.c.type == "outflow") & (t.c.currency == b.c.currency) & t.c.move_id.is_(None)
    & (t.c.date >= b.c.start_date) & (t.c.date < b.c.end_date + literal_column("INTERVAL '1 day'"))
)
# An entry belongs to a line when it has the line's category (a sub line), or is under it (a main-only line).
_ON_LINE = or_(_tx_cat.c.id == a.c.category_id, _tx_cat.c.parent_id == a.c.category_id)


async def spend_by_budget(budgets: Sequence[Dict[str, Any]]) -> Dict[str, Tuple[Dict[str, float], float]]:
    """{budget id: ({line category_id: spent}, total spent)} worked out from the entries, in one query for all the
    budgets. A main-only line counts every sub of its main; a sub line only its own. The total counts an entry once, if
    it is on any line (a main line and its own sub line together do not count it twice). Lines and totals with no
    spending are 0.

    The entries are added up per category first, by a lateral subquery: that is worked out one budget at a time, so each
    reads only its own book's entries of its own days. Joined straight to the budgets, Postgres reads everybody's entries
    once some hundreds of budgets are asked for (running_figures)."""
    ids = [bd.get("_id") or bd.get("id") for bd in budgets]
    result: Dict[str, Tuple[Dict[str, float], float]] = {i: ({}, 0.0) for i in ids}
    if not ids:
        return result
    line_type = a.c.category_id.type
    each = (select(t.c.category_id, func.sum(t.c.amount).label("amount")).where(_COUNTED).group_by(t.c.category_id)
            .correlate(b).lateral("sp_each"))
    spent = (select(b.c.id.label("budget_id"), each.c.category_id, _tx_cat.c.parent_id, each.c.amount)
             .select_from(b.join(each, true()).join(_tx_cat, _tx_cat.c.id == each.c.category_id))
             .where(b.c.id.in_(ids)).cte("sp_spent"))
    # Two lines of a budget may share a category: join each budget's distinct categories, not its line rows, or every
    # matching entry would count once per line.
    line_cats = (select(a.c.budget_id, a.c.category_id).where(a.c.budget_id.in_(ids)).distinct().subquery("sp_lines"))
    per_line = (select(spent.c.budget_id, line_cats.c.category_id.label("line"), func.sum(spent.c.amount).label("spent"))
                .select_from(spent.join(line_cats, (line_cats.c.budget_id == spent.c.budget_id)
                                        & or_(spent.c.category_id == line_cats.c.category_id,
                                              spent.c.parent_id == line_cats.c.category_id)))
                .group_by(spent.c.budget_id, line_cats.c.category_id))
    on_any_line = exists().where(a.c.budget_id == spent.c.budget_id, or_(spent.c.category_id == a.c.category_id,
                                                                         spent.c.parent_id == a.c.category_id))
    total = (select(spent.c.budget_id, cast(null(), line_type).label("line"), func.sum(spent.c.amount).label("spent"))
             .where(on_any_line).group_by(spent.c.budget_id))
    for row in await fetch_all(union_all(per_line, total)):
        lines = result[row["budget_id"]][0]
        amount = round(float(row["spent"] or 0), 2)
        if row["line"] is None:
            result[row["budget_id"]] = (lines, amount)
        else:
            lines[row["line"]] = amount
    return result


async def spent_once(book_id: str, budget_ids: Sequence[str]) -> Dict[str, float]:
    """{currency: spent} over these budgets of the book together: an entry that several of them cover counts once (the
    budgets' own totals added up would count it once for each). A currency with no such entry is left out."""
    if not budget_ids:
        return {}
    covered = exists().where(b.c.id.in_(list(budget_ids)), _COUNTED, a.c.budget_id == b.c.id, _ON_LINE)
    rows = await fetch_all(select(t.c.currency, func.sum(t.c.amount).label("spent"))
                           .select_from(t.join(_tx_cat, _tx_cat.c.id == t.c.category_id))
                           .where(t.c.book_id == book_id, covered).group_by(t.c.currency))
    return {r["currency"]: round(float(r["spent"] or 0), 2) for r in rows}


def _attach_figures(doc: Dict[str, Any], line_spent: Dict[str, float], total_spent: float, tz: tzinfo,
                    now: datetime) -> None:
    """Set the figures and the status on a budget document: each line's spent, percentage and is_exceeded first, then
    the totals, then the status (which reads both). None of it is stored."""
    from budget_status import calculate_budget_status, is_budget_active  # the status code sits above the data layer
    for line in doc["category_budgets"]:
        allocated = float(line["allocated_amount"] or 0)
        spent = line_spent.get(line["category_id"], 0.0)
        line["spent_amount"] = spent
        line["percentage_used"] = round(spent / allocated * 100, 2) if allocated > 0 else 0.0
        line["is_exceeded"] = spent > allocated
    total_budget = float(doc["total_budget"] or 0)
    doc["total_spent"] = total_spent
    doc["remaining_budget"] = round(total_budget - total_spent, 2)
    doc["percentage_used"] = round(total_spent / total_budget * 100, 2) if total_budget > 0 else 0.0
    doc["status"] = calculate_budget_status(doc, now, tz, total_budget=total_budget, total_spent=total_spent).value
    doc["is_active"] = is_budget_active(doc, now, tz)


async def _docs(rows: Sequence[Dict[str, Any]], tz: Optional[tzinfo] = None,
                today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Budget documents of the rows: the allocations (one query for all of them), the figures worked out from the entries
    (one query), and the status on the book's day: `tz` for every row, or each distinct book's zone
    (user_zones.book_zone, once per call). `today`: the day a daily job is running for (its own clock) instead of the
    real day."""
    if not rows:
        return []
    from user_zones import book_zone  # imported here: user_zones reads books, families and users through sql
    allocations: Dict[str, List[Dict[str, Any]]] = {r["id"]: [] for r in rows}
    for alloc in await fetch_all(_select_allocations().where(a.c.budget_id.in_(list(allocations)))):
        allocations[alloc["budget_id"]].append(alloc)
    docs = [budget_doc(r, allocations[r["id"]]) for r in rows]
    spend = await spend_by_budget(rows)
    zones: Dict[str, tzinfo] = {}
    now = datetime.now(timezone.utc)
    for doc in docs:
        zone = tz
        if zone is None:
            if doc["book_id"] not in zones:
                zones[doc["book_id"]] = await book_zone(doc["book_id"])
            zone = zones[doc["book_id"]]
        line_spent, total_spent = spend[doc["_id"]]
        at = datetime.combine(today, time(12, 0), tzinfo=zone) if today else now  # noon of that day in the zone
        _attach_figures(doc, line_spent, total_spent, zone, at)
    return docs


async def _list(stmt, tz: Optional[tzinfo] = None, today: Optional[date] = None) -> List[Dict[str, Any]]:
    return await _docs(await fetch_all(stmt), tz, today)


# ------------------------------------------------------------------ reads
async def get_budget(budget_id: str, book_id: str, *, tz: Optional[tzinfo] = None) -> Optional[Dict[str, Any]]:
    """The budget, only if it is in `book_id` (always given: a budget is read through its book). Every read here
    returns documents with their figures and status worked out now, on the book's day (`tz`, default the book's zone)."""
    stmt = select(b).where(b.c.id == budget_id, b.c.book_id == book_id)
    docs = await _list(stmt, tz)
    return docs[0] if docs else None


async def budget_names(book_id: str) -> List[str]:
    """The different names of the book's budgets."""
    return [r["name"] for r in await fetch_all(select(b.c.name).where(b.c.book_id == book_id).distinct())]


async def budget_currency(budget_id: str) -> Optional[str]:
    return await fetch_value(select(b.c.currency).where(b.c.id == budget_id))


async def list_budgets(book_id: str, *, currency: Optional[str] = None, period: Optional[str] = None,
                       tz: Optional[tzinfo] = None) -> List[Dict[str, Any]]:
    """The book's budgets, newest first."""
    stmt = select(b).where(b.c.book_id == book_id)
    if currency is not None:
        stmt = stmt.where(b.c.currency == currency)
    if period is not None:
        stmt = stmt.where(b.c.period == period)
    return await _list(stmt.order_by(b.c.created_at.desc(), b.c.id), tz)


async def budgets_overlapping(book_id: str, start: date, end: date, currency: Optional[str] = None, *,
                              tz: Optional[tzinfo] = None) -> List[Dict[str, Any]]:
    """Budgets whose days overlap the days [start, end] (start == end: budgets running on that day), newest first. A
    datetime counts as its date."""
    start, end = as_calendar_date(start), as_calendar_date(end)
    stmt = select(b).where(b.c.book_id == book_id, b.c.start_date <= end, b.c.end_date >= start)
    if currency is not None:
        stmt = stmt.where(b.c.currency == currency)
    return await _list(stmt.order_by(b.c.created_at.desc(), b.c.id), tz)


async def created_since(book_id: str, start: date, end: date, since: datetime) -> bool:
    """True when a budget whose days overlap [start, end] was created after the instant `since`. A later edit (which
    moves updated_at) does not count. A deleted budget leaves no trace."""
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


async def find_existing_next(book_id: str, parent_id: str, names: Collection[str], period: str, currency: str,
                             first_start: date, last_start: date) -> Optional[Dict[str, Any]]:
    """A child of parent_id, or a budget with one of these names and the same period/currency starting from first_start
    to last_start."""
    row = await fetch_one(select(b.c.id, b.c.parent_budget_id).where(
        b.c.book_id == book_id,
        or_(b.c.parent_budget_id == parent_id,
            b.c.name.in_(names) & (b.c.period == period) & (b.c.currency == currency)
            & b.c.start_date.between(first_start, last_start)),
    ).limit(1))
    return {"_id": row["id"], "parent_budget_id": row["parent_budget_id"]} if row else None


async def starts_of_name(book_id: str, name: str) -> Set[date]:
    """The first days of the book's budgets with this name."""
    rows = await fetch_all(select(b.c.start_date).where(b.c.book_id == book_id, b.c.name == name))
    return {row["start_date"] for row in rows}


async def named_before(book_id: str, name: str, parent_id: Optional[str]) -> Optional[Tuple[str, date]]:
    """(name, first day) of the nearest budget up the series from parent_id that isn't called `name`; None without one. A
    weekly budget keeps a month's name for up to five weeks: looks at most 10 back."""
    for _ in range(10):
        if not parent_id:
            return None
        row = await fetch_one(select(b.c.name, b.c.start_date, b.c.parent_budget_id).where(
            b.c.book_id == book_id, b.c.id == parent_id))
        if not row:
            return None
        if row["name"] != name:
            return row["name"], row["start_date"]
        parent_id = row["parent_budget_id"]
    return None


# Each daily job's question for one book and for many books at once ("who has anything to do?") share their conditions,
# so the two can't drift apart. `today`: a date, or the column with each book's own today.
def _to_roll_over(today) -> Tuple[Any, ...]:
    child = b.alias("child")
    has_child = exists().where(child.c.book_id == b.c.book_id, child.c.parent_budget_id == b.c.id)
    return b.c.auto_create_enabled.is_(True), b.c.end_date < today, ~has_child


def _to_announce(lookback_start, today) -> Tuple[Any, ...]:
    return (b.c.started_notified.is_(False), b.c.start_date >= lookback_start, b.c.start_date <= today,
            b.c.end_date >= today)


async def rollover_candidates(book_id: str, today: date, *, tz: Optional[tzinfo] = None) -> List[Dict[str, Any]]:
    """The book's auto-create budgets whose last day is before `today` and that have no next budget (one with this
    budget as its parent)."""
    today = as_calendar_date(today)
    return await _list(select(b).where(b.c.book_id == book_id, *_to_roll_over(today))
                       .order_by(b.c.end_date, b.c.id), tz, today)


async def _books_where(books: Sequence[Tuple[str, date]], conditions) -> Set[str]:
    """Of these (book id, its today), the books with a budget for which conditions(the today column) holds."""
    who = given_rows("who", {"book_id": Text, "today": Date}, books)
    stmt = select(who.c.book_id).where(exists().where(b.c.book_id == who.c.book_id, *conditions(who.c.today)))
    return {r["book_id"] for r in await fetch_all(stmt)}


async def books_to_roll_over(books: Sequence[Tuple[str, date]]) -> Set[str]:
    """Of these (book id, its today), those with any of rollover_candidates."""
    return await _books_where(books, _to_roll_over)


async def books_to_roll_over_with_ai(books: Sequence[Tuple[str, date]]) -> Set[str]:
    """Of these (book id, its today), those with any of rollover_candidates that asks for the AI's ideas."""
    return await _books_where(books, lambda today: (*_to_roll_over(today), b.c.auto_create_with_ai.is_(True)))


async def books_to_announce(books: Sequence[Tuple[str, date]], lookback_days: int) -> Set[str]:
    """Of these (book id, its today), those with any of now_active_candidates (looking back this many days)."""
    return await _books_where(books, lambda today: _to_announce(today - lookback_days, today))


async def running_figures(books: Sequence[Tuple[str, date, date]]) -> List[Dict[str, Any]]:
    """The budgets of these (book id, first day, last day) that run on any of the book's days, with their figures, in
    three queries for all of them. Without a status: that needs each book's own clock."""
    who = given_rows("who", {"book_id": Text, "first": Date, "last": Date}, books)
    docs = await _list(select(b).select_from(b.join(who, b.c.book_id == who.c.book_id))
                       .where(b.c.start_date <= who.c["last"], b.c.end_date >= who.c["first"]), timezone.utc)
    for doc in docs:
        del doc["status"], doc["is_active"]
    return docs


async def ending_soon_candidates(book_ids: Sequence[str], today: date, window_start: date, window_end: date, *,
                                 tz: Optional[tzinfo] = None) -> List[Dict[str, Any]]:
    """The books' budgets that have started by `today` and whose last day is in [window_start, window_end], whatever
    their stored status: that is kept on the book's clock (a family's owner), so a member behind the owner can still be
    on a budget's last day when it already reads "completed" (the caller checks the dates on the person's calendar)."""
    if not book_ids:
        return []
    return await _list(select(b).where(
        b.c.book_id.in_(list(book_ids)),
        b.c.start_date <= as_calendar_date(today), b.c.end_date >= as_calendar_date(window_start), b.c.end_date <= as_calendar_date(window_end),
    ).order_by(b.c.end_date, b.c.id), tz)


async def people_to_remind_of_end(people: Sequence[Tuple[str, date]], ending_days: int) -> Set[str]:
    """Of these (person id, their today), who has a budget in one of their books that is running on their today, ends
    at most `ending_days` days later and for which they have had no "ending soon": whom
    notification_service.budget_ending_reminders_for_person has something to tell."""
    mine = books_of(given_rows("who", {"subject_id": Text, "today": Date}, people))
    told = exists().where(n.c.user_id == mine.c.person_id, n.c.type == "budget_ending_soon", n.c.budget_id == b.c.id)
    stmt = (select(mine.c.person_id).distinct().select_from(mine.join(b, b.c.book_id == mine.c.book_id))
            .where(b.c.start_date <= mine.c.today, b.c.end_date >= mine.c.today,
                   b.c.end_date <= mine.c.today + ending_days, ~told))
    return {r["person_id"] for r in await fetch_all(stmt)}


async def now_active_candidates(book_id: str, lookback_start: date, today: date, *,
                                tz: Optional[tzinfo] = None) -> List[Dict[str, Any]]:
    """The book's not yet announced budgets that started in [lookback_start, today] and are still running today (by
    their dates; read on `today`, so each one's status is active or exceeded)."""
    today = as_calendar_date(today)
    return await _list(select(b).where(b.c.book_id == book_id, *_to_announce(as_calendar_date(lookback_start), today))
                       .order_by(b.c.start_date, b.c.id), tz, today)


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


async def lock_budget(budget_id: str) -> bool:
    """SELECT ... FOR UPDATE on the budget row (inside transaction()); False when there is no such budget. Serialises a
    limit edit with the alert check (budget_alerts), until the transaction ends."""
    return await fetch_value(select(b.c.id).where(b.c.id == budget_id).with_for_update()) is not None


async def delete_budget(budget_id: str, book_id: str) -> int:
    """Delete a budget (its allocations cascade; its parent, left with no next budget, can be rolled over again)."""
    return await execute(delete(b).where(b.c.id == budget_id, b.c.book_id == book_id))


async def claim_started_notice(budget_id: str) -> bool:
    """Atomically mark the budget as announced ("now active"); False if it was already."""
    stmt = update(b).where(b.c.id == budget_id, b.c.started_notified.is_(False)).values(started_notified=True)
    return await execute(stmt) > 0


async def claim_auto_create(budget_id: str, now: datetime, stale_before: datetime) -> bool:
    """Claim the right to create budget_id's next budget (stale claims expire)."""
    stmt = update(b).where(b.c.id == budget_id, or_(b.c.auto_create_claimed_at.is_(None),
                                                     b.c.auto_create_claimed_at < stale_before))
    return await execute(stmt.values(auto_create_claimed_at=now)) > 0


async def release_auto_create(budget_id: str) -> None:
    await execute(update(b).where(b.c.id == budget_id).values(auto_create_claimed_at=None))
