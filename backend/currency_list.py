"""The server's currency list: the `currencies` table kept in memory, reloaded every minute.

Everything that needs a symbol, a name, the decimals or the aliases of a currency reads it here, so a currency added or
switched off in the table (the admin panel) shows within a minute. Until the first successful load the built-in list (the
three seeded currencies) answers, so a database blip at startup does not stop the API. A failed reload keeps what is held.

A switched-off currency stays in the list (`active` False): existing things in it keep working; the routes that create
or change things check `is_active` and refuse with `CurrencyNotAvailable`.
"""
import asyncio
import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CurrencyInfo:
    code: str
    symbol: str
    name: str
    name_my: Optional[str]
    decimals: int
    position: int
    active: bool
    aliases: Tuple[str, ...]


# The seed rows as the migrations leave them, used until the first successful load.
BUILT_IN: Tuple[CurrencyInfo, ...] = (
    CurrencyInfo("mmk", "Ks", "Myanmar Kyat", "မြန်မာကျပ်", 0, 1, True, ("k", "ks", "kyat", "kyats", "ကျပ်")),
    CurrencyInfo("usd", "$", "US Dollar", "အမေရိကန်ဒေါ်လာ", 2, 2, True, ("$", "us$", "dollar", "dollars")),
    CurrencyInfo("thb", "฿", "Thai Baht", "ထိုင်းဘတ်", 2, 3, True, ("฿", "baht", "บาท")),
)

# The currency every new person starts with (registration); it can't be switched off in the admin editor.
SIGNUP_CURRENCY = "mmk"

_items: Tuple[CurrencyInfo, ...] = BUILT_IN  # the cache, in position order (tests set and restore it)
_by_code: Dict[str, CurrencyInfo] = {i.code: i for i in BUILT_IN}


def _reset() -> None:
    """Back to the built-in list, as before any load."""
    _set(BUILT_IN)


class CurrencyNotAvailable(Exception):
    """A switched-off (or unknown) currency was named where only a switched-on one is allowed."""

    def __init__(self, code: str):
        super().__init__(f"Currency not available: {code}")
        self.code = code


def _set(items) -> None:
    global _items, _by_code
    ordered = tuple(sorted(items, key=lambda i: (i.position, i.code)))
    _items, _by_code = ordered, {i.code: i for i in ordered}


# ---- the cache ----

async def load() -> None:
    """Replace the cache from the table. On a failure (or an empty table) the cache keeps what it had."""
    from sql import currencies as currencies_db
    rows = await currencies_db.all_rows()
    if not rows:
        return
    _set(CurrencyInfo(code=r["code"], symbol=r["symbol"], name=r["name"], name_my=r.get("name_my"),
                      decimals=int(r["decimals"]), position=int(r["position"]), active=bool(r["active"]),
                      aliases=tuple(r.get("aliases") or ())) for r in rows)


_refresh_task: asyncio.Task | None = None


async def _refresh_forever(interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await load()
        except Exception:  # noqa: BLE001 - keep the last good cache and try again next round
            logger.exception("Could not refresh the currency list from the database")


def start_refresh_loop(seconds: int = 60) -> asyncio.Task:
    """Reload the cache every `seconds` on the running event loop (call once from app startup)."""
    global _refresh_task
    loop = asyncio.get_running_loop()
    if _refresh_task is not None and not _refresh_task.done() and _refresh_task.get_loop() is loop:
        return _refresh_task
    _refresh_task = loop.create_task(_refresh_forever(seconds), name="currency-list-refresh")
    return _refresh_task


# ---- reading ----

def all() -> List[CurrencyInfo]:  # noqa: A001 - the module's own name for "every currency"
    return list(_items)


def get(code: Optional[str]) -> Optional[CurrencyInfo]:
    return _by_code.get(code.strip().lower()) if isinstance(code, str) else None


def codes() -> Tuple[str, ...]:
    return tuple(i.code for i in _items)


def is_active(code: Optional[str]) -> bool:
    info = get(code)
    return bool(info and info.active)


def symbol(code: Optional[str]) -> str:
    info = get(code)
    return info.symbol if info else ""


def display_code(code: Optional[str]) -> str:
    return (code or "").strip().upper()


def decimals(code: Optional[str]) -> int:
    info = get(code)
    return info.decimals if info else 2


def name(code: Optional[str], language: str = "en") -> str:
    info = get(code)
    if info is None:
        return display_code(code)
    if language == "my" and info.name_my:
        return info.name_my
    return info.name or display_code(code)


def round_amount(amount: float, code: Optional[str]) -> float:
    return float(round(amount, decimals(code)))


def format_amount(amount: float, code: Optional[str], *, with_code: bool = False) -> str:
    """The one amount format: symbol, then the number with thousands commas and the currency's decimals
    (Ks1,000, $12.50, ฿300.00); a negative is -Ks1,000; an unknown code has no symbol and 2 decimals; with the code:
    Ks1,000 (MMK). An exact half is shown rounded up (away from zero), as the app does; the amount itself is unchanged."""
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP  # formatting a Decimal rounds by the context; a float would round half to even
        number = f"{Decimal(str(abs(amount))):,.{decimals(code)}f}"
    sign = "-" if amount < 0 and any(ch in "123456789" for ch in number) else ""
    text = f"{sign}{symbol(code)}{number}"
    return f"{text} ({display_code(code)})" if with_code else text


def sign_is_shared(code: Optional[str]) -> bool:
    """True when the sign alone doesn't say which currency an amount is in: another currency of the list (switched off or
    not: existing things keep it) has the same sign, or the code is unknown and has none."""
    sign = symbol(code).strip().casefold()
    return not sign or sum(i.symbol.strip().casefold() == sign for i in _items) > 1


def prompt_amount(amount: float, code: Optional[str]) -> str:
    """An amount as the AI is shown it, and asked to write it: Ks30,000, with the code (`$5.00 (USD)`) only when the
    sign alone doesn't say the currency. A code beside a sign that says it already was copied into the answers."""
    return format_amount(amount, code, with_code=sign_is_shared(code))


def alias_map() -> Dict[str, str]:
    """Every alias and every code, lowercase, mapped to its code. Switched-off currencies are included."""
    out: Dict[str, str] = {}
    for info in _items:
        out[info.code] = info.code
        for alias in info.aliases:
            out[alias.lower()] = info.code
    return out


def prompt_list() -> str:
    """For the readers' prompts: '"mmk" (Ks), "usd" ($), "thb" (฿)'. Every currency is listed, switched off or not."""
    return ", ".join(f'"{i.code}" ({i.symbol})' for i in _items)


def codes_text() -> str:
    """For prompts: 'USD, MMK, THB' (every currency's display code, in list order)."""
    return ", ".join(display_code(i.code) for i in _items)


def signs_text() -> str:
    """For prompts: 'USD uses "$", MMK uses "Ks", THB uses "฿"'."""
    return ", ".join(f'{display_code(i.code)} uses "{i.symbol}"' for i in _items)


def signs_and_codes_text() -> str:
    """For prompts: 'Ks, MMK, $, USD, ฿, THB' (each currency's sign, then its code)."""
    return ", ".join(f"{i.symbol}, {display_code(i.code)}" for i in _items)


def examples(amount: float = 30000) -> List[str]:
    """For prompts: one amount in each currency as the AI writes it (prompt_amount): ['Ks30,000', '$30,000.00', ...]."""
    return [prompt_amount(amount, i.code) for i in _items]


def code_rule_text() -> str:
    """For prompts: when an amount carries its currency's code after it (the same rule as prompt_amount)."""
    shared = [display_code(i.code) for i in _items if sign_is_shared(i.code)]
    if not shared:
        return "The sign says the currency: never write the currency code after an amount"
    return (f"Write the currency code after an amount only for {', '.join(shared)} (their signs are shared); for every "
            f"other currency the sign says it: no code")


def no_decimals_text() -> str:
    """For prompts: 'MMK without decimals' for the currencies whose decimals are 0 (joined with ' and '), '' when none."""
    return " and ".join(f"{display_code(i.code)} without decimals" for i in _items if i.decimals == 0)


def refusal(language: str) -> dict:
    """The body of the refusal for a switched-off currency, in `language`."""
    from notification_service import translate  # late: notification_service reads this module
    return {"code": "currency_not_available", "message": translate("currency_not_available_msg", language)}


def require_active(code: str, user: Mapping[str, Any]) -> None:
    """Refuse (422 currency_not_available, in the user's language) unless `code` is a switched-on currency."""
    if not is_active(code):
        from fastapi import HTTPException
        from plans.access import user_language
        raise HTTPException(status_code=422, detail=refusal(user_language(user)))
