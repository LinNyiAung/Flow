from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Any, Optional, List, Dict
from datetime import date, datetime
from enum import Enum

from models import CurrencyCode, NameText, NonNegativeAmount, NoteText
from tz_utils import CalendarDate


def _validate_period_dates(period, start_date: date, end_date: Optional[date]):
    """Shared validation for budget create / AI-suggest requests (end_date is the inclusive last day)."""
    if period == BudgetPeriod.CUSTOM and end_date is None:
        raise ValueError("end_date is required for custom budgets")
    if end_date is not None and end_date < start_date:
        raise ValueError("end_date must be on or after start_date")

class BudgetPeriod(str, Enum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"
    CUSTOM = "custom"

class BudgetStatus(str, Enum):
    UPCOMING = "upcoming"
    ACTIVE = "active"
    COMPLETED = "completed"
    EXCEEDED = "exceeded"

class CategoryBudget(BaseModel):
    """Stored / response shape (lenient so legacy documents never break reads)."""
    main_category: str  # the main category only (its current name)
    sub_category: Optional[str] = None  # None for a main-only line
    allocated_amount: float
    spent_amount: float = 0.0
    percentage_used: float = 0.0
    is_exceeded: bool = False
    # The line's category: a main for a main-only line, else a sub. Lines are stored and matched by it; the names above
    # are what it is called now.
    category_id: Optional[str] = None
    main_category_id: Optional[str] = None
    main_category_my: Optional[str] = None
    sub_category_my: Optional[str] = None

class CategoryBudgetIn(CategoryBudget):
    """Client / AI input: allocated_amount must be finite and >= 0, a line names its category by `category_id` (which
    wins) or, from an older app, by main_category (the main category only: the old "Main - Sub" text is refused) and
    sub_category (blank: a main-only line)."""
    main_category: Optional[str] = None
    allocated_amount: NonNegativeAmount

    @field_validator("main_category", mode="after")
    @classmethod
    def _main_only(cls, v: Optional[str]) -> Optional[str]:
        if v and " - " in v:
            raise ValueError('main_category must not contain " - "; send the sub-category in sub_category')
        return v

    @field_validator("sub_category", mode="after")
    @classmethod
    def _blank_sub_is_none(cls, v: Optional[str]) -> Optional[str]:
        return v.strip() if v and v.strip() else None

class BudgetCreate(BaseModel):
    name: NameText
    period: BudgetPeriod
    start_date: CalendarDate
    end_date: Optional[CalendarDate] = None  # the inclusive last day
    category_budgets: List[CategoryBudgetIn]
    total_budget: NonNegativeAmount
    description: Optional[NoteText] = None
    auto_create_enabled: bool = False
    auto_create_with_ai: bool = False
    currency: CurrencyCode  # NEW

    @model_validator(mode="after")
    def _check_dates(self):
        _validate_period_dates(self.period, self.start_date, self.end_date)
        return self

class BudgetUpdate(BaseModel):
    name: Optional[NameText] = None
    category_budgets: Optional[List[CategoryBudgetIn]] = None
    # Rule: total_budget is the user's value. If omitted while category_budgets
    # is sent, it is recomputed from the category allocations (sub-categories
    # under a budgeted main category are not double counted).
    total_budget: Optional[NonNegativeAmount] = None
    description: Optional[NoteText] = None
    auto_create_enabled: Optional[bool] = None
    auto_create_with_ai: Optional[bool] = None
    # Note: currency cannot be changed after creation

class BudgetResponse(BaseModel):
    id: str
    book_id: str
    name: str
    period: BudgetPeriod
    start_date: date
    end_date: date  # the inclusive last day
    category_budgets: List[CategoryBudget]
    total_budget: float
    total_spent: float
    remaining_budget: float
    percentage_used: float
    status: BudgetStatus
    description: Optional[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    auto_create_enabled: bool = False
    auto_create_with_ai: bool = False
    parent_budget_id: Optional[str] = None
    currency: CurrencyCode  # NEW

class BudgetSummary(BaseModel):
    total_budgets: int
    active_budgets: int
    completed_budgets: int
    exceeded_budgets: int
    upcoming_budgets: int
    total_allocated: float
    total_spent: float
    overall_remaining: float
    currency: CurrencyCode  # NEW - for filtered summary

class AIBudgetRequest(BaseModel):
    period: BudgetPeriod
    start_date: CalendarDate
    end_date: Optional[CalendarDate] = None  # the inclusive last day
    name: Optional[str] = None
    description: Optional[str] = None
    include_categories: Optional[List[str]] = None
    analysis_months: Optional[int] = Field(default=3, ge=1, le=24)
    user_context: Optional[NoteText] = None
    currency: CurrencyCode  # NEW

    @field_validator("analysis_months", mode="after")
    @classmethod
    def _default_months(cls, v):
        return 3 if v is None else v

    @model_validator(mode="after")
    def _check_dates(self):
        _validate_period_dates(self.period, self.start_date, self.end_date)
        return self

class AIBudgetSuggestion(BaseModel):
    suggested_name: str
    period: BudgetPeriod
    start_date: date
    end_date: date  # the inclusive last day
    category_budgets: List[CategoryBudget]
    total_budget: float
    reasoning: str
    data_confidence: float
    warnings: List[str]
    analysis_summary: Dict[str, Any]
    currency: CurrencyCode  # NEW
    # True when the AI answered; False for the rule-based suggestions that replace it (nothing to go on, or no AI
    # could answer), which the app must not present as the AI's analysis.
    used_ai: bool = False
    
    
class CurrencyBudgetSummary(BaseModel):
    currency: CurrencyCode
    total_budgets: int
    active_budgets: int
    completed_budgets: int
    exceeded_budgets: int
    upcoming_budgets: int
    total_allocated: float
    total_spent: float
    overall_remaining: float

class MultiCurrencyBudgetSummary(BaseModel):
    total_budgets: int
    active_budgets: int
    completed_budgets: int
    exceeded_budgets: int
    upcoming_budgets: int
    currency_summaries: List[CurrencyBudgetSummary]