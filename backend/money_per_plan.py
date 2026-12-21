"""Profit per plan for one Yangon month (spec section 4, ruling R11): who is on each plan, the money in, the AI cost (in
dollars and in kyat at the month's own rate), a share of the bills and the profit, per plan.

Plain functions with no database; money_routes.py feeds them rows from sql/money.py. The month's exact figures come
from money_periods.month_figures and the totals from money_periods.to_period, so totals.money_in_mmk, ai_cost_usd and
profit_mmk equal the Money summary's figures for the same month. Each row's kyat are rounded once on their own, so the
rows may differ from the totals by a kyat or two.
"""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Mapping, Optional, Sequence

from money_periods import ZERO, dollars, kyat, month_figures, month_label, rate_row_for_month, to_period

ROWS = ("free", "trial", "plus", "pro")
_PER_PERSON_USD = Decimal("0.0001")


def _usd_per_person(usd: Decimal, people: int) -> Optional[float]:
    if not people:
        return None
    return float((usd / people).quantize(_PER_PERSON_USD, rounding=ROUND_HALF_UP))


def _kyat_or_none(value: Optional[Decimal]) -> Optional[int]:
    return None if value is None else kyat(value)


def per_plan(month: date, current: date, at: datetime, people: Mapping[str, int], money_in: Mapping[str, int],
             ai_usd: Mapping[str, Decimal], bills: Sequence[Mapping[str, Any]],
             rates: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The per-plan answer for `month` (people counted at `at`). ai_usd holds free, trial, plus, pro and unlinked.

    Bills in kyat (usd bills at the month's rate plus kyat bills) are shared out by people: each row gets them x its
    people / all people (nobody at all: no row gets a share). Without any rate every kyat cost and profit is None."""
    ai = {k: Decimal(ai_usd.get(k) or 0) for k in (*ROWS, "unlinked")}
    money_total = sum(int(v) for v in money_in.values())
    ai_total = sum(ai.values(), ZERO)
    fig = month_figures(month, current, {month: {"money_in": money_total}}, {month: ai_total}, bills, rates)
    period = to_period([fig])
    rate_row = rate_row_for_month(rates, month)
    rate = None if rate_row is None else Decimal(rate_row["mmk_per_usd"])
    bills_k = None if rate is None else fig["bills_usd"] * rate + fig["bills_mmk"]
    everyone = sum(int(people.get(k, 0)) for k in ROWS)

    rows = []
    for plan in ROWS:
        n, m_in, usd = int(people.get(plan, 0)), int(money_in.get(plan, 0)), ai[plan]
        ai_k = share = cost = None
        if rate is not None:
            ai_k = usd * rate
            share = bills_k * n / everyone if everyone else ZERO
            cost = ai_k + share
        rows.append({
            "plan": plan, "people": n, "money_in_mmk": m_in,
            "ai_cost_usd": dollars(usd), "ai_cost_mmk": _kyat_or_none(ai_k), "bills_mmk": _kyat_or_none(share),
            "profit_mmk": None if cost is None else m_in - kyat(cost),
            "ai_cost_per_person_usd": _usd_per_person(usd, n),
            "profit_per_person_mmk": None if cost is None or not n else kyat((Decimal(m_in) - cost) / n),
        })

    return {
        "month": month_label(month),
        "so_far": month == current,
        "at": at,
        "rate": None if rate_row is None else {"mmk_per_usd": float(rate_row["mmk_per_usd"]),
                                               "from_month": month_label(rate_row["from_month"])},
        "rows": rows,
        "unlinked": {"ai_cost_usd": dollars(ai["unlinked"]),
                     "ai_cost_mmk": None if rate is None else kyat(ai["unlinked"] * rate)},
        "totals": {
            "people": everyone,
            "money_in_mmk": period["money_in_mmk"],
            "ai_cost_usd": period["ai_cost_usd"],
            "ai_cost_mmk": None if rate is None else kyat(ai_total * rate),
            "bills_mmk": _kyat_or_none(bills_k),
            "profit_mmk": period["profit_mmk"],
        },
    }
