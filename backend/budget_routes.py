import logging
import uuid
from datetime import datetime, tzinfo, UTC
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException, status, Depends, Query, Path
from pydantic import ValidationError


from ai_providers.errors import AllProvidersFailed
from models import CurrencyCode
import currency_list
from finite_utils import finite_or
from families.book import Book, book_currency, get_book, require_admin, require_writable
from families.deletions import record_deletion
import app_control
import budget_alerts
from plans import quota

from budget_categories import allocation_key, line_fields
from category_picking import category_refusal, pick_category
from sql.categories import load_index
from budget_models import AIBudgetRequest, AIBudgetSuggestion, BudgetCreate, BudgetPeriod, BudgetResponse, BudgetStatus, BudgetSummary, BudgetUpdate, CategoryBudget, CategoryBudgetIn, CurrencyBudgetSummary, MultiCurrencyBudgetSummary
from budget_service import (
    AIRequestRejected,
    BudgetAnalyzer,
    calculate_total_budget_excluding_subcategories,
    derive_budget_state,
    is_budget_active,
)


from notification_service import notify_budget_started, translate
from plans.access import user_language


from save_once import Repeated, SaveOnce, claimed, save_once
from sql import budgets as budgets_db
from sql.db import transaction as db_transaction
from sql import books as books_db
from user_zones import book_zone

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api/budgets", tags=["budgets"])

# Same wording as the transaction routes' request-level AI error.
_AI_BAD_REQUEST = "The AI service could not process this request. Please check it and try again."

# Statuses that count as the "current" budget set for summary totals.
_CURRENT_STATUSES = {BudgetStatus.ACTIVE.value, BudgetStatus.EXCEEDED.value}


_COUNTS = ("total_budgets", "active_budgets", "completed_budgets", "exceeded_budgets", "upcoming_budgets")

_CATEGORY_NUMBER_FIELDS = ("allocated_amount", "spent_amount", "percentage_used")


def _category_budget(cat: dict) -> CategoryBudget:
    """Build a CategoryBudget from a stored dict without failing on legacy invalid values."""
    # Legacy NaN/inf numbers can't be JSON-encoded (the whole response would 500).
    cat = {**cat, **{k: finite_or(cat[k]) for k in _CATEGORY_NUMBER_FIELDS if k in cat}}
    try:
        return CategoryBudget(**cat)
    except ValidationError:
        return CategoryBudget.model_construct(**cat)


def _budget_response(b: dict) -> BudgetResponse:
    return BudgetResponse(
        id=b["_id"],
        book_id=b["book_id"],
        name=b["name"],
        period=BudgetPeriod(b["period"]),
        start_date=b["start_date"],
        end_date=b["end_date"],
        category_budgets=[_category_budget(cat) for cat in b["category_budgets"]],
        total_budget=finite_or(b["total_budget"]),
        total_spent=finite_or(b["total_spent"]),
        remaining_budget=finite_or(b["remaining_budget"]),
        percentage_used=finite_or(b["percentage_used"]),
        status=BudgetStatus(b["status"]),
        description=b.get("description"),
        is_active=b["is_active"],
        auto_create_enabled=b.get("auto_create_enabled", False),
        auto_create_with_ai=b.get("auto_create_with_ai", False),
        parent_budget_id=b.get("parent_budget_id"),
        currency=b.get("currency", "usd"),
        created_at=b["created_at"],
        updated_at=b["updated_at"]
    )


async def _category_lines(lines: List[CategoryBudgetIn], language: str, keep=()) -> List[dict]:
    """A request's lines as stored dicts: each line's category is picked by `category_id` or, from an older app, by its
    names (a blank sub means the main), and carries the ids and current names. A hidden category is refused unless the
    budget already has it (`keep`: the ids of its lines). 422 in the caller's `language` when there is no line, or two
    for one category (a main and a sub of it are two categories)."""
    if not lines:
        raise category_refusal("budget_no_category", translate("budget_no_category_msg", language))
    index = await load_index()
    picked = [{**line.model_dump(),
               **line_fields(index, pick_category(index, "outflow", line.category_id, line.main_category,
                                                  line.sub_category, f"Budget line #{n}: ", noun="budget lines",
                                                  allow_main=True, keep=keep))}
              for n, line in enumerate(lines, 1)]
    seen = set()
    for line in picked:
        key = allocation_key(line)
        if key in seen:
            en, my = (line["sub_category"] or line["main_category"]), (line["sub_category_my"] or line["main_category_my"])
            raise category_refusal("budget_category_repeated", translate(
                "budget_category_repeated_msg", language, category=my if language == "my" and my else en))
        seen.add(key)
    return picked


def _currency(budget: dict) -> str:
    return budget.get("currency", "usd")


async def _summaries(book: Book, budgets: List[dict], tz: tzinfo) -> Dict[str, dict]:
    """{currency: counts + totals} of the book's budgets, using date/spend-derived status ("today" in the book's zone
    `tz`). The limits are added up; an entry that several current budgets cover is spent once."""
    now = datetime.now(UTC)
    groups: Dict[str, List[tuple]] = {}
    for budget in budgets:
        groups.setdefault(_currency(budget), []).append((budget, derive_budget_state(budget, tz, now)["status"]))
    # Exceeded budgets are still "current": they count in the totals.
    spent = await budgets_db.spent_once(
        book.id, [b["_id"] for group in groups.values() for b, s in group if s in _CURRENT_STATUSES])
    return {currency: _summarize(group, spent.get(currency, 0.0)) for currency, group in groups.items()}


def _summarize(group: List[tuple], total_spent: float) -> dict:
    """The counts and totals of (budget, status) pairs in one currency."""
    states = [s for _, s in group]
    total_allocated = sum(finite_or(b.get("total_budget", 0) or 0) for b, s in group if s in _CURRENT_STATUSES)
    return {
        "total_budgets": len(group),
        "active_budgets": states.count(BudgetStatus.ACTIVE.value),
        "upcoming_budgets": states.count(BudgetStatus.UPCOMING.value),
        "completed_budgets": states.count(BudgetStatus.COMPLETED.value),
        "exceeded_budgets": states.count(BudgetStatus.EXCEEDED.value),
        "total_allocated": total_allocated,
        "total_spent": total_spent,
        "overall_remaining": round(total_allocated - total_spent, 2),
    }

# ==================== BUDGETS ====================

@router.post("/ai-suggest", response_model=AIBudgetSuggestion)
async def get_ai_budget_suggestions(
    request: AIBudgetRequest,
    book: Book = Depends(get_book)
):
    """Get AI-generated budget suggestions: one "budget_suggestion" use per request that the AI answered.

    The suggestions are from the request's book; the use is the person's. It is reserved before the AI call (a
    PlanError passes through the handlers below) and kept only when the AI's answer is what comes back (a first guess
    from little data too). An error, and the simple rule-based suggestions that replace an AI that could not answer (or
    was not asked: no entry, no income and no note to go on), give it back.
    """
    current_user = book.person
    app_control.require_on("budget_ideas", user_language(current_user))
    require_admin(book)
    analyzer = BudgetAnalyzer(book.id, user_language(current_user), ai_user_id=current_user["_id"])
    reservation = await quota.reserve(current_user, "budget_suggestion")
    try:
        suggestions = await _ai_budget_suggestions(request, analyzer)
    except BaseException:
        await quota.give_back(reservation)
        raise
    if analyzer.used_ai:
        reservation.commit()
    else:
        await quota.give_back(reservation)
    return suggestions


async def _ai_budget_suggestions(request: AIBudgetRequest, analyzer: BudgetAnalyzer):
    try:
        suggestions = await analyzer.generate_ai_suggestions(
            period=request.period,
            start_date=request.start_date,
            end_date=request.end_date,
            analysis_months=request.analysis_months,
            include_categories=request.include_categories,
            user_context=request.user_context,
            currency=request.currency  # NEW
        )

        return suggestions

    except HTTPException:
        raise
    except AllProvidersFailed as e:
        # Fixed message: the failures' text could carry provider details.
        print(f"AI budget suggestions unavailable: {e}")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=translate("budget_ai_unavailable_msg", analyzer.language))
    except AIRequestRejected:
        # Already logged (redacted) by the service; the provider's text never reaches the response.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_AI_BAD_REQUEST)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        print(f"Error generating AI budget suggestions: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate budget suggestions: {str(e)}"
        )


@router.post("", response_model=BudgetResponse)
async def create_budget(
    budget_data: BudgetCreate,
    book: Book = Depends(get_book),
    once: SaveOnce = Depends(save_once)
):
    """Create a new budget (manual or from AI suggestions) in the request's book"""
    async def stored(ids: dict) -> Optional[BudgetResponse]:
        budget = await budgets_db.get_budget(ids["budget"], book.id)
        return _budget_response(budget) if budget else None

    return await once.answer(budget_data, book.id, lambda: _create_budget(budget_data, book, once), stored)


async def _create_budget(budget_data: BudgetCreate, book: Book, once: SaveOnce) -> BudgetResponse:
    require_writable(book)
    require_admin(book)
    currency_list.require_active(budget_data.currency, book.person)
    try:
        lines = await _category_lines(budget_data.category_budgets, user_language(book.person))
        budget_id = str(uuid.uuid4())
        now = datetime.now(UTC)

        # Calculate end date if not provided (custom budgets without end_date are
        # rejected by BudgetCreate validation with 422).
        if budget_data.end_date is None:
            analyzer = BudgetAnalyzer(book.id)
            try:
                start_date, end_date = analyzer.calculate_period_dates(
                    budget_data.period,
                    budget_data.start_date,
                    None
                )
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
        else:
            start_date = budget_data.start_date
            end_date = budget_data.end_date  # the inclusive last day

        # Determine if currently active (a budget's status is once per book: the book's today)
        tz = await book_zone(book.id)
        window = {"start_date": start_date, "end_date": end_date}
        is_active = is_budget_active(window, now, tz)

        new_budget = {
            "_id": budget_id,
            "book_id": book.id,
            "name": budget_data.name,
            "period": budget_data.period.value,
            "start_date": start_date,
            "end_date": end_date,
            # Spend, status and is_active are worked out when the budget is read, never stored.
            "category_budgets": lines,
            # total_budget is the user's value (see BudgetUpdate rule).
            "total_budget": budget_data.total_budget,
            "description": budget_data.description,
            "auto_create_enabled": budget_data.auto_create_enabled,
            "auto_create_with_ai": budget_data.auto_create_with_ai,
            "parent_budget_id": None,
            "currency": budget_data.currency,
            # Already-running budgets get "budget_started" right below; upcoming ones get
            # the one-time "budget now active" when they start (see notify_budget_now_active_once).
            "started_notified": is_active,
            "created_at": now,
            "updated_at": now
        }

        async with claimed(once.claim(budget=budget_id)):
            await budgets_db.insert_budget(new_budget)

        # Entries already in its days may make an alert due. The budget is saved: a failure here must not turn the
        # create into a 500 (a retry would make a second budget).
        try:
            await budget_alerts.check_book(book.id, budget_data.currency)
        except Exception:
            logger.exception("Budget alert check after create failed")

        if is_active:
            await notify_budget_started(
                book_id=book.id,
                budget_id=budget_id,
                budget_name=budget_data.name,
                total_budget=budget_data.total_budget,
                period=budget_data.period.value
            )

        # Mark AI data as stale
        await books_db.mark_ai_data_stale(book.id)

        # Get updated budget
        updated_budget = await budgets_db.get_budget(budget_id, book.id, tz=tz)

        return _budget_response(updated_budget)

    except (HTTPException, Repeated):
        raise
    except Exception as e:
        print(f"Error creating budget: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create budget: {str(e)}"
        )


@router.get("", response_model=List[BudgetResponse])
async def get_budgets(
    book: Book = Depends(get_book),
    active_only: bool = Query(default=False),
    period: Optional[BudgetPeriod] = None,
    currency: Optional[CurrencyCode] = None
):
    """Get all budgets of the request's book"""
    try:
        # Figures, status and is_active are worked out when read, on the book's day
        budgets = await budgets_db.list_budgets(
            book.id,
            period=period.value if period else None,
            currency=currency,
            tz=await book_zone(book.id),
        )

        if active_only:
            budgets = [b for b in budgets if b.get("is_active")]

        return [_budget_response(b) for b in budgets]

    except Exception as e:
        print(f"Error fetching budgets: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch budgets"
        )


@router.get("/summary", response_model=BudgetSummary)
async def get_budgets_summary(
    book: Book = Depends(get_book),
    currency: Optional[CurrencyCode] = Query(default=None)
):
    """Get summary of budgets for specific currency"""
    try:
        # If currency not specified, use the book's (a family book's is its owner's)
        if currency is None:
            currency = await book_currency(book)

        tz = await book_zone(book.id)
        budgets = await budgets_db.list_budgets(book.id, currency=currency, tz=tz)

        summary = (await _summaries(book, budgets, tz)).get(getattr(currency, "value", currency))
        return BudgetSummary(**(summary or _summarize([], 0.0)), currency=currency)

    except Exception as e:
        print(f"Error calculating budget summary: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to calculate budget summary"
        )


@router.get("/summary/all-currencies", response_model=MultiCurrencyBudgetSummary)
async def get_multi_currency_budgets_summary(
    book: Book = Depends(get_book)
):
    """Get summary of all budgets with per-currency breakdown"""
    try:
        tz = await book_zone(book.id)
        all_budgets = await budgets_db.list_budgets(book.id, tz=tz)

        summaries = await _summaries(book, all_budgets, tz)

        return MultiCurrencyBudgetSummary(
            **{count: sum(s[count] for s in summaries.values()) for count in _COUNTS},
            currency_summaries=[CurrencyBudgetSummary(currency=c, **s) for c, s in summaries.items()]
        )

    except Exception as e:
        print(f"Error calculating multi-currency budget summary: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to calculate budget summary"
        )


@router.get("/{budget_id}", response_model=BudgetResponse)
async def get_budget(
    budget_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Get a specific budget (404 for any id outside the request's book)"""
    try:
        budget = await budgets_db.get_budget(budget_id, book.id)

        if not budget:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Budget not found"
            )

        return _budget_response(budget)

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error fetching budget: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch budget"
        )


@router.put("/{budget_id}", response_model=BudgetResponse)
async def update_budget(
    budget_id: str = Path(...),
    budget_data: BudgetUpdate = ...,
    book: Book = Depends(get_book)
):
    """
    Update a budget.

    total_budget rule: total_budget is the user's value. If the request sends
    total_budget it is stored as-is. If it sends category_budgets WITHOUT total_budget,
    the total is recomputed from the allocations (a sub-category line is not added
    when its main category has a line of its own).
    """
    require_writable(book)
    require_admin(book)
    try:
        budget = await budgets_db.get_budget(budget_id, book.id)

        if not budget:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Budget not found"
            )

        update_data = {"updated_at": datetime.now(UTC)}

        if budget_data.name is not None:
            update_data["name"] = budget_data.name

        if budget_data.description is not None:
            update_data["description"] = budget_data.description

        if budget_data.category_budgets is not None:
            # A category the budget already has stays allowed even when it has been hidden since.
            keep = {allocation_key(c) for c in budget["category_budgets"]}
            category_budgets = await _category_lines(budget_data.category_budgets, user_language(book.person), keep=keep)

            update_data["category_budgets"] = category_budgets
            if budget_data.total_budget is None:
                update_data["total_budget"] = calculate_total_budget_excluding_subcategories(category_budgets)

        if budget_data.total_budget is not None:
            update_data["total_budget"] = budget_data.total_budget

        if budget_data.auto_create_enabled is not None:
            update_data["auto_create_enabled"] = budget_data.auto_create_enabled

        if budget_data.auto_create_with_ai is not None:
            update_data["auto_create_with_ai"] = budget_data.auto_create_with_ai

        # A changed limit (a line's, or the total) re-arms its 80%/100% alerts; this is before the new lines are written
        # and the clearing and the write are one transaction under the budget's row lock, shared with the alert check
        async with db_transaction():
            if not await budgets_db.lock_budget(budget_id):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
            current = await budgets_db.get_budget(budget_id, book.id) or budget  # as it is under the lock
            await budget_alerts.reset_for_edit(
                budget_id, current["category_budgets"], update_data.get("category_budgets", current["category_budgets"]),
                current["total_budget"], update_data.get("total_budget", current["total_budget"]))
            await budgets_db.update_budget(budget_id, update_data, book_id=book.id)

        # A new or lowered limit may make an alert due; the edit is saved, so a failure here is only logged
        try:
            await budget_alerts.check_book(book.id, budget["currency"])
        except Exception:
            logger.exception("Budget alert check after update failed")

        # Mark AI data as stale
        await books_db.mark_ai_data_stale(book.id)

        updated_budget = await budgets_db.get_budget(budget_id, book.id)
        if not updated_budget:  # deleted meanwhile
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")

        return _budget_response(updated_budget)

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error updating budget: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update budget"
        )


@router.delete("/{budget_id}")
async def delete_budget(
    budget_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Delete a budget"""
    require_writable(book)
    require_admin(book)
    try:
        # One transaction: the delete and the family's record of it stand or fall together.
        async with db_transaction():
            budget = await budgets_db.get_budget(budget_id, book.id)

            if not budget:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Budget not found"
                )
            snapshot = {"item": _budget_response(budget).model_dump(mode="json")} if book.is_family else None

            # Deleting an auto-created child leaves its parent with no next budget, which re-opens the parent for the
            # nightly rollover job.
            if await budgets_db.delete_budget(budget_id, book.id) == 0:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to delete budget"
                )

            if snapshot is not None:
                await record_deletion(book.id, book.member["id"], "budget", budget_id, budget["name"],
                                      budget["total_budget"], budget["currency"], snapshot)

            # Mark AI data as stale
            await books_db.mark_ai_data_stale(book.id)

        return {"message": "Budget deleted successfully"}

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error deleting budget: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete budget"
        )


@router.post("/{budget_id}/refresh")
async def refresh_budget(
    budget_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Refresh a budget: its figures are worked out on every read, so this sends the alerts that are due for the book's
    budgets in its currency now, before answering (allowed in a read-only family; admins only in a family book)"""
    require_admin(book)
    try:
        budget = await budgets_db.get_budget(budget_id, book.id)

        if not budget:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Budget not found"
            )

        await budget_alerts.check_book(book.id, budget["currency"])

        return {"message": "Budget refreshed successfully"}

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error refreshing budget: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to refresh budget"
        )
