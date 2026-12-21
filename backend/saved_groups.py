"""Saved groups: the rules that say who is in a group (spec section 4, R9 and R11). A group is 1 to MAX_RULES rules,
all of which must match; it is worked out each time it is used and never stored as a list of people.

A rule is {"field", "op", "value"} (value null for `family` and `last_active never`). validate() checks and normalises
a rule list (ValueError with one readable message naming the rule); conditions() turns it into SQL conditions on
`users` (held accounts are left out by every query that reads them, sql.users.not_deleted); rule_text() writes it as a
sentence for the Activity log ("Plan is Plus · ends within 7 days").

Day windows are Yangon days, as on Renewals (plan-time ruling 16): `plan_ends within_days n` is an end after now and
before growth.ending_until(now, n); `joined` / `last_active` `within_days n` is at or after growth.lapsed_since(now, n),
`more_than_days n` before it. `last_active` is the Users list's own (sql.users.last_active_expr, ruling 18).
`hit_limit` compares this Yangon week's / month's usage counter with the person's plan's counted limits in plans.store
at evaluation time (a trial counts as Plus; ruling 17). A counter row is needed: a counted feature with a quota of 0
matches only people who have a counter row for it this period (no row is read as "never tried", not as "at the
limit")."""
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, false, not_, or_, select
from sqlalchemy.sql import ColumnElement

import currency_list
import growth
from plans import periods, store
from plans.catalog import FEATURES, PERIODS, PLANS
from sql import users as users_db
from sql.tables import family_members, usage_counters, user_tags, users

MAX_RULES = 10
MAX_GROUPS = 50
NAME_MAX = 60
_YANGON = ZoneInfo("Asia/Yangon")

PLAN_VALUES = ("free", "trial", "plus", "pro", "paid")
LANGUAGES = ("en", "my")

# field -> op -> what its value is: ("int", low, high) a whole number in that range; ("choice", options);
# ("currency",) an existing currency code; ("tag",) a tag id; ("feature",) "any" or a quota feature; ("none",) no value.
FIELDS: Dict[str, Dict[str, tuple]] = {
    "plan": {"is": ("choice", PLAN_VALUES), "is_not": ("choice", PLAN_VALUES)},
    "plan_ends": {"within_days": ("int", 1, 90)},
    "joined": {"within_days": ("int", 1, 3650), "more_than_days": ("int", 1, 3650)},
    "last_active": {"within_days": ("int", 1, 3650), "more_than_days": ("int", 1, 3650), "never": ("none",)},
    "language": {"is": ("choice", LANGUAGES)},
    "currency": {"is": ("currency",)},
    "tag": {"has": ("tag",), "has_not": ("tag",)},
    "family": {"in_one": ("none",), "in_none": ("none",)},
    "hit_limit": {"this_period": ("feature",)},
    "entries": {"at_least": ("int", 0, 1_000_000), "fewer_than": ("int", 0, 1_000_000)},
}
_TAG_ID_MAX = 64


# ---------------------------------------------------------------------------------------------------------- validate
def _num(n: int) -> str:
    """3650, 1,000,000: thousands commas from five digits up."""
    return f"{n:,}" if n >= 10_000 else str(n)


def _value(n: int, field: str, op: str, kind: tuple, value: Any) -> Any:
    """The normalised value of rule `n`, or ValueError."""
    what = kind[0]
    if what == "none":
        return None
    if what == "int":
        low, high = kind[1], kind[2]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"Rule {n}: {field} {op} must be a whole number from {_num(low)} to {_num(high)}")
        return value
    text = value.strip().lower() if isinstance(value, str) else None
    if what == "choice":
        if text not in kind[1]:
            raise ValueError(f"Rule {n}: {field} {op} must be one of {', '.join(kind[1])}")
        return text
    if what == "currency":
        if text not in currency_list.codes():
            raise ValueError(f"Rule {n}: currency {op} needs a currency code that exists here")
        return text
    if what == "feature":
        if text != "any" and text not in FEATURES:
            raise ValueError(f"Rule {n}: hit_limit {op} must be any or one of {', '.join(FEATURES)}")
        return text
    # tag: an id, kept as given (a tag deleted later matches nobody with has, everybody with has_not)
    tag = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(tag) <= _TAG_ID_MAX:
        raise ValueError(f"Rule {n}: tag {op} needs a tag")
    return tag


def validate(rules: Any) -> List[Dict[str, Any]]:
    """The rules checked and normalised to [{"field", "op", "value"}]; ValueError with one readable message (naming the
    rule by its number from 1) when something is wrong."""
    if not isinstance(rules, list) or not 1 <= len(rules) <= MAX_RULES:
        raise ValueError(f"A group needs 1 to {MAX_RULES} rules")
    out = []
    for n, rule in enumerate(rules, start=1):
        if not isinstance(rule, Mapping):
            raise ValueError(f"Rule {n}: a rule is a field, a test and a value")
        field, op = rule.get("field"), rule.get("op")
        ops = FIELDS.get(field) if isinstance(field, str) else None
        if ops is None:
            raise ValueError(f"Rule {n}: there is no field {field!r}; use one of {', '.join(FIELDS)}")
        if not isinstance(op, str) or op not in ops:
            raise ValueError(f"Rule {n}: {field} can't use {op!r}; use {' or '.join(ops)}")
        out.append({"field": field, "op": op, "value": _value(n, field, op, ops[op], rule.get("value"))})
    return out


# -------------------------------------------------------------------------------------------------------- conditions
def _plan_is(value: str, now: datetime) -> ColumnElement:
    """Plan now; plus / pro / paid leave trials out (R11), unlike Broadcast's plan buttons."""
    if value == "free":
        return users_db.effectively_free(now)
    if value == "trial":
        return users_db.on_trial(now)
    paid = users_db.active_paid(now) if value == "paid" else users_db.active_plan(value, now)
    return and_(paid, not_(users_db.on_trial(now)))


def _hit_limit(value: str, now: datetime) -> ColumnElement:
    """Used up a counted allowance of their plan (plans.store at `now`; a trial is Plus) in this Yangon week / month:
    the counter of that period is at or over the plan's quota. `value` "any" or one feature."""
    uc = usage_counters
    starts = {p: periods.period_start(p, now, _YANGON) for p in PERIODS}
    per_plan = []
    for plan in PLANS:
        hits = [exists(select(uc.c.user_id).where(uc.c.user_id == users.c.id, uc.c.feature == feature,
                                                   uc.c.period == lim.period, uc.c.period_start == starts[lim.period],
                                                   uc.c.used >= lim.quota).correlate(users))
                for feature, lim in store.limits(plan).items()
                if lim.mode == "counted" and value in ("any", feature)]
        if hits:
            on_plan = users_db.effectively_free(now) if plan == "free" else users_db.active_plan(plan, now)
            per_plan.append(and_(on_plan, or_(*hits)))
    return or_(*per_plan) if per_plan else false()


def _condition(rule: Mapping[str, Any], now: datetime) -> ColumnElement:
    field, op, value = rule["field"], rule["op"], rule["value"]
    if field == "plan":
        cond = _plan_is(value, now)
        return cond if op == "is" else not_(cond)
    if field == "plan_ends":
        return users_db.paid_ending(now, growth.ending_until(now, value))
    if field in ("joined", "last_active"):
        if op == "never":
            return users_db.last_active_expr().is_(None)
        column = users.c.created_at if field == "joined" else users_db.last_active_expr()
        since = growth.lapsed_since(now, value)
        return column >= since if op == "within_days" else column < since
    if field == "language":
        return users.c.language == value
    if field == "currency":
        return users.c.default_currency == value
    if field == "tag":
        has = exists(select(user_tags.c.user_id).where(user_tags.c.user_id == users.c.id, user_tags.c.tag_id == value)
                     .correlate(users))
        return has if op == "has" else not_(has)
    if field == "family":
        fm = family_members
        member = exists(select(fm.c.id).where(fm.c.user_id == users.c.id, fm.c.status == "active",
                                              fm.c.kind == "account").correlate(users))
        return member if op == "in_one" else not_(member)
    if field == "hit_limit":
        return _hit_limit(value, now)
    if field == "entries":
        count = users_db.entry_count_expr()
        return count >= value if op == "at_least" else count < value
    raise ValueError(f"Unknown rule field {field!r}")


def conditions(rules: List[Mapping[str, Any]], now: datetime) -> List[ColumnElement]:
    """SQL conditions on `users` for validated rules, all of which must match (pass them all to one WHERE)."""
    return [_condition(rule, now) for rule in rules]


# --------------------------------------------------------------------------------------------------------- rule text
_PLAN_LABELS = {"free": "Free", "trial": "Trial", "plus": "Plus", "pro": "Pro", "paid": "Paid"}
_LANGUAGE_LABELS = {"en": "English", "my": "Myanmar"}


def _days(n: int) -> str:
    return "1 day" if n == 1 else f"{n:,} days"


def _phrase(rule: Mapping[str, Any], tag_names: Mapping[str, str]) -> str:
    field, op, value = rule["field"], rule["op"], rule.get("value")
    if field == "plan":
        return f"plan is {'not ' if op == 'is_not' else ''}{_PLAN_LABELS.get(value, value)}"
    if field == "plan_ends":
        return f"ends within {_days(value)}"
    if field in ("joined", "last_active"):
        name = "joined" if field == "joined" else "last active"
        if op == "never":
            return "never active"
        return f"{name} within {_days(value)}" if op == "within_days" else f"{name} more than {_days(value)} ago"
    if field == "language":
        return f"language is {_LANGUAGE_LABELS.get(value, value)}"
    if field == "currency":
        return f"currency is {currency_list.display_code(value)}"
    if field == "tag":
        name = tag_names.get(value) or "(deleted tag)"
        return f"tag is {'not ' if op == 'has_not' else ''}{name}"
    if field == "family":
        return "in a family" if op == "in_one" else "not in a family"
    if field == "hit_limit":
        return "hit any limit this period" if value == "any" else f"hit {value.replace('_', ' ')} limit this period"
    if field == "entries":
        return f"has {value:,}+ entries" if op == "at_least" else f"has fewer than {value:,} entries"
    return f"{field} {op} {value}"


def rule_text(rules: List[Mapping[str, Any]], tag_names: Optional[Mapping[str, str]] = None) -> str:
    """The rules as one readable line, joined by " · ", the first letter capitalised: "Plan is Plus · ends within 7
    days". `tag_names`: {tag id: name}; a tag not in it is "(deleted tag)"."""
    text = " \u00b7 ".join(_phrase(r, tag_names or {}) for r in rules)
    return text[:1].upper() + text[1:]
