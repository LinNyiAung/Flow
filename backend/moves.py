"""Money moves between accounts (spec: docs/superpowers/specs/2026-12-11-accounts-design.md, "Moves").

A move is a money_moves row with two linked legs sharing its id as move_id: an outflow on the source account and an
inflow on the destination account, with the same date, currency, amount and description. Each side is the caller's own
account or the wallet (family_wallet account) of the family they are an active member of; at least one side is personal,
the two sides differ and are in the same currency.

- kind own_accounts: both sides personal. Both legs are in the personal book, in the "Between my accounts" categories.
- kind family_wallet: one personal side and one wallet. One leg in each book, in the family wallet transfer categories;
  the family leg records the caller as who added it.

A move only moves money between balances: every income and spending figure leaves rows with a move_id out, the
accounts' balances count them. There is no insufficient-money check: a balance may go below zero.

Money never appears or disappears: the move and both legs are written, and removed, together in one database
transaction while holding the money locks of the books involved (utils.get_books_money_locks: the in-process locks
first, then the transaction, then the row locks, each in sorted id order so two moves between the same books can't
deadlock). The accounts are read again under the locks, so a change made while waiting is honoured.

Refusals are HTTPException(status, {"code", "message"}) in the caller's language: the move codes as in families.book,
account_not_found and account_archived as in accounts.errors.
"""
import uuid
from datetime import UTC, datetime
from typing import Any, Dict, Iterable, Optional, Tuple

from fastapi import BackgroundTasks, HTTPException

from accounts.errors import refuse as refuse_account
from budget_service import update_relevant_budgets
from category_defaults import OWN_MOVE_KEYS, TRANSFER_KEYS
from families.book import Book, get_book, refuse, require_writable
from sql import accounts as accounts_db
from sql import books as books_db
from sql import transactions as transactions_db
from sql.categories import load_index
from tz_utils import as_wall_clock
from utils import get_books_money_locks


async def _family_book(person: dict) -> Optional[Book]:
    """The caller's own family book (whatever X-Book says), or None outside a family."""
    try:
        return await get_book(person, "family")
    except HTTPException:
        return None


FAMILY_WALLET = "family_wallet"  # in place of an account id: the caller's family wallet in the other side's currency


async def _resolve(person: dict, from_id: str, to_id: str) -> Tuple[Dict[str, Any], Dict[str, Any], Optional[Book]]:
    """The two accounts of a move and the family book when one of them is its wallet, or the refusal.

    A side is an account id, or "family_wallet" for the caller's family wallet in the other side's currency, which is
    made when the family has none in it yet (the same get-or-create a family entry uses, sql.accounts.family_wallet).

    404 account_not_found for an account that isn't the caller's own or their family's wallet; 422 move_invalid when
    both are wallets or the same account; 422 move_currency_mismatch; 422 account_archived for an archived
    destination; 403 family_read_only when the family is read-only."""
    book = await _family_book(person)
    sides = []
    for account_id in (from_id, to_id):
        if account_id == FAMILY_WALLET:
            if book is None:
                refuse_account(person, 404, "account_not_found")
            sides.append(None)
            continue
        account = await accounts_db.get_account(account_id)
        mine = account is not None and account["book_id"] == person["personal_book_id"]
        wallet = (account is not None and book is not None and account["book_id"] == book.id
                  and account["kind"] == "family_wallet")
        if not (mine or wallet):
            refuse_account(person, 404, "account_not_found")
        sides.append(account)
    if sides == [None, None]:
        refuse(person, 422, "move_invalid")  # wallet to wallet
    for i, account in enumerate(sides):
        if account is None:
            other = sides[1 - i]
            if other["book_id"] != person["personal_book_id"]:
                refuse(person, 422, "move_invalid")  # wallet to wallet
    source, destination = sides
    known = [a for a in sides if a is not None]
    wallets = [a for a in known if a["book_id"] != person["personal_book_id"]]
    if len(wallets) == 2 or (len(known) == 2 and source["_id"] == destination["_id"]):
        refuse(person, 422, "move_invalid")
    if len(known) == 2 and source["currency"] != destination["currency"]:
        refuse(person, 422, "move_currency_mismatch")
    if destination is not None and destination["archived_at"] is not None:
        refuse_account(person, 422, "account_archived")
    if wallets or len(known) == 1:
        require_writable(book)
    if len(known) == 1:  # the wallet in the personal side's currency, made when there is none
        wallet = await accounts_db.get_account(await accounts_db.family_wallet(book.id, known[0]["currency"]))
        sides = [wallet if a is None else a for a in sides]
        source, destination = sides
    return source, destination, book


def _refresh(background_tasks: BackgroundTasks, legs: Iterable[Dict[str, Any]]) -> None:
    """Budgets of the books involved in the background, as for a normal entry (a move is never budget spending, but
    the budgets are recomputed the same way)."""
    for leg in legs:
        background_tasks.add_task(update_relevant_budgets, leg["book_id"], leg["date"], leg["currency"])


async def create_move(person: dict, from_id: str, to_id: str, amount: float, date: datetime,
                      description: Optional[str], background_tasks: BackgroundTasks) -> Dict[str, str]:
    """Move `amount` out of the account `from_id` into the account `to_id`; see the module docstring."""
    source, destination, _ = await _resolve(person, from_id, to_id)
    move_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    when = as_wall_clock(date)  # the local date and time, no timezone
    note = (description or "").strip() or None
    index = await load_index()

    async with get_books_money_locks((source["book_id"], destination["book_id"])):
        # Under the locks: the same checks again (an account archived, or the family left, while waiting).
        source, destination, book = await _resolve(person, from_id, to_id)
        own = source["book_id"] == destination["book_id"]
        keys = OWN_MOVE_KEYS if own else TRANSFER_KEYS

        def leg(account: Dict[str, Any], type_: str) -> Dict[str, Any]:
            category = index.by_key(keys[type_])
            family = book is not None and account["book_id"] == book.id
            return {"_id": str(uuid.uuid4()), "book_id": account["book_id"], "account_id": account["_id"],
                    "type": type_, "category_id": category.id, "main_category": index.main_of(category.id).name,
                    "sub_category": category.name, "date": when, "description": note, "amount": amount,
                    "currency": source["currency"], "created_at": now, "updated_at": now, "recurrence": None,
                    "move_id": move_id, "added_by_member_id": book.member["id"] if family else None}

        out_leg, in_leg = leg(source, "outflow"), leg(destination, "inflow")
        await transactions_db.insert_move(move_id, "own_accounts" if own else "family_wallet", person["_id"])
        await transactions_db.insert_transaction(out_leg)
        await transactions_db.insert_transaction(in_leg)
        await accounts_db.touch_last_used(a["_id"] for a in (source, destination)
                                          if a["book_id"] == person["personal_book_id"])

    for book_id in {source["book_id"], destination["book_id"]}:
        await books_db.mark_ai_data_stale(book_id)
    _refresh(background_tasks, (out_leg, in_leg))
    return {"move_id": move_id, "kind": "own_accounts" if own else "family_wallet",
            "out_transaction_id": out_leg["_id"], "in_transaction_id": in_leg["_id"]}


async def undo_move(person: dict, move_id: str, background_tasks: BackgroundTasks) -> Dict[str, str]:
    """Remove a move and both its legs, in one database transaction under the money locks of the books involved.

    Only the person who made it may undo it (403 not_allowed, admins included). A family payment is undone by deleting
    its bill entry (409 move_is_payment). Both legs must exist: if one is gone (e.g. the family was deleted, which
    removes the wallet leg while the personal leg stays in the mover's history), 409 move_gone and nothing is deleted.
    A move with the family wallet also needs the mover to still be an active member of that family, and the family to
    be writable (403 not_allowed / family_read_only). Never refused for lack of money."""
    move = await transactions_db.get_move(move_id)
    if move is None:
        refuse(person, 404, "move_not_found")
    if move["created_by"] != person["_id"]:
        refuse(person, 403, "not_allowed")
    if move["kind"] == "family_payment":
        refuse(person, 409, "move_is_payment")
    legs = await transactions_db.move_legs(move_id)
    if len(legs) < 2:
        refuse(person, 409, "move_gone")
    if move["kind"] == "family_wallet":
        book = await _family_book(person)
        family_leg = next((x for x in legs if x["book_id"] != person["personal_book_id"]), None)
        if book is None or family_leg is None or family_leg["book_id"] != book.id:
            refuse(person, 403, "not_allowed")  # a family the caller is no longer in
        require_writable(book)

    async with get_books_money_locks(x["book_id"] for x in legs):  # one transaction: both legs or neither
        legs = await transactions_db.move_legs(move_id)
        if not legs and await transactions_db.get_move(move_id) is None:
            refuse(person, 404, "move_not_found")  # undone meanwhile
        if len(legs) < 2:
            refuse(person, 409, "move_gone")
        await transactions_db.delete_move(move_id)  # the move row; its legs go with it

    for book_id in {x["book_id"] for x in legs}:
        await books_db.mark_ai_data_stale(book_id)
    _refresh(background_tasks, legs)
    return {"message": "Move undone", "move_id": move_id}
