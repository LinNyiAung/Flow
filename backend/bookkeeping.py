"""The monthly bookkeeping file for the accountant (spec section 6, ruling R13): one CSV ledger of a Yangon month's
money in, bills, AI cost and totals.

Plain functions with no database; money_routes.py feeds them rows from sql/money.py. The file holds no name, email or
person id: a payment is named by the first 8 characters of its own id. Dollars become kyat only at the rate recorded for
the month (money_periods.rate_row_for_month), never today's. The Total lines come from money_periods.month_figures and
to_period, so they equal the Money card's and per-plan's figures for the month. Each dollar line adds up on its own:
its amount is rounded to cents and its kyat are that shown amount x the rate, rounded to whole kyat; so the lines may
add up to slightly more or less than the totals, which are worked out once from the exact amounts. UTF-8 with a BOM,
`\\r\\n` line ends, every text cell through users_csv.safe_cell.
"""
import csv
import io
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

import users_csv
from money_periods import ZERO, bill_share, kyat, month_figures, month_label, rate_row_for_month, to_period
from tz_utils import DEFAULT_APP_TIMEZONE

COLUMNS = ["Section", "Date", "Item", "Plan", "Months", "Listed price (Ks)", "Amount", "Currency", "Rate (Ks per $)",
           "Amount in Ks", "Note"]
PROVIDER_LABELS = {"openai": "OpenAI", "gemini": "Gemini", "claude": "Claude"}
SOURCE_NOTES = {"entered": "Typed", "list_price": "List price", "estimated": "Estimated"}
NO_RATE = "No dollar rate set: dollar lines have no kyat"
AI_NOTE = "Yangon month; provider invoices use UTC months, so a few hours at each end may fall in another month."
COSTS_NOTE = ("AI cost and bills in Ks, worked out once from the exact amounts; the lines above are rounded to cents "
              "and whole kyat one by one, so their sum can differ slightly")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")
_CENTS = Decimal("0.01")
_ZONE = ZoneInfo(DEFAULT_APP_TIMEZONE)


def bookkeeping_filename(month: date) -> str:
    return f"toe-pwar-bookkeeping-{month_label(month)}.csv"


def _month_name(month: date) -> str:
    return f"{_MONTH_NAMES[month.month - 1]} {month.year}"


def _cents(value: Decimal) -> Decimal:
    """The amount a line shows: rounded half up to cents."""
    return Decimal(value).quantize(_CENTS, rounding=ROUND_HALF_UP)


def _plain(rate: Decimal) -> str:
    """A rate as a plain number: 4000, 4450.5."""
    return f"{Decimal(rate).normalize():f}"


def _yangon_day(at: datetime) -> str:
    return at.astimezone(_ZONE).date().isoformat()


def _source_note(payment: Mapping[str, Any]) -> str:
    """Typed / List price / Estimated; a typed 0 Ks is a plan given free."""
    if payment["source"] == "entered" and int(payment["amount_mmk"]) == 0:
        return "Free"
    return SOURCE_NOTES.get(payment["source"], payment["source"])


def _bill_note(bill: Mapping[str, Any]) -> str:
    if bill["every"] != "year":
        return "Monthly bill"
    amount = Decimal(bill["amount"])
    whole = f"${amount:,.2f}" if bill["currency"] == "usd" else f"{amount:,.2f} Ks"
    return f"Yearly bill: 1/12 of {whole}"


def _blank(value: Optional[int]) -> Any:
    return "" if value is None else value


def bookkeeping_csv(month: date, current: date, made_at: datetime, payments: List[Dict[str, Any]],
                    bills: Sequence[Mapping[str, Any]], ai_by_provider: Mapping[str, Decimal],
                    rates: Sequence[Mapping[str, Any]]) -> bytes:
    """The ledger of `month` (`current` is this Yangon month: a bill with no end runs to it, and this month's file says
    "so far" and when it was made). payments: sql.money.payments_between's rows (no person fields); ai_by_provider:
    sql.money.ai_cost_by_provider's dollars. Lines: About (the month, the rate used or that there is none), Money in
    (one per payment), Bill (one per bill counted in the month), AI cost (one per provider), Total (Money in, Costs,
    Profit). With no rate, dollar lines have empty rate and kyat cells and Costs and Profit are empty."""
    cell = users_csv.safe_cell
    rate_row = rate_row_for_month(rates, month)
    rate = None if rate_row is None else Decimal(rate_row["mmk_per_usd"])
    rate_cell = "" if rate is None else _plain(rate)

    def usd_to_kyat(shown: Decimal) -> Any:
        """The kyat of a dollar line: its shown (cents) amount x the rate, so Amount x Rate = Amount in Ks."""
        return "" if rate is None else kyat(shown * rate)

    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")

    def line(section: str, day: str = "", item: str = "", plan: str = "", months: Any = "", listed: Any = "",
             amount: Any = "", currency: str = "", rate_used: str = "", in_kyat: Any = "", note: str = "") -> None:
        """Text cells through safe_cell; numbers (never text a spreadsheet could run) as they are."""
        writer.writerow([cell(section), cell(day), cell(item), cell(plan), months, listed, amount, cell(currency),
                         rate_used, in_kyat, cell(note)])

    writer.writerow(COLUMNS)
    title = f"Month: {_month_name(month)}"
    if month == current:
        title += f", so far, made {users_csv.yangon_time(made_at)} Yangon time"
    line("About", item=title)
    if rate_row is None:
        line("About", item=NO_RATE)
    else:
        line("About", item=f"{Decimal(rate).normalize():,f} Ks per $1, set for {_month_name(rate_row['from_month'])}",
             rate_used=rate_cell)

    money_in = estimated = 0
    for p in payments:
        amount = int(p["amount_mmk"])
        money_in += amount
        if p["source"] == "estimated":
            estimated += amount
        line("Money in", day=_yangon_day(p["paid_at"]), item="Payment " + str(p["id"])[:8],
             plan=str(p["plan"]).capitalize(), months=p["months"], listed=_blank(p["list_price_mmk"]), amount=amount,
             currency="MMK", in_kyat=amount, note=_source_note(p))

    for b in bills:
        share = bill_share(b, month, current)
        if share == ZERO:
            continue
        usd, shown = b["currency"] == "usd", _cents(share)
        line("Bill", item=b["name"], amount=shown, currency="USD" if usd else "MMK",
             rate_used=rate_cell if usd else "", in_kyat=usd_to_kyat(shown) if usd else kyat(shown), note=_bill_note(b))

    ai_total = ZERO
    for provider, usd in ai_by_provider.items():
        usd = Decimal(usd or 0)
        ai_total += usd
        shown = _cents(usd)
        line("AI cost", item=PROVIDER_LABELS.get(provider, provider), amount=shown, currency="USD",
             rate_used=rate_cell, in_kyat=usd_to_kyat(shown), note=AI_NOTE)

    fig = month_figures(month, current, {month: {"money_in": money_in, "estimated": estimated}}, {month: ai_total},
                        bills, rates)
    period = to_period([fig])
    line("Total", item="Money in", in_kyat=period["money_in_mmk"],
         note=f"Includes {estimated:,} Ks estimated" if estimated else "")
    line("Total", item="Costs", in_kyat=_blank(period["costs_mmk"]), note=COSTS_NOTE if rate is not None else NO_RATE)
    line("Total", item="Profit", in_kyat=_blank(period["profit_mmk"]), note="" if rate is not None else NO_RATE)
    return out.getvalue().encode("utf-8-sig")
