"""The questions the chat's look-ups ask about one book's entries (chat_lookups): which entries match, how many and what
they come to, and the same in groups. Moves between accounts are never in an answer.

Every statement goes through `_where`, so the list, the totals and the groups are always of the same entries.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import exists, func, select

from sql.db import fetch_all, fetch_one
from sql.tables import family_members as fm, transaction_beneficiaries as tb, transactions as t
from sql.transactions import _FROM, _MAIN_NAME, _SUB_NAME, NOT_TRANSFER, _filtered, _matches
from tz_utils import day_bounds


_tag = tb.alias("lookup_tag")  # the filter's own: shares() joins the table itself to read everyone an entry was for


@dataclass(frozen=True)
class EntryFilter:
    """Which entries of the book; None: any. The dates are whole days, both included."""
    book_id: str
    type_: Optional[str] = None                       # "inflow" | "outflow"
    category_ids: Optional[Tuple[str, ...]] = None    # subs
    currency: Optional[str] = None
    min_amount: Optional[Decimal] = None
    max_amount: Optional[Decimal] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    text: Optional[str] = None
    text_amount: Optional[Decimal] = None             # the amount `text` is, when it is one
    account_ids: Optional[Tuple[str, ...]] = None     # a personal book's
    added_by: Optional[str] = None                    # a member id
    for_member: Optional[str] = None                  # a member id
    whole_family: bool = False                        # only the entries for nobody in particular


def _where(stmt, f: EntryFilter):
    """`stmt` (from _FROM) with the filter's conditions."""
    if not f.book_id:
        raise ValueError("a look-up needs its book")  # without one the query would read everybody's
    start = day_bounds(f.date_from, f.date_from)[0] if f.date_from else None
    end = day_bounds(f.date_to, f.date_to)[1] if f.date_to else None
    stmt = _filtered(stmt, f.book_id, f.type_, f.currency, start, end, None).where(NOT_TRANSFER)
    if f.category_ids is not None:
        stmt = stmt.where(t.c.category_id.in_(f.category_ids))
    if f.min_amount is not None:
        stmt = stmt.where(t.c.amount >= f.min_amount)
    if f.max_amount is not None:
        stmt = stmt.where(t.c.amount <= f.max_amount)
    if f.text is not None:
        # Never by an account's name: in a family book it would tell which account a member paid from, and in a personal
        # one "cash" would add up everything on the account Cash (there is a filter for the account).
        stmt = stmt.where(_matches(f.text, f.text_amount, None))
    if f.account_ids is not None:
        stmt = stmt.where(t.c.account_id.in_(f.account_ids))
    if f.added_by is not None:
        stmt = stmt.where(t.c.added_by_member_id == f.added_by)
    tagged = exists().where(_tag.c.transaction_id == t.c.id)
    if f.for_member is not None:
        stmt = stmt.where(tagged.where(_tag.c.member_id == f.for_member))
    if f.whole_family:
        stmt = stmt.where(~tagged)
    return stmt


_ENTRY = (t.c.id, t.c.date, t.c.created_at, t.c.type, t.c.currency, t.c.amount, t.c.description, t.c.account_id,
          t.c.added_by_member_id, _MAIN_NAME.label("main_category"), _SUB_NAME.label("sub_category"))


async def totals(f: EntryFilter) -> List[Dict[str, Any]]:
    """Per currency and type: total (Decimal) and count."""
    stmt = select(t.c.currency, t.c.type, func.sum(t.c.amount).label("total"), func.count().label("count"))
    return await fetch_all(_where(stmt.select_from(_FROM), f).group_by(t.c.currency, t.c.type))


async def entries(f: EntryFilter, sort: str, limit: int) -> List[Dict[str, Any]]:
    """The first `limit` entries: "newest" or "oldest" first, or "largest": the largest of each currency, then the
    second largest of each, and so on (amounts in different currencies can't be compared)."""
    newest = (t.c.date.desc(), t.c.created_at.desc(), t.c.id.desc())
    stmt = _where(select(*_ENTRY).select_from(_FROM), f)
    if sort == "largest":
        rank = func.row_number().over(partition_by=t.c.currency, order_by=(t.c.amount.desc(), *newest))
        stmt = stmt.order_by(rank, func.count().over(partition_by=t.c.currency).desc(), t.c.currency)
    elif sort == "oldest":
        stmt = stmt.order_by(t.c.date, t.c.created_at, t.c.id)
    else:
        stmt = stmt.order_by(*newest)
    return await fetch_all(stmt.limit(limit))


_GROUPS = {
    "category": (_MAIN_NAME.label("main_category"), _SUB_NAME.label("sub_category")),
    "main_category": (_MAIN_NAME.label("main_category"),),
    "month": (func.to_char(t.c.date, "YYYY-MM").label("month"),),
    "day": (func.to_char(t.c.date, "YYYY-MM-DD").label("day"),),
    "account": (t.c.account_id,),
}


async def groups(f: EntryFilter, by: str) -> List[Dict[str, Any]]:
    """Per currency, type and group (a key of _GROUPS, whose columns each row has): total (Decimal) and count."""
    keys = _GROUPS[by]
    # The labels, not the expressions: to_char's format is a bound parameter, a different one each time it is written.
    grouped = [k.name for k in keys]
    stmt = select(t.c.currency, t.c.type, *keys, func.sum(t.c.amount).label("total"), func.count().label("count"))
    return await fetch_all(_where(stmt.select_from(_FROM), f).group_by(t.c.currency, t.c.type, *grouped))


async def shares(f: EntryFilter) -> List[Dict[str, Any]]:
    """The entries as families.breakdown.entry_shares takes them (sql.families.outflow_shares, with this filter): one row
    per entry and member it was for, `member_id` None for a Whole-family entry, an entry's members in join order."""
    whom = _FROM.outerjoin(tb, tb.c.transaction_id == t.c.id).outerjoin(fm, fm.c.id == tb.c.member_id)
    stmt = _where(select(*_ENTRY, tb.c.member_id).select_from(whom), f)
    return await fetch_all(stmt.order_by(t.c.id, fm.c.joined_at, fm.c.id))


async def first_and_last(book_id: str) -> Optional[Tuple[date, date]]:
    """The days of the book's first and last entry, None when it has none."""
    row = await fetch_one(_where(select(func.min(t.c.date).label("first"), func.max(t.c.date).label("last"))
                                 .select_from(_FROM), EntryFilter(book_id)))
    return (row["first"].date(), row["last"].date()) if row and row["first"] else None


async def used_categories(book_id: str) -> Sequence[Tuple[str, str]]:
    """(main, sub) names of the categories the book's entries have, by name."""
    rows = await fetch_all(_where(select(*_GROUPS["category"]).select_from(_FROM), EntryFilter(book_id))
                           .distinct().order_by("main_category", "sub_category"))
    return [(r["main_category"], r["sub_category"]) for r in rows]
