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

A family payment (kind family_payment, spec "Paying a family entry from your own account") is a move made together with
a family entry: the member's own account to the family wallet, the same amount, currency, date and note as the bill,
which is written on the wallet with paid_by_move_id set. Only the two legs carry move_id, so the bill still counts as
family spending. create_family_payment writes all of it, sync_family_payment mirrors the payer's edits onto the legs
(and moves them with a currency change), drop_family_payment removes the move; each runs inside the caller's
get_books_money_locks block. A payment never touches last_used_at, and undo_move refuses it (the bill is deleted
instead, which removes it).
"""
import uuid
from datetime import UTC, datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException

from accounts import entries as entry_accounts
from accounts.errors import refuse as refuse_account
from category_defaults import OWN_MOVE_KEYS, TRANSFER_KEYS
from families.book import Book, get_book, refuse, require_writable
from families.deletions import record_deletion
from sql import accounts as accounts_db
from sql import books as books_db
from sql import families as families_db
from sql import repeats as repeats_db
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


def _note(description: Optional[str]) -> Optional[str]:
    return (description or "").strip() or None


def _leg(index, keys: Dict[str, str], book_id: str, account_id: str, type_: str, *, move_id: str, when: datetime,
         note: Optional[str], amount: float, currency: str, now: datetime, member_id: Optional[str] = None,
         leg_id: Optional[str] = None) -> Dict[str, Any]:
    """One leg of a move, as an entry row: in the transfer category `keys[type_]`; `member_id` is who added it, for a
    leg in the family book."""
    category = index.by_key(keys[type_])
    return {"_id": leg_id or str(uuid.uuid4()), "book_id": book_id, "account_id": account_id, "type": type_,
            "category_id": category.id, "main_category": index.main_of(category.id).name,
            "sub_category": category.name, "date": when, "description": note, "amount": amount, "currency": currency,
            "created_at": now, "updated_at": now, "move_id": move_id, "added_by_member_id": member_id}


async def resolve_own(person: dict, from_id: str, to_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The two accounts of a move between the caller's own personal accounts, or the refusal: _resolve's, and 422
    move_invalid when a side is the family wallet or any account of a family book. For a move written inside another
    request's locked transaction on the personal book (the batch of entries and moves)."""
    if FAMILY_WALLET in (from_id, to_id):
        refuse(person, 422, "move_invalid")
    source, destination, _ = await _resolve(person, from_id, to_id)
    if person["personal_book_id"] != source["book_id"] or person["personal_book_id"] != destination["book_id"]:
        refuse(person, 422, "move_invalid")
    return source, destination


async def _write_move(person: dict, source: Dict[str, Any], destination: Dict[str, Any], book: Optional[Book],
                      index, *, move_id: str, amount: float, when: datetime, note: Optional[str],
                      now: datetime) -> Tuple[bool, Dict[str, Any], Dict[str, Any]]:
    """Write the move row and both legs, and touch last_used for the personal sides: (own, out leg, in leg). Call
    inside the money locks of the books involved, with the accounts read under them."""
    own = source["book_id"] == destination["book_id"]
    keys = OWN_MOVE_KEYS if own else TRANSFER_KEYS
    common = dict(move_id=move_id, when=when, note=note, amount=amount, currency=source["currency"], now=now)

    def leg(account: Dict[str, Any], type_: str) -> Dict[str, Any]:
        family = book is not None and account["book_id"] == book.id
        return _leg(index, keys, account["book_id"], account["_id"], type_,
                    member_id=book.member["id"] if family else None, **common)

    out_leg, in_leg = leg(source, "outflow"), leg(destination, "inflow")
    await transactions_db.insert_move(move_id, "own_accounts" if own else "family_wallet", person["_id"])
    await transactions_db.insert_transaction(out_leg)
    await transactions_db.insert_transaction(in_leg)
    await accounts_db.touch_last_used(a["_id"] for a in (source, destination)
                                      if a["book_id"] == person["personal_book_id"])
    return own, out_leg, in_leg


def _result(own: bool, out_leg: Dict[str, Any], in_leg: Dict[str, Any]) -> Dict[str, str]:
    return {"move_id": out_leg["move_id"], "kind": "own_accounts" if own else "family_wallet",
            "out_transaction_id": out_leg["_id"], "in_transaction_id": in_leg["_id"]}


async def write_own_move(person: dict, from_id: str, to_id: str, amount: float, date: datetime,
                         description: Optional[str], index, move_id: str) -> Dict[str, str]:
    """One move between two of the caller's own accounts, written inside the caller's locked transaction on the
    personal book (the accounts are read again here, under the lock): the same result as create_move. The caller
    picks the move's id and marks the book's AI data stale."""
    source, destination = await resolve_own(person, from_id, to_id)
    own, out_leg, in_leg = await _write_move(person, source, destination, None, index, move_id=move_id, amount=amount,
                                             when=as_wall_clock(date), note=_note(description),
                                             now=datetime.now(UTC))
    return _result(own, out_leg, in_leg)


async def create_move(person: dict, from_id: str, to_id: str, amount: float, date: datetime,
                      description: Optional[str], move_id: Optional[str] = None,
                      claim: Optional[Callable[[], Awaitable[None]]] = None) -> Dict[str, str]:
    """Move `amount` out of the account `from_id` into the account `to_id`; see the module docstring. A move is never
    budget spending, so no budget is checked. `move_id`: the new move's id (made up when None); `claim`: the save's key
    (save_once), taken with the locks."""
    source, destination, _ = await _resolve(person, from_id, to_id)
    now = datetime.now(UTC)
    when = as_wall_clock(date)  # the local date and time, no timezone
    note = _note(description)
    index = await load_index()

    async with get_books_money_locks((source["book_id"], destination["book_id"]), claim):
        # Under the locks: the same checks again (an account archived, or the family left, while waiting).
        source, destination, book = await _resolve(person, from_id, to_id)
        own, out_leg, in_leg = await _write_move(person, source, destination, book, index,
                                                 move_id=move_id or str(uuid.uuid4()), amount=amount, when=when,
                                                 note=note, now=now)

    for book_id in {source["book_id"], destination["book_id"]}:
        await books_db.mark_ai_data_stale(book_id)
    return _result(own, out_leg, in_leg)


async def stored_move(person: dict, move_id: str) -> Optional[Dict[str, str]]:
    """What create_move answered for a move the person made, while it stands whole; None when it is undone, one leg is
    gone, or it is with the wallet of a family they are no longer in."""
    move = await transactions_db.get_move(move_id)
    if move is None or move["created_by"] != person["_id"]:
        return None
    legs = {x["type"]: x for x in await transactions_db.move_legs(move_id)}
    if len(legs) < 2:
        return None
    own = move["kind"] == "own_accounts"
    if not own:
        book = await _family_book(person)
        if book is None or book.id not in {x["book_id"] for x in legs.values()}:
            return None
    return _result(own, legs["outflow"], legs["inflow"])


def _move_snapshot(book: Book, move_id: str, family_leg: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """(title, snapshot) of the record an undone family-wallet move leaves in the family's deleted items. Only the
    family's side: the mover and the wallet's leg, never the personal account."""
    into = family_leg["type"] == "inflow"
    when = family_leg["date"]
    item = {"move_id": move_id, "kind": "family_wallet", "amount": family_leg["amount"],
            "currency": family_leg["currency"], "date": when.isoformat() if hasattr(when, "isoformat") else when,
            "description": family_leg.get("description"), "direction": "into_family" if into else "out_of_family",
            "member_id": book.member["id"], "member_name": book.member["display_name"],
            "family_transaction_id": family_leg["_id"], "wallet_account_id": family_leg["account_id"]}
    return ("Moved to family wallet" if into else "Moved from family wallet"), {"item": item}


async def undo_move(person: dict, move_id: str) -> Dict[str, str]:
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
    async def family_side(legs: List[Dict[str, Any]]) -> Tuple[Book, Dict[str, Any]]:
        book = await _family_book(person)
        family_leg = next((x for x in legs if x["book_id"] != person["personal_book_id"]), None)
        if book is None or family_leg is None or family_leg["book_id"] != book.id:
            refuse(person, 403, "not_allowed")  # a family the caller is no longer in
        require_writable(book)
        return book, family_leg

    if move["kind"] == "family_wallet":
        await family_side(legs)

    async with get_books_money_locks(x["book_id"] for x in legs):  # one transaction: both legs or neither
        legs = await transactions_db.move_legs(move_id)
        if not legs and await transactions_db.get_move(move_id) is None:
            refuse(person, 404, "move_not_found")  # undone meanwhile
        if len(legs) < 2:
            refuse(person, 409, "move_gone")
        if move["kind"] == "family_wallet":  # the same membership and writable checks again, under the locks
            book, leg = await family_side(legs)
        await transactions_db.delete_move(move_id)  # the move row; its legs go with it
        if move["kind"] == "family_wallet":  # the family's record of it, in the same transaction
            title, snapshot = _move_snapshot(book, move_id, leg)
            await record_deletion(book.id, book.member["id"], "move", move_id, title, leg["amount"], leg["currency"],
                                  snapshot)

    for book_id in {x["book_id"] for x in legs}:
        await books_db.mark_ai_data_stale(book_id)
    return {"message": "Move undone", "move_id": move_id}


# ---------------------------------------------------------------------------------------------- family payments
async def _write_payment(created_by: str, move_id: str, source: Dict[str, Any], wallet: str, entry: Dict[str, Any],
                         ids: Tuple[Optional[str], Optional[str]] = (None, None)) -> None:
    """The money_moves row of a payment and its two legs (out of `source`, into the wallet `wallet`), written like the
    bill `entry`: its amount, currency, date and note. `ids` are the out- and in-leg ids (made up when None)."""
    index = await load_index()
    common = dict(move_id=move_id, when=entry["date"], note=_note(entry.get("description")), amount=entry["amount"],
                  currency=entry["currency"], now=entry["created_at"])
    await transactions_db.insert_move(move_id, "family_payment", created_by)
    await transactions_db.insert_transaction(_leg(index, TRANSFER_KEYS, source["book_id"], source["_id"], "outflow",
                                                  leg_id=ids[0], **common))
    await transactions_db.insert_transaction(_leg(index, TRANSFER_KEYS, entry["book_id"], wallet, "inflow",
                                                  member_id=entry["added_by_member_id"], leg_id=ids[1], **common))


async def _start_payment(book: Book, account_id: str, entry: Dict[str, Any]) -> Tuple[Dict[str, Any], str, str]:
    """Check the caller's own account again (under the locks) and write the payment of the bill `entry`: (the source
    account, the wallet id, the move id). Not touching last_used_at."""
    account_id = await entry_accounts.for_create(book, account_id, entry["currency"], own_account=True)
    source = await accounts_db.get_account(account_id)
    wallet = await accounts_db.family_wallet(book.id, entry["currency"])
    move_id = str(uuid.uuid4())
    await _write_payment(book.person["_id"], move_id, source, wallet, entry)
    return source, wallet, move_id


async def create_family_payment(book: Book, account_id: str, entry: Dict[str, Any], for_whom: List[str],
                                repeat: Optional[Dict[str, Any]] = None,
                                claim: Optional[Callable[[], Awaitable[None]]] = None) -> None:
    """Save the new family bill `entry` (a family-book row with no account yet) paid from the caller's own account
    `account_id`: the payment move, its legs, the bill on the wallet with paid_by_move_id, and who it is for, in one
    database transaction under both books' money locks. The account is checked again under the locks (an account
    archived while waiting). `repeat`: the repeat the bill starts (sql.repeats doc), written before the bill in the
    same transaction, on the wallet and paid by the caller from that account. `claim`: the save's key (save_once),
    taken with the locks."""
    async with get_books_money_locks((book.id, book.person["personal_book_id"]), claim):
        source, wallet, move_id = await _start_payment(book, account_id, entry)
        entry["account_id"], entry["paid_by_move_id"] = wallet, move_id
        if repeat is not None:
            repeat.update(account_id=wallet, payer_user_id=book.person["_id"], pay_from_account_id=source["_id"])
            await repeats_db.insert_repeat(repeat)
        await transactions_db.insert_transaction(entry)
        if for_whom:
            await families_db.set_beneficiaries(entry["_id"], for_whom)
    await books_db.mark_ai_data_stale(source["book_id"])


async def attach_family_payment(book: Book, account_id: str, entry: Dict[str, Any]) -> str:
    """The recorder switches a wallet-paid bill to their own account `account_id`: the payment of the bill `entry` (its
    values after the edit), written like a new one; returns the move id, which the caller then sets as the bill's
    paid_by_move_id. Call inside the money locks of both books."""
    source, _, move_id = await _start_payment(book, account_id, entry)
    await books_db.mark_ai_data_stale(source["book_id"])
    return move_id


async def payer_move(book: Book, entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The payment move (its money_moves row) of the family bill `entry` when the caller paid it: they made the move
    and recorded the bill. None for anyone else, and for a bill nobody paid from a personal account."""
    move_id = entry.get("paid_by_move_id")
    if not (book.is_family and move_id and entry.get("added_by_member_id") == book.member["id"]):
        return None
    move = await transactions_db.get_move(move_id)
    return move if move and move["created_by"] == book.person["_id"] else None


async def sync_family_payment(book: Book, move_id: str, changes: Dict[str, Any], pay_from: Optional[str]) -> None:
    """The payer edited the bill: `changes` (any of amount, date, currency, description, as the bill now has them) are
    written onto both legs too, and `pay_from` (one of their own accounts) takes over the out-leg. A currency change
    moves the in-leg to the wallet in the new currency and needs the out-leg's account in it: pay_from, else 422
    account_currency_mismatch. Call inside the money locks of both books; nothing is written when a check refuses."""
    legs = {x["type"]: x for x in await transactions_db.move_legs(move_id)}
    if len(legs) < 2:
        return  # a leg is gone: nothing to keep in step
    out, inn = legs["outflow"], legs["inflow"]
    currency = changes.get("currency", out["currency"])
    account = None
    if pay_from and pay_from != out["account_id"]:
        account = await entry_accounts.for_create(book, pay_from, currency, own_account=True)
    elif currency != out["currency"]:
        refuse_account(book.person, 422, "account_currency_mismatch")
    if not changes and account is None:
        return
    if "description" in changes:
        changes = {**changes, "description": _note(changes["description"])}
    out_fields = {**changes, **({"account_id": account} if account else {})}
    in_fields = {**changes, **({"account_id": await accounts_db.family_wallet(book.id, currency)}
                               if "currency" in changes else {})}
    stamp = {"updated_at": datetime.now(UTC)}
    await transactions_db.update_transaction(out["_id"], out["book_id"], {**out_fields, **stamp})
    await transactions_db.update_transaction(inn["_id"], inn["book_id"], {**in_fields, **stamp})
    await books_db.mark_ai_data_stale(out["book_id"])


async def drop_family_payment(book: Book, move_id: str) -> None:
    """Remove a payment move and its legs (the bill stays, or is deleted by the caller, and is paid from the wallet).
    Call inside the money locks of both books."""
    await transactions_db.delete_move(move_id)
    await books_db.mark_ai_data_stale(book.person["personal_book_id"])


async def repeat_payer(repeat: Dict[str, Any]) -> Optional[Tuple[Dict[str, Any], str]]:
    """(the personal account, the payer's user id) a copy of the repeat `repeat` (sql.repeats) is paid from, or None:
    it is then paid from the wallet alone. Nothing is rewritten when someone leaves; each copy decides when it is made.
    A copy is paid from the repeat's pay_from_account_id only while the repeat is spending, the member who set it up is
    still an active member and is its payer (payer_user_id), and the account exists, isn't archived and is in the
    repeat's currency. (Only the payer may change a paid repeat, so its amount is what the payer set.)"""
    payer, account_id = repeat.get("payer_user_id"), repeat.get("pay_from_account_id")
    if not (payer and account_id and repeat.get("added_by_member_id")) or repeat["type"] != "outflow":
        return None  # nobody pays from their own account, or it is no spending
    if await families_db.active_member_user_id(repeat["book_id"], repeat["added_by_member_id"]) != payer:
        return None
    account = await accounts_db.get_account(account_id)
    if account is None or account["archived_at"] is not None or account["currency"] != repeat["currency"]:
        return None
    return account, payer


async def insert_paid_repeat(child: Dict[str, Any], source: Dict[str, Any], created_by: str,
                             for_whom: List[str]) -> bool:
    """Insert the copy `child` of a paid repeat together with its payment from `source`, in one locked block, with ids
    made from the copy's: the move "<child>:move", the legs "<child>:out" and "<child>:in". The copy goes first; when it
    already existed (an earlier run) no move is made. False in that case.
    The source account is read again under the locks (repeat_payer read it before them): when it is gone, archived or in
    another currency by now, the copy is inserted without a payment, as repeat_payer would have decided."""
    move_id = f"{child['_id']}:move"
    paid = False
    async with get_books_money_locks((child["book_id"], source["book_id"])):
        fresh = await accounts_db.get_account(source["_id"])
        paid = fresh is not None and fresh["archived_at"] is None and fresh["currency"] == child["currency"]
        if not await transactions_db.insert_transaction(child):
            return False
        if paid:
            await _write_payment(created_by, move_id, fresh, child["account_id"], child,
                                 (f"{child['_id']}:out", f"{child['_id']}:in"))
            await transactions_db.update_transaction(child["_id"], child["book_id"], {"paid_by_move_id": move_id})
        if for_whom:
            await families_db.set_beneficiaries(child["_id"], for_whom)
    if paid:
        await books_db.mark_ai_data_stale(source["book_id"])
    return True
