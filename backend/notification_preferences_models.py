from pydantic import BaseModel, StringConstraints
from typing import Annotated, Dict, Optional
from datetime import datetime

# A time of day as "HH:MM", 00:00 to 23:59.
ClockTime = Annotated[str, StringConstraints(strict=True, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]

class NotificationPreferences(BaseModel):
    # Goal notifications
    goal_progress: bool = True
    goal_milestone: bool = True
    goal_approaching_date: bool = True
    goal_achieved: bool = True
    
    # Budget notifications
    budget_started: bool = True
    budget_ending_soon: bool = True
    budget_threshold: bool = True
    budget_exceeded: bool = True
    budget_auto_created: bool = True
    budget_now_active: bool = True
    
    # Transaction notifications
    large_transaction: bool = True
    unusual_spending: bool = True
    payment_reminder: bool = True
    recurring_transaction_created: bool = True
    recurring_transaction_ended: bool = True
    recurring_transaction_disabled: bool = True
    
    
    # Insights notifications
    weekly_insights_generated: bool = True
    monthly_insights_generated: bool = True

class NotificationPreferencesResponse(BaseModel):
    user_id: str
    preferences: NotificationPreferences
    updated_at: datetime
    # The daily reminder's time on the person's own clock ("HH:MM"), None when it is off.
    daily_reminder_time: Optional[str] = None

class NotificationPreferencesUpdate(BaseModel):
    preferences: Dict[str, bool] = {}
    daily_reminder_time: Optional[ClockTime] = None  # left out: unchanged; null: off