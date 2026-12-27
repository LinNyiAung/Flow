import calendar
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, tzinfo, UTC
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from pydantic import ValidationError

from recurrence_models import RecurrenceConfig, RecurrenceFrequency
import currency_list
import moves
from sql import accounts as accounts_db
from sql import families as families_db
from sql import repeats as repeats_db
from sql import transactions as transactions_db
from sql import books as books_db
from utils import get_book_money_lock
from notification_service import create_notification
from tz_utils import as_calendar_date, as_wall_clock, day_bounds

logger = logging.getLogger(__name__)

# Safety cap: max occurrences generated for a single recurring transaction per job run.
MAX_CATCHUP_OCCURRENCES = 366

# Catch-up window: missed occurrences older than this many days (relative to the book's
# today) are skipped instead of being back-filled in one burst.
CATCHUP_WINDOW_DAYS = 31

# Hard bound on how many stale occurrences we will step over in one run (defensive; a
# daily recurrence 10 years behind is ~3650 steps).
MAX_SKIP_STEPS = 100_000


def _clamped(base: datetime, year: int, month: int, day: int) -> datetime:
    """`base` moved to year/month/day, clamping day to the last valid day of that month."""
    last_day = calendar.monthrange(year, month)[1]
    return base.replace(year=year, month=month, day=min(day, last_day))


def is_config_complete(config: RecurrenceConfig) -> bool:
    """True if the config has the fields its frequency needs."""
    if config.frequency == RecurrenceFrequency.WEEKLY:
        return config.day_of_week is not None
    if config.frequency == RecurrenceFrequency.MONTHLY:
        return config.day_of_month is not None
    if config.frequency == RecurrenceFrequency.ANNUALLY:
        return config.month is not None and config.day_of_year is not None
    return True


def complete_config(config: RecurrenceConfig, start: date) -> RecurrenceConfig:
    """`config` with the day fields its frequency needs, a missing one taken from the repeat's first date `start`
    (weekly from a Tuesday: every Tuesday). The database takes no repeat without them."""
    if is_config_complete(config):
        return config
    fallback = {RecurrenceFrequency.WEEKLY: {"day_of_week": start.weekday()},
                RecurrenceFrequency.MONTHLY: {"day_of_month": start.day},
                RecurrenceFrequency.ANNUALLY: {"month": start.month, "day_of_year": start.day}}[config.frequency]
    return config.model_copy(update={k: v for k, v in fallback.items() if getattr(config, k) is None})


def calculate_next_occurrence(
    last_date: datetime,
    config: RecurrenceConfig
) -> Optional[datetime]:
    """
    Calculate the first occurrence strictly AFTER last_date (compared by calendar date).

    Dates are local wall-clock values (naive datetimes; a date counts as its 00:00); the
    time-of-day of last_date is preserved. Days that don't exist in a month are clamped to
    the month's last day (Jan 31 monthly -> Feb 28/29; Apr 31 annually -> Apr 30).
    Returns None when the recurrence has ended or the config is incomplete.
    """
    last_date = as_wall_clock(last_date)
    end_date = as_calendar_date(config.end_date)

    if end_date and last_date.date() >= end_date:
        return None  # Recurrence has ended

    next_date: Optional[datetime] = None

    if config.frequency == RecurrenceFrequency.DAILY:
        next_date = last_date + timedelta(days=1)

    elif config.frequency == RecurrenceFrequency.WEEKLY:
        if config.day_of_week is None:
            return None
        days_ahead = config.day_of_week - last_date.weekday()
        if days_ahead <= 0:  # Target day already happened this week
            days_ahead += 7
        next_date = last_date + timedelta(days=days_ahead)

    elif config.frequency == RecurrenceFrequency.MONTHLY:
        if config.day_of_month is None:
            return None
        # Same month first (e.g. start Jan 5, day_of_month 20 -> Jan 20).
        candidate = _clamped(last_date, last_date.year, last_date.month, config.day_of_month)
        if candidate.date() <= last_date.date():
            year, month = last_date.year, last_date.month + 1
            if month > 12:
                year, month = year + 1, 1
            candidate = _clamped(last_date, year, month, config.day_of_month)
        next_date = candidate

    elif config.frequency == RecurrenceFrequency.ANNUALLY:
        if config.month is None or config.day_of_year is None:
            return None
        candidate = _clamped(last_date, last_date.year, config.month, config.day_of_year)
        if candidate.date() <= last_date.date():
            candidate = _clamped(last_date, last_date.year + 1, config.month, config.day_of_year)
        next_date = candidate

    # Whole-day semantics for end_date: an occurrence ON the end date is still created.
    if next_date and end_date and next_date.date() > end_date:
        return None

    return next_date


def rearmed_recurrence_pointer(start: date, config: RecurrenceConfig, today: date) -> date:
    """
    Pure helper: last_created_date (a date) to store when a recurrence is (re-)enabled or its
    schedule changes, so the daily job does NOT back-fill the past.

    Walks the occurrences after `start` and returns the date of the latest one on/before
    `today`, i.e. everything up to and including today counts as already handled. Returns
    `start`'s date itself when no occurrence falls in (start, today].

    Decision: if today is itself an occurrence date, today's occurrence is NOT created
    either (the user re-enabled/rescheduled today; the first auto-created transaction is
    the next occurrence after today). The pointer never moves before `start`.
    """
    current = as_wall_clock(start)
    for _ in range(MAX_SKIP_STEPS):
        nxt = calculate_next_occurrence(current, config)
        if nxt is None or nxt.date() > today:
            break
        current = nxt
    return current.date()


def recurrence_schedule_key(config) -> Optional[tuple]:
    """Comparable key of the schedule-defining fields (frequency + day fields; end_date excluded)."""
    if not config:
        return None
    try:
        cfg = config if isinstance(config, RecurrenceConfig) else RecurrenceConfig(**config)
    except (ValidationError, TypeError):
        return ("invalid", repr(config))
    return (cfg.frequency.value, cfg.day_of_week, cfg.day_of_month, cfg.month, cfg.day_of_year)


def occurrence_id(parent_id: str, occurrence_date: datetime) -> str:
    """Deterministic _id for an auto-created occurrence (makes creation idempotent)."""
    return f"{parent_id}:{occurrence_date:%Y%m%d}"


class OccurrencePlan(NamedTuple):
    dates: List[datetime]               # occurrences to create (oldest first)
    ended: bool                         # recurrence has no further occurrences
    skipped: int                        # stale occurrences skipped (older than the window)
    last_skipped: Optional[datetime]    # newest skipped occurrence (pointer target), if any


def plan_due_occurrences(
    last_created: datetime,
    config: RecurrenceConfig,
    today: date,
    limit: int = MAX_CATCHUP_OCCURRENCES,
    catchup_days: Optional[int] = CATCHUP_WINDOW_DAYS,
) -> OccurrencePlan:
    """
    Pure helper: occurrences after last_created (a local wall-clock datetime; the occurrences
    keep its time of day) whose calendar date is <= `today` (the book's today, so today's
    occurrence is due at the book's 06:00 run whatever the UTC date).

    Occurrences dated before (today - catchup_days) are skipped (counted, not returned;
    they don't count towards `limit`). At most `limit` occurrences are returned.
    """
    cutoff: Optional[date] = today - timedelta(days=catchup_days) if catchup_days is not None else None
    dates: List[datetime] = []
    skipped = 0
    last_skipped: Optional[datetime] = None
    current = as_wall_clock(last_created)
    while len(dates) < limit:
        nxt = calculate_next_occurrence(current, config)
        if nxt is None:
            return OccurrencePlan(dates, True, skipped, last_skipped)
        if nxt.date() > today:
            return OccurrencePlan(dates, False, skipped, last_skipped)
        if cutoff is not None and nxt.date() < cutoff:
            skipped += 1
            last_skipped = nxt
            if skipped >= MAX_SKIP_STEPS:
                return OccurrencePlan(dates, False, skipped, last_skipped)
        else:
            dates.append(nxt)
        current = nxt
    return OccurrencePlan(dates, False, skipped, last_skipped)


def due_occurrences(
    last_created: datetime,
    config: RecurrenceConfig,
    today: date,
    limit: int = MAX_CATCHUP_OCCURRENCES,
) -> Tuple[List[datetime], bool]:
    """
    Pure helper: all occurrences after last_created whose calendar date is <= `today` (the book's today, in its
    zone user_zones.book_zone; no catch-up window), capped at `limit`.
    Returns (dates, ended) where ended=True means the recurrence has no further occurrences.
    """
    plan = plan_due_occurrences(last_created, config, today, limit=limit, catchup_days=None)
    return plan.dates, plan.ended


async def _notice_recipient(repeat: dict) -> Optional[str]:
    """Who is told about a repeat: a personal book's person, or for a family book's repeat only the member who set it
    up, while that member is an active account member (else nobody). Never every member. (The notice links the
    repeat's book, which marks a family repeat's notice as the family's.)"""
    book = await books_db.get_book_row(repeat["book_id"])
    if book is None:
        return None
    if book["kind"] == "personal":
        return book["person_id"]
    member_id = repeat.get("added_by_member_id")
    return await families_db.active_member_user_id(book["id"], member_id) if member_id else None


async def _copy_exists_on_date(repeat: dict, occ_date: datetime) -> bool:
    """True if the repeat already has a copy on occ_date's calendar date: an entry with its repeat_id other than its
    first entry (older copies have uuid ids, so the deterministic id alone can't dedupe them)."""
    day = as_calendar_date(occ_date)
    return await repeats_db.entry_exists_on(repeat["book_id"], repeat["_id"], *day_bounds(day, day))


async def _repeat_account(repeat: dict) -> Optional[str]:
    """The account a copy of the repeat goes on: the repeat's own, while it exists, is not archived and is in the
    repeat's book and currency (an account's currency can change once it has no entries); else None, and the insert
    picks the book's default account in the currency."""
    if not repeat.get("account_id"):
        return None
    account = await accounts_db.get_account(repeat["account_id"])
    if (account is None or account["archived_at"] is not None or account["currency"] != repeat["currency"]
            or account["book_id"] != repeat["book_id"]):
        return None
    return account["_id"]


def _last_handled(repeat: dict) -> datetime:
    """The last occurrence of the repeat that was handled: its pointer's date, at the repeat's own time of day."""
    start = as_wall_clock(repeat["starts_at"])
    pointer = repeat.get("last_created_date")
    return datetime.combine(as_calendar_date(pointer), start.time()) if pointer else start


def _has_work(repeat: dict, today: date) -> bool:
    """True when _process_repeat has something to do for the repeat on `today`: the first step of its plan
    (plan_due_occurrences) finds an occurrence, or that there are no more. Also when that can't be told."""
    try:
        upcoming = calculate_next_occurrence(_last_handled(repeat), RecurrenceConfig(**repeat["config"]))
    except Exception:  # noqa: BLE001 - a bad row must not stop the others: the run deals with it (and logs it)
        return True
    return upcoming is None or upcoming.date() <= today


async def no_copy_due(books: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (book id, its today, its zone), the books for which recurring_for_book has nothing to do: no active
    repeat has a copy due or has reached its end."""
    todays = {book_id: today for book_id, today, _ in books}
    busy = {repeat["book_id"] for repeat in await repeats_db.active_schedules(list(todays))
            if _has_work(repeat, todays[repeat["book_id"]])}
    return set(todays) - busy


async def _process_repeat(
    repeat: dict,
    now: datetime,
    today: date,
    affected: Dict[str, Dict[str, List[datetime]]],
) -> int:
    """Create all due copies (dated up to its book's `today`) of one active repeat (sql.repeats doc), made from the
    repeat itself (never from an entry). Returns the number created. `now`: the instant stamped on the copies."""
    try:
        config = RecurrenceConfig(**repeat["config"])
    except ValidationError as e:
        logger.warning(f"Repeat {repeat['_id']}: invalid config, skipping: {e}")
        return 0

    # Copies keep the repeat's start time of day.
    plan = plan_due_occurrences(_last_handled(repeat), config, today)
    dates, ended = plan.dates, plan.ended

    if plan.skipped and plan.last_skipped is not None:
        # Too-old missed occurrences are not back-filled; just move the pointer past them.
        logger.warning(
            f"Repeat {repeat['_id']}: skipped {plan.skipped} missed occurrence(s) older than "
            f"{CATCHUP_WINDOW_DAYS} days (through {plan.last_skipped:%Y-%m-%d})"
        )
        await repeats_db.set_pointer(repeat["_id"], plan.last_skipped.date())

    created = 0
    last_new_id = None
    # A family repeat's copies keep who set it up and who it is for (so the adder may change them and the
    # per-person breakdown counts them).
    for_whom = list(repeat.get("for_whom") or [])
    # Copies go on the repeat's account, unless it has been archived (or deleted) or is in another currency since: then
    # the insert picks the book's default account in the currency (new entries never use an archived account).
    # (This pick is before the lock and is checked again under it, below; the e2e pause point sits on it.)
    account_id = await _repeat_account(repeat) if dates else None
    # A family bill paid from a member's own account is paid from there only while that member still can
    # (moves.repeat_payer); otherwise from the wallet alone.
    paid_by = await moves.repeat_payer(repeat) if dates else None
    for occ_date in dates:
        new_id = occurrence_id(repeat["_id"], occ_date)
        if await _copy_exists_on_date(repeat, occ_date):
            # Already created (possibly by an older run with a uuid id) - just advance the pointer.
            # Still refresh caches/budgets: a crashed run may have skipped that.
            affected[repeat["book_id"]][repeat["currency"]].append(occ_date)
            await repeats_db.set_pointer(repeat["_id"], occ_date.date())
            continue
        copy = {
            "_id": new_id,
            "book_id": repeat["book_id"],
            "account_id": account_id,
            "type": repeat["type"],
            "category_id": repeat["category_id"],  # the repeat's, also after it is hidden
            "date": occ_date,
            "description": repeat.get("description"),
            "amount": repeat["amount"],
            "currency": repeat["currency"],
            "created_at": now,
            "updated_at": now,
            "repeat_id": repeat["_id"],
            "added_by_member_id": repeat.get("added_by_member_id"),
        }
        # False = already created by a previous (possibly crashed) run: just advance the pointer.
        try:
            if paid_by:
                inserted = await moves.insert_paid_repeat(copy, *paid_by, for_whom)
            else:
                # Under the book's money lock (the one an account's currency change, delete and archive take), with the
                # account checked again: it may have changed since the check above.
                async with get_book_money_lock(repeat["book_id"]):
                    copy["account_id"] = await _repeat_account(repeat)
                    inserted = await transactions_db.insert_transaction(copy)
                    if inserted and for_whom:
                        await families_db.set_beneficiaries(new_id, for_whom)
        except currency_list.CurrencyNotAvailable:
            # The currency is switched off and the repeat has no account left in it to put a copy on (no new account
            # is opened in a switched-off currency). Make no copy and leave the pointer: the copies are made once an
            # account exists, unless the repeat reaches its end date in this run; then it is marked ended and those
            # copies are not made. Every later date of this run would fail the same way, so stop here: one warning per
            # repeat per run.
            logger.warning(f"Repeat {repeat['_id']}: no copy made, currency {repeat['currency']} is not available "
                           f"and the repeat has no usable account in it")
            break
        if inserted:
            created += 1
            last_new_id = new_id
        # Track even duplicates: a crashed run may have skipped the cache/budget refresh.
        affected[repeat["book_id"]][copy["currency"]].append(occ_date)

        # Advance the pointer after every copy so a crash never re-creates (and the deterministic id makes a retry
        # harmless anyway).
        await repeats_db.set_pointer(repeat["_id"], occ_date.date())

    label = repeat.get("description") or repeat["sub_category"]
    recipient = None
    if created or ended:
        try:
            recipient = await _notice_recipient(repeat)
        except Exception as e:
            logger.error(f"Could not find who to notify for repeat {repeat['_id']}: {e}")

    if created and recipient:
        amount_text = currency_list.format_amount(repeat["amount"], repeat["currency"])
        if created == 1:
            message = (
                f"Your recurring {repeat['type']} of {amount_text} "
                f"for '{label}' has been automatically created."
            )
        else:
            message = (
                f"{created} occurrences of your recurring {repeat['type']} of "
                f"{amount_text} for '{label}' have been automatically created."
            )
        try:
            await create_notification(
                user_id=recipient,
                notification_type="recurring_transaction_created",
                title="Recurring Transaction Created 🔄",
                message=message,
                label=label,
                links={"transaction_id": last_new_id, "book_id": repeat["book_id"]},
            )
        except Exception as e:
            logger.error(f"Failed to notify recurring creation for {repeat['_id']}: {e}")

    if ended and await repeats_db.set_status(repeat["_id"], repeat["book_id"], "ended", config.end_date) and recipient:
        try:
            await create_notification(
                user_id=recipient,
                notification_type="recurring_transaction_ended",
                title="Recurring Transaction Ended 🏁",
                message=f"Your recurring transaction '{label}' has reached its end date.",
                label=label,
                links={"repeat_id": repeat["_id"], "book_id": repeat["book_id"]},
            )
        except Exception as e:
            logger.error(f"Failed to notify recurring end for {repeat['_id']}: {e}")

    return created


async def _refresh_book_after_recurring(book_id: str, per_currency: Dict[str, List[datetime]]) -> None:
    """Mark AI data stale and send the budget alerts the new entries make due (per currency)."""
    import budget_alerts  # local import: avoid import cycles

    await books_db.mark_ai_data_stale(book_id)
    for currency, dates in per_currency.items():
        if not dates:
            continue
        try:
            await budget_alerts.check_book(book_id, currency)
        except Exception as e:
            logger.error(f"Budget alert check after recurring creation failed for book {book_id}: {e}")


async def recurring_for_book(book_id: str, today: date, tz: tzinfo) -> int:
    """The book's daily repeats run (local_jobs, 06:00 on the book's clock: a personal book's person's, a family
    book's owner's): create every due copy of its active repeats (catch-up), dated up to the book's `today`. Returns
    how many were created. Each copy has a deterministic id and the pointer moves after each one, so a retried run
    never creates one twice."""
    now = datetime.now(UTC)
    created_count = 0
    # book_id -> currency -> [occurrence dates]
    affected: Dict[str, Dict[str, List[datetime]]] = defaultdict(lambda: defaultdict(list))

    for repeat in await repeats_db.active_for_book(book_id):
        try:
            created_count += await _process_repeat(repeat, now, today, affected)
        except Exception as e:
            # One bad row must never abort the whole run.
            logger.exception(f"Error processing repeat {repeat.get('_id')}: {e}")

    for affected_book, per_currency in affected.items():
        try:
            await _refresh_book_after_recurring(affected_book, per_currency)
        except Exception as e:
            logger.exception(f"Error refreshing book {affected_book} after recurring creation: {e}")

    if created_count > 0:
        logger.info(f"✅ Created {created_count} recurring transactions in book {book_id}")

    return created_count


async def stop_repeat(repeat: dict, today: date) -> bool:
    """Stop an active repeat (stopped_on = the book's `today`) and tell whoever is told about it
    (`_notice_recipient`), linking the repeat. False, with no notice, when it was not active (stopped by someone else
    at the same time)."""
    if not await repeats_db.set_status(repeat["_id"], repeat["book_id"], "stopped", today):
        return False
    try:
        recipient = await _notice_recipient(repeat)
        if recipient:
            label = repeat.get("description") or repeat["sub_category"]
            await create_notification(
                user_id=recipient,
                notification_type="recurring_transaction_disabled",
                title="Recurring Transaction Stopped 🛑",
                message=f"Automatic creation has been stopped for '{label}'.",
                label=label,
                links={"repeat_id": repeat["_id"], "book_id": repeat["book_id"]},
            )
    except Exception as e:  # the repeat is stopped; a lost notice must not fail the request
        logger.error(f"Failed to notify the stop of repeat {repeat['_id']}: {e}")
    return True


def get_recurring_transaction_preview(
    last_date: datetime,
    config: RecurrenceConfig,
    count: int = 5
) -> List[datetime]:
    """Preview the next N occurrences of a recurring transaction"""
    occurrences = []
    current_date = last_date

    for _ in range(count):
        next_date = calculate_next_occurrence(current_date, config)
        if not next_date:
            break
        occurrences.append(next_date)
        current_date = next_date

    return occurrences
