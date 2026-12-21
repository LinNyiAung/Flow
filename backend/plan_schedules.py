"""Scheduled plan changes (spec section 7, R20-R27): the pure rules.

A schedule holds per-plan fields only (limits, AI cost caps, prices, family limits; R27) as items [{key, value}] in the
change history's keys (settings_history). Its start is a Yangon date and time at least a minute and at most 366 days
ahead; its optional end is a last day: it runs through that Yangon day and ends at 00:00 Yangon the next day (R21).
Two schedules that are on may not change one field in overlapping windows (R23). At the end only the fields still
holding the scheduled value go back to the values in force just before the start; a field changed by hand keeps the
hand value (R22). No database access.
"""
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from plans.catalog import FEATURES, PLANS

YANGON = ZoneInfo("Asia/Yangon")
MIN_LEAD = timedelta(minutes=1)
MAX_AHEAD = timedelta(days=366)
PLAN_VALUE_KEYS = ("cost_cap_usd", "price_monthly_mmk", "price_yearly_mmk", "family_max_members",
                   "family_max_placeholders")
# The suffixes of the price keys ("<plan>.price_monthly_mmk"): a schedule with one needs a super admin (R25).
PRICE_KEYS = (".price_monthly_mmk", ".price_yearly_mmk")

_PLAN_NAMES = {"free": "Free", "plus": "Plus", "pro": "Pro"}
_FIELD_NAMES = {"cost_cap_usd": "AI cost cap", "price_monthly_mmk": "monthly", "price_yearly_mmk": "yearly",
                "family_max_members": "family members limit", "family_max_placeholders": "family placeholders limit"}


def schedulable(key: str) -> bool:
    """Whether a Plans key can be scheduled: a plan's limit, cost cap, price or family limit -- not the upgrade contact
    or the owner's contact details (R27)."""
    parts = key.split(".")
    if not parts or parts[0] not in PLANS:
        return False
    if len(parts) == 3:
        return parts[1] == "limits" and parts[2] in FEATURES
    return len(parts) == 2 and parts[1] in PLAN_VALUE_KEYS


SCHEDULABLE = schedulable


def window(starts_at: datetime, last_day: Optional[date], now: datetime) -> Tuple[datetime, Optional[datetime]]:
    """(starts_at, ends_at) of a schedule; ends_at is 00:00 Yangon the day after `last_day` (None: no end). ValueError
    when the start has no offset, is less than a minute ahead or more than 366 days ahead, or the last day is before the
    start's Yangon day or more than 366 days after it."""
    if starts_at.tzinfo is None or starts_at.utcoffset() is None:
        raise ValueError("The start needs its time zone (Yangon time is +06:30)")
    if starts_at < now + MIN_LEAD:
        raise ValueError("The start must be at least a minute from now")
    if starts_at > now + MAX_AHEAD:
        raise ValueError("The start can be at most 366 days from now")
    if last_day is None:
        return starts_at, None
    first_day = starts_at.astimezone(YANGON).date()
    if last_day < first_day:
        raise ValueError("The last day can't be before the day it starts")
    if (last_day - first_day).days > MAX_AHEAD.days:  # checked before the date arithmetic (no overflow near date.max)
        raise ValueError("The last day can be at most 366 days after the start")
    return starts_at, datetime.combine(last_day + timedelta(days=1), time(0, 0), tzinfo=YANGON)


def last_day_of(ends_at: Optional[datetime]) -> Optional[date]:
    """The last day a schedule runs (the Yangon day before its end), or None when it has no end."""
    return (ends_at.astimezone(YANGON) - timedelta(days=1)).date() if ends_at is not None else None


def items_from(stored_flat: Mapping[str, Any], after_flat: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """[{key, value}] (by key) of the fields whose value in the edited form differs from the stored one.
    ValueError("not_schedulable") when one of them can't be scheduled (a contact text), ValueError("no_changes") when
    none differs."""
    keys = sorted(k for k in set(stored_flat) | set(after_flat) if stored_flat.get(k) != after_flat.get(k))
    if any(not schedulable(k) for k in keys):
        raise ValueError("not_schedulable")
    if not keys:
        raise ValueError("no_changes")
    return [{"key": k, "value": after_flat.get(k)} for k in keys]


def has_price(items: Iterable[Mapping]) -> bool:
    """Whether any item is a plan price."""
    return any(it["key"].endswith(PRICE_KEYS) for it in items or ())


def overlaps(a_items: Sequence[Mapping], a_start: datetime, a_end: Optional[datetime],
             b_items: Sequence[Mapping], b_start: datetime, b_end: Optional[datetime]) -> bool:
    """Whether two schedules change a common field in windows that overlap ([start, end); no end = open)."""
    if not {it["key"] for it in a_items} & {it["key"] for it in b_items}:
        return False
    return (b_end is None or a_start < b_end) and (a_end is None or b_start < a_end)


def end_plan(items: Sequence[Mapping], before: Mapping[str, Any],
             current_flat: Mapping[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """At a schedule's end -> ({key: the value before the start} for every field still at its scheduled value, [the
    keys changed by hand during the window, which keep their value])."""
    put_back: Dict[str, Any] = {}
    kept: List[str] = []
    for it in items:
        if current_flat.get(it["key"]) == it["value"]:
            put_back[it["key"]] = before.get(it["key"])
        else:
            kept.append(it["key"])
    return put_back, kept


# ---- readable text (the Activity log and the end's change row) ----

def field_label(key: str) -> str:
    """"Pro monthly", "Plus AI cost cap", "Pro chat"."""
    parts = key.split(".")
    plan = _PLAN_NAMES.get(parts[0], parts[0])
    if len(parts) == 3:
        return f"{plan} {parts[2].replace('_', ' ')}"
    return f"{plan} {_FIELD_NAMES.get(parts[-1], parts[-1])}"


def value_text(key: str, value: Any) -> str:
    """A value as people read it: "8,000 Ks", "no price", "500 a month", "locked", "5 USD", "4"."""
    if key.endswith(PRICE_KEYS):
        return f"{value:,} Ks" if isinstance(value, int) else "no price"
    if key.endswith(".cost_cap_usd"):
        return f"{value:g} USD" if isinstance(value, (int, float)) else str(value)
    if isinstance(value, Mapping):
        if value.get("mode") == "counted":
            return f"{value.get('quota')} a {value.get('period')}"
        return str(value.get("mode"))
    return str(value)


def items_text(items: Sequence[Mapping]) -> str:
    """"Pro monthly 7,500 Ks; Pro yearly 80,000 Ks"."""
    return "; ".join(f"{field_label(it['key'])} {value_text(it['key'], it['value'])}" for it in items)


def kept_text(kept: Sequence[str], current_flat: Mapping[str, Any]) -> str:
    """"Pro monthly was changed by hand during the offer, so it was left at 8,000 Ks" for each kept field ("" for
    none)."""
    return ". ".join(f"{field_label(k)} was changed by hand during the offer, so it was left at "
                     f"{value_text(k, current_flat.get(k))}" for k in kept)
