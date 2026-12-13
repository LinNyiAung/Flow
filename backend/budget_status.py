"""A budget's status, worked out from its dates and its figures. Pure functions (no database), so the read layer
(sql/budgets.py) and budget_service can both use them.

"Today" is the book's day: a personal book's person's, a family book's owner's (user_zones.book_zone).
"""
from datetime import datetime, timezone, tzinfo
from typing import Dict, Optional

from budget_models import BudgetStatus
from tz_utils import as_calendar_date, local_today


def calculate_budget_status(
    budget: Dict,
    current_date: datetime,
    tz: tzinfo,
    total_budget: Optional[float] = None,
    total_spent: Optional[float] = None,
) -> BudgetStatus:
    """
    Calculate the current status of a budget.

    current_date is a real instant (e.g. datetime.now(UTC)); its date in the book's zone `tz` ("today",
    user_zones.book_zone) is compared with the budget's start date and inclusive end date.

    total_budget / total_spent override the values in `budget`. Category `is_exceeded` flags are read from
    budget["category_budgets"], so the lines' figures must be attached first.
    """
    today = local_today(tz, current_date)

    # Check if budget hasn't started yet
    if today < as_calendar_date(budget["start_date"]):
        return BudgetStatus.UPCOMING

    # Check if budget period has ended (its end date is its last day)
    if today > as_calendar_date(budget["end_date"]):
        return BudgetStatus.COMPLETED

    if total_budget is None:
        total_budget = budget.get("total_budget", 0) or 0
    if total_spent is None:
        total_spent = budget.get("total_spent", 0) or 0

    if round(total_spent, 2) > round(total_budget, 2):
        return BudgetStatus.EXCEEDED

    # Check individual categories
    for cat_budget in budget.get("category_budgets", []):
        if cat_budget.get("is_exceeded", False):
            return BudgetStatus.EXCEEDED

    return BudgetStatus.ACTIVE


def is_budget_active(budget: Dict, current_date: datetime, tz: tzinfo) -> bool:
    """Check if a budget is running today: start_date <= today <= end_date.

    current_date is a real instant; "today" is its date in the book's zone `tz` (see calculate_budget_status).
    """
    today = local_today(tz, current_date)
    return as_calendar_date(budget["start_date"]) <= today <= as_calendar_date(budget["end_date"])


def derive_budget_state(budget: Dict, tz: tzinfo, current_date: Optional[datetime] = None) -> Dict:
    """Date + spend derived {"status": str, "is_active": bool} for a budget document, "today" in the book's zone `tz`.
    The document must carry its figures (total_spent, the lines' is_exceeded): the read layer attaches them."""
    now = current_date or datetime.now(timezone.utc)
    return {
        "status": calculate_budget_status(budget, now, tz).value,
        "is_active": is_budget_active(budget, now, tz),
    }


# A budget is "running" (counts as the user's current budget for chat, insights and
# "ending soon" alerts) when today in the book's zone is inside its date window AND its
# status is active or exceeded. Exceeded budgets are still running.
RUNNING_BUDGET_STATUSES = (BudgetStatus.ACTIVE.value, BudgetStatus.EXCEEDED.value)
