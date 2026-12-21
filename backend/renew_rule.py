"""Renew as before (pure, no database): Yangon calendar months, and what "as before" offers a person.

Spec: docs/superpowers/specs/2026-12-21-admin-step2-round-e-design.md section 3 (R6, R7) and plan rulings 8-11.
"As before" is the person's latest payment over 0 Ks with 1 to 36 months (sql.money.latest_paid_payments): its plan
and its months. It is offered when the person now has that plan as a paid plan (not a trial) with an end date (the new
end counts from that end), or is on Free or a trial (from now). Not for another paid plan, nor for the same plan with
no end date (lifetime: there is no end to add to, and an end must not be put on it).
"""
import calendar
from datetime import UTC, datetime
from typing import Any, Dict, Mapping, Optional
from zoneinfo import ZoneInfo

import money_pricing
from plans.access import effective_plan, is_trial
from tz_utils import as_utc

MAX_MONTHS = 36
_YANGON = ZoneInfo("Asia/Yangon")


def add_months_yangon(when: datetime, months: int) -> datetime:
    """`when` plus calendar months on the Yangon calendar, at the same Yangon time of day, the day clamped to the
    length of the month it lands in (31 Jan + 1 month = 28 Feb). Returns UTC."""
    local = when.astimezone(_YANGON)
    index = local.year * 12 + (local.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    return local.replace(year=year, month=month, day=day).astimezone(UTC)


def offer(user: Mapping[str, Any], last: Optional[Mapping[str, Any]], now: datetime,
          prices: money_pricing.Prices) -> Optional[Dict[str, Any]]:
    """What "Renew as before" would do for `user` (its subscription_type, subscription_expires_at and trial_ends_at),
    given `last`, their latest payment that counts ({plan, months, amount_mmk, paid_at}; None when there is none):
    {plan, months, current_end (the base end; None when the base is now), new_end, list_price_mmk (today's listed price
    for those months: what an empty amount box records), last_amount_mmk, last_paid_at}, or None when not offered."""
    if last is None or not (last.get("amount_mmk") or 0) > 0 or not 1 <= (last.get("months") or 0) <= MAX_MONTHS:
        return None
    plan, months = last["plan"], last["months"]
    have = effective_plan(user, now)
    current_end = None
    if have == "free" or is_trial(user, now):
        base = now
    elif have == plan:
        current_end = as_utc(user.get("subscription_expires_at"))
        if current_end is None:  # lifetime (ruling 9)
            return None
        base = current_end
    else:  # another paid plan
        return None
    return {"plan": plan, "months": months, "current_end": current_end, "new_end": add_months_yangon(base, months),
            "list_price_mmk": money_pricing.list_price_mmk(plan, months, prices),
            "last_amount_mmk": last["amount_mmk"], "last_paid_at": as_utc(last["paid_at"])}


def offer_json(o: Optional[Dict[str, Any]], kyat: bool = True) -> Optional[Dict[str, Any]]:
    """An offer for an API answer: datetimes as ISO strings; with `kyat` False the two amounts are null."""
    if o is None:
        return None
    out = {**o, **{k: o[k].isoformat() if o[k] is not None else None
                   for k in ("current_end", "new_end", "last_paid_at")}}
    if not kyat:
        out["list_price_mmk"] = out["last_amount_mmk"] = None
    return out
