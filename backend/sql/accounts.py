"""Accounts: where a book's money is (spec: docs/superpowers/specs/2026-12-11-accounts-design.md).

A personal book has the person's accounts (cash, mobile wallets, banks); a family book has its wallet, one account of
kind family_wallet per currency, created on demand. Every entry is on an account of its book in its currency.

An entry created without an account (API clients, tests) gets `default_account`: in a personal book the last used
account in that currency, else the first by position, else a new "Cash" account; in a family book the wallet. Accounts
made here are race-safe: the insert does nothing on a unique-index conflict and the row is selected again.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import Date, case, cast, delete, exists, func, insert, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

import currency_list
from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction
from sql.docs import row_to_doc, transaction_doc
from sql.tables import accounts as a, books, money_moves, transactions as t

DEFAULT_CASH_NAME = "Cash"
FAMILY_WALLET_NAME = "Family wallet"


def _next_position(book_id: str):
    """The position after the book's last account (a scalar subquery, evaluated in the insert)."""
    return (select(func.coalesce(func.max(a.c.position) + 1, 0)).where(a.c.book_id == book_id)).scalar_subquery()


async def family_wallet(book_id: str, currency: str) -> str:
    """The id of the family book's wallet in `currency`, created when it has none (not in a switched-off currency:
    CurrencyNotAvailable)."""
    found = select(a.c.id).where(a.c.book_id == book_id, a.c.currency == currency, a.c.kind == "family_wallet")
    wallet = await fetch_value(found)
    if wallet:
        return wallet
    if not currency_list.is_active(currency):
        raise currency_list.CurrencyNotAvailable(currency)
    await execute(pg_insert(a).values(id=str(uuid.uuid4()), book_id=book_id, kind="family_wallet",
                                      name=FAMILY_WALLET_NAME, currency=currency, position=_next_position(book_id))
                  # The predicate must be a literal for Postgres to match it to the partial unique index.
                  .on_conflict_do_nothing(index_elements=[a.c.book_id, a.c.currency],
                                          index_where=text("kind = 'family_wallet'")))
    return await fetch_value(found)


async def default_account(book_id: str, currency: str) -> str:
    """The account a new entry in `book_id` and `currency` goes on when none was given.

    Personal book: the non-archived account in that currency used last (largest last_used_at), else the first by
    position, else a new "Cash" account (kind cash). Family book: the family wallet in that currency. A switched-off currency with
    no account to use raises CurrencyNotAvailable instead of opening one."""
    if await fetch_value(select(books.c.kind).where(books.c.id == book_id)) == "family":
        return await family_wallet(book_id, currency)
    found = (select(a.c.id).where(a.c.book_id == book_id, a.c.currency == currency, a.c.archived_at.is_(None))
             .order_by(a.c.last_used_at.desc().nulls_last(), a.c.position, a.c.id).limit(1))
    account = await fetch_value(found)
    if account:
        return account
    if not currency_list.is_active(currency):
        raise currency_list.CurrencyNotAvailable(currency)  # no new account in a switched-off currency
    await execute(pg_insert(a).values(id=str(uuid.uuid4()), book_id=book_id, kind="cash", name=DEFAULT_CASH_NAME,
                                      currency=currency, position=_next_position(book_id))
                  .on_conflict_do_nothing(index_elements=[a.c.book_id, a.c.currency, func.lower(a.c.name)],
                                          index_where=text("archived_at IS NULL")))
    return await fetch_value(found)


async def get_account(account_id: str) -> Optional[Dict[str, Any]]:
    return row_to_doc(await fetch_one(select(a).where(a.c.id == account_id)))


async def list_accounts(book_id: str) -> List[Dict[str, Any]]:
    """Every account of the book, archived ones included, in display order."""
    rows = await fetch_all(select(a).where(a.c.book_id == book_id).order_by(a.c.position, a.c.created_at, a.c.id))
    return [row_to_doc(r) for r in rows]


# ------------------------------------------------------------------ balances
def _signed():
    """An entry's effect on its account: + for an inflow, - for an outflow."""
    return case((t.c.type == "inflow", t.c.amount), else_=-t.c.amount)


async def account_balances(book_id: str) -> Dict[str, Decimal]:
    """{account id: opening balance + every entry on it (legs included)} for each account of the book, archived ones
    too, in one grouped query."""
    stmt = (select(a.c.id.label("id"), (a.c.opening_balance + func.coalesce(func.sum(_signed()), 0)).label("balance"))
            .select_from(a.outerjoin(t, t.c.account_id == a.c.id)).where(a.c.book_id == book_id).group_by(a.c.id))
    return {row["id"]: row["balance"] for row in await fetch_all(stmt)}


async def currency_balances(book_id: str) -> Dict[str, Decimal]:
    """{currency: the sum of the book's account balances in it}: includes currencies that have accounts but no
    entries."""
    per_account = (select(a.c.currency.label("currency"),
                          (a.c.opening_balance + func.coalesce(func.sum(_signed()), 0)).label("balance"))
                   .select_from(a.outerjoin(t, t.c.account_id == a.c.id)).where(a.c.book_id == book_id)
                   .group_by(a.c.id, a.c.currency, a.c.opening_balance).subquery())
    stmt = (select(per_account.c.currency, func.sum(per_account.c.balance).label("balance"))
            .group_by(per_account.c.currency))
    return {row["currency"]: row["balance"] for row in await fetch_all(stmt)}


async def account_balance(account_id: str) -> Decimal:
    stmt = (select(a.c.opening_balance + func.coalesce(func.sum(_signed()), 0))
            .select_from(a.outerjoin(t, t.c.account_id == a.c.id)).where(a.c.id == account_id)
            .group_by(a.c.id))
    return (await fetch_value(stmt)) or Decimal("0.00")


async def has_entries(account_id: str) -> bool:
    return bool(await fetch_value(select(exists().where(t.c.account_id == account_id))))


# ------------------------------------------------------------------ figures of a period
async def period_figures(book_id: str, start: datetime, end: datetime,
                         account_id: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """{account id: figures of the inclusive naive window} for every account of the book (only `account_id` when one is
    given), in one grouped query:
    start_balance, income, spending, moved_in, moved_out, paid_for_family, end_balance (Decimal), income_count,
    spending_count. Move legs are never income or spending; an outgoing family_payment leg is paid_for_family."""
    inside = t.c.date.between(start, end)
    entry, leg = inside & t.c.move_id.is_(None), inside & t.c.move_id.is_not(None)
    money_in, money_out = t.c.type == "inflow", t.c.type == "outflow"
    family_bill = func.coalesce(money_moves.c.kind, "") == "family_payment"

    def total(condition, value=t.c.amount):
        return func.coalesce(func.sum(value).filter(condition), 0)

    stmt = (select(a.c.id.label("id"),
                   (a.c.opening_balance + total(t.c.date < start, _signed())).label("start_balance"),
                   total(entry & money_in).label("income"),
                   total(entry & money_out).label("spending"),
                   total(leg & money_in).label("moved_in"),
                   total(leg & money_out & ~family_bill).label("moved_out"),
                   total(leg & money_out & family_bill).label("paid_for_family"),
                   (a.c.opening_balance + total(t.c.date <= end, _signed())).label("end_balance"),
                   func.count(t.c.id).filter(entry & money_in).label("income_count"),
                   func.count(t.c.id).filter(entry & money_out).label("spending_count"))
            .select_from(a.outerjoin(t, t.c.account_id == a.c.id)
                         .outerjoin(money_moves, money_moves.c.id == t.c.move_id))
            .where(a.c.book_id == book_id).group_by(a.c.id))
    if account_id is not None:
        stmt = stmt.where(a.c.id == account_id)
    return {row["id"]: {k: v for k, v in row.items() if k != "id"} for row in await fetch_all(stmt)}


async def daily_changes(account_id: str, start: datetime, end: datetime) -> List[Tuple[date, Decimal]]:
    """(day, the sum of the account's entries on it) for each day of the window that has an entry, oldest first."""
    day = cast(t.c.date, Date)
    stmt = (select(day.label("day"), func.sum(_signed()).label("change"))
            .where(t.c.account_id == account_id, t.c.date.between(start, end)).group_by(day).order_by(day))
    return [(row["day"], row["change"]) for row in await fetch_all(stmt)]


# ------------------------------------------------------------------ writes
async def create_account(book_id: str, kind: str, name: str, currency: str, opening_balance: Decimal) -> str:
    """Insert a personal account at the end of the book's list; IntegrityError when the name is taken (see
    uq_accounts_book_name)."""
    account_id = str(uuid.uuid4())
    await execute(insert(a).values(id=account_id, book_id=book_id, kind=kind, name=name, currency=currency,
                                   opening_balance=opening_balance, position=_next_position(book_id)))
    return account_id


async def update_account(account_id: str, fields: Dict[str, Any]) -> None:
    """Set columns (name, kind, currency, opening_balance); IntegrityError when the name is taken."""
    await execute(update(a).where(a.c.id == account_id).values(**fields))


async def set_archived(account_id: str, archived: bool) -> None:
    """Archive, or restore; IntegrityError on a restore into a taken name."""
    await execute(update(a).where(a.c.id == account_id).values(archived_at=func.now() if archived else None))


async def touch_last_used(account_ids: Iterable[str]) -> None:
    """Mark personal accounts as used just now (an entry or move was created on them)."""
    ids = list(set(account_ids))
    if ids:
        await execute(update(a).where(a.c.id.in_(ids)).values(last_used_at=func.now()))


async def delete_account(account_id: str) -> int:
    return await execute(delete(a).where(a.c.id == account_id))


async def non_archived_ids(book_id: str) -> List[str]:
    rows = await fetch_all(select(a.c.id).where(a.c.book_id == book_id, a.c.archived_at.is_(None)))
    return [r["id"] for r in rows]


async def set_order(book_id: str, ids: List[str]) -> None:
    """The non-archived accounts take positions 0.. in `ids` order; archived ones follow, keeping their order."""
    archived = await fetch_all(select(a.c.id).where(a.c.book_id == book_id, a.c.archived_at.is_not(None))
                               .order_by(a.c.position, a.c.created_at, a.c.id))
    async with transaction() as conn:
        for position, account_id in enumerate(ids + [r["id"] for r in archived]):
            await conn.execute(update(a).where(a.c.id == account_id).values(position=position))


# ------------------------------------------------------------------ history
async def history(account_id: str, limit: int, before: Optional[Tuple[datetime, datetime, str]],
                  hide_payment_legs: bool) -> List[Dict[str, Any]]:
    """The account's entries newest first (date, created_at, id), each with `running_balance`, the account's balance
    just after it (the opening balance plus every entry up to and including it). `before` is the (date, created_at,
    id) of the last row of the previous page. `hide_payment_legs` leaves out the legs of family_payment moves (the
    family wallet's), which still count in the running balance."""
    from sql.transactions import _select_tx  # here: sql.transactions imports this module for default_account

    opening = select(a.c.opening_balance).where(a.c.id == account_id).scalar_subquery()
    running = (opening + func.sum(_signed()).over(order_by=(t.c.date, t.c.created_at, t.c.id))).label("running_balance")
    payment_leg = exists().where(money_moves.c.id == t.c.move_id, money_moves.c.kind == "family_payment") \
        .label("payment_leg")
    inner = _select_tx().add_columns(running, payment_leg).where(t.c.account_id == account_id).subquery()
    stmt = select(inner)
    if hide_payment_legs:
        stmt = stmt.where(inner.c.payment_leg.is_(False))
    if before is not None:
        stmt = stmt.where(tuple_(inner.c.date, inner.c.created_at, inner.c.id) < tuple_(*before))
    stmt = stmt.order_by(inner.c.date.desc(), inner.c.created_at.desc(), inner.c.id.desc()).limit(limit)
    return [transaction_doc({k: v for k, v in row.items() if k != "payment_leg"}) for row in await fetch_all(stmt)]
