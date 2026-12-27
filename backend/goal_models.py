from pydantic import BaseModel, field_validator
from typing import List, Optional
from datetime import date, datetime
from enum import Enum

from models import AddedBy, CurrencyCode, FiniteAmount, NameText, NonNegativeAmount, PositiveAmount
from tz_utils import CalendarDate

class GoalType(str, Enum):
    SAVINGS = "savings"
    DEBT_REDUCTION = "debt_reduction"
    LARGE_PURCHASE = "large_purchase"

class GoalStatus(str, Enum):
    ACTIVE = "active"
    ACHIEVED = "achieved"

class GoalCreate(BaseModel):
    name: NameText
    target_amount: PositiveAmount
    target_date: Optional[CalendarDate] = None
    goal_type: GoalType
    initial_contribution: Optional[NonNegativeAmount] = 0.0
    currency: CurrencyCode = "usd"  # NEW

    @field_validator("initial_contribution", mode="after")
    @classmethod
    def _none_to_zero(cls, v):
        return 0.0 if v is None else v

class GoalUpdate(BaseModel):
    name: Optional[NameText] = None
    target_amount: Optional[PositiveAmount] = None
    target_date: Optional[CalendarDate] = None
    goal_type: Optional[GoalType] = None

class GoalContribution(BaseModel):
    amount: FiniteAmount  # Positive for adding, negative for reducing

    @field_validator("amount", mode="after")
    @classmethod
    def _non_zero(cls, v: float) -> float:
        if round(v, 2) == 0:
            raise ValueError("Contribution amount must not be zero")
        return v

class GoalResponse(BaseModel):
    id: str
    book_id: str
    name: str
    target_amount: float
    current_amount: float
    target_date: Optional[date]
    goal_type: GoalType
    status: GoalStatus
    progress_percentage: float
    created_at: datetime
    updated_at: datetime
    achieved_at: Optional[datetime] = None
    currency: CurrencyCode  # NEW

class GoalEntryResponse(BaseModel):
    id: str
    kind: str  # start | add | withdraw | carried_over
    amount: float  # signed: negative for a withdraw
    created_at: datetime
    added_by: Optional[AddedBy] = None  # the family member who moved the money; none in a personal book


class GoalHistoryResponse(BaseModel):
    entries: List[GoalEntryResponse]  # newest first
    total: int  # every entry of the goal, not just this page


class GoalsSummary(BaseModel):
    total_goals: int
    active_goals: int
    achieved_goals: int
    total_allocated: float
    total_target: float
    overall_progress: float
    currency: Optional[CurrencyCode] = None  # NEW - for currency-specific summary


class CurrencySummary(BaseModel):
    currency: CurrencyCode
    active_goals: int
    achieved_goals: int
    total_allocated: float
    total_target: float
    overall_progress: float

class MultiCurrencyGoalsSummary(BaseModel):
    total_goals: int
    active_goals: int
    achieved_goals: int
    currency_summaries: List[CurrencySummary]  # Per-currency breakdown
