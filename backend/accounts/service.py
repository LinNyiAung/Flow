"""The accounts API's logic (spec: docs/superpowers/specs/2026-12-11-accounts-design.md).

A person's accounts live in their personal book. Routes that change an account (edit, archive, restore, delete, order)
only reach the caller's personal book; a family wallet answers 404 there, so it can never be archived, renamed or
deleted. Setting a balance and reading the history also accept the wallet of the family the caller is an active member
of.
"""
import base64
import json
import uuid
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.exc import IntegrityError

import budget_alerts
import currency_list
from accounts.errors import refuse
from category_defaults import CORRECTION_KEYS
from families.book import Book, get_book, require_writable
from report_models import category_breakdown
from save_once import SaveOnce, claimed
from sql import accounts as accounts_db
from sql import books as books_db
from sql import families as fdb
from sql import transactions as transactions_db
from sql.categories import load_index
from sql.docs import money
from sql.notifications import is_fk_violation
from tz_utils import day_bounds, local_now, local_today
from user_zones import book_zone, user_zone
from utils import get_book_money_lock

PERSONAL_KINDS = ("cash", "mobile_wallet", "bank", "other")
MAX_NAME = 40
CORRECTION_NOTE = "Balance correction"
MAX_ANALYSIS_DAYS = 366
MAX_DAILY_POINTS = 31
TOP_CATEGORIES = 5


def _float(value: Decimal) -> float:
    return float(Decimal(value).quantize(Decimal("0.01")))


def account_doc(account: Dict[str, Any], balance: Decimal) -> Dict[str, Any]:
    return {"id": account["_id"], "name": account["name"], "kind": account["kind"], "currency": account["currency"],
            "opening_balance": account["opening_balance"], "balance": _float(balance),
            "position": account["position"], "archived": account["archived_at"] is not None,
            "last_used_at": account["last_used_at"]}


def _name(user: dict, value: str) -> str:
    name = (value or "").strip()
    if not 1 <= len(name) <= MAX_NAME:
        refuse(user, 422, "account_name_invalid")
    return name


def _kind(user: dict, value: str) -> str:
    if value not in PERSONAL_KINDS:  # family_wallet included: a wallet is made by the family, never by a person
        refuse(user, 422, "account_kind_invalid")
    return value


async def _own(user: dict, account_id: str) -> Dict[str, Any]:
    """The account, if it is in the caller's personal book; else 404 account_not_found."""
    account = await accounts_db.get_account(account_id)
    if account is None or account["book_id"] != user["personal_book_id"]:
        refuse(user, 404, "account_not_found")
    return account


async def _reachable(user: dict, account_id: str) -> Tuple[Dict[str, Any], Book]:
    """The account and its book: one of the caller's own, or the wallet of their family (they must be an active
    member). Anything else is 404 account_not_found."""
    account = await accounts_db.get_account(account_id)
    if account is None:
        refuse(user, 404, "account_not_found")
    if account["book_id"] == user["personal_book_id"]:
        return account, Book.personal(user)
    if account["kind"] == "family_wallet":
        try:
            book = await get_book(user, "family")
        except HTTPException:
            book = None
        if book is not None and book.id == account["book_id"]:
            return account, book
    refuse(user, 404, "account_not_found")


async def _doc(account_id: str) -> Dict[str, Any]:
    account = await accounts_db.get_account(account_id)
    return account_doc(account, await accounts_db.account_balance(account_id))


async def _changed(book_id: str) -> None:
    await books_db.mark_ai_data_stale(book_id)


async def list_for(user: dict) -> Dict[str, Any]:
    """The caller's accounts (their personal book, whatever book the request names), the account last used per
    currency, and their family's wallets while they are an active member."""
    book_id = user["personal_book_id"]
    balances = await accounts_db.account_balances(book_id)
    accounts = await accounts_db.list_accounts(book_id)
    last_used: Dict[str, Tuple[datetime, str]] = {}
    for a in accounts:
        used = a["last_used_at"]
        if used is not None and a["archived_at"] is None and (a["currency"] not in last_used
                                                               or used > last_used[a["currency"]][0]):
            last_used[a["currency"]] = (used, a["_id"])
    wallets = None
    member = await fdb.active_membership(user["_id"])
    family_book = await books_db.family_book_id(member["family_id"]) if member else None
    if family_book:
        wallet_balances = await accounts_db.account_balances(family_book)
        wallets = [{"id": w["_id"], "currency": w["currency"], "balance": _float(wallet_balances[w["_id"]])}
                   for w in await accounts_db.list_accounts(family_book) if w["kind"] == "family_wallet"]
    return {"accounts": [account_doc(a, balances[a["_id"]]) for a in accounts],
            "last_used": {c: v[1] for c, v in last_used.items()}, "family_wallet": wallets}


async def stored(user: dict, account_id: str) -> Optional[Dict[str, Any]]:
    """The account as the API shows it (archived too), None when it isn't in the caller's personal book (any more)."""
    account = await accounts_db.get_account(account_id)
    if account is None or account["book_id"] != user["personal_book_id"]:
        return None
    return account_doc(account, await accounts_db.account_balance(account_id))


async def create(user: dict, name: str, kind: str, currency: str, opening_balance: float,
                 once: SaveOnce) -> Dict[str, Any]:
    name, kind = _name(user, name), _kind(user, kind)
    currency_list.require_active(currency, user)  # no new account in a switched-off currency
    account_id = str(uuid.uuid4())
    try:
        async with claimed(once.claim(account=account_id)):
            await accounts_db.create_account(account_id, user["personal_book_id"], kind, name, currency,
                                             money(opening_balance))
    except IntegrityError:
        refuse(user, 409, "account_name_taken")
    await _changed(user["personal_book_id"])
    return await _doc(account_id)


async def update(user: dict, account_id: str, name: Optional[str], kind: Optional[str], opening_balance: Optional[float],
                 currency: Optional[str]) -> Dict[str, Any]:
    account = await _own(user, account_id)
    fields: Dict[str, Any] = {}
    if name is not None:
        fields["name"] = _name(user, name)
    if kind is not None:
        fields["kind"] = _kind(user, kind)
    if opening_balance is not None:
        fields["opening_balance"] = money(opening_balance)
    book_id = user["personal_book_id"]
    try:
        async with get_book_money_lock(book_id):
            if currency is not None and currency != account["currency"]:
                currency_list.require_active(currency, user)
                if await accounts_db.has_entries(account_id):
                    refuse(user, 409, "account_has_entries")
                fields["currency"] = currency
            if fields:
                await accounts_db.update_account(account_id, fields)
    except IntegrityError as e:
        # The database refuses a new currency under an account's entries, as the check above does.
        refuse(user, 409, "account_has_entries" if is_fk_violation(e) else "account_name_taken")
    await _changed(book_id)
    return await _doc(account_id)


async def reorder(user: dict, ids: List[str]) -> Dict[str, Any]:
    book_id = user["personal_book_id"]
    if len(ids) != len(set(ids)) or set(ids) != set(await accounts_db.non_archived_ids(book_id)):
        refuse(user, 422, "account_order_mismatch")
    await accounts_db.set_order(book_id, ids)
    await _changed(book_id)
    return await list_for(user)


async def set_archived(user: dict, account_id: str, archived: bool) -> Dict[str, Any]:
    await _own(user, account_id)
    try:
        # Under the personal book's money lock, like every writer that puts an entry on an account re-checks it, so a
        # write that checked "not archived" cannot land on an account archived meanwhile.
        async with get_book_money_lock(user["personal_book_id"]):
            await _own(user, account_id)  # deleted while this waited for the lock: 404, as the first check answers
            await accounts_db.set_archived(account_id, archived)
    except IntegrityError:  # restoring into a name a newer account now has
        refuse(user, 409, "account_name_taken")
    await _changed(user["personal_book_id"])
    return await _doc(account_id)


async def delete(user: dict, account_id: str) -> None:
    await _own(user, account_id)
    book_id = user["personal_book_id"]
    async with get_book_money_lock(book_id):
        if await accounts_db.has_entries(account_id):
            refuse(user, 409, "account_has_entries")
        await accounts_db.delete_account(account_id)
    await _changed(book_id)


async def set_balance(user: dict, account_id: str, balance: float,
                      background_tasks: BackgroundTasks) -> Tuple[Book, Dict[str, Any], Optional[Dict[str, Any]]]:
    """Make the account's balance `balance` by writing the difference as a correction entry (an outflow when the app
    showed too much, an inflow when too little; none when equal). Own account, or the family wallet when the family
    is writable for the caller. An archived account may be corrected too (to empty it). Returns the book, the account
    doc and the entry (None when nothing changed)."""
    account, book = await _reachable(user, account_id)
    if book.is_family:
        require_writable(book)
    entry = None
    async with get_book_money_lock(book.id):
        # Re-read under the lock: the account's currency may have changed (or the account gone) since the read above.
        account = await accounts_db.get_account(account_id)
        if account is None or account["book_id"] != book.id:
            refuse(user, 404, "account_not_found")
        diff = money(balance) - money(await accounts_db.account_balance(account_id))
        if diff != 0:
            type_ = "inflow" if diff > 0 else "outflow"
            index = await load_index()
            category = index.by_key(CORRECTION_KEYS[type_])
            now = datetime.now(UTC)
            entry = {"_id": str(uuid.uuid4()), "book_id": book.id, "type": type_, "category_id": category.id,
                     "main_category": index.main_of(category.id).name, "sub_category": category.name,
                     "date": local_now(await book_zone(book.id)), "description": CORRECTION_NOTE,
                     "amount": abs(diff), "currency": account["currency"], "account_id": account_id,
                     "created_at": now, "updated_at": now}
            if book.is_family:
                entry["added_by_member_id"] = book.member["id"]
            await transactions_db.insert_transaction(entry)
    await _changed(book.id)
    if entry is not None:
        background_tasks.add_task(budget_alerts.check_book, book.id, entry["currency"])
        entry = await transactions_db.get_transaction(entry["_id"], book.id)
    return book, await _doc(account_id), entry


def _balance_points(start: date, end: date, today: date, opening: Decimal,
                    changes: List[Tuple[date, Decimal]]) -> List[Dict[str, Any]]:
    """The balance at the end of each day (of each month, for a window over 31 days), up to the later of today and the
    window's last entry, never past `end`."""
    last = min(end, max([today] + [day for day, _ in changes]))
    daily = (end - start).days < MAX_DAILY_POINTS
    points, balance, pending = [], opening, dict(changes)
    # Counted rather than stepped past `last`: the day after 9999-12-31 is no date.
    for day in (start + timedelta(days=n) for n in range((last - start).days + 1)):
        balance += pending.get(day, 0)
        if daily or day == last or day.day == monthrange(day.year, day.month)[1]:
            points.append({"date": day.isoformat(), "balance": _float(balance)})
    return points


async def analysis(user: dict, account_id: str, start: Optional[date], end: Optional[date]) -> Dict[str, Any]:
    """The figures of one of the caller's own accounts over the calendar dates `start`..`end` (both inclusive; neither
    given: the current month in their zone)."""
    account = await _own(user, account_id)
    today = local_today(user_zone(user))
    if start is None and end is None:
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if start is None or end is None or not 0 <= (end - start).days < MAX_ANALYSIS_DAYS:
        refuse(user, 422, "account_period_invalid")
    book_id = user["personal_book_id"]
    date_from, date_to = day_bounds(start, end)
    figures = (await accounts_db.period_figures(book_id, date_from, date_to, account_id=account_id)).get(account_id)
    if figures is None:  # deleted since the check above
        refuse(user, 404, "account_not_found")
    categories = await transactions_db.category_totals(book_id, date_from=date_from, date_to=date_to,
                                                       account_id=account_id)

    def top(type_: str, total: Decimal) -> List[Dict[str, Any]]:
        return [category_breakdown(c, c["total"], c["count"], float(total)).model_dump()
                for c in categories if c["type"] == type_][:TOP_CATEGORIES]

    changes = await accounts_db.daily_changes(account_id, date_from, date_to)
    return {"account_id": account_id, "currency": account["currency"], "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            **{k: v if k.endswith("_count") else _float(v) for k, v in figures.items()},
            "spending_by_category": top("outflow", figures["spending"]),
            "income_by_category": top("inflow", figures["income"]),
            "balance_points": _balance_points(start, end, today, figures["start_balance"], changes)}


def encode_cursor(doc: Dict[str, Any]) -> str:
    raw = json.dumps([doc["date"].isoformat(), doc["created_at"].isoformat(), doc["_id"]])
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(user: dict, cursor: str) -> Tuple[datetime, datetime, str]:
    try:
        day, created, entry_id = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        day, created = datetime.fromisoformat(day), datetime.fromisoformat(created)
    except (ValueError, TypeError):
        refuse(user, 422, "account_cursor_invalid")
    # The date column is a naive wall clock and created_at is timestamptz: anything else would fail in the driver.
    if day.tzinfo is not None or created.tzinfo is None:
        refuse(user, 422, "account_cursor_invalid")
    return day, created, str(entry_id)


async def history(user: dict, account_id: str, limit: int,
                  before: Optional[str]) -> Tuple[Book, List[Dict[str, Any]], Optional[str]]:
    """One page of the account's entries, newest first, each with `running_balance`: (book, docs, next cursor)."""
    account, book = await _reachable(user, account_id)
    cursor = _decode_cursor(user, before) if before else None
    docs = await accounts_db.history(account_id, limit + 1, cursor, hide_payment_legs=account["kind"] == "family_wallet")
    page = docs[:limit]
    return book, page, encode_cursor(page[-1]) if len(docs) > limit else None