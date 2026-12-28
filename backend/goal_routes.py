import uuid
from datetime import datetime, UTC
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

from fastapi import APIRouter, HTTPException, status, Depends, Path, Query

import currency_list
from models import AddedBy, CurrencyCode
from families.book import Book, get_book, require_admin, require_writable
from families.deletions import record_deletion
from save_once import SaveOnce, save_once
from utils import get_book_balance, get_book_money_lock
from goal_models import CurrencySummary, GoalContribution, GoalCreate, GoalEntryResponse, GoalHistoryResponse, GoalResponse, GoalStatus, GoalType, GoalUpdate, GoalsSummary, MultiCurrencyGoalsSummary

from notification_service import (
    check_goal_notifications,
    check_milestone_amount,
)

from sql import goal_entries as goal_entries_db
from sql import goals as goals_db
from sql import books as books_db
from sql import families as families_db

router = APIRouter(prefix="/api/goals", tags=["goals"])

_CENT = Decimal("0.01")


def to_cents(value) -> Decimal:
    """Money value as a Decimal rounded to cents (avoids float artefacts like 0.30000000000000004)."""
    return Decimal(repr(float(value or 0))).quantize(_CENT, rounding=ROUND_HALF_UP)


def _money(value: Decimal) -> float:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _entry_member(book: Book) -> Optional[str]:
    """Who a goal entry records: the acting member in a family book, nobody in a personal book."""
    return book.member["id"] if book.is_family else None


def _goal_response(g: dict) -> GoalResponse:
    """The API shape of a goal read from the database (one builder for every goal route)."""
    return GoalResponse(
        id=g["_id"],
        book_id=g["book_id"],
        name=g["name"],
        target_amount=g["target_amount"],
        current_amount=g["current_amount"],
        target_date=g.get("target_date"),
        goal_type=GoalType(g["goal_type"]),
        status=GoalStatus(g["status"]),
        progress_percentage=(g["current_amount"] / g["target_amount"] * 100) if g["target_amount"] > 0 else 0,
        currency=g.get("currency", "usd"),
        created_at=g["created_at"],
        updated_at=g.get("updated_at", g["created_at"]),
        achieved_at=g.get("achieved_at")
    )


async def _history_entries(book: Book, entries: List[dict]) -> List[GoalEntryResponse]:
    """Goal entries as the API shows them: in a family book each names the member who moved the money."""
    # Former members keep their names, so every member row counts; an id with no row names nobody.
    names = {m["id"]: m["display_name"] for m in await families_db.list_members(book.family["id"])} if book.is_family else {}
    return [
        GoalEntryResponse(
            id=e["_id"],
            kind=e["kind"],
            amount=e["amount"],
            created_at=e["created_at"],
            added_by=AddedBy(member_id=e["added_by_member_id"], display_name=names[e["added_by_member_id"]])
            if e["added_by_member_id"] in names else None,
        )
        for e in entries
    ]


async def _stored_goal(book: Book, goal_id: str) -> Optional[GoalResponse]:
    """The goal as the API shows it, None when it isn't in the book (any more)."""
    goal = await goals_db.get_goal(goal_id, book.id)
    return _goal_response(goal) if goal else None


# ==================== FINANCIAL GOALS ====================

@router.post("", response_model=GoalResponse)
async def create_goal(
    goal_data: GoalCreate,
    book: Book = Depends(get_book),
    once: SaveOnce = Depends(save_once)
):
    """Create a new financial goal in the request's book"""
    return await once.answer(goal_data, book.id, lambda: _create_goal(goal_data, book, once),
                             lambda ids: _stored_goal(book, ids["goal"]))


async def _create_goal(goal_data: GoalCreate, book: Book, once: SaveOnce) -> GoalResponse:
    require_writable(book)
    require_admin(book)
    currency_list.require_active(goal_data.currency, book.person)
    initial = to_cents(goal_data.initial_contribution or 0)
    target = to_cents(goal_data.target_amount)
    if target <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target amount must be at least 0.01")
    if initial > target:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Initial contribution cannot exceed the target amount"
        )

    goal_id = str(uuid.uuid4())

    # Serialize with other balance-moving operations of this user so two concurrent
    # requests can't both allocate the same available balance.
    async with get_book_money_lock(book.id, once.claim(goal=goal_id)):
        if initial > 0:
            # Check (inside the lock) that the user has enough available balance
            balance_data = await get_book_balance(book.id, goal_data.currency)
            available_balance = to_cents(balance_data["available_balance"])
            if initial > available_balance:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Insufficient balance. Available for goals: {currency_list.format_amount(available_balance, goal_data.currency)}"
                )

        now = datetime.now(UTC)
        current_amount = _money(initial)

        # Check if goal is already achieved
        status_value = GoalStatus.ACHIEVED if initial >= target else GoalStatus.ACTIVE
        achieved_at = now if status_value == GoalStatus.ACHIEVED else None

        new_goal = {
            "_id": goal_id,
            "book_id": book.id,
            "name": goal_data.name,
            "target_amount": _money(target),
            "target_date": goal_data.target_date,
            "goal_type": goal_data.goal_type.value,
            "status": status_value.value,
            "currency": goal_data.currency,
            "created_at": now,
            "updated_at": now,
            "achieved_at": achieved_at
        }

        await goals_db.insert_goal(new_goal)
        if initial > 0:  # the goal's money is its entries: the initial contribution is the first one
            await goal_entries_db.add_entry(goal_id, goal_entries_db.KIND_START, initial, _entry_member(book))

        # AI data stale (same transaction as the goal)
        await books_db.mark_ai_data_stale(book.id)

    progress = (current_amount / new_goal["target_amount"] * 100) if new_goal["target_amount"] > 0 else 0

    return GoalResponse(
        id=goal_id,
        book_id=book.id,
        name=goal_data.name,
        target_amount=new_goal["target_amount"],
        current_amount=current_amount,
        target_date=goal_data.target_date,
        goal_type=goal_data.goal_type,
        status=status_value,
        progress_percentage=progress,
        currency=goal_data.currency,
        created_at=now,
        updated_at=now,
        achieved_at=achieved_at
    )


@router.get("", response_model=List[GoalResponse])
async def get_goals(
    book: Book = Depends(get_book),
    status_filter: Optional[GoalStatus] = None,
    currency: Optional[CurrencyCode] = None  # unknown codes are a 422, not a 500
):
    """Get all user goals"""
    goals = await goals_db.list_goals(
        book.id,
        status=status_filter.value if status_filter else None,
        currency=currency,
    )

    return [_goal_response(g) for g in goals]


@router.get("/summary", response_model=GoalsSummary)
async def get_goals_summary(
    book: Book = Depends(get_book),
    currency: Optional[CurrencyCode] = None  # unknown codes are a 422, not a 500
):
    """Get summary of all goals"""
    goals = await goals_db.list_goals(book.id, currency=currency)

    total_goals = len(goals)
    active_goals = len([g for g in goals if g["status"] == "active"])
    achieved_goals = len([g for g in goals if g["status"] == "achieved"])
    # Every goal holding money (active AND achieved), the same set as the dashboard's
    # "set aside for goals" (allocated_by_currency sums current_amount over all goals).
    total_allocated = sum(g["current_amount"] for g in goals)
    total_target = sum(g["target_amount"] for g in goals)
    overall_progress = (total_allocated / total_target * 100) if total_target > 0 else 0

    return GoalsSummary(
        total_goals=total_goals,
        active_goals=active_goals,
        achieved_goals=achieved_goals,
        total_allocated=total_allocated,
        total_target=total_target,
        overall_progress=overall_progress,
        currency=currency
    )


@router.get("/{goal_id}", response_model=GoalResponse)
async def get_goal(
    goal_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Get a specific goal"""
    goal = await goals_db.get_goal(goal_id, book.id)

    if not goal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Goal not found"
        )

    return _goal_response(goal)


@router.get("/{goal_id}/history", response_model=GoalHistoryResponse)
async def get_goal_history(
    goal_id: str = Path(...),
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
    book: Book = Depends(get_book)
):
    """A page of the goal's money movements, newest first (readable by anyone who can read the book)"""
    if not await goals_db.get_goal(goal_id, book.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")

    entries = await goal_entries_db.list_entries(goal_id, limit, offset)
    total = await goal_entries_db.count_entries(goal_id)
    return GoalHistoryResponse(entries=await _history_entries(book, entries), total=total)


@router.put("/{goal_id}", response_model=GoalResponse)
async def update_goal(
    goal_id: str = Path(...),
    goal_data: GoalUpdate = ...,
    book: Book = Depends(get_book)
):
    """Update a goal's details"""
    require_writable(book)
    require_admin(book)
    goal = await goals_db.get_goal(goal_id, book.id)

    if not goal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Goal not found"
        )

    update_data = {"updated_at": datetime.now(UTC)}

    if goal_data.name is not None:
        update_data["name"] = goal_data.name
    if goal_data.target_amount is not None:
        new_target = to_cents(goal_data.target_amount)
        if new_target <= 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target amount must be at least 0.01")
        update_data["target_amount"] = _money(new_target)
        if to_cents(goal["current_amount"]) >= new_target:
            update_data["status"] = GoalStatus.ACHIEVED.value
            if not goal.get("achieved_at"):
                update_data["achieved_at"] = datetime.now(UTC)
        else:
            update_data["status"] = GoalStatus.ACTIVE.value
            update_data["achieved_at"] = None
    if goal_data.target_date is not None:
        update_data["target_date"] = goal_data.target_date
    if goal_data.goal_type is not None:
        update_data["goal_type"] = goal_data.goal_type.value

    updated_goal = await goals_db.update_goal(goal_id, update_data)

    await books_db.mark_ai_data_stale(book.id)

    return _goal_response(updated_goal)


@router.post("/{goal_id}/contribute", response_model=GoalResponse)
async def contribute_to_goal(
    goal_id: str = Path(...),
    contribution: GoalContribution = ...,
    book: Book = Depends(get_book),
    once: SaveOnce = Depends(save_once)
):
    """Add or reduce amount from a goal (serialized per book: one entry per call, written under the money lock)"""
    return await once.answer(contribution, book.id, lambda: _contribute(goal_id, contribution, book, once),
                             lambda ids: _stored_goal(book, ids["goal"]))


async def _contribute(goal_id: str, contribution: GoalContribution, book: Book, once: SaveOnce) -> GoalResponse:
    require_writable(book)
    amount = to_cents(contribution.amount)
    if amount < 0:
        require_admin(book)  # taking money out of a family goal is for admins; adding is for every member
    if amount == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Contribution amount must not be zero")

    # Serialize all balance-moving operations of this user (database row lock, so across
    # workers too): two concurrent contributions can't both spend the same available balance.
    async with get_book_money_lock(book.id, once.claim(goal=goal_id)):
        # 1. READ (inside the lock): Fetch the goal state
        goal = await goals_db.get_goal(goal_id, book.id)

        if not goal:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")

        # 2. CAPTURE STATE
        original_amount = goal["current_amount"]
        original = to_cents(original_amount)
        target = to_cents(goal["target_amount"])

        if goal["status"] == GoalStatus.ACHIEVED.value and amount > 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot add funds to an achieved goal")

        goal_currency = goal.get("currency", "usd")

        old_progress = (original_amount / goal["target_amount"] * 100) if goal["target_amount"] > 0 else 0
        new_total = original + amount

        # --- VALIDATION LOGIC (cent-exact) ---
        if amount > 0:
            if new_total > target:
                max_can_add = max(target - original, Decimal("0"))
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot exceed target amount. Maximum you can add: {currency_list.format_amount(max_can_add, goal_currency)}"
                )

            # Re-read balance inside the lock
            balance_data = await get_book_balance(book.id, goal_currency)
            available_balance = to_cents(balance_data["available_balance"])

            if amount > available_balance:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Insufficient balance. Available for goals: {currency_list.format_amount(available_balance, goal_currency)}"
                )

        if amount < 0 and -amount > original:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot reduce more than current amount: {currency_list.format_amount(original, goal_currency)}"
            )

        new_amount = _money(new_total)

        # --- STATUS CALCULATION ---
        new_status = goal["status"]
        achieved_at = goal.get("achieved_at")
        now = datetime.now(UTC)

        if new_total >= target and new_status == GoalStatus.ACTIVE.value:
            new_status = GoalStatus.ACHIEVED.value
            achieved_at = now
        elif new_total < target and new_status == GoalStatus.ACHIEVED.value:
            new_status = GoalStatus.ACTIVE.value
            achieved_at = None

        # --- WRITE (one transaction under the lock): the status, then the entry that moves the money ---
        # The update comes first: it locks the goal row, so a goal deleted meanwhile is a 404 here rather than a
        # foreign-key error on the entry.
        if await goals_db.update_goal(goal_id, {"status": new_status, "updated_at": now, "achieved_at": achieved_at}) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
        kind = goal_entries_db.KIND_ADD if amount > 0 else goal_entries_db.KIND_WITHDRAW
        await goal_entries_db.add_entry(goal_id, kind, amount, _entry_member(book))

        # AI data stale (same transaction as the contribution)
        await books_db.mark_ai_data_stale(book.id)

    # --- POST-UPDATE ACTIONS ---
    new_progress = (new_amount / goal["target_amount"] * 100) if goal["target_amount"] > 0 else 0

    if amount > 0:
        await check_goal_notifications(
            book_id=book.id,
            goal_id=goal_id,
            old_progress=old_progress,
            new_progress=new_progress,
            goal_label=goal["name"]
        )
        if new_status != GoalStatus.ACHIEVED.value:  # "achieved" says it all: no second notice for the same payment
            await check_milestone_amount(
                book_id=book.id,
                goal_id=goal_id,
                old_amount=original_amount,
                new_amount=new_amount,
                goal_label=goal["name"]
            )

    updated_goal = await goals_db.get_goal(goal_id, book.id)

    return _goal_response(updated_goal)


@router.delete("/{goal_id}")
async def delete_goal(
    goal_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Delete a goal and return its amount to balance"""
    require_writable(book)
    require_admin(book)
    # Under the book's money lock (one transaction), like Add/Withdraw: the goal, its history and the family's record
    # of the delete are read, removed and written in one go, so a record's amount always matches its history.
    async with get_book_money_lock(book.id):
        goal = await goals_db.get_goal(goal_id, book.id)

        if not goal:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Goal not found"
            )

        returned_amount = goal["current_amount"]
        snapshot = None
        if book.is_family:
            every = await goal_entries_db.all_entries(goal_id)
            snapshot = {
                "item": _goal_response(goal).model_dump(mode="json"),
                "history": GoalHistoryResponse(entries=await _history_entries(book, every), total=len(every)).model_dump(mode="json"),
            }

        if await goals_db.delete_goal(goal_id, book.id) == 0:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to delete goal"
            )

        if snapshot is not None:
            await record_deletion(book.id, book.member["id"], "goal", goal_id, goal["name"], goal["current_amount"],
                                  goal["currency"], snapshot)

        await books_db.mark_ai_data_stale(book.id)

    return {
        "message": "Goal deleted successfully",
        "returned_amount": returned_amount
    }


@router.get("/summary/all-currencies", response_model=MultiCurrencyGoalsSummary)
async def get_multi_currency_goals_summary(
    book: Book = Depends(get_book)
):
    """Get summary of all goals with per-currency breakdown"""
    all_goals = await goals_db.list_goals(book.id)

    total_goals = len(all_goals)
    active_goals = len([g for g in all_goals if g["status"] == "active"])
    achieved_goals = len([g for g in all_goals if g["status"] == "achieved"])

    # Group goals by currency
    currency_groups = {}
    for goal in all_goals:
        currency = goal.get("currency", "usd")
        if currency not in currency_groups:
            currency_groups[currency] = []
        currency_groups[currency].append(goal)

    # Calculate summary for each currency
    currency_summaries = []
    for currency, goals in currency_groups.items():
        active = [g for g in goals if g["status"] == "active"]
        achieved = [g for g in goals if g["status"] == "achieved"]

        # Active AND achieved goals, matching the goal count the app shows and the
        # dashboard's "set aside for goals" (which sums every goal's current_amount).
        total_allocated = sum(g["current_amount"] for g in goals)
        total_target = sum(g["target_amount"] for g in goals)
        overall_progress = (total_allocated / total_target * 100) if total_target > 0 else 0

        currency_summaries.append(CurrencySummary(
            currency=currency,
            active_goals=len(active),
            achieved_goals=len(achieved),
            total_allocated=total_allocated,
            total_target=total_target,
            overall_progress=overall_progress
        ))

    return MultiCurrencyGoalsSummary(
        total_goals=total_goals,
        active_goals=active_goals,
        achieved_goals=achieved_goals,
        currency_summaries=currency_summaries
    )