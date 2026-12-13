from enum import Enum
from pydantic import BaseModel, Field
from typing import Optional

from tz_utils import CalendarDate, WallClock

class RecurrenceFrequency(str, Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    ANNUALLY = "annually"

class RecurrenceConfig(BaseModel):
    frequency: RecurrenceFrequency
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)  # 0-6 for Monday-Sunday (weekly)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)  # 1-31 (monthly)
    month: Optional[int] = Field(default=None, ge=1, le=12)  # 1-12 (annually)
    day_of_year: Optional[int] = Field(default=None, ge=1, le=31)  # 1-31 (annually, day within `month`)
    end_date: Optional[CalendarDate] = None  # Optional last day of the recurrence (an occurrence on it is created)

class TransactionRecurrence(BaseModel):
    """What a new entry sends to start a repeat (enabled with a config); ignored on an entry's update. Other fields an
    older app still sends (last_created_date, parent_transaction_id) are dropped."""
    enabled: bool = False
    config: Optional[RecurrenceConfig] = None


class RecurrencePreviewRequest(BaseModel):
    start_date: WallClock
    frequency: RecurrenceFrequency
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)
    month: Optional[int] = Field(default=None, ge=1, le=12)
    day_of_year: Optional[int] = Field(default=None, ge=1, le=31)
    end_date: Optional[CalendarDate] = None
