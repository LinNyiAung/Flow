"""The arithmetic of the Money tab: Yangon months, which rate and which bills apply to a month, and one period's figures.

Plain functions with no database, so they are easy to test; money_routes.py feeds them rows from sql/money.py.
Kyat are whole numbers (rounded half up, once, at the end of a sum); dollars in the answer have 2 decimals.
"""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from tz_utils import DEFAULT_APP_TIMEZONE

ZERO = Decimal(0)
TWELVE = Decimal(12)


def month_start_of(now: datetime) -> date:
    """The 1st of the Yangon calendar month `now` falls in."""
    local = now.astimezone(ZoneInfo(DEFAULT_APP_TIMEZONE))
    return date(local.year, local.month, 1)


def add_months(month: date, n: int) -> date:
    k = month.year * 12 + month.month - 1 + n
    return date(k // 12, k % 12 + 1, 1)


def month_label(month: date) -> str:
    return f"{month.year:04d}-{month.month:02d}"


def months_between(first: date, last: date) -> List[date]:
    """Every month from `first` to `last`, inclusive, oldest first."""
    out, m = [], first
    while m <= last:
        out.append(m)
        m = add_months(m, 1)
    return out


def kyat(value: Decimal) -> int:
    """Whole kyat, rounded half up."""
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def dollars(value: Decimal) -> float:
    """Dollars to 2 decimals, as a JSON number."""
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rate_row_for_month(rates: Sequence[Mapping[str, Any]], month: date) -> Optional[Mapping[str, Any]]:
    """The rate with the latest from_month at or before `month`, else the earliest rate; None when there are no rates."""
    if not rates:
        return None
    ordered = sorted(rates, key=lambda r: r["from_month"])
    chosen = ordered[0]
    for r in ordered:
        if r["from_month"] <= month:
            chosen = r
    return chosen


def rate_for_month(rates: Sequence[Mapping[str, Any]], month: date) -> Optional[Decimal]:
    row = rate_row_for_month(rates, month)
    return None if row is None else Decimal(row["mmk_per_usd"])


def bill_share(bill: Mapping[str, Any], month: date, current: date) -> Decimal:
    """What one bill counts in `month` (in its own currency): its amount, or a twelfth of it when yearly, in every month
    from from_month to to_month (to `current` when it has no end)."""
    last = bill["to_month"] or current
    if not (bill["from_month"] <= month <= last):
        return ZERO
    amount = Decimal(bill["amount"])
    return amount / TWELVE if bill["every"] == "year" else amount


def month_figures(month: date, current: date, payments: Mapping[date, Mapping[str, int]], ai: Mapping[date, Any],
                  bills: Iterable[Mapping[str, Any]], rates: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """One month's exact figures (nothing rounded yet). costs is None when no rate exists."""
    pay = payments.get(month) or {}
    ai_usd = Decimal(ai.get(month) or 0)
    bills_usd = bills_mmk = ZERO
    for b in bills:
        share = bill_share(b, month, current)
        if b["currency"] == "usd":
            bills_usd += share
        else:
            bills_mmk += share
    rate = rate_for_month(rates, month)
    costs = None if rate is None else (ai_usd + bills_usd) * rate + bills_mmk
    return {"money_in": int(pay.get("money_in", 0)), "estimated": int(pay.get("estimated", 0)), "ai_usd": ai_usd,
            "bills_usd": bills_usd, "bills_mmk": bills_mmk, "costs": costs}


def to_period(figures: Sequence[Mapping[str, Any]], month: Optional[date] = None) -> Dict[str, Any]:
    """The answer's period object for one or several months of figures: sums them, then rounds."""
    money_in = sum(f["money_in"] for f in figures)
    costs = None if any(f["costs"] is None for f in figures) else sum((f["costs"] for f in figures), ZERO)
    costs_mmk = None if costs is None else kyat(costs)
    period: Dict[str, Any] = {}
    if month is not None:
        period["month"] = month_label(month)
    period.update({
        "money_in_mmk": money_in,
        "estimated_mmk": sum(f["estimated"] for f in figures),
        "ai_cost_usd": dollars(sum((f["ai_usd"] for f in figures), ZERO)),
        "bills_mmk": kyat(sum((f["bills_mmk"] for f in figures), ZERO)),
        "bills_usd": dollars(sum((f["bills_usd"] for f in figures), ZERO)),
        "costs_mmk": costs_mmk,
        "profit_mmk": None if costs_mmk is None else money_in - costs_mmk,
    })
    return period


def build_summary(current: date, payments: Mapping[date, Mapping[str, int]], ai: Mapping[date, Any],
                  bills: Sequence[Mapping[str, Any]], rates: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The whole summary: this month, last month, all time and the last 12 months (oldest first)."""
    def fig(m):
        return month_figures(m, current, payments, ai, bills, rates)

    starts = [*payments, *ai, *(b["from_month"] for b in bills)]
    first = min([current, *starts])
    window = months_between(add_months(current, -11), current)
    current_rate = rate_row_for_month(rates, current)
    return {
        "rate": None if current_rate is None else {"mmk_per_usd": float(current_rate["mmk_per_usd"]),
                                                   "from_month": month_label(current_rate["from_month"])},
        "this_month": to_period([fig(current)]),
        "last_month": to_period([fig(add_months(current, -1))]),
        "all_time": to_period([fig(m) for m in months_between(first, current)]),
        "months": [to_period([fig(m)], m) for m in window],
    }
