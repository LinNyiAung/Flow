"""Income / expense transactions. An entry a repeat made (or that started it) carries its repeat_id (sql.repeats).

Amounts are exact NUMERIC and always finite and positive (database CHECK), so the
NaN/infinity filters the MongoDB code needed are gone. Sums are exact and returned as float.
"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import Text, case, cast, delete, distinct, exists, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert as pg_insert

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.docs import money, row_to_doc, transaction_doc, transaction_row, wall_bound as _wall
from sql.accounts import default_account
from sql.tables import TS, accounts, books, categories, family_members, money_moves, transactions as t
from tz_utils import as_wall_clock

# An entry is stored with its category's id; the names (English and Myanmar) are read from the category, so a rename
# shows on every entry at once.
_sub = categories.alias("tx_sub")
_main = categories.alias("tx_main")
_FROM = t.join(_sub, _sub.c.id == t.c.category_id).join(_main, _main.c.id == _sub.c.parent_id)
_MAIN_NAME = _main.c.name
_SUB_NAME = _sub.c.name
_NAME_FIELDS = ("main_category", "sub_category", "main_category_id", "main_category_my", "sub_category_my",
                "move_kind")  # labels
MOVE_KIND = select(money_moves.c.kind).where(money_moves.c.id == t.c.move_id).scalar_subquery()


def _select_tx():
    """SELECT of an entry: its columns, with the category names (and the main's id) from the join, and the kind of
    its move (null for an entry that is no leg)."""
    columns = list(t.c)
    columns += [_MAIN_NAME.label("main_category"), _SUB_NAME.label("sub_category"),
                _main.c.id.label("main_category_id"), _main.c.name_my.label("main_category_my"),
                _sub.c.name_my.label("sub_category_my"), MOVE_KIND.label("move_kind")]
    return select(*columns).select_from(_FROM)


# A move of money between accounts (e.g. one of a person's accounts and the family wallet) is a pair of rows (legs)
# with a move_id. It only moves money between two balances, so it is never income or spending: every aggregate below
# leaves it out (the balance adds currency_totals' transfer_in / transfer_out back).
NOT_TRANSFER = t.c.move_id.is_(None)


def _plain(value: Any) -> Any:
    return getattr(value, "value", value)  # str enums (type, currency, frequency) -> str


def _row(doc: Dict[str, Any]) -> Dict[str, Any]:
    if not doc.get("category_id"):
        raise ValueError("a new entry needs its category_id")  # the name columns alone would leave it unlinked
    return {k: _plain(v) for k, v in transaction_row(doc).items() if k not in _NAME_FIELDS}


def _values(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Update fields in document shape -> column values."""
    if ("main_category" in fields or "sub_category" in fields) and not fields.get("category_id"):
        raise ValueError("a changed category needs its category_id")  # names alone would leave the id stale
    values: Dict[str, Any] = {}
    for key, value in fields.items():
        if key in _NAME_FIELDS:
            continue  # labels, not columns: the category_id carries the change
        if key == "amount":
            values["amount"] = money(value)
        elif key == "date":
            values["date"] = as_wall_clock(value)
        else:
            values["id" if key == "_id" else key] = _plain(value)
    return values


# ------------------------------------------------------------------ writes
async def _with_account(doc: Dict[str, Any], defaults: Optional[Dict[Tuple[str, str], str]] = None) -> Dict[str, Any]:
    """A new entry without an account goes on its book's default account in its currency (sql.accounts); the doc is
    updated in place, so the caller sees the account used. `defaults` caches the default per (book, currency) over
    one batch."""
    if not doc.get("account_id"):
        key = (doc["book_id"], _plain(doc.get("currency") or "usd"))
        defaults = {} if defaults is None else defaults
        if key not in defaults:
            defaults[key] = await default_account(*key)
        doc["account_id"] = defaults[key]
    return doc


async def insert_transaction(doc: Dict[str, Any]) -> bool:
    """Insert; False if a transaction with this id already exists (idempotent recurring inserts)."""
    stmt = pg_insert(t).values(**_row(await _with_account(doc))).on_conflict_do_nothing(index_elements=[t.c.id])
    return await execute(stmt) == 1


async def insert_many(docs: List[Dict[str, Any]]) -> None:
    """All-or-nothing batch insert."""
    if docs:
        async with transaction() as conn:
            defaults: Dict[Tuple[str, str], str] = {}
            rows = [_row(await _with_account(d, defaults)) for d in docs]
            await conn.execute(insert(t), rows)


async def insert_move(move_id: str, kind: str, created_by: Optional[str]) -> None:
    """The money_moves row of a new move; its legs are inserted after it, in the same transaction."""
    await execute(insert(money_moves).values(id=move_id, kind=kind, created_by=created_by))


async def update_transaction(transaction_id: str, book_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Apply fields; returns the updated transaction (None if it no longer exists)."""
    stmt = update(t).where(t.c.id == transaction_id, t.c.book_id == book_id).values(**_values(fields)).returning(t.c.id)
    if await write_returning(stmt) is None:
        return None
    return await get_transaction(transaction_id, book_id)  # read back with the category names


async def delete_transaction(transaction_id: str, book_id: str) -> int:
    return await execute(delete(t).where(t.c.id == transaction_id, t.c.book_id == book_id))


async def delete_move(move_id: str) -> None:
    """Delete a move: its money_moves row, and with it (ON DELETE CASCADE) every leg."""
    await execute(delete(money_moves).where(money_moves.c.id == move_id))


async def prune_empty_moves() -> int:
    """Delete the moves with no entry left (no leg, and no bill they paid): the people or families whose books had them
    were deleted. A move is written in one transaction with its legs, so none is caught half made."""
    return await execute(delete(money_moves).where(
        ~exists().where(t.c.move_id == money_moves.c.id), ~exists().where(t.c.paid_by_move_id == money_moves.c.id)))


# ------------------------------------------------------------------ reads
async def get_transaction(transaction_id: str, book_id: str) -> Optional[Dict[str, Any]]:
    """The transaction, only if it is in `book_id` (always given: an entry is read through its book)."""
    stmt = _select_tx().where(t.c.id == transaction_id, t.c.book_id == book_id)
    return transaction_doc(await fetch_one(stmt))


async def get_move(move_id: str) -> Optional[Dict[str, Any]]:
    """The money_moves row ({"id", "kind", "created_by", ...}), or None."""
    return row_to_doc(await fetch_one(select(money_moves).where(money_moves.c.id == move_id)))


async def move_legs(move_id: str) -> List[Dict[str, Any]]:
    """The legs of a move (two, or fewer if one is gone), in a stable order."""
    rows = await fetch_all(_select_tx().where(t.c.move_id == move_id).order_by(t.c.type, t.c.id))
    return [transaction_doc(r) for r in rows]


async def payer_accounts(move_ids: List[str], user_id: str) -> Dict[str, str]:
    """move id -> the account its out-leg is on, for the family_payment moves among `move_ids` made by `user_id`: the one
    place a family payment's personal account is read, and only for the person who paid."""
    stmt = (select(t.c.move_id, t.c.account_id).select_from(t.join(money_moves, money_moves.c.id == t.c.move_id))
            .where(t.c.move_id.in_(move_ids), t.c.type == "outflow", money_moves.c.kind == "family_payment",
                   money_moves.c.created_by == user_id))
    return {r["move_id"]: r["account_id"] for r in await fetch_all(stmt)}


def _filtered(stmt, book_id: Optional[str], type_: Optional[str], currency: Optional[str],
              date_from: Optional[datetime], date_to: Optional[datetime], date_before: Optional[datetime]):
    if book_id is not None:
        stmt = stmt.where(t.c.book_id == book_id)
    if type_ is not None:
        stmt = stmt.where(t.c.type == type_)
    if currency is not None:
        stmt = stmt.where(t.c.currency == currency)
    if date_from is not None:
        stmt = stmt.where(t.c.date >= _wall(date_from))
    if date_to is not None:
        stmt = stmt.where(t.c.date <= _wall(date_to))
    if date_before is not None:
        stmt = stmt.where(t.c.date < _wall(date_before))
    return stmt


def _matches(text: str, amount: Optional[Decimal], accounts_of: Optional[str]):
    """The condition of a search: `text` is in the description, a category name (English or Myanmar) or, among the
    accounts of the book `accounts_of` (None: none), the name of the entry's account, ignoring case; or the entry's
    amount is `amount`. strpos takes the text as it is, so % _ and \\ need no escaping."""
    needle = func.lower(text)
    conds = [func.strpos(func.lower(column), needle) > 0
             for column in (t.c.description, _sub.c.name, _sub.c.name_my, _main.c.name, _main.c.name_my)]
    if accounts_of is not None:
        # The book is named so that only its few accounts are read, not everybody's.
        conds.append(exists().where(accounts.c.id == t.c.account_id, accounts.c.book_id == accounts_of,
                                    func.strpos(func.lower(accounts.c.name), needle) > 0))
    if amount is not None:
        conds.append(t.c.amount == amount)
    return or_(*conds)


async def find_transactions(book_id: str, *, type_: Optional[str] = None, currency: Optional[str] = None,
                            date_from: Optional[datetime] = None, date_to: Optional[datetime] = None,
                            date_before: Optional[datetime] = None, skip: int = 0,
                            limit: Optional[int] = None, include_transfers: bool = True,
                            hide_payment_legs: bool = False, repeat_id: Optional[str] = None,
                            search: Optional[str] = None, search_amount: Optional[Decimal] = None,
                            search_accounts: bool = False) -> List[Dict[str, Any]]:
    """Newest first (date, then created_at, then id: a stable order for skip/limit paging).
    date_from / date_to are inclusive, date_before is exclusive. include_transfers=False leaves the legs of transfers
    out: every income or spending figure (reports, insights, budgets, the chat context) must. hide_payment_legs leaves
    out only the legs of family_payment moves: the family book's list, where the payment is shown as the bill itself.
    repeat_id: only that repeat's entries (the copies it made and its first entry). search: only the entries `_matches`
    finds; search_accounts only for a personal book, since an account's name is private to its person."""
    stmt = _filtered(_select_tx(), book_id, type_, currency, date_from, date_to, date_before)
    if repeat_id is not None:
        stmt = stmt.where(t.c.repeat_id == repeat_id)
    if search is not None:
        stmt = stmt.where(_matches(search, search_amount, book_id if search_accounts else None))
    if not include_transfers:
        stmt = stmt.where(NOT_TRANSFER)
    if hide_payment_legs:
        stmt = stmt.where(func.coalesce(MOVE_KIND, "") != "family_payment")
    stmt = stmt.order_by(t.c.date.desc(), t.c.created_at.desc(), t.c.id.desc()).offset(skip)
    if limit is not None:
        stmt = stmt.limit(limit)
    return [transaction_doc(r) for r in await fetch_all(stmt)]


async def has_transactions_between(book_id: str, start: datetime, end: datetime) -> bool:
    """True when an income or spending entry (not a transfer) is dated within [start, end]."""
    return bool(await fetch_value(select(exists().where(
        t.c.book_id == book_id, t.c.date >= _wall(start), t.c.date <= _wall(end), NOT_TRANSFER))))


async def changed_since(book_id: str, start: datetime, end: datetime, since: datetime) -> bool:
    """True when an income or spending entry (not a transfer) dated within [start, end] was created or edited after
    `since`."""
    return bool(await fetch_value(select(exists().where(
        t.c.book_id == book_id, t.c.date >= _wall(start), t.c.date <= _wall(end), NOT_TRANSFER,
        (t.c.created_at > since) | (t.c.updated_at > since)))))


async def currencies(book_id: str) -> List[str]:
    rows = await fetch_all(select(distinct(t.c.currency).label("c")).where(t.c.book_id == book_id).order_by("c"))
    return [r["c"] for r in rows]


async def count_transactions(book_id: Optional[str]) -> int:
    """Entries in `book_id`; None counts every book's (admin totals), and must be passed explicitly."""
    stmt = select(func.count()).select_from(t)
    if book_id is not None:
        stmt = stmt.where(t.c.book_id == book_id)
    return await fetch_value(stmt)


async def latest_created_at(book_id: str) -> Optional[datetime]:
    return await fetch_value(select(func.max(t.c.created_at)).where(t.c.book_id == book_id))


async def active_user_ids(since: datetime) -> List[str]:
    """People who added a transaction to their personal book since `since` (person ids; family books are left out)."""
    stmt = (select(distinct(books.c.person_id).label("user_id")).select_from(t.join(books, books.c.id == t.c.book_id))
            .where(t.c.created_at >= since, books.c.person_id.isnot(None)))
    return [r["user_id"] for r in await fetch_all(stmt)]


async def added_since(people: Sequence[Tuple[str, datetime]]) -> Set[str]:
    """Of these (person id, instant) pairs, the people who added anything themselves since their instant, whatever date
    it is for: an entry or a move in their personal book, or an entry they recorded in a family's book. What a repeat
    made is nobody's entry: a copy, its payment and a part it was split into have a ":" in their ids
    (recurring_transaction_service.occurrence_id). Nor is the payment of a family bill, which is there as the bill.

    One query for all of them. The two places are asked for apart, each on its own index (book and created_at; the
    member): in one condition Postgres would read everybody's entries of the day for each person."""
    who = (func.unnest(cast([p for p, _ in people], ARRAY(Text)), cast([s for _, s in people], ARRAY(TS)))
           .table_valued("person_id", "since", name="who").render_derived())
    theirs = (t.c.created_at >= who.c.since, func.strpos(t.c.id, ":") == 0,
              func.coalesce(MOVE_KIND, "") != "family_payment")
    personal = exists().where(books.c.person_id == who.c.person_id, t.c.book_id == books.c.id, *theirs)
    family = exists().where(family_members.c.user_id == who.c.person_id, t.c.added_by_member_id == family_members.c.id,
                            *theirs)
    return {r["person_id"] for r in await fetch_all(select(who.c.person_id).where(or_(personal, family)))}


# ------------------------------------------------------------------ aggregates
def _f(value: Any) -> float:
    return float(value or 0)


async def currency_totals(book_id: str, *, currency: Optional[str] = None, date_from: Optional[datetime] = None,
                          date_to: Optional[datetime] = None,
                          hide_payment_legs: bool = False) -> List[Dict[str, Any]]:
    """Per currency with any row: total_inflow, total_outflow, inflow_count, outflow_count, count, amount_sum, min_date
    and max_date over income and spending entries only, plus transfer_in / transfer_out, the sums of the transfer legs
    into and out of the book (hide_payment_legs leaves the legs of family payments out of those two). A currency with
    only transfers has count 0 (and min_date / max_date None)."""
    is_in, is_out = (t.c.type == "inflow") & NOT_TRANSFER, (t.c.type == "outflow") & NOT_TRANSFER
    is_transfer = t.c.move_id.is_not(None)
    if hide_payment_legs:  # the legs of family payments are not "moved" money: the bill itself is the spending
        is_transfer = is_transfer & (func.coalesce(MOVE_KIND, "") != "family_payment")
    stmt = select(
        t.c.currency,
        func.sum(case((is_in, t.c.amount), else_=0)).label("total_inflow"),
        func.sum(case((is_out, t.c.amount), else_=0)).label("total_outflow"),
        func.sum(case(((t.c.type == "inflow") & is_transfer, t.c.amount), else_=0)).label("transfer_in"),
        func.sum(case(((t.c.type == "outflow") & is_transfer, t.c.amount), else_=0)).label("transfer_out"),
        func.count().filter(is_in).label("inflow_count"),
        func.count().filter(is_out).label("outflow_count"),
        func.count().filter(NOT_TRANSFER).label("count"),
        func.sum(t.c.amount).filter(NOT_TRANSFER).label("amount_sum"),
        func.min(t.c.date).filter(NOT_TRANSFER).label("min_date"),
        func.max(t.c.date).filter(NOT_TRANSFER).label("max_date"),
    )
    stmt = _filtered(stmt, book_id, None, currency, date_from, date_to, None).group_by(t.c.currency).order_by(t.c.currency)
    rows = await fetch_all(stmt)
    for r in rows:
        for k in ("total_inflow", "total_outflow", "transfer_in", "transfer_out", "amount_sum"):
            r[k] = _f(r[k])
    return rows


async def category_totals(book_id: str, *, type_: Optional[str] = None, currency: Optional[str] = None,
                          date_from: Optional[datetime] = None, date_to: Optional[datetime] = None,
                          account_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Per (currency, type, category): total and count, largest total first. Each row has category_id, main_category_id
    and the category's current names (main_category, sub_category, main_category_my, sub_category_my). Transfers are
    left out (they are neither income nor spending)."""
    total = func.sum(t.c.amount).label("total")
    stmt = select(t.c.currency, t.c.type, t.c.category_id, _main.c.id.label("main_category_id"),
                  _MAIN_NAME.label("main_category"), _SUB_NAME.label("sub_category"),
                  _main.c.name_my.label("main_category_my"), _sub.c.name_my.label("sub_category_my"),
                  total, func.count().label("count")).select_from(_FROM)
    stmt = _filtered(stmt, book_id, type_, currency, date_from, date_to, None).where(NOT_TRANSFER)
    if account_id is not None:
        stmt = stmt.where(t.c.account_id == account_id)
    stmt = stmt.group_by(t.c.currency, t.c.type, t.c.category_id, _main.c.id, _MAIN_NAME, _SUB_NAME,
                         _main.c.name_my, _sub.c.name_my)
    stmt = stmt.order_by(total.desc(), _MAIN_NAME, _SUB_NAME)
    rows = await fetch_all(stmt)
    for r in rows:
        r["total"] = _f(r["total"])
    return rows
