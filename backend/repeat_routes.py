"""The repeats API: a book's repeating payments, listed, changed, stopped and deleted (spec:
docs/superpowers/specs/2026-12-13-repeats-design.md). Copies are made by recurring_transaction_service; an entry
starts a repeat through POST /api/transactions. The book comes from get_book (X-Book), as for entries.

Who may act: changing needs a writable book, `can_change_entry` on the repeat and, while its copies are still paid from a
member's own account (moves.repeat_payer), that member; a stopped repeat can't be changed. Stopping needs
`can_change_entry` only (the repair rule: it works in a read-only family too). Deleting needs a writable book and
`can_change_entry`, and is only for a repeat that makes no more copies: its entries stay. Refusals are
HTTPException(status, {"code", "message"}) with the message repeat_<code>_msg in the caller's language."""
import logging
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import ValidationError

from accounts import entries as entry_accounts
from accounts.errors import refuse as refuse_account
from category_picking import pick_category
from families.book import Book, active_account_ids_of, can_change_entry, clean_for_whom, get_book, refuse, require_change_entry, require_writable
import currency_list
from models import AddedBy
from moves import repeat_payer
from notification_service import translate
from plans.access import user_language
from recurrence_models import RecurrenceConfig
from recurring_transaction_service import (
    calculate_next_occurrence, is_config_complete, rearmed_recurrence_pointer, recurrence_schedule_key, stop_repeat)
from repeat_models import RepeatResponse, RepeatUpdate
from sql import accounts as accounts_db
from sql import families as families_db
from sql import repeats as repeats_db
from sql.categories import load_index
from tz_utils import as_calendar_date, as_wall_clock, local_today
from user_zones import book_zone

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/repeats", tags=["repeats"])

RepeatId = Path(min_length=1, max_length=128)


def _refuse(user: Mapping[str, Any], status: int, code: str):
    """Raise the repeat refusal `code` (HTTP `status`, message repeat_<code>_msg in the user's language)."""
    raise HTTPException(status_code=status,
                        detail={"code": code, "message": translate(f"repeat_{code}_msg", user_language(user))})


def _next_date(repeat: Dict[str, Any]):
    """The date of the next copy: the next occurrence after the pointer, None when the repeat isn't active, has none
    left or its schedule can't be read."""
    if repeat["status"] != "active":
        return None
    try:
        start = as_wall_clock(repeat["starts_at"])
        pointer = as_calendar_date(repeat["last_created_date"]) if repeat.get("last_created_date") else start.date()
        nxt = calculate_next_occurrence(datetime.combine(pointer, start.time()), RecurrenceConfig(**repeat["config"]))
    except Exception:  # noqa: BLE001  (a malformed stored schedule shows no next date)
        return None
    return nxt.date() if nxt else None


def _is_payer_blocked(book: Book, paid: Optional[Tuple[Dict[str, Any], str]]) -> bool:
    """True when the repeat's copies are still paid from a member's own account (`paid`, its moves.repeat_payer: the
    payer is still the active member who set it up and the account is still usable) and the caller isn't that member.
    Once the payment can't happen (the payer left, the account was deleted or archived) the lock is gone: copies come
    from the wallet."""
    return paid is not None and paid[1] != book.person["_id"]


async def _is_paid_from_archived(repeat: Dict[str, Any], paid: Optional[Tuple[Dict[str, Any], str]]) -> bool:
    """True when the account named to pay the repeat is archived. The account is read only when nobody's own account
    pays right now (`paid`, its moves.repeat_payer, is None): one that pays isn't archived."""
    if paid is not None or not repeat.get("pay_from_account_id"):
        return False
    account = await accounts_db.get_account(repeat["pay_from_account_id"])
    return account is not None and account["archived_at"] is not None


def _can_change(book: Book, repeat: Dict[str, Any], payer_blocked: bool, active_ids: Set[str]) -> bool:
    return (not book.read_only and can_change_entry(book, repeat, active_ids) and not payer_blocked
            and repeat["status"] != "stopped")


def _can_stop(book: Book, repeat: Dict[str, Any], active_ids: Set[str]) -> bool:
    return can_change_entry(book, repeat, active_ids) and repeat["status"] == "active"


def _can_delete(book: Book, repeat: Dict[str, Any], active_ids: Set[str]) -> bool:
    return not book.read_only and can_change_entry(book, repeat, active_ids) and repeat["status"] != "active"


async def _people(book: Book) -> Tuple[Dict[str, str], Set[str]]:
    """(member id -> display name of the family, ids of its active account members), from one query: former members
    keep their names; both are empty for a personal book."""
    if not book.is_family:
        return {}, set()
    members = await families_db.list_members(book.family["id"])
    return ({m["id"]: m["display_name"] for m in members},
            active_account_ids_of(members))


async def _response(book: Book, repeat: Dict[str, Any], people: Tuple[Dict[str, str], Set[str]]) -> RepeatResponse:
    names, active_ids = people
    added = repeat.get("added_by_member_id")
    added_by = AddedBy(member_id=added, display_name=names[added]) if added in names else None
    paid = await repeat_payer(repeat)
    is_payer = repeat.get("payer_user_id") == book.person["_id"]
    return RepeatResponse(
        id=repeat["_id"], book_id=repeat["book_id"], type=repeat["type"], category_id=repeat["category_id"],
        main_category=repeat["main_category"], sub_category=repeat["sub_category"],
        main_category_my=repeat.get("main_category_my"), sub_category_my=repeat.get("sub_category_my"),
        amount=repeat["amount"], currency=repeat["currency"], account_id=repeat.get("account_id"),
        description=repeat.get("description"), for_whom=list(repeat.get("for_whom") or []),
        added_by=added_by,
        paid_from_account_id=repeat.get("pay_from_account_id") if is_payer else None,
        paid_by=added_by if paid else None,  # the payer is always the member who set the repeat up
        paid_from_archived=is_payer and await _is_paid_from_archived(repeat, paid),
        schedule=RecurrenceConfig(**repeat["config"]), starts_at=repeat["starts_at"], status=repeat["status"],
        stopped_on=repeat.get("stopped_on"), next_date=_next_date(repeat),
        can_change=_can_change(book, repeat, _is_payer_blocked(book, paid), active_ids),
        can_stop=_can_stop(book, repeat, active_ids),
        can_delete=_can_delete(book, repeat, active_ids))


async def _get(book: Book, repeat_id: str) -> Dict[str, Any]:
    repeat = await repeats_db.get_repeat(repeat_id, book.id)
    if repeat is None:
        _refuse(book.person, 404, "not_found")
    return repeat


@router.get("")
async def list_repeats(book: Book = Depends(get_book)) -> Dict[str, Any]:
    """The book's repeats: the active ones by next copy (earliest first), then the stopped and ended ones by the day they
    stopped (latest first; those with no date last)."""
    people = await _people(book)
    items = []
    for doc in await repeats_db.list_repeats(book.id):
        try:
            items.append(await _response(book, doc, people))
        except ValidationError:  # a malformed stored schedule: leave it out rather than fail the whole list
            logger.exception(f"Repeat {doc['_id']}: stored schedule can't be read, left out of the list")
    active = sorted((i for i in items if i.status == "active"), key=lambda i: (i.next_date is None, i.next_date or 0, i.id))
    done = [i for i in items if i.status != "active"]
    done.sort(key=lambda i: i.id)
    done.sort(key=lambda i: (i.stopped_on is None, -(i.stopped_on.toordinal() if i.stopped_on else 0)))
    return {"items": [i.model_dump(mode="json") for i in active + done]}


@router.get("/{repeat_id}", response_model=RepeatResponse)
async def get_repeat(repeat_id: str = RepeatId, book: Book = Depends(get_book)) -> RepeatResponse:
    return await _response(book, await _get(book, repeat_id), await _people(book))


async def _account_fields(book: Book, repeat: Dict[str, Any], account_id: Optional[str], currency: str) -> Dict[str, Any]:
    """The account columns an edit changes, checked as for an entry the caller added (PUT /api/transactions): {} when
    nothing changes. In a family book one of the caller's own accounts makes the caller the payer (the repeat itself
    stays on the wallet), the wallet clears the payer; a new currency moves a wallet repeat to the wallet in it."""
    named = await entry_accounts.resolve_wallet(book, account_id, currency)
    current, pay_from = repeat.get("account_id"), repeat.get("pay_from_account_id")
    if named and named != pay_from and not (named == current and not pay_from):
        checked = await entry_accounts.for_create(book, named, currency, own_account=True)
        if await entry_accounts.pays_from_own(book, checked):
            # Only the one who set the repeat up can be its payer: the payment is made only while they still are.
            if repeat.get("added_by_member_id") != book.member["id"]:
                refuse(book.person, 403, "not_allowed")
            if repeat["type"] != "outflow":
                refuse_account(book.person, 422, "account_invalid")  # only spending is paid for
            return {"account_id": await accounts_db.family_wallet(book.id, currency),
                    "payer_user_id": book.person["_id"], "pay_from_account_id": checked}
        return {"account_id": checked, "payer_user_id": None, "pay_from_account_id": None}
    if currency != repeat["currency"]:
        if pay_from:
            refuse_account(book.person, 422, "account_currency_mismatch")  # name an account in the new currency
        if book.is_family:
            return {"account_id": await accounts_db.family_wallet(book.id, currency)}
        account = await accounts_db.get_account(current) if current else None
        if account is not None and account["currency"] != currency:
            refuse_account(book.person, 422, "account_currency_mismatch")
    return {}


@router.patch("/{repeat_id}", response_model=RepeatResponse)
async def update_repeat(body: RepeatUpdate, repeat_id: str = RepeatId, book: Book = Depends(get_book)) -> RepeatResponse:
    """Change a repeat; it applies from the next copy on (copies already made are never touched). A new schedule moves
    the pointer up to today, so the past isn't back-filled; an ended repeat whose new schedule has a copy still to come
    becomes active again."""
    require_writable(book)
    repeat = await _get(book, repeat_id)
    await require_change_entry(book, repeat)
    if _is_payer_blocked(book, await repeat_payer(repeat)):
        _refuse(book.person, 403, "payer_only")
    if repeat["status"] == "stopped":
        _refuse(book.person, 409, "stopped")
    # A payer left over from a payment that can no longer happen (the payer left, the account is gone): someone else's
    # change drops it, so the repeat is plainly on the wallet from now on.
    stored = repeat
    stale_payer = bool(repeat.get("payer_user_id")) and repeat["payer_user_id"] != book.person["_id"]
    if stale_payer:
        repeat = {**repeat, "payer_user_id": None, "pay_from_account_id": None}

    fields: Dict[str, Any] = {}
    currency = body.currency or repeat["currency"]
    if body.currency:
        if currency != repeat["currency"]:
            currency_list.require_active(currency, book.person)  # a repeat can be moved only to a switched-on currency
        fields["currency"] = currency
    if body.amount is not None:
        fields["amount"] = body.amount
    if "description" in body.model_fields_set:
        fields["description"] = (body.description or "").strip() or None
    if body.category_id and body.category_id != repeat["category_id"]:
        fields["category_id"] = pick_category(await load_index(), repeat["type"], body.category_id, None, None).id
    if body.for_whom is not None:
        fields["for_whom"] = await clean_for_whom(book, body.for_whom, already_tagged=repeat["for_whom"])
    fields.update(await _account_fields(book, repeat, body.account_id, currency))

    if body.schedule is not None:
        config = body.schedule
        if not is_config_complete(config):
            _refuse(book.person, 422, "schedule_incomplete")
        fields["config"] = config.model_dump()
        start_day = max(as_calendar_date(repeat["last_created_date"] or repeat["starts_at"]),
                        as_calendar_date(repeat["starts_at"]))
        armed = rearmed_recurrence_pointer(start_day, config, local_today(await book_zone(book.id)))
        if recurrence_schedule_key(config) != recurrence_schedule_key(repeat["config"]):
            fields["last_created_date"] = armed
        if repeat["status"] == "ended":
            # A later end date (or a new schedule) with a copy still to come brings it back, from today on.
            if calculate_next_occurrence(datetime.combine(armed, as_wall_clock(repeat["starts_at"]).time()), config):
                fields.update(status="active", stopped_on=None, last_created_date=armed)
            elif config.end_date:
                fields["stopped_on"] = config.end_date  # still ended: on its (new) end date

    if not fields:
        return await _response(book, stored, await _people(book))
    if stale_payer:
        fields.setdefault("payer_user_id", None)
        fields.setdefault("pay_from_account_id", None)
    updated = await repeats_db.update_repeat(repeat_id, book.id, fields)
    if updated is None:
        _refuse(book.person, 404, "not_found")
    return await _response(book, updated, await _people(book))


@router.post("/{repeat_id}/stop", response_model=RepeatResponse)
async def stop_repeat_route(repeat_id: str = RepeatId, book: Book = Depends(get_book)) -> RepeatResponse:
    """Stop an active repeat: it makes no more copies. Allowed even in a read-only family, but only to the member who
    set it up; an owner or admin may stop it only once that member is no longer an active account member. The person
    told is the one who set it up."""
    repeat = await _get(book, repeat_id)
    await require_change_entry(book, repeat)
    if repeat["status"] != "active":
        _refuse(book.person, 409, "stopped")
    if not await stop_repeat(repeat, local_today(await book_zone(book.id))):
        _refuse(book.person, 409, "stopped")  # stopped by someone else a moment ago
    return await _response(book, await _get(book, repeat_id), await _people(book))


@router.delete("/{repeat_id}")
async def delete_repeat_route(repeat_id: str = RepeatId, book: Book = Depends(get_book)) -> Dict[str, bool]:
    """Delete a stopped or ended repeat (an active one is stopped first: 409 still_active). The entries it made stay as
    plain entries, so no figure changes; for that reason a family keeps no record of it, as it does of a deleted entry."""
    require_writable(book)
    repeat = await _get(book, repeat_id)
    await require_change_entry(book, repeat)
    if not await repeats_db.delete_repeat(repeat_id, book.id):
        await _get(book, repeat_id)  # 404 when someone else deleted it a moment ago
        _refuse(book.person, 409, "still_active")
    return {"deleted": True}
