"""Accounts: where a book's money is (spec: docs/superpowers/specs/2026-12-11-accounts-design.md).

A personal book has the person's accounts (cash, mobile wallets, banks); a family book has its wallet, one account of
kind family_wallet per currency, created on demand. Every entry is on an account of its book in its currency.

An entry created without an account (API clients, tests) gets `default_account`: in a personal book the last used
account in that currency, else the first by position, else a new "Cash" account; in a family book the wallet. Accounts
made here are race-safe: the insert does nothing on a unique-index conflict and the row is selected again.
"""
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql.db import execute, fetch_all, fetch_one, fetch_value
from sql.docs import row_to_doc
from sql.tables import accounts as a, books

DEFAULT_CASH_NAME = "Cash"
FAMILY_WALLET_NAME = "Family wallet"


def _next_position(book_id: str):
    """The position after the book's last account (a scalar subquery, evaluated in the insert)."""
    return (select(func.coalesce(func.max(a.c.position) + 1, 0)).where(a.c.book_id == book_id)).scalar_subquery()


async def family_wallet(book_id: str, currency: str) -> str:
    """The id of the family book's wallet in `currency`, created when it has none."""
    found = select(a.c.id).where(a.c.book_id == book_id, a.c.currency == currency, a.c.kind == "family_wallet")
    wallet = await fetch_value(found)
    if wallet:
        return wallet
    await execute(pg_insert(a).values(id=str(uuid.uuid4()), book_id=book_id, kind="family_wallet",
                                      name=FAMILY_WALLET_NAME, currency=currency, position=_next_position(book_id))
                  # The predicate must be a literal for Postgres to match it to the partial unique index.
                  .on_conflict_do_nothing(index_elements=[a.c.book_id, a.c.currency],
                                          index_where=text("kind = 'family_wallet'")))
    return await fetch_value(found)


async def default_account(book_id: str, currency: str) -> str:
    """The account a new entry in `book_id` and `currency` goes on when none was given.

    Personal book: the non-archived account in that currency used last (largest last_used_at), else the first by
    position, else a new "Cash" account (kind cash). Family book: the family wallet in that currency."""
    if await fetch_value(select(books.c.kind).where(books.c.id == book_id)) == "family":
        return await family_wallet(book_id, currency)
    found = (select(a.c.id).where(a.c.book_id == book_id, a.c.currency == currency, a.c.archived_at.is_(None))
             .order_by(a.c.last_used_at.desc().nulls_last(), a.c.position, a.c.id).limit(1))
    account = await fetch_value(found)
    if account:
        return account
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
