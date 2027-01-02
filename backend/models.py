from pydantic import BaseModel, EmailStr
from pydantic import (BeforeValidator as _BeforeValidator, Field as _Field, StringConstraints as _StringConstraints,
                      field_validator as _field_validator)
from typing import Optional, List
from typing import Annotated as _Annotated, Literal as _Literal
from datetime import datetime
from enum import Enum

import currency_list
from recurrence_models import TransactionRecurrence
from tz_utils import WallClock

class TransactionType(str, Enum):
    INFLOW = "inflow"
    OUTFLOW = "outflow"
    
    
def _currency_code(value):
    """A currency code from the server's list (currency_list), trimmed and lowercased; anything else is refused."""
    if isinstance(value, str):
        code = value.strip().lower()
        if code in currency_list.codes():
            return code
    raise ValueError("unknown currency")


# A currency code kept in the `currencies` table (switched-off ones included).
CurrencyCode = _Annotated[str, _BeforeValidator(_currency_code)]


def _normalize_email_input(value):
    """Strip whitespace and lowercase e-mail input before EmailStr validation."""
    if isinstance(value, str):
        return value.strip().lower()
    return value


# E-mail address normalised to lowercase (used by all user auth request bodies)
NormalizedEmail = _Annotated[EmailStr, _BeforeValidator(_normalize_email_input)]

# Languages accepted by PUT /api/auth/language
SUPPORTED_LANGUAGES = ("en", "my")


class LanguageUpdate(BaseModel):
    language: _Literal["en", "my"]

class CurrencyUpdate(BaseModel):
    default_currency: CurrencyCode

class SubscriptionType(str, Enum):
    FREE = "free"
    PLUS = "plus"
    PRO = "pro"

class UserCreate(BaseModel):
    name: str
    email: NormalizedEmail
    password: str = _Field(..., min_length=6)

class UserLogin(BaseModel):
    email: NormalizedEmail
    password: str

class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    created_at: datetime
    subscription_type: SubscriptionType
    subscription_expires_at: Optional[datetime] = None
    default_currency: CurrencyCode = currency_list.SIGNUP_CURRENCY
    is_verified: bool = False
    has_claimed_free_trial: bool = False  # <-- NEW FIELD
    language: Optional[str] = None
    welcome_done: bool = False  # the app's welcome guide has been seen or skipped
    
    
class ForgotPasswordRequest(BaseModel):
    email: NormalizedEmail


class ResendVerificationRequest(BaseModel):
    email: NormalizedEmail
    only_if_needed: bool = False  # nothing is sent while a code that was sent still works


class VerifyEmailCodeRequest(BaseModel):
    email: NormalizedEmail
    password: str
    code: str


class DeleteAccountRequest(BaseModel):
    password: str


class VerifyOTPRequest(BaseModel):
    email: NormalizedEmail
    otp: str  # 6-digit string e.g. "482910"


class ResetPasswordRequest(BaseModel):
    email: NormalizedEmail
    reset_token: str
    new_password: str
    confirm_password: str
    
    

# NEW: Subscription update model
class SubscriptionUpdate(BaseModel):
    subscription_type: SubscriptionType
    subscription_expires_at: Optional[datetime] = None

# NEW: Profile update model
class ProfileUpdate(BaseModel):
    name: str

    @_field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        if len(v) > 100:
            raise ValueError("Name must be at most 100 characters")
        return v

    
class PasswordChange(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str
    # The push token of the device making the change: its row is kept, every other device is signed out.
    fcm_token: Optional[str] = None

class Token(BaseModel):
    access_token: str
    token_type: str
    user: UserResponse


# ---- Money validation (transactions / goals / budgets) ----
from pydantic import Field as _MoneyField
from typing import Annotated as _MoneyAnnotated

# Upper bound for any single money value. Large enough for MMK amounts, small
# enough that sums can never overflow to +/-inf.
MAX_MONEY_AMOUNT = 1e13

# Strictly positive, finite amount (NaN / +-inf rejected with 422).
PositiveAmount = _MoneyAnnotated[float, _MoneyField(gt=0, le=MAX_MONEY_AMOUNT, allow_inf_nan=False)]
# Zero or positive, finite amount.
NonNegativeAmount = _MoneyAnnotated[float, _MoneyField(ge=0, le=MAX_MONEY_AMOUNT, allow_inf_nan=False)]
# Any finite amount (sign allowed).
FiniteAmount = _MoneyAnnotated[float, _MoneyField(ge=-MAX_MONEY_AMOUNT, le=MAX_MONEY_AMOUNT, allow_inf_nan=False)]

# What a person types, in characters. The app stops sooner (frontend/lib/utils/text_limits.dart: 500 and 100 letters as
# a person counts them); a Myanmar letter with its marks is usually two to four characters here, so a full note fits.
MAX_NOTE_LENGTH = 2000
MAX_NAME_LENGTH = 400
# A note on an entry, a move, a repeat or a budget.
NoteText = _Annotated[str, _StringConstraints(max_length=MAX_NOTE_LENGTH)]
# The name of a goal or a budget: never empty, without the blanks round it.
NameText = _Annotated[str, _StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NAME_LENGTH)]


class TransactionCreate(BaseModel):
    type: TransactionType
    # Older apps send the English names; newer ones the id of the sub category (it wins over the names).
    main_category: Optional[str] = None
    sub_category: Optional[str] = None
    category_id: Optional[str] = None
    date: WallClock  # the local date and time picked on the phone (an offset sent with it is dropped, not applied)
    description: Optional[NoteText] = None
    recurrence: Optional[TransactionRecurrence] = None  # enabled with a config: the entry starts a repeat
    amount: PositiveAmount
    currency: CurrencyCode = "usd"  # NEW
    # Family book: the member ids it was for (None or [] = Whole family). Must be empty in a personal book.
    for_whom: Optional[List[str]] = _Field(default=None, max_length=100)
    # The account the entry is on (one of the caller's own in a personal book; in a family book the wallet in the
    # entry's currency). Left out: the book's default account in the currency.
    account_id: Optional[str] = None

class TransactionUpdate(BaseModel):
    type: Optional[TransactionType] = None
    main_category: Optional[str] = None
    sub_category: Optional[str] = None
    category_id: Optional[str] = None  # wins over the names
    date: Optional[WallClock] = None
    description: Optional[NoteText] = None
    recurrence: Optional[TransactionRecurrence] = None  # ignored: a repeat is changed through the repeat itself
    amount: Optional[PositiveAmount] = None
    currency: Optional[CurrencyCode] = None  # NEW
    # Family book: None (left out) keeps who it was for; [] makes it Whole family.
    for_whom: Optional[List[str]] = _Field(default=None, max_length=100)
    account_id: Optional[str] = None  # None (left out) keeps the account


class AddedBy(BaseModel):
    """The family member who recorded a family entry (a former member keeps their name)."""
    member_id: str
    display_name: str


class TransactionResponse(BaseModel):
    id: str
    book_id: str
    type: TransactionType
    main_category: str  # the category's current English names
    sub_category: str
    category_id: Optional[str] = None
    main_category_id: Optional[str] = None
    main_category_my: Optional[str] = None
    sub_category_my: Optional[str] = None
    date: WallClock
    description: Optional[str]
    repeat_id: Optional[str] = None  # the repeat that made it, or that it is the first entry of
    amount: float
    currency: CurrencyCode  # NEW
    created_at: datetime
    updated_at: datetime
    # Family book: who recorded it (null in a personal book or when not recorded) and who it was for ([] = Whole family).
    added_by: Optional[AddedBy] = None
    for_whom: List[str] = []
    # The account the entry is on; for a leg of a move, the move and its kind; for a family bill paid from a personal
    # account, the payment's move (paid_from_account_id is set only for the member who paid, from Task 5 on).
    account_id: Optional[str] = None
    move_id: Optional[str] = None
    move_kind: Optional[str] = None
    paid_by_move_id: Optional[str] = None
    paid_from_account_id: Optional[str] = None

class CategorySubResponse(BaseModel):
    id: str
    name: str
    name_my: Optional[str] = None
    key: Optional[str] = None  # a built-in category's permanent key, whatever it is called now; None for an added one


class CategoryResponse(BaseModel):
    main_category: str
    sub_categories: List[str]
    id: Optional[str] = None
    name_my: Optional[str] = None
    icon: Optional[str] = None
    subs: List[CategorySubResponse] = []

class TransactionExtraction(BaseModel):
    type: str
    main_category: str
    sub_category: str
    category_id: Optional[str] = None
    date: WallClock
    description: Optional[str] = None
    amount: float
    currency: CurrencyCode = "usd"  # NEW
    confidence: float
    reasoning: Optional[str] = None
    # "move": money moved between two of the person's own accounts (type and categories are then ""). The ids are the
    # accounts the AI named, when they match one of theirs; always null in a family book, which never lists accounts.
    kind: _Literal["entry", "move"] = "entry"
    account_id: Optional[str] = None
    to_account_id: Optional[str] = None

    @_field_validator("description", mode="after")
    @classmethod
    def _note_can_be_saved(cls, v: Optional[str]) -> Optional[str]:
        return v[:MAX_NOTE_LENGTH] if v else v

class TextExtractionRequest(BaseModel):
    # At most about 7 minutes of speech (every character is paid for in the prompt).
    text: str = _Field(..., max_length=10_000)
    # The voice_token transcribe-audio returned for this exact text: the voice entry is then one use, not two.
    voice_token: Optional[str] = None  # any value is accepted: an invalid or oversize one is ignored, never a 422

class MultipleTransactionExtraction(BaseModel):
    transactions: List[TransactionExtraction]
    total_count: int
    overall_confidence: float
    analysis: Optional[str] = None
    # A photo with no finished payment in it: `transactions` is then one item without an amount, for older apps, which
    # expect at least one; the app says so instead of showing it.
    nothing_found: bool = False
    
    
class FeedbackCategory(str, Enum):
    BUG = "bug"
    FEATURE = "feature_request"
    GENERAL = "general"
    USABILITY = "usability"

class FeedbackCreate(BaseModel):
    category: FeedbackCategory
    message: str
    rating: Optional[int] = _Field(None, ge=1, le=5)  # 1 to 5 stars
    screenshot_url: Optional[str] = None # Optional: if you plan to upload images later

    @_field_validator("message")
    @classmethod
    def _strip_message(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Message is required")
        if len(v) > 5000:
            raise ValueError("Message must be at most 5000 characters")
        return v

class FeedbackResponse(BaseModel):
    id: str
    user_id: str
    category: FeedbackCategory
    message: str
    rating: Optional[int]
    created_at: datetime
    status: str = "pending" # pending, reviewed, resolved