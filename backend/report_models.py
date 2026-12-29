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


def category_breakdown(row, amount, count, total) -> CategoryBreakdown:
    """One by-category item from a row carrying category_id, main_category_id and the current names"""
    return CategoryBreakdown(
        category=f"{row['main_category']} > {row['sub_category']}",
        main_category=row["main_category"],
        category_id=row["category_id"],
        main_category_id=row["main_category_id"],
        main_category_my=row.get("main_category_my"),
        sub_category_my=row.get("sub_category_my"),
        amount=amount,
        percentage=(amount / total * 100) if total > 0 else 0,
        transaction_count=count,
    )


class AccountBreakdown(BaseModel):
    """One of the person's accounts over a report's period. Moves are neither income nor spending."""
    account_id: str
    name: str
    kind: str
    archived: bool
    income: float
    spending: float
    moved_in: float
    moved_out: float
    paid_for_family: float
    end_balance: float
    income_count: int
    spending_count: int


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
    days_counted: int  # what the averages are divided by (report_routes.days_counted)

    currency: CurrencyCode  # NEW - which currency this report is for
    generated_at: datetime
    by_account: List[AccountBreakdown] = []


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
    days_counted: int
    by_account: List[AccountBreakdown] = []

class MultiCurrencyFinancialReport(BaseModel):
    period: ReportPeriod
    start_date: datetime
    end_date: datetime
    currency_reports: List[CurrencyReport]
    goals: List[GoalProgress]  # All goals across currencies
    total_transactions: int
    generated_at: datetime
