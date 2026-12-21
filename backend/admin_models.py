from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationInfo, field_validator
from typing import Dict, Literal, Optional, List
from datetime import datetime
from enum import Enum

from models import SubscriptionType, CurrencyCode
from notification_models import NotificationType

MAX_TITLE = 100  # the Broadcast form's limits
MAX_MESSAGE = 500


class AdminRole(str, Enum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    MODERATOR = "moderator"


class AdminCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: AdminRole = AdminRole.ADMIN


class AdminRoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: AdminRole


class AdminLogin(BaseModel):
    email: EmailStr
    password: str


class AdminResponse(BaseModel):
    id: str
    name: str
    email: str
    role: AdminRole
    created_at: datetime
    last_login: Optional[datetime] = None


class AdminToken(BaseModel):
    access_token: str
    token_type: str
    admin: AdminResponse


class AdminPasswordChange(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str
    
    
class AdminUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None


class TagRef(BaseModel):
    id: str
    name: str
    tone: str


class UserListResponse(BaseModel):
    id: str
    name: str
    email: str
    subscription_type: SubscriptionType  # as stored; an expired Plus/Pro stays here until the hourly expiry job
    effective_plan: SubscriptionType  # the plan the user has now (plans.access.effective_plan): what the badge shows
    subscription_expires_at: Optional[datetime] = None
    default_currency: CurrencyCode
    created_at: datetime
    total_transactions: int = 0
    total_goals: int = 0
    last_active: Optional[datetime] = None
    device_count: int = 0  # devices the person is signed in on (push tokens)
    language: str = "en"
    ai_cost_month: float = 0.0  # estimated AI spend (USD) since the start of the current UTC month
    suspended: bool = False
    tags: List[TagRef] = []


class DeviceInfo(BaseModel):
    """One device of a person. Never carries the push token."""
    created_at: datetime
    last_seen_at: datetime


class UserStatsResponse(BaseModel):
    total_users: int
    free_users: int
    plus_users: int
    pro_users: int
    paid_users: int  # plus + pro
    new_users_last_30_days: int
    active_users_last_7_days: int
    total_transactions: int
    total_goals: int


class SuspensionInfo(BaseModel):
    at: datetime
    reason: Optional[str] = None
    by_email: Optional[str] = None  # None when the admin who suspended is gone


class SignInInfo(BaseModel):
    is_verified: bool
    verified_at: Optional[datetime] = None
    last_sign_in_at: Optional[datetime] = None
    reset_locked_until: Optional[datetime] = None  # while wrong reset codes have locked the person out


class FixInfo(BaseModel):
    """What the "Fix it" tools need to show: whether a report is stuck and when the weekly insight can be rewritten."""
    stuck_report_since: Optional[datetime] = None  # created_at of the person's oldest pending custom report (any age)
    weekly_insight_at: Optional[datetime] = None  # when their latest real weekly insight was made
    insight_regenerate_after: Optional[datetime] = None  # while the 24 hour limit holds: when it lifts


class FamilyRef(BaseModel):
    """The family a person is an active member of, for the link from their page to Family books."""
    id: str
    name: str
    role: str
    members: int
    placeholders: int


class UserDetailResponse(BaseModel):
    id: str
    name: str
    email: str
    subscription_type: SubscriptionType  # as stored
    effective_plan: SubscriptionType  # the plan the user has now
    subscription_expires_at: Optional[datetime] = None
    trial_ends_at: Optional[datetime] = None  # set only while the person is on a free trial (the plan editor counts from now)
    default_currency: CurrencyCode
    language: str
    created_at: datetime
    total_transactions: int
    total_goals: int
    total_budgets: int
    total_chat_sessions: int
    last_active: Optional[datetime] = None
    device_count: int = 0
    devices: List[DeviceInfo] = []
    suspension: Optional[SuspensionInfo] = None
    sign_in: Optional[SignInInfo] = None
    fix: Optional[FixInfo] = None
    tags: List[TagRef] = []
    family: Optional[FamilyRef] = None


class UpdateUserSubscriptionRequest(BaseModel):
    subscription_type: SubscriptionType
    subscription_expires_at: Optional[datetime] = None
    # Whole kyat the person paid; empty counts the listed price for the time given (0 = a gift, shown as "free").
    amount_received_mmk: Optional[int] = Field(None, ge=0, le=100_000_000)


class AdminActionLog(BaseModel):
    id: str
    admin_id: Optional[str] = None
    admin_email: str
    action: str
    target_user_id: Optional[str] = None
    target_user_email: Optional[str] = None
    details: Optional[str] = None
    timestamp: datetime


class SystemStatsResponse(BaseModel):
    total_users: int
    free_users: int
    plus_users: int
    pro_users: int
    paid_users: int  # plus + pro
    total_transactions: int
    total_goals: int
    total_budgets: int
    total_chat_sessions: int
    total_notifications: int
    new_users_today: int
    new_users_this_week: int
    new_users_this_month: int
    active_users_today: int
    active_users_this_week: int
    pending_upgrade_requests: int = 0

    
class BroadcastText(BaseModel):
    """A broadcast's text and type: the body of the test send (POST /api/admin/broadcasts/test) and the base of the
    send and schedule bodies."""
    title: str
    message: str
    notification_type: NotificationType = NotificationType.SYSTEM_BROADCAST

    @field_validator("title", "message")
    @classmethod
    def _not_blank(cls, v: str, info: ValidationInfo) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        limit = MAX_TITLE if info.field_name == "title" else MAX_MESSAGE
        if len(v) > limit:
            raise ValueError(f"must be at most {limit} characters")
        return v


class BroadcastNotificationRequest(BroadcastText):
    target_users: Literal["all", "free", "plus", "pro", "paid"] = "all"  # paid = plus or pro
    # A saved group's id: when set, target_users is ignored and the broadcast copies the group's name and rules (R10).
    # Only the held send and the schedule take it; the synchronous send-now refuses it (ruling 23).
    group_id: Optional[str] = None


class BroadcastNotificationResponse(BaseModel):
    message: str
    total_users: int
    notifications_sent: int
    fcm_sent: int
    fcm_failed: int
    broadcast_id: Optional[str] = None
    
    
class AdminFeedbackListResponse(BaseModel):
    id: str
    user_id: str
    user_name: str
    user_email: str
    category: str
    message: str
    rating: Optional[int] = None
    created_at: datetime
    status: str
    assigned_to: Optional[Dict[str, str]] = None  # {id, name}; null when unassigned (or that admin is gone)
    reply_count: int = 0
    last_reply_at: Optional[datetime] = None


class FeedbackStatsResponse(BaseModel):
    total: int
    pending: int
    waiting: int
    reviewed: int
    resolved: int
    mine: Optional[int] = None  # the caller's own unresolved feedback; null for a moderator
    average_rating: Optional[float] = None