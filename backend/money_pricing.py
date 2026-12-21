"""What a plan grant is worth: months of time given, the listed price for them, and whether a payment is recorded.

Pure functions (no database): admin_routes.apply_plan calls quote_payment with the user row as it was before the change.
The same rules price the estimate of older grants. See docs/superpowers/specs/2026-11-30-money-and-trends-design.md.
"""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Optional

from plans.access import effective_plan, is_trial
from plans.catalog import PLAN_RANK
from tz_utils import as_utc

# {plan: {"monthly": int | None, "yearly": int | None}}, in whole kyat.
Prices = Mapping[str, Mapping[str, Optional[int]]]

# The limits of the payments table (ck_payments_months_range, ck_payments_amount_range).
MAX_MONTHS = 1200
MAX_AMOUNT_MMK = 100_000_000


def months_from_days(days: float) -> int:
    """Time added, in whole months: days / 30 rounded to the nearest (30 days -> 1, 365 -> 12, 45 -> 2, 14 -> 0)."""
    return max(0, math.floor(days / 30 + 0.5))


def list_price_mmk(plan: str, months: int, prices: Prices) -> int:
    """The listed price of `months` months of `plan`. From 12 months with a yearly price: the yearly price for each whole
    year plus the monthly price for the rest; otherwise the monthly price for each month. A plan with no monthly price
    counts 0."""
    price = prices.get(plan) or {}
    monthly, yearly = price.get("monthly"), price.get("yearly")
    if monthly is None:
        return 0
    if months >= 12 and yearly is not None:
        return yearly * (months // 12) + monthly * (months % 12)
    return monthly * months


def billing_price_mmk(price: Mapping[str, Optional[int]], billing: Optional[str]) -> Optional[int]:
    """The listed price an upgrade request's billing names, from one plan's plans.store.prices ({monthly_mmk,
    yearly_mmk}): the monthly price for "month", the yearly one for "year"; None without billing."""
    if billing is None:
        return None
    return price["monthly_mmk" if billing == "month" else "yearly_mmk"]


@dataclass
class PaymentQuote:
    records: bool
    months: int = 0
    amount_mmk: int = 0
    source: Optional[str] = None  # entered / list_price
    list_price_mmk: Optional[int] = None  # the listed price used; None for a typed amount
    reason: Optional[str] = None  # why nothing is recorded: free / ended / lower_plan / no_end_date / no_time_added / too_long


def quote_payment(before: dict, plan: str, expires_at: Optional[datetime], typed: Optional[int], now: datetime,
                  prices: Prices, months: Optional[int] = None) -> PaymentQuote:
    """Whether setting `plan` until `expires_at` on a user who was `before` records a payment, and how much.

    The time given is the new end date minus a base: the user's current end date when they hold a running paid plan (not
    a trial) of at least the new plan's rank (a renewal adds to it), otherwise now. A typed amount (0 included) records
    whenever the plan is not Free and has not already ended, whatever the time given. Without one, a lower plan than the
    user has running, a plan with no end date, or no time added records nothing.

    `months` given (Renew as before, which adds exactly that many calendar months): that many months are recorded,
    typed or at the listed price, instead of the days counted in months (months_from_days rounds 34 calendar months,
    1,035 days, to 35)."""
    if plan == "free":
        return PaymentQuote(False, reason="free")
    expires = as_utc(expires_at)
    if expires is not None and expires <= now:
        return PaymentQuote(False, reason="ended")

    have = effective_plan(before, now)
    running = have != "free" and not is_trial(before, now)
    if running and PLAN_RANK[have] > PLAN_RANK[plan] and typed is None:
        return PaymentQuote(False, reason="lower_plan")

    days = 0.0
    if expires is not None:
        base = now
        if running and PLAN_RANK[have] >= PLAN_RANK[plan]:
            ends = as_utc(before.get("subscription_expires_at"))
            base = ends if ends is not None else expires  # a plan with no end date: nothing is added
        days = max(0.0, (expires - base) / timedelta(days=1))
    if months is None:
        months = months_from_days(days)
    if months > MAX_MONTHS:  # more than the payments table holds (a far-future end date): the plan change still goes ahead
        return PaymentQuote(False, reason="too_long")

    if typed is not None:
        return PaymentQuote(True, months, typed, "entered")
    if expires is None:
        return PaymentQuote(False, reason="no_end_date")
    if months < 1:
        return PaymentQuote(False, reason="no_time_added")
    price = list_price_mmk(plan, months, prices)
    if price > MAX_AMOUNT_MMK:
        return PaymentQuote(False, reason="too_long")
    return PaymentQuote(True, months, price, "list_price", price)
