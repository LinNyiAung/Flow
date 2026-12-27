"""The repeats API's request and response bodies (spec: docs/superpowers/specs/2026-12-13-repeats-design.md)."""
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from models import AddedBy, CurrencyCode, NoteText, PositiveAmount, TransactionType
from recurrence_models import RecurrenceConfig
from tz_utils import CalendarDate, WallClock


class RepeatUpdate(BaseModel):
    """What may change on a repeat; left out (or null) means unchanged, except `description`, where null clears the
    note. It applies from the next copy on."""
    model_config = ConfigDict(extra="forbid")
    amount: Optional[PositiveAmount] = None
    category_id: Optional[str] = None
    account_id: Optional[str] = None  # the wallet or an account of the caller's, as for an entry; see repeat_routes
    currency: Optional[CurrencyCode] = None
    description: Optional[NoteText] = None
    for_whom: Optional[List[str]] = Field(default=None, max_length=100)  # [] = Whole family
    schedule: Optional[RecurrenceConfig] = None


class RepeatResponse(BaseModel):
    id: str  # the id of the repeat's first entry
    book_id: str
    type: TransactionType
    category_id: str
    main_category: str  # the category's current names
    sub_category: str
    main_category_my: Optional[str] = None
    sub_category_my: Optional[str] = None
    amount: float
    currency: CurrencyCode
    account_id: Optional[str] = None  # None: the book's default account in the currency
    description: Optional[str] = None
    for_whom: List[str] = []
    added_by: Optional[AddedBy] = None
    paid_from_account_id: Optional[str] = None  # the caller's own account that pays it; the payer only
    # Whose own account pays the next copies, for every member of the family; None when nobody's does right now
    # (moves.repeat_payer) and in a personal book. Which account it is stays the payer's alone.
    paid_by: Optional[AddedBy] = None
    paid_from_archived: bool = False  # the payer only: paid_from_account_id is archived, so the wallet pays for now
    schedule: RecurrenceConfig
    starts_at: WallClock
    status: str  # active, stopped or ended
    stopped_on: Optional[CalendarDate] = None
    next_date: Optional[CalendarDate] = None  # the next copy's date; None unless active (or when none is left)
    can_change: bool
    can_stop: bool
    can_delete: bool  # only one that makes no more copies (stopped or ended)
