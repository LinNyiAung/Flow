"""The account an income or spending entry is on: what a create or an edit may name (spec:
docs/superpowers/specs/2026-12-11-accounts-design.md).

Personal book: one of the caller's own accounts, not archived when it is new to the entry, in the entry's currency.
Family book: the family wallet in the entry's currency, or, for a new entry or an edit by the payer (`own_account`),
one of the caller's own personal accounts (not archived, in the entry's currency), which pays the bill: moves.py makes
the payment, the entry itself stays on the wallet.

In a family book the literal FAMILY_WALLET ("family_wallet") names the family wallet in the entry's currency, which is
made when the family has none in it yet (Ruling F-C1, like a move's side in moves.py). A personal book refuses it.
"""
from typing import Any, Dict, Optional

from accounts.errors import refuse
from families.book import Book
from sql import accounts as accounts_db

FAMILY_WALLET = "family_wallet"  # in place of an account id: the family wallet in the entry's currency


async def resolve_wallet(book: Book, account_id: Optional[str], currency: str) -> Optional[str]:
    """`account_id` with the literal FAMILY_WALLET replaced by the family wallet's id in `currency` (created when the
    family has none in it yet); 422 account_invalid for the literal in a personal book. Anything else unchanged."""
    if account_id != FAMILY_WALLET:
        return account_id
    if not book.is_family:
        refuse(book.person, 422, "account_invalid")
    return await accounts_db.family_wallet(book.id, currency)


async def _checked(book: Book, account_id: str, currency: str, own_account: bool = False) -> Dict[str, Any]:
    """The account `account_id` for a new entry (or a moved one) of `book` in `currency`, or the refusal.

    `own_account`: a family book also accepts one of the caller's own personal accounts (a payment from it)."""
    account = await accounts_db.get_account(account_id)
    paying = (own_account and book.is_family and account is not None
              and account["book_id"] == book.person["personal_book_id"])
    if book.is_family and not paying:
        if (account is None or account["book_id"] != book.id or account["kind"] != "family_wallet"
                or account["currency"] != currency):
            refuse(book.person, 422, "account_invalid")
        return account
    if account is None or (account["book_id"] != book.id and not paying):
        refuse(book.person, 422, "account_invalid")
    if account["archived_at"] is not None:
        refuse(book.person, 422, "account_archived")
    if account["currency"] != currency:
        refuse(book.person, 422, "account_currency_mismatch")
    return account


async def for_create(book: Book, account_id: Optional[str], currency: str, own_account: bool = False) -> Optional[str]:
    """The account a new entry names, checked; None when it names none (the book's default account is used).
    `own_account`: a family entry may name one of the caller's own accounts (see _checked)."""
    if not account_id:
        return None
    account_id = await resolve_wallet(book, account_id, currency)
    return (await _checked(book, account_id, currency, own_account))["_id"]


async def pays_from_own(book: Book, account_id: Optional[str]) -> bool:
    """True when a (checked) account is one of the caller's own named by a family entry, which it pays for."""
    if not book.is_family or not account_id:
        return False
    account = await accounts_db.get_account(account_id)
    return account is not None and account["book_id"] != book.id


async def for_update(book: Book, entry: Dict[str, Any], account_id: Optional[str], currency: str) -> Optional[str]:
    """The account an edited entry moves to, checked; None when it stays where it is.

    An entry keeps its account when the request names none or the one it is on, even an archived one. Moving it checks
    the target like a new entry. A new currency needs an account in it: a personal entry is refused
    (account_currency_mismatch); a family entry moves to the family wallet in the new currency."""
    current = entry["account_id"]
    account_id = await resolve_wallet(book, account_id, currency)
    if account_id and account_id != current:
        return (await _checked(book, account_id, currency))["_id"]
    if currency != (entry.get("currency") or "usd"):
        if book.is_family:
            return await accounts_db.family_wallet(book.id, currency)
        account = await accounts_db.get_account(current)
        if account["currency"] != currency:
            refuse(book.person, 422, "account_currency_mismatch")
    return None
