from pydantic import BaseModel
from typing import Optional, List, Dict
from datetime import datetime
from enum import Enum

from models import CurrencyCode
from tz_utils import CalendarDate

class ReportPeriod(str, Enum):
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"
    CUSTOM = "custom"

class ReportRequest(BaseModel):
    """Week / month / year are the person's own (their zone, user_zones.user_zone); an old app's timezone_offset is
    ignored like any other unknown field."""
    period: ReportPeriod
    start_date: Optional[CalendarDate] = None  # custom period: the first and last day (inclusive)
    end_date: Optional[CalendarDate] = None
    currency: Optional[CurrencyCode] = None  # NEW - optional currency filter

class CategoryBreakdown(BaseModel):
    category: str
    main_category: str  # NEW - Add this field
    category_id: Optional[str] = None  # the sub category's id
    main_category_id: Optional[str] = None
    main_category_my: Optional[str] = None
    sub_category_my: Optional[str] = None
    amount: float
    percentage: float
    transaction_count: int

class GoalProgress(BaseModel):
    goal_id: str
    name: str
    target_amount: float
    current_amount: float
    progress_percentage: float
    status: str
    currency: CurrencyCode  # NEW

class FinancialReport(BaseModel):
    period: ReportPeriod
    start_date: datetime
    end_date: datetime

    # Overall metrics
    total_inflow: float
    total_outflow: float
    net_balance: float

    # Category breakdowns
    inflow_by_category: List[CategoryBreakdown]
    outflow_by_category: List[CategoryBreakdown]

    # Goals
    goals: List[GoalProgress]
    total_allocated_to_goals: float

    # Transaction counts
    total_transactions: int
    inflow_count: int
    outflow_count: int

    # Top categories
    top_income_category: Optional[str] = None
    top_expense_category: Optional[str] = None

    # Daily averages
    average_daily_inflow: float
    average_daily_outflow: float

    currency: CurrencyCode  # NEW - which currency this report is for
    generated_at: datetime


# NEW - Multi-currency report models
class CurrencyReport(BaseModel):
    currency: CurrencyCode
    total_inflow: float
    total_outflow: float
    net_balance: float
    inflow_by_category: List[CategoryBreakdown]
    outflow_by_category: List[CategoryBreakdown]
    total_transactions: int
    inflow_count: int
    outflow_count: int
    average_daily_inflow: float
    average_daily_outflow: float

class MultiCurrencyFinancialReport(BaseModel):
    period: ReportPeriod
    start_date: datetime
    end_date: datetime
    currency_reports: List[CurrencyReport]
    goals: List[GoalProgress]  # All goals across currencies
    total_transactions: int
    generated_at: datetime
