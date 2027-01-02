import io
import json
import os
import re
from PIL import Image, ImageOps
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, UTC
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Optional, Set, Tuple
import logging

# Added BackgroundTasks to imports
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status, Depends, Query, Path, BackgroundTasks
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ai_providers import runner as _runner
from ai_providers.errors import AllProvidersFailed, UnusableAnswer, redact
from ai_providers.types import Completion, Prompt
from utils import get_current_user, get_book_balance, get_book_money_lock, get_books_money_locks
from families.deletions import entry_title, record_deletion
from families.book import Book, book_currency, clean_for_whom, get_book, refuse, require_change_entry, require_writable
import app_control
from plans import quota, voice_token
from plans.access import user_language
from goal_routes import to_cents
from recurring_transaction_service import complete_config, get_recurring_transaction_preview
from recurrence_models import RecurrenceConfig, RecurrencePreviewRequest, TransactionRecurrence
import budget_alerts
import currency_list
import entry_search
from entry_search import SearchText
from models import (
    AddedBy, CurrencyCode, MultipleTransactionExtraction, NoteText, PositiveAmount, TextExtractionRequest,
    TransactionCreate, TransactionExtraction, TransactionResponse, TransactionType, TransactionUpdate
)

from notification_service import check_large_transaction

import moves as family_payments
from accounts import entries as entry_accounts
from accounts.errors import refuse as refuse_account
from accounts.matching import match_account
from move_routes import MoveBody
from save_once import SaveOnce, save_once
from sql import accounts as accounts_db
from sql import families as families_db
from sql import repeats as repeats_db
from sql import transactions as transactions_db
from sql import books as books_db
from sql.categories import get_categories_doc, load_index
from sql.db import transaction as db_transaction

from category_index import Category, CategoryIndex
from category_picking import pick_category
from category_matching import is_known_type, normalize_type, parse_positive_amount, snap_category
from tz_utils import WallClock, as_calendar_date, as_wall_clock, local_today
from user_zones import user_zone
from finite_utils import finite_amount_or_none, is_finite_number


logger = logging.getLogger(__name__)


async def _isolated(func, *args, **kwargs):
    """A background task that logs its failure instead of raising: Starlette stops a request's background tasks at the
    first exception, so one failing check must not skip the ones queued after it."""
    try:
        await func(*args, **kwargs)
    except Exception:
        logger.exception("Background task %s failed", getattr(func, "__name__", func))


router = APIRouter(prefix="/api/transactions", tags=["transactions"])


# ==================== HELPERS ====================

# --- Entry categories: an entry is stored with its category's id (never cached: see sql.categories.load_index) ---
def category_fields(index: CategoryIndex, category: Category) -> dict:
    """What an entry carries for its category: the id and the current names (the name columns are still written)."""
    main = index.main_of(category.id)
    return {"category_id": category.id, "main_category": main.name, "sub_category": category.name,
            "main_category_id": main.id, "main_category_my": main.name_my, "sub_category_my": category.name_my}


# --- AI extraction post-processing ---
def _safe_confidence(value) -> float:
    try:
        c = float(value)
    except (TypeError, ValueError):
        return 0.0
    if c != c:  # NaN
        return 0.0
    return min(max(c, 0.0), 1.0)


def _extraction_date(value, today: date) -> datetime:
    """Model-produced date (YYYY-MM-DD) as a wall-clock datetime at 00:00; `today` (the person's) if unusable."""
    try:
        return as_wall_clock(as_calendar_date(str(value).strip()[:10]))
    except (TypeError, ValueError):
        return as_wall_clock(today)


def _named_currency(value) -> Optional[str]:
    """The supported currency code `value` names ("MMK", "Ks", "$"...: the list's codes and aliases), "" when it names
    none (missing or blank), None when it names a currency the app doesn't record (e.g. "SGD")."""
    text = str(value).strip().lower() if value is not None else ""
    if not text:
        return ""
    return currency_list.alias_map().get(text)


def _extraction_currency(value, default: str) -> str:
    for candidate in (_named_currency(value) or None, default, "usd"):
        code = str(candidate).strip().lower() if candidate else ""
        if code in currency_list.codes():
            return code
    return "usd"


def _is_zero(amount: Any) -> bool:
    """True when the model gave the amount 0 itself (not a missing or unreadable one)."""
    try:
        return not isinstance(amount, bool) and float(amount) == 0
    except (TypeError, ValueError):
        return False


async def _build_extraction(
    data: dict, default_currency: str, keep_invalid_amount: bool, *, today: date,
    index: Optional[CategoryIndex] = None, accounts: Optional[List[dict]] = None,
    allow_move: bool = True
) -> Optional[TransactionExtraction]:
    """
    Turn one model-produced transaction dict into a TransactionExtraction whose type and
    categories are valid (snapped to the closest configured category, else the type's
    "Other" category), so the result can be sent to create/batch-create as-is.

    Amount <= 0 / missing: returns None (caller drops it) unless keep_invalid_amount, in
    which case amount=0 and confidence=0 are returned with a note in `reasoning` (a photo the
    model gave 0 with a reason keeps that reason alone).
    today: the person's today, the date when the model gave none. index: the category list (loaded when not given).
    accounts: the person's usable (not archived) accounts in a personal book, [] when they have none; None in a family
    book, which lists no accounts: the result is then always an entry with no account, even when the model answered
    "move". allow_move=False (a receipt, which is always an entry) does the same for a personal book, keeping the
    accounts so the one it was paid with is matched. In a personal book a "move" (money between two of their own
    accounts) has no type or category, and the account names the model gave are matched to the accounts in the item's
    currency (null when none matches).
    """
    if not isinstance(data, dict):
        return None
    notes = []
    wants_move = str(data.get("kind") or "").strip().lower() == "move"
    kind = "move" if wants_move and accounts is not None and allow_move else "entry"
    if wants_move and kind == "entry":
        notes.append("It looked like money moved between accounts, which this entry doesn't record; "
                     "it was read as an entry.")
    index = index or await load_index()
    if kind == "move":
        tx_type, main, sub, category = "", "", "", None
    else:
        tx_type = normalize_type(data.get("type"))
        raw_main, raw_sub = data.get("main_category"), data.get("sub_category")
        main, sub, adjusted = snap_category(tx_type, raw_main, raw_sub, index)
        category = index.resolve(tx_type, main, sub)  # the snapped names are visible ones: they resolve to those
        if adjusted:
            logger.info(f"AI extraction: category '{raw_main} / {raw_sub}' snapped to '{main} / {sub}' ({tx_type})")
            if raw_main or raw_sub:  # none was given: nothing the person has to know
                notes.append(f"Category '{raw_main} / {raw_sub}' was mapped to '{main} / {sub}'.")

    confidence = _safe_confidence(data.get("confidence"))
    amount, flipped = parse_positive_amount(data.get("amount"))
    if amount is None:
        if not keep_invalid_amount:
            logger.info(f"AI extraction: dropping item without a valid amount: {data.get('amount')!r}")
            return None
        amount, confidence = 0.0, 0.0
        # A photo the model answered 0 for on purpose (a failed payment, no receipt) comes with its reason: the person
        # must not be asked to enter money that never moved.
        if allow_move or not _is_zero(data.get("amount")) or not str(data.get("reasoning") or "").strip():
            notes.append("Amount could not be determined; please enter it.")
    elif flipped:
        notes.append("Amount was negative; using its absolute value.")

    # No usable type: it was recorded as spending by default. Say so, and don't let it pass as a sure item.
    if kind == "entry" and not is_known_type(data.get("type")):
        notes.append("It wasn't clear whether this is money in or out; recorded as spending.")
        confidence = min(confidence, 0.5)

    # A currency the app doesn't record (e.g. a 25 SGD receipt): its number must not be saved as the book's currency
    # (25 SGD as Ks25). Like a missing amount: dropped from a list, or left for the person to enter.
    if amount and _named_currency(data.get("currency")) is None:
        if not keep_invalid_amount:
            logger.info(f"AI extraction: dropping item in an unsupported currency: {data.get('currency')!r}")
            return None
        notes.append(f"This is in {str(data.get('currency')).strip().upper()}, which the app doesn't record; "
                     f"please enter the amount in {(default_currency or 'your currency').upper()}.")
        amount, confidence = 0.0, 0.0

    reasoning = data.get("reasoning")
    if notes:
        reasoning = " ".join([str(reasoning)] + notes) if reasoning else " ".join(notes)

    currency = _extraction_currency(data.get("currency"), default_currency)
    usable = [a for a in accounts or [] if a["currency"] == currency]
    spoken = lambda key: data.get(key) if isinstance(data.get(key), str) else ""  # noqa: E731
    return TransactionExtraction(
        type=tx_type,
        main_category=main,
        sub_category=sub,
        category_id=category.id if category else None,
        date=_extraction_date(data.get("date"), today),
        description=data.get("description"),
        amount=amount,
        currency=currency,
        confidence=confidence,
        reasoning=reasoning,
        kind=kind,
        account_id=match_account(spoken("account"), usable),
        to_account_id=match_account(spoken("to_account"), usable) if kind == "move" else None,
    )


# What speech-to-text models are known to "hear" in silence or noise (whisper's training on subtitled video): a
# transcript that is only one of these is treated as no speech, so it never becomes an entry (and the use is given
# back, as for silence).
_FILLER_TRANSCRIPTS = frozenset({
    "thank you", "thank you very much", "thanks", "thanks for watching", "thank you for watching",
    "please subscribe", "subscribe", "bye", "you", "okay", "ok", "music", "applause", "silence",
})


def _without_filler(transcript: str) -> str:
    """`transcript`, or "" when it is only a known silence filler ("Thank you.", "[Music]", "Thanks for watching!")."""
    words = re.sub(r"[\W_]+", " ", (transcript or "").lower()).strip()
    return "" if not words or words in _FILLER_TRANSCRIPTS else transcript


def _entry_failed(user: dict) -> str:
    """The message an AI entry read (text, voice, receipt) fails with, in the user's language: never the exception's
    own text, which can carry provider or internal details (those go to the server log)."""
    from notification_service import translate
    from plans.access import user_language
    return translate("entry_ai_failed_msg", user_language(user))


# --- The extraction prompts (one source for the rules all three share) ---
def _categories_text(inflow_cats, outflow_cats) -> str:
    text = "AVAILABLE CATEGORIES:\n\nINFLOW:\n"
    for cat in (inflow_cats or {}).get("categories", []):
        text += f"- {cat['main_category']}: {', '.join(cat['sub_categories'])}\n"
    text += "\nOUTFLOW:\n"
    for cat in (outflow_cats or {}).get("categories", []):
        text += f"- {cat['main_category']}: {', '.join(cat['sub_categories'])}\n"
    return text


def _accounts_text(accounts: Optional[List[dict]]) -> str:
    """The list of the person's accounts for the prompt of a personal book (name and currency, never a balance);
    "" in a family book (accounts=None), which lists no accounts."""
    if accounts is None:
        return ""
    lines = [f"- {a['name']} ({a['currency'].upper()})" for a in accounts] or ["- (none yet)"]
    return "\nYOUR ACCOUNTS:\n" + "\n".join(lines) + "\n"


def _kind_rule(accounts: Optional[List[dict]], receipt: bool = False) -> str:
    """The rule for "kind", "account" and "to_account", which every item carries. A family book (accounts=None) and a
    receipt always give an entry."""
    if accounts is None:
        return ("KIND: \"kind\" is always \"entry\", and \"account\" and \"to_account\" are always \"\" (empty).")
    if receipt:
        return ("KIND: \"kind\" is always \"entry\". Put in \"account\" the account the receipt was paid with (a card, "
                "KBZPay...) as it is named in YOUR ACCOUNTS above, or \"\" when the receipt doesn't say. For a payment "
                "screenshot it is the account of the app or bank the screenshot is from, for money sent and money received "
                "alike, never the other person's; \"\" when none in YOUR ACCOUNTS is that app's. "
                "\"to_account\" is always \"\".")
    return ("""KIND AND ACCOUNTS:
   - "kind" is "entry" for money spent or received, and "move" for money the user moved between two of their own
     accounts (an ATM withdrawal, topping up a wallet, a bank transfer to themselves). A move is never spending or income.
   - In "account", put the account the money was paid from or received into, as it is named in YOUR ACCOUNTS above;
     "" when none is said. For a move, it is the account the money leaves.
   - For a move, "to_account" is the account the money goes into, named the same way; for an entry it is "". An ATM
     withdrawal moves money from a bank account into the user's cash.
   - For a move, "type", "main_category" and "sub_category" are "".""")


def _type_rule() -> str:
    return ("TYPE: \"outflow\" for money spent or paid out; \"inflow\" for money received (salary, a sale, a refund, a "
            "gift received). If it is unclear, use \"outflow\" and lower the confidence.")


def _category_words() -> str:
    """Words the models put in the wrong category (live test of 2027-01-02). Kinds of spending, not category names: an
    admin can rename those."""
    return ("WORDS: \"ဆီဖိုး\" with nothing else said is fuel for a vehicle, like \"ကားဆီဖိုး\" and \"ဓာတ်ဆီဖိုး\", never "
            "cooking gas; oil for cooking (\"စားသုံးဆီ\", \"ဟင်းချက်ဆီ\") is groceries. A ride with Grab or another "
            "ride app is a taxi, never public transport; a food order (GrabFood, foodpanda) is eating out.")


def _date_rules(today: date) -> str:
    yesterday = today - timedelta(days=1)
    # The past week spelled out: models miscount weekdays ("last Friday" read as a Tuesday in the 2026-11-25 live test).
    past_week = "; ".join(f"{d:%A} {d.isoformat()}" for d in (today - timedelta(days=n) for n in range(1, 8)))
    return f"""DATES:
   - Today is {today:%A}, {today.isoformat()}. Yesterday was {yesterday:%A}, {yesterday.isoformat()}.
   - The past 7 days: {past_week}. For "last <weekday>" (or "on <weekday>"), use the date listed for that weekday.
   - Work out words like "yesterday", "last Friday" or "on the 3rd" from today; never count weekdays yourself.
   - When no date is said or shown, use today ({today.isoformat()}). Never make up a date, and never use a date after
     today unless the text says so."""


def _amount_rules() -> str:
    return """AMOUNTS (never guess one):
   - Use the amount exactly as said or shown, as a plain number with no thousands separators. If no amount is stated,
     or it can't be read, set "amount": 0 and "confidence": 0. Never invent an amount.
   - Myanmar digits ၀ ၁ ၂ ၃ ၄ ၅ ၆ ၇ ၈ ၉ are 0 to 9: "၄,၅၀၀" is 4500.
   - Myanmar number words: ထောင် = 1,000; သောင်း = 10,000; သိန်း = 100,000; သန်း = 1,000,000; ခွဲ adds a half:
     "၅ ထောင်" = 5000, "နှစ်သောင်း" = 20000, "၁ သိန်းခွဲ" or "တစ်သိန်းခွဲ" = 150000.
   - "lakh" is 100,000: "1.5 lakh" = 150000.
   - A short number followed by the letter k means thousands: "5k" = 5000, "2.5k" = 2500, "12K" = 12000. K or Ks
     written before a full amount, or after one with thousands ("K 4,500", "4,500 Ks"), is the kyat sign, not
     thousands."""


def _currency_words() -> str:
    """'Use "mmk" for Ks, k, kyat, kyats, ကျပ် or MMK; "usd" for ...': each currency's sign, aliases and code, from the list."""
    parts = []
    for info in currency_list.all():
        words: List[str] = []
        for word in (info.symbol, *info.aliases, currency_list.display_code(info.code)):
            if word and word.lower() not in (w.lower() for w in words):
                words.append(word)
        parts.append(f'"{info.code}" for {", ".join(words[:-1])} or {words[-1]}' if len(words) > 1
                     else f'"{info.code}" for {words[0]}')
    return "Use " + "; ".join(parts) + "."


def _currency_rules(default_currency: str) -> str:
    return f"""CURRENCY:
   - The app records only {currency_list.prompt_list()}. {_currency_words()}
   - If an amount is in any other currency, return that currency's code as written (for example "SGD"). Never
     convert it, and never relabel it as one of the recorded ones.
   - If no currency is mentioned, use the user's default currency: "{default_currency}"."""


def _ground_rule(source: str) -> str:
    return (f"Use only what the {source} says. Never make up an amount, a date, a merchant or an item; when something "
            "is missing, use the defaults above and lower the confidence.")


def _text_prompt(categories_text: str, today: date, default_currency: str,
                 accounts: Optional[List[dict]] = None) -> str:
    return f"""You are a financial transaction extraction assistant. Extract one transaction from the user's text.

{categories_text}{_accounts_text(accounts)}

RULES:
1. {_type_rule()}
2. Select the most appropriate main_category and sub_category from the list above. {_category_words()}
3. {_amount_rules()}
4. {_date_rules(today)}
5. Put any description or notes in "description".
6. {_currency_rules(default_currency)}
7. Give a confidence score (0.0-1.0) for how clearly the text states the amount, date and category.
8. In "reasoning", say briefly what you read and why you chose the category.
9. {_ground_rule("text")}
10. {_kind_rule(accounts)}

Respond in JSON format:
{{
    "kind": "entry" or "move",
    "type": "inflow" or "outflow",
    "main_category": "selected main category",
    "sub_category": "selected sub category",
    "date": "YYYY-MM-DD",
    "description": "optional description",
    "amount": 4500,
    "currency": "mmk",
    "account": "account name, or empty",
    "to_account": "the account a move goes into, or empty",
    "confidence": 0.95,
    "reasoning": "why you chose these categories"
}}"""


def _multi_prompt(categories_text: str, today: date, default_currency: str,
                  accounts: Optional[List[dict]] = None) -> str:
    return f"""You are a financial transaction extraction assistant. Extract EVERY transaction in the user's text (often a
voice note): there may be one or many.

{categories_text}{_accounts_text(accounts)}

RULES:
1. Each separate purchase, payment or income is its own item: "lunch 3000 and taxi 5000" is two items. Don't split
   one purchase into its parts, and don't add an item that wasn't said.
2. For each item:
   - {_type_rule()}
   - Select the most appropriate main_category and sub_category from the list above. {_category_words()}
   - {_amount_rules()}
   - {_date_rules(today)}
   - Put any description or notes in "description".
   - {_currency_rules(default_currency)} Each item can have its own currency.
   - Give a confidence score (0.0-1.0) for how clearly the item's amount, date and category were said.
   - In "reasoning", say briefly what you heard for this item.
   - {_kind_rule(accounts)}
3. {_ground_rule("text")}
4. Give an overall confidence and a brief analysis of what you found.

Respond in JSON format:
{{
    "transactions": [
        {{
            "kind": "entry" or "move",
            "type": "inflow" or "outflow",
            "main_category": "selected main category",
            "sub_category": "selected sub category",
            "date": "YYYY-MM-DD",
            "description": "optional description",
            "amount": 3000,
            "currency": "mmk",
            "account": "account name, or empty",
            "to_account": "the account a move goes into, or empty",
            "confidence": 0.95,
            "reasoning": "what you heard"
        }}
    ],
    "total_count": 1,
    "overall_confidence": 0.90,
    "analysis": "Found 1 transaction: lunch"
}}"""


def _several_rule() -> str:
    """How many items a photo is, for the reading that takes a list of past payments apart."""
    return f"""HOW MANY ITEMS:
   - A receipt, or a screenshot of one payment, is exactly one item. Never split a receipt into its lines. Separate
     receipts in one photo are one item each.
   - A LIST OF PAST PAYMENTS (the "Transaction History", "Recent Transactions", "မှတ်တမ်း" of a payment app or a bank's
     app) is one item for each finished payment or transfer in it, from the top down, each of them, also when two look the
     same. The rules above hold for each. If there are more than {MAX_PHOTO_ITEMS}, give the first {MAX_PHOTO_ITEMS}.
   - The date of an item in a list is the one on its row, or the date heading above it ("Today", "28 Dec", "ယနေ့"). Without
     a year it is the latest such date that isn't after today. If its date is cut off or not shown, use the closest date
     that is shown and a confidence of 0.4.
   - Leave out of a list what failed, is pending or was cancelled, balances, the totals of a day or a month, and a row that
     is cut off so that its amount can't be read in full: such rows are not given with the amount 0.
   - Money moved between the user's own accounts in a list (a top-up of their wallet, cash in, cash out, a transfer to
     themselves) is neither spending nor income: give it as an item with a confidence of 0.4, and say so in "reasoning".
     Phone credit bought ("MPT Top up") is spending.
   - Keep "reasoning" to one short sentence for each item.
   - When the whole photo has nothing to record (no receipt or payment in it, or only what failed, is pending, was
     cancelled, is only requested or isn't paid yet, or a balance screen), answer with an empty "transactions" list and say
     why in "analysis". A receipt or a finished payment whose amount can't be read is not that: it is an item with the
     amount 0."""


def _receipt_prompt(categories_text: str, today: date, default_currency: str,
                    accounts: Optional[List[dict]] = None, several: bool = False) -> str:
    """The prompt for a photo. several: a list of past payments is read too, one item for each payment, and the answer is
    a list; else (the older app) a photo is one entry, and a list has no amount."""
    if several:
        intro = ("Extract the transactions from a photo of a receipt, from a screenshot of\n"
                 "a finished payment or transfer in a payment app, or from a screenshot of a list of past payments.")
        readable = "a receipt, a finished payment or a list of past payments"
        no_payment = ("or a balance screen, give no item; when that is all the photo shows, it has nothing to\n"
                      "     record (rule 13).")
        how_many = f"\n13. {_several_rule()}"
        answer = """{
    "transactions": [
        {
            "kind": "entry",
            "type": "inflow" or "outflow",
            "main_category": "selected main category",
            "sub_category": "selected sub category",
            "date": "YYYY-MM-DD",
            "description": "merchant name and brief description",
            "amount": 12500,
            "currency": "mmk",
            "account": "account name, or empty",
            "to_account": "",
            "confidence": 0.95,
            "reasoning": "what you saw"
        }
    ],
    "total_count": 1,
    "overall_confidence": 0.95,
    "analysis": "what the photo is"
}"""
    else:
        intro = ("Extract the transaction from a photo of a receipt, or from a screenshot of\n"
                 "a finished payment or transfer in a payment app.")
        readable = "a receipt or a finished payment"
        no_payment = ("a balance screen or a list of past payments, set \"amount\": 0 and\n"
                      "     \"confidence\": 0, and say which it is in \"reasoning\".")
        how_many = ""
        answer = """{
    "kind": "entry",
    "type": "inflow" or "outflow",
    "main_category": "selected main category",
    "sub_category": "selected sub category",
    "date": "YYYY-MM-DD",
    "description": "merchant name and brief description",
    "amount": 12500,
    "currency": "mmk",
    "account": "account name, or empty",
    "to_account": "",
    "confidence": 0.95,
    "reasoning": "what you saw on the receipt"
}"""
    no_total = (f"If the photo\n   isn't {readable}, or the total can't be read, set \"amount\": 0 and \"confidence\": 0, "
                "and say why in\n   \"reasoning\".") if not several else (
        f"If the total\n   can't be read, set \"amount\": 0 and \"confidence\": 0, and say why in \"reasoning\". If the photo\n"
        f"   isn't {readable}, it has nothing to record (rule 13).")
    return f"""You are a financial receipt analyzer. {intro}

{categories_text}{_accounts_text(accounts)}

RULES:
1. {_type_rule()} A receipt is almost always "outflow".
2. Select the most appropriate category from the list above, from the merchant and the items. {_category_words()}
3. TOTAL: use the final amount payable, the grand total after tax, service charge and discounts. Never use the cash
   handed over ("Cash", "Paid", "Tendered"), the change given back, a subtotal, or a single line item. {no_total}
4. {_amount_rules()}
5. {_date_rules(today)} Use the date printed on the receipt when there is one.
6. Put the merchant name and a brief description in "description".
7. {_currency_rules(default_currency)} Clues: Myanmar text or Ks prices suggest "mmk", Thai text suggests "thb".
8. Give a confidence score (0.0-1.0) for how clearly you could read the total, the date and the merchant.
9. In "reasoning", say what you saw on the receipt.
10. {_ground_rule("receipt or screenshot")}
11. {_kind_rule(accounts, receipt=True)}
12. PAYMENT SCREENSHOTS: a screen of KBZPay, WavePay (Wave Money), AYA Pay, CB Pay, UAB Pay or a bank's app, in English or
   Myanmar, that shows one finished payment or transfer. For these:
   - Money the user sent or paid is "outflow"; money the user received is "inflow". A minus or a plus before the amount
     shows which; give the amount itself as a plain positive number.
   - The amount is what left or reached the user's account: for money sent, the total with the fee ("Fee", "Charges",
     "ဝန်ဆောင်ခ") when it is shown; for money received, what was received. It is never the balance ("Balance",
     "လက်ကျန်ငွေ"). What rule 3 says about "Paid" is for receipts: in an app it is the payment itself.
   - The date is the transaction's own date, never the clock at the top of the phone's screen.
   - In "description", put the name of the other person or shop, and the note ("Note", "Remark", "မှတ်ချက်") when there
     is one. Never put a phone number, an account number or a transaction id there or in "reasoning".
   - Choose the category from the note and the shop; when they don't say what it was for, the closest "Other" one, with
     a lower confidence.
   - Only a finished payment has an amount. For one that failed ("မအောင်မြင်ပါ"), is pending, was cancelled or is only
     requested, for the screen before paying, {no_payment}{how_many}

Respond in JSON format:
{answer}"""


async def _extraction_accounts(book: Book) -> Optional[List[dict]]:
    """The accounts an extraction may name: the person's own that can take a new entry (not archived), in a personal
    book; None in a family book, which never lists or matches a personal account (a family entry is on the wallet)."""
    if book.is_family:
        return None
    return [a for a in await accounts_db.list_accounts(book.id) if a["archived_at"] is None]


# --- AI calls (the transaction_text / transaction_image / transaction_audio provider chains) ---
_AI_UNAVAILABLE = "AI is temporarily unavailable"
_AI_BAD_REQUEST = "The AI service could not process this request. Please check it and try again."

# One extracted transaction, as the prompts ask for it. Explicit and closed (additionalProperties false) so
# the structured-output modes of every provider accept it.
_TX_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string"},
        "type": {"type": "string"},
        "main_category": {"type": "string"},
        "sub_category": {"type": "string"},
        "date": {"type": "string"},
        "description": {"type": "string"},
        "amount": {"type": "number"},
        "currency": {"type": "string"},
        "account": {"type": "string"},
        "to_account": {"type": "string"},
        "confidence": {"type": "number"},
        "reasoning": {"type": "string"},
    },
    "required": ["kind", "type", "main_category", "sub_category", "date", "description", "amount", "currency",
                 "account", "to_account", "confidence", "reasoning"],
    "additionalProperties": False,
}
_MULTI_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "transactions": {"type": "array", "items": _TX_ITEM_SCHEMA},
        "total_count": {"type": "integer"},
        "overall_confidence": {"type": "number"},
        "analysis": {"type": "string"},
    },
    "required": ["transactions", "total_count", "overall_confidence", "analysis"],
    "additionalProperties": False,
}

# Output limits per answering provider. OpenAI keeps what the routes sent before (the receipt route 1000; the text
# routes had no limit, so these are far above any answer). Gemini's thinking tokens and Claude's thinking both
# count toward the limit, so they get more room.
_TEXT_MAX_TOKENS = {"openai": 4000, "gemini": 8192, "claude": 8000}
_MULTI_MAX_TOKENS = {"openai": 8000, "gemini": 8192, "claude": 8000}
_IMAGE_MAX_TOKENS = {"openai": 1000, "gemini": 8192, "claude": 8000}
MAX_PHOTO_ITEMS = 30  # of a list of past payments in one photo: their answer has to fit in _MULTI_MAX_TOKENS
_TX_TEMPERATURE = 0.3  # as before; sent to OpenAI and Gemini, never to Claude


def _tx_call(feature: str, system: str, user: str, schema: dict, max_tokens: Dict[str, int],
             image: Optional[bytes] = None, image_mime: Optional[str] = None):
    """A runner `call` that builds the JSON prompt for the answering target (its token limit depends on the provider)."""
    async def call(client, t):
        prompt = Prompt(system=system, user=user, image=image, image_mime=image_mime, json_schema=schema,
                        max_tokens=max_tokens[t.provider], temperature=_TX_TEMPERATURE)
        return await _runner.default_call(prompt, feature)(client, t)
    return call


def _parse_extraction_json(c: Completion) -> dict:
    """A runner `parse`: the answer's JSON object.

    Raises UnusableAnswer (the runner then tries the next provider) only when the text is not a JSON object,
    which the routes could not use at all. Everything else (a zero or odd amount, low confidence, an unknown
    category, missing fields, an empty transaction list) is accepted and handled by _build_extraction and the
    routes, exactly as before the provider runner.
    """
    try:
        data = json.loads(c.text)
    except ValueError as e:
        raise UnusableAnswer("answer is not JSON") from e
    if not isinstance(data, dict):
        raise UnusableAnswer("answer is not a JSON object")
    return data


async def _run_ai(feature: str, user_id: str, call, parse=lambda c: c, allow_empty: bool = False):
    """_runner.run for the transaction routes, with their error mapping.

    AllProvidersFailed -> 503 with a fixed message. The runner re-raises only request-level errors (the request
    itself was refused, e.g. an invalid image: no fallback), so any other exception escaping it -> 400 with a fixed
    message. Either way provider text is only logged (redacted) and never reaches the response or the routes'
    generic handlers.
    """
    try:
        return await _runner.run(feature, user_id=user_id, call=call, parse=parse, allow_empty=allow_empty)
    except AllProvidersFailed as e:
        logger.warning(f"{feature} unavailable for user {user_id}: {e}")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_AI_UNAVAILABLE) from e
    except Exception as e:
        # error, not warning: this path also catches our own bugs, which must be visible in the logs
        logger.error(f"{feature} request rejected for user {user_id}: {redact(f'{type(e).__name__}: {e}')}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_AI_BAD_REQUEST) from e


@asynccontextmanager
async def _entry_use(user: dict, text: Optional[str] = None, token: Optional[str] = None):
    """One use of the shared "entry" allowance around an extraction: reserved before the AI call (a locked feature,
    the cost cap or a used-up allowance raise PlanError, which no handler below may swallow), committed when the
    block ends cleanly, released when it raises (a 503, a 400, an unusable answer).

    A voice entry is one use: a valid `token` for this user and exactly this `text` (see plans.voice_token) means
    transcribe-audio already counted it, so nothing more is reserved. Any other token is ignored, the request counts
    normally, and a user at the cost cap gets the normal refusal.
    """
    if token and text is not None and voice_token.is_valid(token, user["_id"], text) \
            and not await quota.over_cost_cap(user):
        yield
        return
    async with quota.use(user, "entry"):
        yield


def _log_ai_usage(label: str, user_id: str, result) -> None:
    c, t = result.completion, result.target
    logger.info(
        f"📝 [{t.provider.upper()} TOKEN USAGE - {label}] User: {user_id} | "
        f"in={c.input_tokens:,} out={c.output_tokens:,} total={c.input_tokens + c.output_tokens:,} | model={t.model}"
        + (f" | fallback from {result.fallback_from}" if result.fallback_from else "")
    )


# --- Repeats ---
def _starts_repeat(rec: Optional[TransactionRecurrence]) -> bool:
    return bool(rec and rec.enabled and rec.config)


def _new_repeat(entry: dict, rec: Optional[TransactionRecurrence], for_whom: List[str]) -> Optional[dict]:
    """The repeat (sql.repeats doc) a new entry starts when its `recurrence` is enabled with a config, else None. It
    takes the entry's id and values as its template, starts at the entry's date and time, and its pointer is the
    entry's date (the first copy is the next occurrence after it). Sets the entry's repeat_id. Who pays from their own
    account is added by moves.create_family_payment; nothing server-managed is taken from the client."""
    if not _starts_repeat(rec):
        return None
    entry["repeat_id"] = entry["_id"]
    return {"_id": entry["_id"], "book_id": entry["book_id"], "added_by_member_id": entry.get("added_by_member_id"),
            "type": entry["type"], "category_id": entry["category_id"], "amount": entry["amount"],
            "currency": entry["currency"], "account_id": entry.get("account_id"), "description": entry.get("description"),
            "payer_user_id": None, "pay_from_account_id": None,
            "config": complete_config(rec.config, as_calendar_date(entry["date"])).model_dump(),
            "starts_at": entry["date"], "last_created_date": as_calendar_date(entry["date"]), "status": "active",
            "stopped_on": None, "for_whom": list(for_whom)}


async def _insert_repeat_for(entry: dict, repeat: Optional[dict]) -> None:
    """Write the repeat a new entry starts, before the entry, inside the entry's transaction: an entry with no account
    yet is given the book's default one first, so the repeat's copies go on the same account."""
    if repeat is None:
        return
    if not entry.get("account_id"):
        entry["account_id"] = await accounts_db.default_account(entry["book_id"], entry["currency"])
    repeat["account_id"] = entry["account_id"]
    await repeats_db.insert_repeat(repeat)


# (member id -> display name, transaction id -> [member ids it was for], transaction id -> the caller's own account that
# paid it) of a book's entries; empty for a personal book.
EntryPeople = Tuple[Dict[str, str], Dict[str, List[str]], Dict[str, str]]
_NO_PEOPLE: EntryPeople = ({}, {}, {})


async def _entry_people(book: Book, docs: List[dict]) -> EntryPeople:
    """Who added and who each entry was for, and which of the caller's own accounts paid each family bill they paid
    (nobody else ever gets an account, see transactions_db.payer_accounts), in three queries whatever the number of
    entries (former members keep their names)."""
    if not book.is_family or not docs:
        return _NO_PEOPLE
    names = {m["id"]: m["display_name"] for m in await families_db.list_members(book.family["id"])}
    bills = {d["paid_by_move_id"]: d["_id"] for d in docs if d.get("paid_by_move_id")}
    paid_from = await transactions_db.payer_accounts(list(bills), book.person["_id"]) if bills else {}
    return (names, await families_db.beneficiaries_for([d["_id"] for d in docs]),
            {bills[move_id]: account_id for move_id, account_id in paid_from.items()})


async def _entry_snapshot(book: Book, entry: dict, *, payment_removed: bool) -> Dict[str, Any]:
    """The snapshot recorded when a family entry is deleted (families.deletions): the entry as listed, without the
    payer's own account (paid_from_account_id), who it was for by name (a former member keeps theirs), the name of the
    wallet it is on, who paid a bill from their own account (the recorder; never their account) and whether that
    payment went with the bill. Nothing of a member's personal accounts."""
    people = await _entry_people(book, [entry])
    names, for_whom, _ = people
    item = _transaction_response(entry, people).model_dump(mode="json", exclude={"paid_from_account_id"})
    account = await accounts_db.get_account(entry["account_id"]) if entry.get("account_id") else None
    return {"item": item,
            "for_whom_names": [{"member_id": m, "display_name": names[m]} for m in for_whom.get(entry["_id"], [])
                               if m in names],
            "account_name": account["name"] if account and account["kind"] == "family_wallet" else None,
            "paid_by": {"member_id": entry["added_by_member_id"]} if entry.get("paid_by_move_id") else None,
            "payment_removed": payment_removed}


async def _respond(book: Book, t: dict) -> TransactionResponse:
    return _transaction_response(t, await _entry_people(book, [t]))


def _transaction_response(t: dict, people: EntryPeople = _NO_PEOPLE) -> TransactionResponse:
    names, for_whom, paid_from = people
    added = t.get("added_by_member_id")
    amount = t.get("amount")
    if not is_finite_number(amount):
        # Legacy NaN/inf amount (can't be JSON-encoded): shown as 0 so the user can still
        # open, fix or delete the row. Lists skip such rows (see _transaction_responses).
        logger.warning(f"Transaction {t.get('_id')!r} has a non-finite/invalid amount {amount!r}; returning 0")
        amount = 0.0
    return TransactionResponse(
        id=t["_id"],
        book_id=t["book_id"],
        type=TransactionType(t["type"]),
        main_category=t["main_category"],
        sub_category=t["sub_category"],
        category_id=t.get("category_id"),
        main_category_id=t.get("main_category_id"),
        main_category_my=t.get("main_category_my"),
        sub_category_my=t.get("sub_category_my"),
        date=t["date"],
        description=t.get("description"),
        amount=amount,
        currency=t.get("currency", "usd"),
        created_at=t["created_at"],
        updated_at=t.get("updated_at", t["created_at"]),
        repeat_id=t.get("repeat_id"),
        added_by=AddedBy(member_id=added, display_name=names[added]) if added in names else None,
        for_whom=list(for_whom.get(t["_id"], [])),
        account_id=t.get("account_id"),
        move_id=t.get("move_id"),
        move_kind=t.get("move_kind"),
        paid_by_move_id=t.get("paid_by_move_id"),
        paid_from_account_id=paid_from.get(t["_id"]),  # a family bill's payer account, for the payer only
    )


def _transaction_responses(docs: List[dict], people: EntryPeople = _NO_PEOPLE) -> List[TransactionResponse]:
    """Serialize a list; rows with a non-finite amount or otherwise malformed are skipped (logged)."""
    results = []
    for t in docs:
        if finite_amount_or_none(t) is None:
            continue
        try:
            results.append(_transaction_response(t, people))
        except Exception as e:
            logger.warning(f"Skipping malformed transaction {t.get('_id')!r}: {e}")
    return results


def _not_a_move_leg(book: Book, transaction: dict, code: str = "move_not_editable") -> None:
    """409 `code` for a leg of a move, whatever the edit (amount, currency, account): a move is changed or
    removed only through the moves API (DELETE /api/moves/{move_id})."""
    if transaction.get("move_id"):
        refuse(book.person, 409, code)


_ENTRY_LOCK_TRIES = 3  # how often a delete starts over when the bill's payment needs a lock it did not take


def _money_locks(book: Book, payment: Any):
    """The money lock(s) for changing an entry: its book's, and for a bill its caller paid from their own account also
    their personal book's (the payment's out-leg is there), all in one transaction."""
    if payment:
        return get_books_money_locks((book.id, book.person["personal_book_id"]))
    return get_book_money_lock(book.id)


def _new_entry_fields(book: Book) -> dict:
    """Book-owned fields of a new entry: who added it, in a family book (personal entries have none)."""
    return {"added_by_member_id": book.member["id"]} if book.is_family else {}


def _cents_or_zero(value) -> Decimal:
    """to_cents for a stored amount; legacy NaN/inf/invalid amounts count as 0."""
    return to_cents(value) if is_finite_number(value) else Decimal("0.00")


# --- Goal allocation guard ---
async def _ensure_goal_allocations_covered(book_id: str, old_tx: dict, new_values: Optional[dict]) -> None:
    """
    Reject (400) deleting/editing an inflow when that would make a currency's
    available_balance (balance - allocated_to_goals) negative while money is allocated
    to goals. new_values = {"type", "amount", "currency"} after the edit, None for delete.
    Must be called while holding get_book_money_lock(book_id).
    """
    if old_tx.get("type") != TransactionType.INFLOW.value:
        return

    deltas: Dict[str, Decimal] = defaultdict(Decimal)
    # A legacy NaN/inf amount was never part of the balance (it is excluded there): 0.
    deltas[old_tx.get("currency", "usd")] -= _cents_or_zero(old_tx.get("amount"))
    if new_values is not None:
        signed = _cents_or_zero(new_values["amount"])
        if new_values["type"] != TransactionType.INFLOW.value:
            signed = -signed
        deltas[new_values["currency"]] += signed

    for currency, delta in deltas.items():
        if delta >= 0:
            continue
        balance = await get_book_balance(book_id, currency)
        allocated = to_cents(balance.get("allocated_to_goals", 0))
        if allocated <= 0:
            continue
        new_available = to_cents(balance.get("available_balance", 0)) + delta
        if new_available < 0:
            cur = currency.upper()
            negative, held, short = (currency_list.format_amount(value, currency)
                                     for value in (new_available, allocated, -new_available))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"This change would make your available {cur} balance negative "
                    f"({negative}) because {held} is allocated to goals. "
                    f"Please withdraw at least {short} from your goals first."
                )
            )


# ==================== TRANSACTIONS ====================

@router.post("", response_model=TransactionResponse)
async def create_transaction(
    transaction_data: TransactionCreate,
    background_tasks: BackgroundTasks,
    book: Book = Depends(get_book),
    once: SaveOnce = Depends(save_once)
):
    """Create new transaction in the request's book"""
    async def stored(ids: dict) -> Optional[TransactionResponse]:
        entry = await transactions_db.get_transaction(ids["entry"], book.id)
        return await _respond(book, entry) if entry else None

    return await once.answer(transaction_data, book.id,
                             lambda: _create_transaction(transaction_data, background_tasks, book, once), stored)


async def _create_transaction(transaction_data: TransactionCreate, background_tasks: BackgroundTasks, book: Book,
                              once: SaveOnce) -> TransactionResponse:
    require_writable(book)
    if _starts_repeat(transaction_data.recurrence):
        currency_list.require_active(transaction_data.currency, book.person)  # a new repeat needs a switched-on currency
    index = await load_index()
    category = pick_category(index, transaction_data.type.value, transaction_data.category_id,
                             transaction_data.main_category, transaction_data.sub_category)
    for_whom = await clean_for_whom(book, transaction_data.for_whom) or []
    account_id = await entry_accounts.for_create(book, transaction_data.account_id, transaction_data.currency,
                                                 own_account=True)
    paying = await entry_accounts.pays_from_own(book, account_id)  # a family bill paid from the caller's own account
    if paying and transaction_data.type != TransactionType.OUTFLOW:
        refuse_account(book.person, 422, "account_invalid")  # only spending is paid for

    transaction_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    tx_date = transaction_data.date  # the local date and time, no timezone

    new_transaction = {
        "_id": transaction_id,
        "book_id": book.id,
        "account_id": account_id,  # None: the book's default account in the currency, filled in by the insert
        "type": transaction_data.type.value,
        **category_fields(index, category),
        "date": tx_date,
        "description": transaction_data.description,
        "amount": transaction_data.amount,
        "currency": transaction_data.currency,
        "created_at": now,
        "updated_at": now,
        **_new_entry_fields(book),
    }
    # Repeat on: the repeat (with the entry's id) is written first, then the entry linked to it, in one transaction.
    repeat = _new_repeat(new_transaction, transaction_data.recurrence, for_whom)
    claim = once.claim(entry=transaction_id)

    if paying:
        await family_payments.create_family_payment(book, account_id, new_transaction, for_whom, repeat, claim)
    else:
        # Under the book's money lock (the one an account's currency change, delete and archive take): the account is
        # checked again here, so it cannot change between the check and the insert.
        async with get_book_money_lock(book.id, claim):
            new_transaction["account_id"] = await entry_accounts.for_create(
                book, transaction_data.account_id, transaction_data.currency, own_account=True)
            await _insert_repeat_for(new_transaction, repeat)
            await transactions_db.insert_transaction(new_transaction)
            if not book.is_family:
                await accounts_db.touch_last_used([new_transaction["account_id"]])
            if for_whom:
                await families_db.set_beneficiaries(transaction_id, for_whom)
    await books_db.mark_ai_data_stale(book.id)

    # Check for large transaction
    try:
        user_transactions = await transactions_db.find_transactions(
            book.id, type_="outflow", currency=transaction_data.currency, limit=50, include_transfers=False
        )

        if user_transactions:
            avg_amount = sum(t["amount"] for t in user_transactions) / len(user_transactions)
            user_profile = {"avg_transaction": avg_amount}
        else:
            user_profile = None

        background_tasks.add_task(
            _isolated, check_large_transaction,
            book_id=book.id,
            transaction=new_transaction,
            user_spending_profile=user_profile
        )
    except Exception as e:
        print(f"Error checking large transaction: {e}")

    background_tasks.add_task(_isolated, budget_alerts.check_book, book.id, transaction_data.currency)

    return await _respond(book, new_transaction)


@router.get("", response_model=List[TransactionResponse])
async def get_transactions(
    book: Book = Depends(get_book),
    limit: int = Query(default=50, ge=1, le=10000),
    skip: int = Query(default=0, ge=0),
    transaction_type: Optional[TransactionType] = None,
    start_date: Optional[WallClock] = None,
    end_date: Optional[WallClock] = None,
    currency: Optional[CurrencyCode] = None,
    repeat_id: Optional[str] = None,
    search: Annotated[Optional[SearchText], Query()] = None,
):
    """Get user transactions with filters. start_date / end_date are local date-times or dates, compared directly with
    the transactions' dates (an offset sent with them is dropped, not applied). repeat_id: only that repeat's entries
    (its first entry and the copies it made). search: only the entries with this text in their description, category
    (English or Myanmar) or, in a personal book, account name, or of this amount; blank is no search."""
    wanted = entry_search.clean(search)
    if end_date:
        # Date-only semantics when the client sent a date or exactly midnight (e.g. "2025-01-31"): that whole day is
        # included. Precise timestamps are respected as-is.
        if (end_date.hour, end_date.minute, end_date.second, end_date.microsecond) == (0, 0, 0, 0):
            end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)

    # Newest first; the id tiebreaker gives a stable order for skip/limit pagination.
    transactions = await transactions_db.find_transactions(
        book.id,
        type_=transaction_type.value if transaction_type else None,
        currency=currency,
        date_from=start_date,
        date_to=end_date,
        skip=skip,
        limit=limit,
        hide_payment_legs=book.is_family,  # the family's list shows the bill, not the payment's leg into the wallet
        repeat_id=repeat_id,
        search=wanted,
        search_amount=entry_search.amount_in(wanted) if wanted else None,
        # Never in a family book: finding a bill by an account's name would tell which account a member paid it from.
        search_accounts=not book.is_family,
    )

    return _transaction_responses(transactions, await _entry_people(book, transactions))


@router.post("/preview-recurrence")
async def preview_transaction_recurrence(
    request: RecurrencePreviewRequest,
    count: int = Query(default=5, ge=1, le=10),
    current_user: dict = Depends(get_current_user)
):
    """Preview upcoming occurrences of a recurring transaction"""

    # Bounds (day_of_week 0-6, day_of_month 1-31, month 1-12, day_of_year 1-31) are
    # enforced by RecurrencePreviewRequest -> 422 on bad input.
    try:
        config = RecurrenceConfig(
            frequency=request.frequency,
            day_of_week=request.day_of_week,
            day_of_month=request.day_of_month,
            month=request.month,
            day_of_year=request.day_of_year,
            end_date=request.end_date
        )
        occurrences = get_recurring_transaction_preview(
            last_date=request.start_date,
            config=complete_config(config, as_calendar_date(request.start_date)),  # as the repeat would be saved
            count=count
        )
    except (ValidationError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid recurrence: {e}")

    return {
        "occurrences": [date.isoformat() for date in occurrences],
        "count": len(occurrences)
    }


@router.get("/{transaction_id}", response_model=TransactionResponse)
async def get_transaction(
    transaction_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Get single transaction (404 for any id outside the request's book)"""
    transaction = await transactions_db.get_transaction(transaction_id, book.id)

    if not transaction:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    return await _respond(book, transaction)


@router.put("/{transaction_id}", response_model=TransactionResponse)
async def update_transaction(
    background_tasks: BackgroundTasks,
    transaction_id: str = Path(...),
    transaction_data: TransactionUpdate = ...,
    book: Book = Depends(get_book)
):
    """Update transaction"""
    require_writable(book)
    transaction = await transactions_db.get_transaction(transaction_id, book.id)

    if not transaction:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    _not_a_move_leg(book, transaction)
    await require_change_entry(book, transaction)
    # None: unchanged. The entry's current tags may stay, former members included (R20).
    current_tags: List[str] = []
    if transaction_data.for_whom is not None and book.is_family:
        current_tags = (await families_db.beneficiaries_for([transaction_id])).get(transaction_id, [])
    for_whom = await clean_for_whom(book, transaction_data.for_whom, already_tagged=current_tags)

    update_data = {"updated_at": datetime.now(UTC)}

    for field in ["type", "main_category", "sub_category", "date", "description", "amount", "currency"]:
        value = getattr(transaction_data, field, None)
        if value is not None:
            update_data[field] = value.value if field == "type" else value

    # An empty description is how the app clears a note; store it as "no note".
    if isinstance(update_data.get("description"), str) and not update_data["description"].strip():
        update_data["description"] = None

    new_type = update_data.get("type", transaction["type"])
    new_main = update_data.get("main_category", transaction["main_category"])
    new_sub = update_data.get("sub_category", transaction["sub_category"])
    new_currency = update_data.get("currency", transaction.get("currency", "usd"))
    if new_currency != transaction.get("currency", "usd"):
        currency_list.require_active(new_currency, book.person)  # an entry can be moved only to a switched-on currency
    # A family bill the caller paid from their own account (`payment`): its payment is kept in step with their edits.
    # `named` is the account the request names: the wallet takes the payment away (`drop`), one of their own accounts
    # pays from there (`pay_from`). Anyone else naming an account outside the family's wallets is refused. The literal
    # 'family_wallet' names the wallet in the entry's (new) currency (Ruling F-C1), so it drops a payment too.
    payment = await family_payments.payer_move(book, transaction)
    named, pay_from = await entry_accounts.resolve_wallet(book, transaction_data.account_id, new_currency), None
    if book.is_family and named and named != transaction["account_id"]:
        account = await accounts_db.get_account(named)
        if account is None or account["book_id"] != book.id:
            # Only whoever pays may name an account of their own: the payer, or the recorder of a wallet-paid bill.
            if payment is None and not (transaction.get("added_by_member_id") == book.member["id"]
                                        and not transaction["paid_by_move_id"]):
                refuse(book.person, 403, "not_allowed")
            named, pay_from = None, named
    attach = payment is None and bool(pay_from)  # a wallet-paid bill switched to the recorder's own account
    if payment is None and transaction["paid_by_move_id"] and new_type != transaction["type"]:
        refuse(book.person, 403, "not_allowed")  # a paid bill stays spending unless its payer changes it (T5-S1)
    drop = bool(payment) and bool(transaction_data.account_id) and not pay_from
    if (payment and not drop or attach) and new_type != TransactionType.OUTFLOW.value:
        refuse_account(book.person, 422, "account_invalid")
    new_account = await entry_accounts.for_update(book, transaction, named, new_currency)
    if new_account:
        update_data["account_id"] = new_account

    # The category is checked (pickable, not hidden) only when the request changes it: the app always resends the type
    # and the names, so editing e.g. only the amount of an entry in a hidden category must not be refused. A given
    # category_id wins over the names. Only the id is stored.
    index = await load_index()
    current_id = transaction["category_id"]
    if transaction_data.category_id:
        changed = transaction_data.category_id != current_id or new_type != transaction["type"]
    else:
        changed = (new_type != transaction["type"] or new_main != transaction["main_category"]
                   or new_sub != transaction["sub_category"])
    update_data.pop("main_category", None)
    update_data.pop("sub_category", None)
    if changed:
        update_data["category_id"] = pick_category(index, new_type, transaction_data.category_id or None,
                                                   new_main, new_sub).id

    # A `recurrence` sent with an edit is ignored: an entry is only an entry, its repeat is changed on its own.

    async with _money_locks(book, payment or attach):
        # The checks above ran on `transaction`, read before the lock: if the entry's payment link or account changed
        # while this edit waited, nothing is written (the person reloads the entry and tries again).
        fresh = await transactions_db.get_transaction(transaction_id, book.id)
        if fresh is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
        if (fresh.get("paid_by_move_id") != transaction.get("paid_by_move_id")
                or fresh.get("account_id") != transaction.get("account_id")):
            refuse(book.person, 409, "entry_changed")
        # The account the edit moves the entry to was checked before the lock: check it again here, where an account's
        # currency change, delete and archive (which take this lock) cannot run, and answer as that check does.
        new_account = await entry_accounts.for_update(book, fresh, named, new_currency)
        if new_account:
            update_data["account_id"] = new_account
        else:
            update_data.pop("account_id", None)
        # What the edit changes is judged against the entry as it is now (another edit may have changed its amount, type or
        # currency while this one waited), not against the pre-lock read.
        lock_type = update_data.get("type", fresh["type"])
        lock_amount = update_data.get("amount", fresh["amount"])
        lock_currency = update_data.get("currency", fresh.get("currency", "usd"))
        if (lock_type != fresh["type"]
                or lock_currency != fresh.get("currency", "usd")
                or _cents_or_zero(lock_amount) != _cents_or_zero(fresh.get("amount"))):
            await _ensure_goal_allocations_covered(
                book.id,
                fresh,
                {"type": lock_type, "amount": lock_amount, "currency": lock_currency},
            )
        if attach:
            update_data["paid_by_move_id"] = await family_payments.attach_family_payment(
                book, pay_from, {**fresh, **update_data})
        elif payment and drop:
            await family_payments.drop_family_payment(book, payment["_id"])
        elif payment:
            await family_payments.sync_family_payment(
                book, payment["_id"],
                {k: update_data[k] for k in ("amount", "date", "currency", "description") if k in update_data}, pay_from)

        async with db_transaction():
            updated_transaction = await transactions_db.update_transaction(transaction_id, book.id, update_data)
            if updated_transaction and for_whom is not None:
                await families_db.set_beneficiaries(transaction_id, for_whom)
        await books_db.mark_ai_data_stale(book.id)

    if not updated_transaction:  # deleted meanwhile
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    # The alerts due in the new currency, and in the old one when it changed
    # (one task: each currency is checked on its own, so a failure in the first doesn't skip the second)
    background_tasks.add_task(budget_alerts.check_currencies, book.id, (new_currency, transaction.get("currency", "usd")))

    return await _respond(book, updated_transaction)


MIN_PARTS, MAX_PARTS = 2, 10


class SplitPart(BaseModel):
    amount: PositiveAmount
    category_id: str
    description: Optional[NoteText] = None


class SplitBody(BaseModel):
    """What an entry is split into. The date, account, currency, type and who it was for stay the entry's."""
    parts: List[SplitPart] = Field(min_length=MIN_PARTS, max_length=MAX_PARTS)


class SplitDone(BaseModel):
    transactions: List[TransactionResponse]  # in the order of the parts; the first is the entry itself


@router.post("/{transaction_id}/split", response_model=SplitDone)
async def split_transaction(
    split: SplitBody,
    background_tasks: BackgroundTasks,
    transaction_id: str = Path(...),
    book: Book = Depends(get_book),
    once: SaveOnce = Depends(save_once)
):
    """Split an entry into parts that add up to it exactly, in one write: the entry becomes the first part (it keeps its
    id and its repeat), the others are added beside it as entries of their own. No figure changes: the parts are on the
    entry's account and date, of its type, and belong to whoever added it. Afterwards nothing links them."""
    async def stored(ids: dict) -> Optional[SplitDone]:
        """All the parts, or None when one of them is gone."""
        entries = [await transactions_db.get_transaction(i, book.id) for i in ids["entries"]]
        if None in entries:
            return None
        people = await _entry_people(book, entries)
        return SplitDone(transactions=[_transaction_response(t, people) for t in entries])

    async def write() -> SplitDone:
        ids = await _split_transaction(transaction_id, split.parts, background_tasks, book, once)
        done = await stored({"entries": ids})
        if done is None:  # deleted since the write
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
        return done

    return await once.answer(split, book.id, write, stored)


async def _split_transaction(transaction_id: str, parts: List[SplitPart], background_tasks: BackgroundTasks, book: Book,
                             once: SaveOnce) -> List[str]:
    """Do the split; the parts' ids, in order."""
    require_writable(book)
    transaction = await transactions_db.get_transaction(transaction_id, book.id)
    if not transaction:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    await require_change_entry(book, transaction)
    # A move is a pair of entries of one amount, and so is a bill with the payment from its payer's own account.
    if transaction.get("move_id") or transaction.get("paid_by_move_id"):
        refuse(book.person, 422, "split_not_possible")
    amounts = [to_cents(part.amount) for part in parts]
    if min(amounts) <= 0 or sum(amounts) != to_cents(transaction["amount"]):  # as stored, a part can round to nothing
        refuse(book.person, 422, "split_total")
    index = await load_index()
    # The category the entry already has may stay, though it is hidden by now (as in an edit).
    categories = [pick_category(index, transaction["type"], part.category_id, None, None,
                                keep={transaction["category_id"]}) for part in parts]
    notes = [part.description if (part.description or "").strip() else None for part in parts]
    # What a repeat made keeps the ":" in the ids of its parts too: nobody added them (transactions_db.added_since).
    mark = ":part" if ":" in transaction_id else ""
    ids = [transaction_id] + [f"{uuid.uuid4()}{mark}" for _ in parts[1:]]

    async with get_book_money_lock(book.id, once.claim(entries=ids)):
        # The checks above ran before the lock: an entry whose money changed while this waited is left as it is.
        fresh = await transactions_db.get_transaction(transaction_id, book.id)
        if fresh is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
        if any(fresh[k] != transaction[k] for k in ("amount", "currency", "type", "account_id", "paid_by_move_id")):
            refuse(book.person, 409, "entry_changed")
        # The book's total stays, so what goals hold is still covered, and the account is the one the money is on
        # already (archived or not): there is nothing more to check here than in an edit that changes neither.
        for_whom = (await families_db.beneficiaries_for([transaction_id])).get(transaction_id, [])
        now = datetime.now(UTC)
        await transactions_db.update_transaction(transaction_id, book.id, {
            "amount": amounts[0], "category_id": categories[0].id, "description": notes[0], "updated_at": now})
        await transactions_db.insert_many([{
            "_id": part_id,
            "book_id": book.id,
            "account_id": fresh["account_id"],
            "type": fresh["type"],
            **category_fields(index, category),
            "date": fresh["date"],
            "description": note,
            "amount": amount,
            "currency": fresh["currency"],
            # Added when the entry was: a split adds nothing (the daily reminder still asks). A microsecond apart, so
            # the list, newest first, has them in the order they were sent.
            "created_at": fresh["created_at"] - timedelta(microseconds=n),
            "updated_at": now,
            "repeat_id": None,  # the repeat goes on from the entry itself; its copies are not split
            "added_by_member_id": fresh.get("added_by_member_id"),
        } for n, (part_id, amount, category, note) in enumerate(zip(ids, amounts, categories, notes)) if n > 0])
        if for_whom:
            for part_id in ids[1:]:
                await families_db.set_beneficiaries(part_id, for_whom)
        await books_db.mark_ai_data_stale(book.id)

    # A part in another category can fill that category's budget.
    background_tasks.add_task(_isolated, budget_alerts.check_book, book.id, fresh["currency"])
    return ids


@router.delete("/{transaction_id}")
async def delete_transaction(
    background_tasks: BackgroundTasks,
    transaction_id: str = Path(...),
    book: Book = Depends(get_book)
):
    """Delete transaction"""
    require_writable(book)
    transaction = await transactions_db.get_transaction(transaction_id, book.id)

    if not transaction:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction not found"
        )
    _not_a_move_leg(book, transaction, "use_move_undo")
    await require_change_entry(book, transaction)
    # A bill the caller paid: its payment goes with it. The payment is worked out again under the lock, from the entry as
    # re-read there (the payer may have switched the bill meanwhile). When it now needs the personal book's lock, which
    # this try does not hold, nothing is written, every lock is let go and the next try starts with the right ones.
    entry = transaction
    for _ in range(_ENTRY_LOCK_TRIES):
        payment = await family_payments.payer_move(book, entry)
        async with _money_locks(book, payment):
            fresh = await transactions_db.get_transaction(transaction_id, book.id)
            if fresh is None:  # deleted meanwhile (a second tap, another device): nothing to do
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
            paying = await family_payments.payer_move(book, fresh)
            if paying and not payment:
                entry = fresh
                continue

            # Deleting an inflow must not leave money "allocated to goals" that no longer exists.
            await _ensure_goal_allocations_covered(book.id, fresh, None)

            # A family delete leaves a record, written in this transaction after the delete (nothing deleted: nothing
            # recorded), so a failing record rolls the delete back.
            payment_removed = paying is not None
            snapshot = await _entry_snapshot(book, fresh, payment_removed=payment_removed) if book.is_family else None
            deleted = await transactions_db.delete_transaction(transaction_id, book.id)
            if deleted == 0:  # under the lock `fresh` exists, so this is not expected: answer like a missing entry
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
            if paying:
                await family_payments.drop_family_payment(book, paying["_id"])
            if snapshot is not None:
                await record_deletion(book.id, book.member["id"], "entry", transaction_id,
                                      entry_title(fresh.get("description"), fresh["sub_category"]),
                                      # A legacy NaN amount is recorded as 0 (as _transaction_response shows it): the
                                      # amount_finite CHECK would otherwise make that entry undeletable.
                                      fresh["amount"] if is_finite_number(fresh["amount"]) else 0.0, fresh["currency"],
                                      snapshot)
            await books_db.mark_ai_data_stale(book.id)
        break
    else:
        refuse(book.person, 409, "entry_changed")

    background_tasks.add_task(budget_alerts.check_book, book.id, fresh.get("currency", "usd"))

    return {"message": "Transaction deleted successfully"}


# App language code -> Whisper (ISO-639-1) language code
_WHISPER_LANGUAGES = {"en": "en", "my": "my", "mm": "my"}


@router.post("/transcribe-audio")
async def transcribe_audio(
    audio: UploadFile = File(...),
    language: Optional[str] = Form(default=None),
    current_user: dict = Depends(get_current_user)
):
    """
    Transcribe audio to text with the transaction_audio provider chain (OpenAI Whisper by default).

    Optional multipart form field `language`: "en" or "my" (Burmese; "mm" accepted as an
    alias). When omitted, the language is auto-detected.

    Uses one "entry" allowance, kept only for a non-empty transcript (silence, an error or a refusal gives it back).
    A kept use returns a `voice_token` beside the transcription: send it as `voice_token` with the text extraction
    of that transcript and the voice entry stays one use (plans.voice_token).
    """
    app_control.require_on("voice", user_language(current_user))  # before any allowance is reserved
    reservation = await quota.reserve(current_user, "entry")  # outside the handlers below: a PlanError passes through
    try:
        out = await _transcribe_audio(audio, language, current_user)
        empty = not out["transcription"].strip()  # inside the try: a malformed result still gives the use back
    except BaseException:
        await quota.give_back(reservation)
        raise
    if empty:
        await quota.give_back(reservation)
        return out
    reservation.commit()
    token = voice_token.issue(current_user["_id"], out["transcription"])
    return {**out, "voice_token": token} if token else out


async def _transcribe_audio(audio: UploadFile, language: Optional[str], current_user: dict) -> dict:
    whisper_language = None
    if language is not None and language.strip():
        whisper_language = _WHISPER_LANGUAGES.get(language.strip().lower())
        if whisper_language is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported language. Use 'en' or 'my', or omit it for auto-detection."
            )

    try:
        MAX_AUDIO_SIZE = 25 * 1024 * 1024
        too_large = HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Audio file exceeds the 25MB limit."
        )
        content_length = audio.headers.get('content-length')
        if content_length and int(content_length) > MAX_AUDIO_SIZE:
            raise too_large

        audio_bytes = await audio.read(MAX_AUDIO_SIZE + 1)
        if len(audio_bytes) > MAX_AUDIO_SIZE:
            raise too_large

        # Providers pick the audio format from the file extension (.wav when there is none).
        file_ext = os.path.splitext(audio.filename)[1] if audio.filename else ""
        filename = f"audio{file_ext or '.wav'}"

        async def call(client, t):
            return await client.transcribe(t.model, audio_bytes, filename, whisper_language)

        # Silence or noise transcribes to "": that is a valid answer, not a reason to ask a backup provider.
        result = await _run_ai("transaction_audio", current_user["_id"], call, allow_empty=True)
        _log_ai_usage("Audio Transcription", current_user["_id"], result)
        return {"transcription": _without_filler(result.value.text)}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Transcription internal error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_entry_failed(current_user)
        )


@router.post("/extract-from-text", response_model=TransactionExtraction)
async def extract_transaction_from_text(
    request: TextExtractionRequest,
    current_user: dict = Depends(get_current_user),
    book: Book = Depends(get_book)
):
    """Extract transaction details from text with the transaction_text provider chain (one "entry" use). An entry
    that names no currency gets the book's (a family book's is its owner's)."""
    if not voice_token.is_valid(request.voice_token, current_user["_id"], request.text):
        app_control.require_on("voice", user_language(current_user))  # a voice entry already paid for finishes
    async with _entry_use(current_user, request.text, request.voice_token):
        return await _extract_transaction_from_text(request, current_user, await book_currency(book),
                                                    await _extraction_accounts(book))


async def _extract_transaction_from_text(request: TextExtractionRequest, current_user: dict, default_currency: str,
                                         accounts: Optional[List[dict]] = None):
    try:
        inflow_cats = await get_categories_doc("inflow")
        outflow_cats = await get_categories_doc("outflow")

        user_default_currency = default_currency
        today = local_today(user_zone(current_user))
        system_prompt = _text_prompt(_categories_text(inflow_cats, outflow_cats), today, user_default_currency,
                                     accounts)

        result = await _run_ai(
            "transaction_text", current_user["_id"],
            call=_tx_call("transaction_text", system_prompt, f"Extract transaction from: {request.text}",
                          _TX_ITEM_SCHEMA, _TEXT_MAX_TOKENS),
            parse=_parse_extraction_json,
        )
        _log_ai_usage("Text Extraction", current_user["_id"], result)
        result = result.value

        extraction = await _build_extraction(result, user_default_currency, keep_invalid_amount=True, today=today,
                                             accounts=accounts)
        if extraction is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI returned an unexpected response")
        return extraction

    except HTTPException:
        raise
    except Exception as e:
        print(f"Extraction error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_entry_failed(current_user)
        )


@router.post("/extract-multiple-from-text", response_model=MultipleTransactionExtraction)
async def extract_multiple_transactions_from_text(
    request: TextExtractionRequest,
    current_user: dict = Depends(get_current_user),
    book: Book = Depends(get_book)
):
    """Extract multiple transaction details from text with the transaction_text provider chain (one "entry" use;
    an answer that finds no transactions still counts). Entries naming no currency get the book's."""
    if not voice_token.is_valid(request.voice_token, current_user["_id"], request.text):
        app_control.require_on("voice", user_language(current_user))  # a voice entry already paid for finishes
    async with _entry_use(current_user, request.text, request.voice_token):
        return await _extract_multiple_transactions_from_text(request, current_user, await book_currency(book),
                                                              await _extraction_accounts(book))


async def _extract_multiple_transactions_from_text(request: TextExtractionRequest, current_user: dict,
                                                  default_currency: str, accounts: Optional[List[dict]] = None):
    try:
        inflow_cats = await get_categories_doc("inflow")
        outflow_cats = await get_categories_doc("outflow")

        user_default_currency = default_currency
        today = local_today(user_zone(current_user))
        system_prompt = _multi_prompt(_categories_text(inflow_cats, outflow_cats), today, user_default_currency,
                                      accounts)

        result = await _run_ai(
            "transaction_text", current_user["_id"],
            call=_tx_call("transaction_text", system_prompt, f"Extract all transactions from: {request.text}",
                          _MULTI_JSON_SCHEMA, _MULTI_MAX_TOKENS),
            parse=_parse_extraction_json,
        )
        _log_ai_usage("Multiple Text Extraction", current_user["_id"], result)
        result = result.value

        transactions = []
        raw_items = result.get("transactions") or []
        if not isinstance(raw_items, list):
            raw_items = []
        index = await load_index()
        for tx_data in raw_items:
            extraction = await _build_extraction(tx_data, user_default_currency, keep_invalid_amount=False,
                                                 today=today, index=index, accounts=accounts)
            if extraction is not None:
                transactions.append(extraction)

        analysis = result.get("analysis")
        dropped = len(raw_items) - len(transactions)
        if dropped:
            note = f"{dropped} item(s) without a valid amount were omitted."
            analysis = f"{analysis} {note}" if analysis else note

        return MultipleTransactionExtraction(
            transactions=transactions,
            total_count=len(transactions),
            overall_confidence=_safe_confidence(result.get("overall_confidence")),
            analysis=analysis
        )

    except HTTPException:
        raise
    except Exception as e:
        print(f"Extraction error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_entry_failed(current_user)
        )


class BatchCreate(BaseModel):
    """What the voice and receipt screens save together: entries and moves between the person's own accounts."""
    model_config = ConfigDict(extra="forbid")
    transactions: List[TransactionCreate] = []
    moves: List[MoveBody] = []


class BatchCreated(BaseModel):
    transactions: List[TransactionResponse]
    moves: List[Dict[str, str]]  # as POST /api/moves answers


@router.post("/batch-create", response_model=BatchCreated)
async def batch_create_transactions(
    batch: BatchCreate,
    background_tasks: BackgroundTasks,
    book: Book = Depends(get_book),
    once: SaveOnce = Depends(save_once)
):
    """Create entries and moves between the caller's own accounts at once (one all-or-nothing write under the book's
    money lock) in the request's book. Not an AI call: every plan may use it.

    A move here is between two of the caller's personal accounts only: in a family book any move is refused, and a
    family wallet or family book account is refused anywhere (422 move_invalid), as the batch holds only the personal
    book's lock. Any refusal writes nothing."""
    async def stored(ids: dict) -> Optional[dict]:
        """The whole batch, or None when any part of it is gone."""
        entries = [await transactions_db.get_transaction(i, book.id) for i in ids["entries"]]
        moves = [await family_payments.stored_move(book.person, i) for i in ids["moves"]]
        if None in entries or None in moves:
            return None
        people = await _entry_people(book, entries)
        return {"transactions": [_transaction_response(t, people) for t in entries], "moves": moves}

    return await once.answer(batch, book.id, lambda: _batch_create(batch, background_tasks, book, once), stored)


async def _batch_create(batch: BatchCreate, background_tasks: BackgroundTasks, book: Book, once: SaveOnce) -> dict:
    require_writable(book)
    transactions_data = batch.transactions
    for d in transactions_data:
        if _starts_repeat(d.recurrence):
            currency_list.require_active(d.currency, book.person)  # a new repeat needs a switched-on currency
    new_transactions = []

    now = datetime.now(UTC)

    # 0. Pick the category and the account of every item before inserting anything
    index = await load_index()
    categories = []
    if batch.moves and book.is_family:
        refuse(book.person, 422, "move_invalid")
    for move in batch.moves:
        await family_payments.resolve_own(book.person, move.from_account_id, move.to_account_id)
    accounts = [await entry_accounts.for_create(book, d.account_id, d.currency) for d in transactions_data]
    for number, transaction_data in enumerate(transactions_data, start=1):
        label = (transaction_data.description or "").strip()
        label = f" ('{label[:40]}')" if label else ""
        categories.append(pick_category(
            index, transaction_data.type.value, transaction_data.category_id,
            transaction_data.main_category, transaction_data.sub_category,
            prefix=f"Transaction #{number}{label}: "))
    # ... and who each one is for (voice and receipt entries may say per item)
    for_whom = [await clean_for_whom(book, d.for_whom) or [] for d in transactions_data]
    tags = []
    repeats = []  # (entry, the repeat it starts)

    # 1. Prepare all documents in memory (Fast)
    for n, (transaction_data, item_for_whom, category, account_id) in enumerate(
            zip(transactions_data, for_whom, categories, accounts)):
        transaction_id = str(uuid.uuid4())
        if item_for_whom:
            tags.append((transaction_id, item_for_whom))
        tx_date = transaction_data.date  # the local date and time, no timezone

        doc = {
            "_id": transaction_id,
            "book_id": book.id,
            "account_id": account_id,  # None: the default account in the currency, filled in by the insert
            "type": transaction_data.type.value,
            **category_fields(index, category),
            "date": tx_date,
            "description": transaction_data.description,
            "amount": transaction_data.amount,
            "currency": transaction_data.currency,
            # A millisecond apart, so the list, newest first, has them in the order they were sent; the parts of one
            # that is split later (a microsecond apart) stay beside it.
            "created_at": now - timedelta(milliseconds=n),
            "updated_at": now,
            "repeat_id": None,  # every row of the batch insert has the same columns; _new_repeat sets it
            **_new_entry_fields(book),
        }
        repeat = _new_repeat(doc, transaction_data.recurrence, item_for_whom)
        if repeat:
            repeats.append((doc, repeat))

        new_transactions.append(doc)
        _transaction_response(doc)  # fail before inserting anything if a document can't be answered

    # 2. One all-or-nothing write (entries, who they are for, and the moves, each checked again under the lock)
    moves = []
    move_ids = [str(uuid.uuid4()) for _ in batch.moves]
    if new_transactions or batch.moves:
        async with get_book_money_lock(book.id, once.claim(entries=[d["_id"] for d in new_transactions], moves=move_ids)):
            if new_transactions:
                # Each account is checked again under the lock (the checks above ran before it).
                for doc, item in zip(new_transactions, transactions_data):
                    doc["account_id"] = await entry_accounts.for_create(book, item.account_id, item.currency)
                for doc, repeat in repeats:  # each repeat before the entry that links to it
                    await _insert_repeat_for(doc, repeat)
                await transactions_db.insert_many(new_transactions)
                if not book.is_family:
                    await accounts_db.touch_last_used(d["account_id"] for d in new_transactions)
                for transaction_id, item_for_whom in tags:
                    await families_db.set_beneficiaries(transaction_id, item_for_whom)
            for move, move_id in zip(batch.moves, move_ids):
                moves.append(await family_payments.write_own_move(
                    book.person, move.from_account_id, move.to_account_id, move.amount, move.date, move.description,
                    index, move_id))

        # 3. Post-processing (the budget alerts the entries make due, in the background; AI data stale). Moves are
        # never budget spending.
        if new_transactions:
            background_tasks.add_task(budget_alerts.check_book, book.id)
        await books_db.mark_ai_data_stale(book.id)

    people = await _entry_people(book, new_transactions)
    return {"transactions": [_transaction_response(doc, people) for doc in new_transactions], "moves": moves}


# Constants
MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB Hard Limit
# The largest receipt image sent to the model: its long and short sides. A receipt is long and narrow, so fitting it
# in a square (1024 x 1024, before) made a 1000 x 4000 photo 256 px wide and its figures hard to read.
MAX_IMAGE_LONG_SIDE, MAX_IMAGE_SHORT_SIDE = 3200, 1600


def process_and_resize_image(image_data: bytes) -> bytes:
    """
    CPU-bound task: opens the image, turns it upright (the camera's EXIF orientation), shrinks it to fit
    MAX_IMAGE_LONG_SIDE x MAX_IMAGE_SHORT_SIDE (never enlarges it, keeps the aspect ratio) and re-encodes it as an
    optimized JPEG (returns the JPEG bytes). This runs in a threadpool to avoid blocking the async event loop.
    """
    try:
        with Image.open(io.BytesIO(image_data)) as img:
            # 1. Upright: a phone photo is often stored sideways with an EXIF "rotate me" tag the model doesn't read.
            img = ImageOps.exif_transpose(img)

            # 2. JPEG takes RGB or greyscale (PNGs with transparency, palettes, CMYK... become RGB)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")

            # 3. Shrink a large image to the long / short side limits
            w, h = img.size
            scale = min(1.0, MAX_IMAGE_LONG_SIDE / max(w, h), MAX_IMAGE_SHORT_SIDE / min(w, h))
            if scale < 1.0:
                img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)

            # 3. Save to optimized JPEG buffer
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=85, optimize=True)

            return buffer.getvalue()
    except Exception as e:
        logger.error(f"Image processing failed: {e}")
        raise ValueError("Invalid image format")

@router.post("/extract-from-image", response_model=TransactionExtraction)
async def extract_transaction_from_image(
    image: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    book: Book = Depends(get_book)
):
    """
    Extract transaction details from a receipt image with the transaction_image provider chain (one "entry" use).
    (Memory Optimized: Resizes images before processing)
    """
    app_control.require_on("receipts", user_language(current_user))
    async with _entry_use(current_user):
        return await _extract_transaction_from_image(image, current_user, await book_currency(book),
                                                     await _extraction_accounts(book))


@router.post("/extract-multiple-from-image", response_model=MultipleTransactionExtraction)
async def extract_multiple_transactions_from_image(
    image: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    book: Book = Depends(get_book)
):
    """As extract-from-image (one "entry" use for the photo, however many it holds), but a screenshot of a list of past
    payments gives an entry for each of them. There is always at least one: with amount 0 and the reason when there is
    nothing to record, and `nothing_found` is then true. That reading counts as a use too."""
    app_control.require_on("receipts", user_language(current_user))
    async with _entry_use(current_user):
        return await _extract_transaction_from_image(image, current_user, await book_currency(book),
                                                     await _extraction_accounts(book), several=True)


def _plain_item(item: dict) -> dict:
    """`item` with its words as text: one odd field in one row must not lose the whole photo."""
    words = {k: v if isinstance(v, str) else str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
             for k, v in item.items() if k not in ("amount", "confidence")}
    return {**item, **words}


async def _photo_entries(answer: dict, default_currency: str, today: date,
                         accounts: Optional[List[dict]]) -> MultipleTransactionExtraction:
    """What was read from a photo that may hold several payments. Nothing is dropped without a word: an item with no
    usable amount stays, with amount 0 and confidence 0 (the app leaves it unticked beside others)."""
    items = answer.get("transactions")
    if isinstance(items, dict):
        items = [items]
    elif not isinstance(items, list):  # one entry without a list around it
        items = [answer] if "amount" in answer else []
    items = [_plain_item(item) for item in items if isinstance(item, dict)][:MAX_PHOTO_ITEMS]
    analysis = answer.get("analysis") if isinstance(answer.get("analysis"), str) else None
    nothing_found = not items
    if nothing_found:  # one item all the same, for older apps
        items = [{"type": "outflow", "amount": 0, "reasoning": analysis}]
    index = await load_index()
    found = [await _build_extraction(item, default_currency, keep_invalid_amount=True, today=today, index=index,
                                     accounts=accounts, allow_move=False) for item in items]
    for item, entry in zip(items, found):
        if not is_known_type(item.get("type")):  # in or out isn't clear: the person ticks it after a look
            entry.confidence = min(entry.confidence, 0.4)
    return MultipleTransactionExtraction(
        transactions=found, total_count=len(found),
        overall_confidence=_safe_confidence(answer.get("overall_confidence")),
        analysis=analysis,
        nothing_found=nothing_found,
    )


async def _extract_transaction_from_image(image: UploadFile, current_user: dict, default_currency: str,
                                          accounts: Optional[List[dict]] = None, several: bool = False):
    try:
        # 1. Validate File Size (Content-Length Header)
        # Fail fast if the client reports a file larger than our limit
        content_length = image.headers.get('content-length')
        if content_length and int(content_length) > MAX_IMAGE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Image file too large. Please upload an image smaller than 10MB."
            )

        # 3. Read File Safely (Chunked Read)
        # Prevent reading massive files into RAM if Content-Length was missing/faked
        image_data = bytearray()
        chunk_size = 1024 * 1024  # 1MB chunks

        while True:
            chunk = await image.read(chunk_size)
            if not chunk:
                break
            image_data.extend(chunk)
            if len(image_data) > MAX_IMAGE_SIZE_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Image file exceeds the 10MB limit."
                )

        # 4. Process Image (Resize & Encode)
        # Run CPU-intensive PIL operations in a separate thread
        try:
            jpeg_bytes = await run_in_threadpool(process_and_resize_image, bytes(image_data))
        except ValueError:
             raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid image file. Please upload a valid JPG or PNG."
            )

        # 5. Prepare Categories for Prompt
        inflow_cats = await get_categories_doc("inflow")
        outflow_cats = await get_categories_doc("outflow")

        user_default_currency = default_currency
        today = local_today(user_zone(current_user))

        # 6. Construct System Prompt
        system_prompt = _receipt_prompt(_categories_text(inflow_cats, outflow_cats), today, user_default_currency,
                                        accounts, several=several)

        # 7. Ask the transaction_image provider chain (the resized receipt goes as one JPEG image)
        result = await _run_ai(
            "transaction_image", current_user["_id"],
            call=_tx_call("transaction_image", system_prompt,
                          "Analyze this receipt or payment screenshot and extract transaction details:",
                          _MULTI_JSON_SCHEMA if several else _TX_ITEM_SCHEMA,
                          _MULTI_MAX_TOKENS if several else _IMAGE_MAX_TOKENS,
                          image=jpeg_bytes, image_mime="image/jpeg"),
            parse=_parse_extraction_json,
        )
        _log_ai_usage("Image Extraction", current_user["_id"], result)
        result = result.value

        if several:
            return await _photo_entries(result, user_default_currency, today, accounts)
        extraction = await _build_extraction(result, user_default_currency, keep_invalid_amount=True, today=today,
                                             accounts=accounts, allow_move=False)
        if extraction is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI returned an unexpected response")
        return extraction

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Image extraction error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_entry_failed(current_user)
        )