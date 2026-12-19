"""Family books for the admin panel: read-only for every role (moderator and up). An admin can look at a family's shape
(owner, plan, members, invites, what members deleted as counts, this month's AI cost) and tell the person what to do in
the app; nothing here changes a family, and no route reads an entry, goal, budget or move.

What an admin sees of a family: its id, name, creation date and currency; the owner's id, name, e-mail (masked for a
moderator) and whether the account is held; the owner's plan and the limits it gives; each member's id, display name,
kind, role, status, dates and linked account id; each invite's id, e-mail (masked for a moderator), status, dates and
the display names of who invited and who it was for; counts of deleted items by kind and by member; the book's AI cost
this month. Never a deleted item's title, amount, currency or snapshot, and never any entry, goal, budget or move name
or amount.

Errors are {"detail": {"code", "message"}}: 404 family_not_found. A read doesn't write: an overdue pending invite is
shown as expired, not marked so.
"""
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel

from admin_utils import email_for, require_moderator_or_above
from families import service as families_service
from plans.access import effective_plan
from plans.catalog import PAID_PLANS
from plans import store
from sql import family_admin as family_admin_db

router = APIRouter(prefix="/api/admin/family-books", tags=["admin", "families"])

DELETION_DAYS = 30


class FamilyStats(BaseModel):
    families: int
    members: int
    placeholders: int
    average_size: float
    read_only: int
    deleted_30d: int


class OwnerRef(BaseModel):
    user_id: str
    name: str
    email: Optional[str] = None
    held: bool


class FamilyRow(BaseModel):
    id: str
    name: str
    created_at: datetime
    owner: Optional[OwnerRef] = None
    plan: str
    read_only: bool
    over_limit: bool
    members: int
    placeholders: int
    entries: int
    last_entry_at: Optional[datetime] = None


class FamilyList(BaseModel):
    items: List[FamilyRow]


class FamilyHead(BaseModel):
    id: str
    name: str
    created_at: datetime
    currency: str
    plan: str
    read_only: bool
    over_limit: bool


class Limits(BaseModel):
    max_members: int
    max_placeholders: int


class MemberRow(BaseModel):
    id: str
    display_name: str
    kind: str
    role: Optional[str] = None
    status: str
    joined_at: datetime
    left_at: Optional[datetime] = None
    user_id: Optional[str] = None


class DeletedByType(BaseModel):
    entry: int
    move: int
    goal: int
    budget: int


class DeletedByMember(BaseModel):
    member_id: str
    display_name: str
    count: int


class Deletions(BaseModel):
    days: int
    total: int
    by_type: DeletedByType
    by_member: List[DeletedByMember]


class InviteRow(BaseModel):
    id: str
    email: Optional[str] = None
    status: str
    created_at: datetime
    expires_at: datetime
    invited_by: Optional[str] = None
    linked_to: Optional[str] = None


class OwnerLink(BaseModel):
    user_id: str
    held: bool


class FamilyDetail(BaseModel):
    family: FamilyHead
    owner: Optional[OwnerLink] = None
    limits: Limits
    members: List[MemberRow]
    deletions: Deletions
    invites: List[InviteRow]
    ai_cost_month: float


def _not_found():
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                         detail={"code": "family_not_found", "message": "Family book not found."})


def _name_for(role: str, name: Optional[str]) -> Optional[str]:
    """A person's name as this role may see it. A member's name falls back to their e-mail when their profile name is
    blank, so any name containing "@" gets the e-mail masking (none for admin and super_admin)."""
    if name and "@" in name:
        return email_for(role, name)
    return name


def _owner_plan(row: Dict[str, Any], now: datetime) -> str:
    """The owner's effective plan; "free" when the family has no active owner."""
    if row.get("owner_user_id") is None or row.get("owner_subscription_type") is None:
        return "free"
    return effective_plan({"subscription_type": row["owner_subscription_type"],
                           "subscription_expires_at": row["owner_subscription_expires_at"]}, now)


def _over_limit(plan: str, members: int, placeholders: int) -> bool:
    """More active account members or placeholders than the owner's paid plan allows (a plan without family limits is
    shown as read-only instead)."""
    if plan not in PAID_PLANS:
        return False
    max_members, max_placeholders = store.family_limits(plan)
    return members > max_members or placeholders > max_placeholders


@router.get("/stats", response_model=FamilyStats)
async def family_stats(admin: dict = Depends(require_moderator_or_above)):
    return FamilyStats(**await family_admin_db.stats(datetime.now(UTC)))


@router.get("", response_model=FamilyList)
async def list_families(
    plan: Optional[Literal["free", "plus", "pro"]] = Query(None),
    search: Optional[str] = Query(None, max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    admin: dict = Depends(require_moderator_or_above),
):
    """Families, newest activity first. `search` matches the family's or the owner's name, never an e-mail."""
    role = admin.get("role")
    now = datetime.now(UTC)
    items = []
    for row in await family_admin_db.list_page(plan, search, skip, limit, now):
        owner_plan = _owner_plan(row, now)
        owner = None
        if row["owner_user_id"] is not None:
            owner = OwnerRef(user_id=row["owner_user_id"], name=_name_for(role, row["owner_name"] or "") or "",
                             email=email_for(role, row["owner_email"]), held=row["owner_deleted_at"] is not None)
        items.append(FamilyRow(
            id=row["id"], name=row["name"], created_at=row["created_at"], owner=owner, plan=owner_plan,
            read_only=owner_plan not in PAID_PLANS, over_limit=_over_limit(owner_plan, row["members"], row["placeholders"]),
            members=row["members"], placeholders=row["placeholders"], entries=row["entries"],
            last_entry_at=row["last_entry_at"]))
    return FamilyList(items=items)


@router.get("/{family_id}", response_model=FamilyDetail)
async def family_detail(family_id: str = Path(..., max_length=100), admin: dict = Depends(require_moderator_or_above)):
    role = admin.get("role")
    now = datetime.now(UTC)
    row = await family_admin_db.detail(family_id)
    if row is None:
        raise _not_found()
    plan = _owner_plan(row, now)
    limits = store.family_limits(plan)
    since = now - timedelta(days=DELETION_DAYS)
    month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
    counts = await family_admin_db.deletion_counts(row["book_id"], since) if row["book_id"] else {
        "total": 0, "by_type": {"entry": 0, "move": 0, "goal": 0, "budget": 0}, "by_member": []}
    cost = await family_admin_db.ai_cost_since(row["book_id"], month_start) if row["book_id"] else 0.0
    invites = []
    for inv in await family_admin_db.invites(family_id):
        shown = "expired" if inv["status"] == "pending" and inv["expires_at"] <= now else inv["status"]
        invites.append(InviteRow(id=inv["id"], email=email_for(role, inv["email"]), status=shown,
                                 created_at=inv["created_at"], expires_at=inv["expires_at"],
                                 invited_by=_name_for(role, inv["invited_by"]),
                                 linked_to=_name_for(role, inv["linked_to"])))
    return FamilyDetail(
        family=FamilyHead(id=row["id"], name=row["name"], created_at=row["created_at"],
                          currency=await families_service.family_currency(family_id), plan=plan,
                          read_only=plan not in PAID_PLANS,
                          over_limit=_over_limit(plan, row["members"], row["placeholders"])),
        limits=Limits(max_members=limits[0], max_placeholders=limits[1]),
        owner=(OwnerLink(user_id=row["owner_user_id"], held=row["owner_deleted_at"] is not None)
               if row["owner_user_id"] is not None else None),
        members=[MemberRow(**{**m, "display_name": _name_for(role, m["display_name"])}) for m in row["member_rows"]],
        deletions=Deletions(days=DELETION_DAYS, total=counts["total"], by_type=DeletedByType(**counts["by_type"]),
                            by_member=[DeletedByMember(**{**m, "display_name": _name_for(role, m["display_name"])})
                                       for m in counts["by_member"]]),
        invites=invites,
        ai_cost_month=round(cost, 4))
