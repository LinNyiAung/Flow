"""The plan limits the app enforces: per plan and feature (locked / included / counted), a monthly AI cost cap per
plan, each paid plan's price in kyat (monthly, and an optional yearly price), each plan's family limits (members and
placeholders; read here, edited by the admin Plans page), and the upgrade contact texts and the
owner's own contact details (email, Viber number, Telegram number or username, Facebook page link and Messenger link).
The owner edits them in the admin panel; they live in the database
(sql.plans) and are served from an in-memory cache that is loaded at startup and refreshed every minute, so
a change is visible in this process at once and in the others within a minute.

Until a load succeeds (e.g. the database was down at boot) the catalogue defaults apply (and no plan has a price).
"""
import asyncio
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from sql import plans as plans_db

from .contact import (normalize_email, normalize_facebook_url, normalize_messenger_url, normalize_telegram,
                      normalize_viber)
from .catalog import DEFAULT_COST_CAPS, DEFAULT_FAMILY_LIMITS, DEFAULT_LIMITS, FEATURES, MODES, PERIODS, PLANS, Limit

logger = logging.getLogger(__name__)

MAX_CONTACT_LENGTH = 500
MAX_QUOTA = 2_147_483_647   # plan_limits.quota is a 32-bit integer
MAX_COST_CAP = 999_999.0    # plan_settings.cost_cap_usd is NUMERIC(12, 6)
MAX_PRICE_MMK = 1_000_000_000  # plan_settings.price_*_mmk are 32-bit integers; far above any real price
PRICE_KEYS = ("monthly_mmk", "yearly_mmk")
# The owner's contact fields, in the order they are shown: (key, normaliser, label for an error message). Each
# normaliser returns the stored form or None for an empty value, and raises a readable ValueError.
OWNER_FIELDS = (
    ("email", normalize_email, "email"),
    ("viber", normalize_viber, "Viber number"),
    ("telegram", normalize_telegram, "Telegram"),
    ("facebook", normalize_facebook_url, "Facebook page link"),
    ("messenger", normalize_messenger_url, "Messenger link"),
)
OWNER_KEYS = tuple(key for key, _, _ in OWNER_FIELDS)

_limits: Dict[str, Dict[str, Limit]] = {p: dict(f) for p, f in DEFAULT_LIMITS.items()}
_caps: Dict[str, float] = dict(DEFAULT_COST_CAPS)
_prices: Dict[str, Dict[str, Optional[int]]] = {p: {k: None for k in PRICE_KEYS} for p in PLANS}
_contact: Dict[str, str] = {"en": "", "my": ""}
_owner: Dict[str, str] = {key: "" for key in OWNER_KEYS}
_family: Dict[str, Tuple[int, int]] = dict(DEFAULT_FAMILY_LIMITS)
MAX_FAMILY_LIMIT = 50  # plan_settings.family_max_* are CHECKed BETWEEN 0 AND 50
FAMILY_KEYS = ("max_members", "max_placeholders")


# ---- reading (the cache) ----

def limits(plan: str) -> Dict[str, Limit]:
    """Every feature's limit on the plan (a copy)."""
    return dict(_limits[plan])


def cost_cap(plan: str) -> float:
    """The plan's monthly AI spend cap in USD."""
    return _caps[plan]


def prices(plan: str) -> Dict[str, Optional[int]]:
    """{"monthly_mmk": int | None, "yearly_mmk": int | None}: the plan's price in kyat (None: not set; Free has none)."""
    return dict(_prices[plan])


def family_limits(plan: str) -> Tuple[int, int]:
    """(max account members including the owner, max placeholders) a family owned by someone on the plan may have;
    (0, 0): the plan can't create a family."""
    return _family[plan]


def upgrade_contact() -> Dict[str, str]:
    """{"en": ..., "my": ...}: how to reach the owner to upgrade (empty string when not set)."""
    return dict(_contact)


def owner_contact() -> Dict[str, str]:
    """{"email", "viber", "telegram", "facebook", "messenger"}: the owner's own contact details in their stored form
    (Viber: `+` and digits; Telegram: `+` and digits or `@name`; Facebook and Messenger: an `https://` link); empty
    string when not set."""
    return dict(_owner)


# ---- validation ----

def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _limit(where: str, value: Any, errors: List[str]) -> Limit | None:
    """A Limit from a Limit or a {mode, quota, period} mapping; problems are appended to `errors`."""
    if isinstance(value, Limit):
        mode, quota, period = value.mode, value.quota, value.period
    elif isinstance(value, Mapping):
        mode, quota, period = value.get("mode"), value.get("quota"), value.get("period")
    else:
        errors.append(f"{where}: expected a limit with a mode")
        return None
    if mode not in MODES:
        errors.append(f"{where}: unknown mode {mode!r} (use {', '.join(MODES)})")
        return None
    if mode != "counted":
        if quota is not None or period is not None:
            errors.append(f"{where}: a {mode} limit must not have a quota or a period")
            return None
        return Limit(mode)
    ok = True
    if quota is None:
        errors.append(f"{where}: a counted limit needs a quota (0 or more)")
        ok = False
    elif not _is_int(quota) or quota < 0 or quota > MAX_QUOTA:
        errors.append(f"{where}: the quota must be a whole number from 0 to {MAX_QUOTA}")
        ok = False
    if period is None:
        errors.append(f"{where}: a counted limit needs a period ({' or '.join(PERIODS)})")
        ok = False
    elif period not in PERIODS:
        errors.append(f"{where}: unknown period {period!r} (use {' or '.join(PERIODS)})")
        ok = False
    return Limit("counted", quota, period) if ok else None


def _owner_contact(value: Any, errors: List[str]) -> Dict[str, str]:
    """The keys of {"email", "viber", "telegram", "facebook", "messenger"} that the mapping has, normalised ("" when
    empty); a key it leaves out is left out (save keeps its stored value). Problems are appended to `errors`."""
    if not isinstance(value, Mapping):
        errors.append("owner contact must be an object with email, viber, telegram, facebook and messenger")
        return {}
    for key in value:
        if key not in OWNER_KEYS:
            errors.append(f"Unknown owner contact field '{key}'")
    out: Dict[str, str] = {}
    for key, normalise, label in OWNER_FIELDS:
        if key not in value:
            continue
        raw = value[key]
        if raw is not None and not isinstance(raw, str):
            errors.append(f"owner contact {label} must be text")
            continue
        try:
            out[key] = normalise(raw) or ""
        except ValueError as e:
            errors.append(f"owner contact {label}: {e}")
    return out


def _price_problems(plan: str, monthly: Any, yearly: Any) -> List[str]:
    """What is wrong with one plan's {monthly, yearly} price in kyat (None: not set); [] when it is fine."""
    errors: List[str] = []
    for label, value in (("monthly", monthly), ("yearly", yearly)):
        if value is not None and (not _is_int(value) or value < 1 or value > MAX_PRICE_MMK):
            errors.append(f"{plan}: the {label} price must be a whole number of kyat from 1 to {MAX_PRICE_MMK:,}")
    if plan == "free" and (monthly is not None or yearly is not None):
        errors.append("free: Free has no price")
    elif yearly is not None and monthly is None:
        errors.append(f"{plan}: a yearly price needs a monthly price")
    return errors


def _prices_of(value: Any, errors: List[str]) -> Dict[str, Dict[str, Optional[int]]]:
    """{plan: {"monthly_mmk", "yearly_mmk"}} for every plan from a mapping plan -> {monthly_mmk, yearly_mmk};
    problems are appended to `errors`."""
    if not isinstance(value, Mapping):
        errors.append("prices must be an object keyed by plan")
        return {}
    for plan in value:
        if plan not in PLANS:
            errors.append(f"Unknown plan '{plan}' in the prices")
    out: Dict[str, Dict[str, Optional[int]]] = {}
    for plan in PLANS:
        price = value.get(plan)
        if not isinstance(price, Mapping):
            errors.append(f"{plan}: price is missing")
            continue
        for key in price:
            if key not in PRICE_KEYS:
                errors.append(f"{plan}: unknown price field '{key}'")
        monthly, yearly = price.get("monthly_mmk"), price.get("yearly_mmk")
        problems = _price_problems(plan, monthly, yearly)
        errors.extend(problems)
        if not problems:
            out[plan] = {"monthly_mmk": monthly, "yearly_mmk": yearly}
    return out


def _family_of(value: Any, errors: List[str]) -> Dict[str, Tuple[int, int]]:
    """{plan: (max_members, max_placeholders)} for every plan from a mapping plan -> {max_members, max_placeholders}
    (each a whole number from 0 to MAX_FAMILY_LIMIT; Free's numbers are only stored, they never let Free create a
    family); problems are appended to `errors`."""
    if not isinstance(value, Mapping):
        errors.append("family limits must be an object keyed by plan")
        return {}
    for plan in value:
        if plan not in PLANS:
            errors.append(f"Unknown plan '{plan}' in the family limits")
    out: Dict[str, Tuple[int, int]] = {}
    for plan in PLANS:
        row = value.get(plan)
        if not isinstance(row, Mapping):
            errors.append(f"{plan}: family limits are missing")
            continue
        for key in row:
            if key not in FAMILY_KEYS:
                errors.append(f"{plan}: unknown family limit '{key}'")
        ok = True
        for label, key in (("members", "max_members"), ("placeholders", "max_placeholders")):
            if _family_limit(row.get(key)) is None:
                errors.append(f"{plan}: the family {label} limit must be a whole number from 0 to {MAX_FAMILY_LIMIT}")
                ok = False
        if ok:
            out[plan] = (row["max_members"], row["max_placeholders"])
    return out


def _validate(plan_rows: Any, caps: Any, contact: Any, owner: Any = None, prices: Any = None, family: Any = None):
    """-> (normalised limits {plan: {feature: Limit}}, caps {plan: float}, contact {"en", "my"}, owner contact
    {"email", "viber", "telegram", "facebook", "messenger"} or None when `owner` is None, prices
    {plan: {"monthly_mmk", "yearly_mmk"}} or None when `prices` is None, family limits {plan: (members,
    placeholders)} or None when `family` is None); ValueError if invalid."""
    errors: List[str] = []
    rows: Dict[str, Dict[str, Limit]] = {}
    if not isinstance(plan_rows, Mapping):
        raise ValueError("plans must be an object keyed by plan")
    for plan in plan_rows:
        if plan not in PLANS:
            errors.append(f"Unknown plan '{plan}'")
    for plan in PLANS:
        feats = plan_rows.get(plan)
        if not isinstance(feats, Mapping):
            errors.append(f"Plan '{plan}' is missing its limits")
            continue
        for feature in feats:
            if feature not in FEATURES:
                errors.append(f"{plan}: unknown feature '{feature}'")
        rows[plan] = {}
        for feature in FEATURES:
            if feature not in feats:
                errors.append(f"{plan}.{feature}: missing (every plan needs every feature)")
                continue
            lim = _limit(f"{plan}.{feature}", feats[feature], errors)
            if lim is not None:
                rows[plan][feature] = lim
        trans = rows[plan].get("insight_translation")
        if plan == "free" and trans is not None and trans.mode != "locked":
            errors.append("free.insight_translation: Free never gets translated insights, so it must stay locked")
        chat, adv = rows[plan].get("chat"), rows[plan].get("chat_advanced")
        if chat is not None and adv is not None and chat.mode == "locked" and adv.mode != "locked":
            errors.append(f"{plan}.chat_advanced: can only be available when chat is not locked")

    out_caps: Dict[str, float] = {}
    if not isinstance(caps, Mapping):
        raise ValueError("cost caps must be an object keyed by plan")
    for plan in caps:
        if plan not in PLANS:
            errors.append(f"Unknown plan '{plan}' in the cost caps")
    for plan in PLANS:
        cap = caps.get(plan)
        if plan not in caps:
            errors.append(f"{plan}: cost cap is missing")
        elif isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(cap) \
                or cap < 0 or cap > MAX_COST_CAP:
            errors.append(f"{plan}: the cost cap must be a number from 0 to {MAX_COST_CAP:g} (USD)")
        else:
            out_caps[plan] = round(float(cap), 6)

    out_contact: Dict[str, str] = {}
    if not isinstance(contact, Mapping):
        raise ValueError("upgrade contact must be an object with en and my")
    for lang in contact:
        if lang not in ("en", "my"):
            errors.append(f"Unknown upgrade contact language '{lang}'")
    for lang in ("en", "my"):
        text = contact.get(lang)
        if lang not in contact:
            errors.append(f"upgrade contact ({lang}) is missing")
        elif not isinstance(text, str):
            errors.append(f"upgrade contact ({lang}) must be text")
        elif len(text) > MAX_CONTACT_LENGTH:
            errors.append(f"upgrade contact ({lang}) is {len(text)} characters; the limit is {MAX_CONTACT_LENGTH}")
        else:
            out_contact[lang] = text

    out_owner = _owner_contact(owner, errors) if owner is not None else None
    out_prices = _prices_of(prices, errors) if prices is not None else None
    out_family = _family_of(family, errors) if family is not None else None

    if errors:
        raise ValueError("; ".join(errors))
    return rows, out_caps, out_contact, out_owner, out_prices, out_family


# ---- the cache <-> the database ----

def _set_cache(new_limits: Dict[str, Dict[str, Limit]], new_caps: Dict[str, float], new_contact: Dict[str, str],
               new_owner: Dict[str, str], new_prices: Dict[str, Dict[str, Optional[int]]],
               new_family: Optional[Dict[str, Tuple[int, int]]] = None) -> None:
    """Swap in the new values; `new_family` None keeps the family limits (save() doesn't write them)."""
    global _limits, _caps, _contact, _owner, _prices, _family
    _limits, _caps, _contact, _owner, _prices = new_limits, new_caps, new_contact, new_owner, new_prices
    if new_family is not None:
        _family = new_family


def _family_limit(value: Any) -> Optional[int]:
    """A stored family limit if it is a whole number from 0 to MAX_FAMILY_LIMIT, else None."""
    return value if _is_int(value) and 0 <= value <= MAX_FAMILY_LIMIT else None


# Bumped by every save, before the write and after the cache changes. A load whose read overlapped a save may hold
# a stale snapshot, so it compares the counter and drops its result if it moved.
_write_gen = 0


@dataclass(frozen=True)
class Prepared:
    """Validated, normalised values ready to store (prepare / save). owner, prices and family None: left as they are."""
    rows: Dict[str, Dict[str, Limit]]
    caps: Dict[str, float]
    contact: Dict[str, str]
    owner: Optional[Dict[str, str]]
    prices: Optional[Dict[str, Dict[str, Optional[int]]]]
    family: Optional[Dict[str, Tuple[int, int]]]


def _as_snapshot(limits_: Mapping[str, Mapping[str, Limit]], caps: Mapping[str, float], contact: Mapping[str, str],
                 owner: Mapping[str, str], prices_: Mapping[str, Mapping[str, Optional[int]]],
                 family: Mapping[str, Tuple[int, int]]) -> dict:
    """The values in the admin API's JSON shape (GET /api/admin/plans)."""
    return {
        "plans": {
            plan: {
                "limits": {f: {"mode": lim.mode, "quota": lim.quota, "period": lim.period}
                           for f, lim in limits_[plan].items()},
                "cost_cap_usd": caps[plan],
                "price_monthly_mmk": prices_[plan]["monthly_mmk"],
                "price_yearly_mmk": prices_[plan]["yearly_mmk"],
                "family_max_members": family[plan][0],
                "family_max_placeholders": family[plan][1],
            }
            for plan in PLANS
        },
        "upgrade_contact": dict(contact),
        "owner_contact": {key: owner.get(key, "") for key in OWNER_KEYS},
    }


def snapshot() -> dict:
    """What the cache holds now, in the admin API's JSON shape."""
    return _as_snapshot(_limits, _caps, _contact, _owner, _prices, _family)


async def _read_stored():
    """(limits, caps, contact, owner, prices, family) as the database holds them, read the way load() reads them."""
    limit_rows, cap_rows, texts = await plans_db.read_all()

    new_limits = {p: dict(f) for p, f in DEFAULT_LIMITS.items()}
    for row in limit_rows:
        plan, feature = row.get("plan"), row.get("feature")
        if plan not in PLANS or feature not in FEATURES:
            logger.warning("Ignoring the stored plan limit for %r/%r: unknown plan or feature", plan, feature)
            continue
        errors: List[str] = []
        lim = _limit(f"{plan}.{feature}", row, errors)
        if lim is None:
            logger.warning("Ignoring the stored plan limit: %s", "; ".join(errors))
            continue
        new_limits[plan][feature] = lim
    seen = {(r.get("plan"), r.get("feature")) for r in limit_rows}
    for plan in PLANS:
        for feature in FEATURES:
            if (plan, feature) not in seen:
                logger.warning("No stored plan limit for %s.%s; using the default", plan, feature)

    new_caps = dict(DEFAULT_COST_CAPS)
    new_prices = {p: {k: None for k in PRICE_KEYS} for p in PLANS}
    new_family = dict(DEFAULT_FAMILY_LIMITS)
    for row in cap_rows:
        plan = row.get("plan")
        if plan in PLANS and row.get("cost_cap_usd") is not None:
            new_caps[plan] = float(row["cost_cap_usd"])
        if plan in PLANS:
            members = _family_limit(row.get("family_max_members"))
            placeholders = _family_limit(row.get("family_max_placeholders"))
            if members is None or placeholders is None:
                logger.warning("Ignoring the stored family limits of %s: not whole numbers from 0 to %d", plan,
                               MAX_FAMILY_LIMIT)
            else:
                new_family[plan] = (members, placeholders)
            monthly, yearly = row.get("price_monthly_mmk"), row.get("price_yearly_mmk")
            problems = _price_problems(plan, monthly, yearly)
            if problems:
                logger.warning("Ignoring the stored price of %s: %s", plan, "; ".join(problems))
            else:
                new_prices[plan] = {"monthly_mmk": monthly, "yearly_mmk": yearly}
    new_contact = {lang: texts.get(key, "") for lang, key in plans_db.CONTACT_KEYS.items()}
    # A stored owner contact that no longer passes validation (edited by hand) is not shown.
    new_owner = {}
    for name, normalise, _ in OWNER_FIELDS:
        key = plans_db.OWNER_CONTACT_KEYS[name]
        try:
            new_owner[name] = normalise(texts.get(key)) or ""
        except ValueError:
            logger.warning("Ignoring the stored owner contact %s: not valid", name)
            new_owner[name] = ""
    return new_limits, new_caps, new_contact, new_owner, new_prices, new_family


async def load() -> None:
    """Read the limits, caps, prices and contact texts into the cache.

    A missing or malformed row keeps its catalogue default (logged); a stored price that breaks the rules is not
    shown (the plan has no price, logged). If a save happened while the rows were being
    read, the snapshot may predate it, so it is discarded (the next refresh reads a consistent state).
    """
    gen = _write_gen
    values = await _read_stored()
    if _write_gen != gen:
        logger.debug("Discarding a stale plans snapshot: a save happened while it was being read")
        return
    _set_cache(*values)


# ---- one save, in steps (ruling 27): the change-history service reads, prepares and writes inside its own
# transaction, and refreshes the cache only after the commit ----

async def stored_snapshot() -> dict:
    """What the database holds (not the cache), in the admin API's JSON shape; joins an open transaction."""
    return _as_snapshot(*await _read_stored())


def prepare(snap: Mapping) -> Prepared:
    """Validate and normalise a whole snapshot in the admin API's shape (every plan with its limits, cost cap, prices
    and family limits; the upgrade contact; the owner's contact details). ValueError with a readable message."""
    if not isinstance(snap, Mapping) or not isinstance(snap.get("plans"), Mapping):
        raise ValueError("plans must be an object keyed by plan")
    plans = {p: v for p, v in snap["plans"].items()}
    rows = {p: (v.get("limits") if isinstance(v, Mapping) else None) for p, v in plans.items()}
    caps = {p: v["cost_cap_usd"] for p, v in plans.items() if isinstance(v, Mapping) and "cost_cap_usd" in v}
    prices_ = {p: {"monthly_mmk": v.get("price_monthly_mmk"), "yearly_mmk": v.get("price_yearly_mmk")}
               for p, v in plans.items() if isinstance(v, Mapping)}
    family = {p: {"max_members": v.get("family_max_members"), "max_placeholders": v.get("family_max_placeholders")}
              for p, v in plans.items() if isinstance(v, Mapping)}
    owner = snap.get("owner_contact")
    return Prepared(*_validate(rows, caps, snap.get("upgrade_contact"), owner if owner is not None else {}, prices_,
                               family))


def snapshot_of(prepared: Prepared) -> dict:
    """The prepared values in the admin API's shape (what the cache will hold after cache_prepared)."""
    return _as_snapshot(prepared.rows, prepared.caps, prepared.contact, {**_owner, **(prepared.owner or {})},
                        prepared.prices if prepared.prices is not None else _prices,
                        prepared.family if prepared.family is not None else _family)


async def write_prepared(prepared: Prepared) -> None:
    """Store the prepared values (joins an open transaction). The cache is untouched: call cache_prepared after the
    commit."""
    global _write_gen
    flat = [{"plan": p, "feature": f, "mode": lim.mode, "quota": lim.quota, "period": lim.period}
            for p in PLANS for f, lim in prepared.rows[p].items()]
    _write_gen += 1
    await plans_db.write_all(flat, prepared.caps, prepared.contact, prepared.owner, prepared.prices, prepared.family)


def cache_prepared(prepared: Prepared) -> None:
    """Put the prepared values in this process's cache (after they were committed)."""
    global _write_gen
    _set_cache(prepared.rows, prepared.caps, prepared.contact, {**_owner, **(prepared.owner or {})},
               prepared.prices if prepared.prices is not None else {p: dict(v) for p, v in _prices.items()},
               prepared.family)
    _write_gen += 1


async def save(plan_rows: Mapping, caps: Mapping, contact: Mapping, admin_id: str,
               owner_contact: Mapping | None = None, prices: Mapping | None = None,
               family: Mapping | None = None) -> None:
    """Validate, store and cache the limits (plan -> feature -> Limit or {mode, quota, period}), the cost caps
    (plan -> USD), the upgrade contact texts ({"en", "my"}), when given the owner's {"email", "viber", "telegram",
    "facebook", "messenger"} (an empty string clears one; a missing key keeps its stored value, so an older admin
    panel that doesn't know a field never clears it; None leaves them all as they are) and,
    when given, every plan's price (plan -> {"monthly_mmk", "yearly_mmk"} in whole kyat, None for not set; Free has none and a yearly price needs a monthly one; None leaves
    the prices as they are) and, when given, every plan's family limits (plan -> {"max_members",
    "max_placeholders"}, whole numbers from 0 to 50; None leaves them as they are). Raises ValueError with a readable message when anything is invalid; nothing is written
    then. `admin_id` is only recorded in the server log (the route writes the admin action log).
    """
    prepared = Prepared(*_validate(plan_rows, caps, contact, owner_contact, prices, family))
    await write_prepared(prepared)
    cache_prepared(prepared)
    logger.info("Plans saved by admin %s", admin_id)


_refresh_task: asyncio.Task | None = None


async def _refresh_forever(interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await load()
        except Exception:  # noqa: BLE001 - keep the last good cache and try again next round
            logger.exception("Could not refresh the plan limits from the database")


def start_refresh_loop(interval: float = 60.0) -> asyncio.Task:
    """Reload the cache every `interval` seconds on the running event loop (call once from app startup).

    Never started at import. Calling it again while the task is alive returns the same task.
    """
    global _refresh_task
    loop = asyncio.get_running_loop()
    if _refresh_task is not None and not _refresh_task.done() and _refresh_task.get_loop() is loop:
        return _refresh_task
    _refresh_task = loop.create_task(_refresh_forever(interval), name="plans-refresh")
    return _refresh_task
