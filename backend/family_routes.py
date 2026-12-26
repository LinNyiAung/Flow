"""The family: /api/family (members, roles, invitations, the per-person breakdown). Thin routes over families.service,
which holds the rules and raises the refusals as {"detail": {"code", "message"}}, and families.breakdown."""
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

import app_control
from families import breakdown as family_breakdown
from families import deletions
from families import service
from families import spending as family_spending
from families.book import Book, get_book, refuse
from models import CurrencyCode
from sql import books as books_db
from plans.access import user_language
from plans.contact import normalize_email
from report_models import ReportPeriod
from report_routes import calculate_report_dates
from save_once import SaveOnce, save_once
from tz_utils import CalendarDate
from user_zones import user_zone
from utils import get_current_user

router = APIRouter(prefix="/api/family", tags=["family"])

MAX_NAME_LENGTH = 60


def _name(value: str) -> str:
    """Stripped, 1 to MAX_NAME_LENGTH characters."""
    value = (value or "").strip()
    if not value or len(value) > MAX_NAME_LENGTH:
        raise ValueError(f"must be 1 to {MAX_NAME_LENGTH} characters")
    return value


class FamilyName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _name(v)


class ConfirmName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_name: str


class Placeholder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str

    @field_validator("display_name")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _name(v)


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: Optional[str] = None
    role: Optional[Literal["admin", "member"]] = None

    @field_validator("display_name")
    @classmethod
    def _clean(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else _name(v)

    @model_validator(mode="after")
    def _something(self):
        if self.display_name is None and self.role is None:
            raise ValueError("give display_name or role")
        return self


class Ownership(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str


class InviteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    link_member_id: Optional[str] = None

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        email = normalize_email(v)
        if email is None:
            raise ValueError("Enter a valid email address")
        return email.lower()


@router.get("")
async def get_family(current_user: dict = Depends(get_current_user)):
    return await service.overview(current_user)


@router.post("")
async def create_family(body: FamilyName, current_user: dict = Depends(get_current_user)):
    app_control.require_on("family_new", user_language(current_user))
    return await service.create_family(current_user, body.name)


@router.patch("")
async def rename_family(body: FamilyName, current_user: dict = Depends(get_current_user)):
    return await service.rename_family(current_user, body.name)


@router.delete("")
async def delete_family(body: ConfirmName, current_user: dict = Depends(get_current_user)):
    return await service.delete_family(current_user, body.confirm_name)


@router.get("/breakdown")
async def breakdown(start_date: CalendarDate = Query(...), end_date: CalendarDate = Query(...),
                    currency: Optional[CurrencyCode] = None, book: Book = Depends(get_book)):
    """Spending per person it was for, start_date..end_date as whole calendar days (as custom reports take them),
    in `currency` (default: the family's, service.family_currency). Any active member; X-Book is optional here."""
    family = book.family if book.is_family else await service.family_of(book.person)
    date_from, date_to = calculate_report_dates(ReportPeriod.CUSTOM, start_date, end_date, user_zone(book.person))
    code = currency or await service.family_currency(family["id"])
    return await family_breakdown.family_breakdown(family, code, date_from, date_to)


async def _spending_scope(book: Book, month: str, currency: Optional[CurrencyCode]):
    """(family, person, currency code, the month's 1st) for a Family spending request; 409 no_family outside a family,
    422 invalid_month for a month that isn't YYYY-MM in 1900..2999."""
    family = book.family if book.is_family else await service.family_of(book.person)
    try:
        first = family_spending.parse_month(month)
    except ValueError:
        refuse(book.person, status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_month")
    code = currency or await service.family_currency(family["id"])
    return family, book.person, code, first


@router.get("/spending")
async def spending(month: str = Query(...), currency: Optional[CurrencyCode] = None, book: Book = Depends(get_book)):
    """The Family spending screen's month: spending per person it was for (the breakdown's rows) with each person's
    previous month, in `currency` (default: the family's). Any active member; X-Book is optional here."""
    family, person, code, first = await _spending_scope(book, month, currency)
    return await family_spending.month_overview(family, person, code, first)


@router.get("/spending/person")
async def spending_person(month: str = Query(...), currency: Optional[CurrencyCode] = None,
                          member_id: Optional[str] = None, book: Book = Depends(get_book)):
    """One person's month on the Family spending screen (no member_id: Whole family): categories, the 6-month trend,
    the biggest entries and who added them. 404 not_found for a member_id that isn't in the caller's family."""
    family, person, code, first = await _spending_scope(book, month, currency)
    result = await family_spending.person_month(family, person, code, first, member_id)
    if result is None:
        refuse(person, status.HTTP_404_NOT_FOUND, "not_found")
    return result


@router.get("/deletions")
async def deleted_items(limit: int = Query(deletions.PAGE_SIZE, ge=1, le=100),
                        before: Optional[str] = Query(None, min_length=1, max_length=64),
                        book: Book = Depends(get_book)):
    """What members deleted from the family book, newest first: {"items", "next_before"}; pass the last item's id as
    before for the next page. Any active member (read-only families included) reads it; X-Book is optional. 409
    no_family outside a family, 404 not_found for a before that isn't a record of this book."""
    if book.is_family:
        book_id = book.id
    else:
        family = await service.family_of(book.person)
        book_id = await books_db.family_book_id(family["id"])
    try:
        return await deletions.page(book_id, limit, before)
    except LookupError:
        refuse(book.person, status.HTTP_404_NOT_FOUND, "not_found")


@router.post("/placeholders")
async def add_placeholder(body: Placeholder, current_user: dict = Depends(get_current_user),
                          once: SaveOnce = Depends(save_once)):
    member_id = str(uuid.uuid4())
    return await once.answer(
        body, None,
        lambda: service.add_placeholder(current_user, body.display_name, member_id, once.claim(member=member_id)),
        lambda ids: service.with_member(current_user, ids["member"]))


@router.patch("/members/{member_id}")
async def update_member(member_id: str, body: MemberUpdate, current_user: dict = Depends(get_current_user)):
    return await service.update_member(current_user, member_id, body.display_name, body.role)


@router.delete("/members/{member_id}")
async def remove_member(member_id: str, current_user: dict = Depends(get_current_user)):
    return await service.remove_member(current_user, member_id)


@router.post("/leave")
async def leave(current_user: dict = Depends(get_current_user)):
    return await service.leave(current_user)


@router.post("/transfer-ownership")
async def transfer_ownership(body: Ownership, current_user: dict = Depends(get_current_user)):
    return await service.transfer_ownership(current_user, body.member_id)


@router.post("/invites")
async def create_invite(body: InviteBody, current_user: dict = Depends(get_current_user)):
    app_control.require_on("family_new", user_language(current_user))
    return await service.create_invite(current_user, body.email, body.link_member_id)


@router.get("/invites/mine")
async def my_invites(current_user: dict = Depends(get_current_user)):
    return await service.my_invites(current_user)


@router.delete("/invites/{invite_id}")
async def cancel_invite(invite_id: str, current_user: dict = Depends(get_current_user)):
    return await service.cancel_invite(current_user, invite_id)


@router.post("/invites/{invite_id}/accept")
async def accept_invite(invite_id: str, current_user: dict = Depends(get_current_user)):
    app_control.require_on("family_new", user_language(current_user))
    return await service.accept_invite(current_user, invite_id)


@router.post("/invites/{invite_id}/decline")
async def decline_invite(invite_id: str, current_user: dict = Depends(get_current_user)):
    return await service.decline_invite(current_user, invite_id)

