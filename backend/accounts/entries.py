"""The account an income or spending entry is on: what a create or an edit may name (spec:
docs/superpowers/specs/2026-12-11-accounts-design.md).

Personal book: one of the caller's own accounts, not archived when it is new to the entry, in the entry's currency.
Family book: the family wallet in the entry's currency (personal accounts pay family bills from Task 5 on).
"""
from typing import Any, Dict, Optional

from accounts.errors import refuse
from families.book import Book
from sql import accounts as accounts_db


async def _checked(book: Book, account_id: str, currency: str) -> Dict[str, Any]:
    """The account `account_id` for a new entry (or a moved one) of `book` in `currency`, or the refusal."""
    account = await accounts_db.get_account(account_id)
    if book.is_family:
        if (account is None or account["book_id"] != book.id or account["kind"] != "family_wallet"
                or account["currency"] != currency):
            refuse(book.person, 422, "account_invalid")
        return account
    if account is None or account["book_id"] != book.id:
        refuse(book.person, 422, "account_invalid")
    if account["archived_at"] is not None:
        refuse(book.person, 422, "account_archived")
    if account["currency"] != currency:
        refuse(book.person, 422, "account_currency_mismatch")
    return account


async def for_create(book: Book, account_id: Optional[str], currency: str) -> Optional[str]:
    """The account a new entry names, checked; None when it names none (the book's default account is used)."""
    if not account_id:
        return None
    return (await _checked(book, account_id, currency))["_id"]


async def for_update(book: Book, entry: Dict[str, Any], account_id: Optional[str], currency: str) -> Optional[str]:
    """The account an edited entry moves to, checked; None when it stays where it is.

    An entry keeps its account when the request names none or the one it is on, even an archived one. Moving it checks
    the target like a new entry. A new currency needs an account in it: a personal entry is refused
    (account_currency_mismatch); a family entry moves to the family wallet in the new currency."""
    current = entry["account_id"]
    if account_id and account_id != current:
        return (await _checked(book, account_id, currency))["_id"]
    if currency != (entry.get("currency") or "usd"):
        if book.is_family:
            return await accounts_db.family_wallet(book.id, currency)
        account = await accounts_db.get_account(current)
        if account["currency"] != currency:
            refuse(book.person, 422, "account_currency_mismatch")
    return None
