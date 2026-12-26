"""Admin API for the currency list (the Currencies page of the admin panel).

Moderators can view; admins and super admins can add a currency, change its sign, names and words, switch it on or off
and order the list. The code and the decimals are chosen when adding and never change (PATCH refuses both with 422).
Every write runs in one transaction that first locks every currency row, then re-reads, so two admins never both pass a
check; afterwards the server reloads its own list at once (the public list and the validation see the change in the
same moment; the app picks it up when it next reads the list). Every write is written to the admin action log (no
person is the target). Errors are {"detail": {"code", ...}}: 404 currency_not_found, 409 currency_exists, alias_taken,
last_active or signup_currency, 422 bad_aliases, no_changes or bad_order.
"""
import logging
import re
from typing import Any, Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator

import currency_list
from admin_utils import log_admin_action, require_admin_or_super, require_moderator_or_above
from sql import currencies as currencies_db
from sql.db import transaction

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/currencies", tags=["admin", "currencies"])

MAX_WORDS = 20
MAX_WORD_LENGTH = 20
MAX_LOG_DETAILS = 2000
_CODE = re.compile(r"^[a-z]{3}$")


# ---- pure helpers (tested directly) ----

def clean_aliases(words: Sequence[str], own_code: str) -> List[str]:
    """Lowercase, trim, drop empties, the currency's own code and duplicates; keep the order. More than 20 words or a
    word over 20 characters is a ValueError."""
    if len(words) > MAX_WORDS:
        raise ValueError(f"At most {MAX_WORDS} words.")
    out: List[str] = []
    for word in words:
        w = word.strip().lower()
        if len(w) > MAX_WORD_LENGTH:
            raise ValueError(f"A word can be at most {MAX_WORD_LENGTH} characters.")
        if w and w != own_code and w not in out:
            out.append(w)
    return out


def alias_owner(word: str, rows: Sequence[Dict[str, Any]], except_code: str) -> Optional[str]:
    """The code of another currency whose code or words contain `word`, or None."""
    w = word.strip().lower()
    for row in rows:
        if row["code"] == except_code:
            continue
        if row["code"] == w or w in [a.lower() for a in (row.get("aliases") or [])]:
            return row["code"]
    return None


def switch_off_refusal(code: str, rows: Sequence[Dict[str, Any]]) -> Optional[str]:
    """Why `code` can't be switched off: "signup_currency", "last_active", or None."""
    if code == currency_list.SIGNUP_CURRENCY:
        return "signup_currency"
    if not any(r["active"] for r in rows if r["code"] != code):
        return "last_active"
    return None


# ---- bodies ----

def _strip(v: Any) -> Any:
    return v.strip() if isinstance(v, str) else v


class CurrencyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: StrictStr
    symbol: StrictStr = Field(min_length=1, max_length=5)
    name: StrictStr = Field(min_length=1, max_length=40)
    name_my: Optional[StrictStr] = Field(default=None, max_length=40)
    decimals: StrictInt = Field(ge=0, le=2)  # amounts are stored with 2
    aliases: List[StrictStr] = []
    active: StrictBool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, v: Any) -> Any:
        v = _strip(v)
        if isinstance(v, str):
            v = v.lower()
            if not _CODE.match(v):
                raise ValueError("The code is three letters.")
        return v

    @field_validator("symbol", "name", "name_my", mode="before")
    @classmethod
    def _text(cls, v: Any) -> Any:
        return _strip(v)

    @field_validator("name_my", mode="after")
    @classmethod
    def _empty_my(cls, v: Optional[str]) -> Optional[str]:
        return v or None


class CurrencyUpdate(BaseModel):
    """Only the fields sent are changed. An empty or null name_my clears it. The code and decimals are not accepted."""
    model_config = ConfigDict(extra="forbid")
    symbol: Optional[StrictStr] = Field(default=None, min_length=1, max_length=5)
    name: Optional[StrictStr] = Field(default=None, min_length=1, max_length=40)
    name_my: Optional[StrictStr] = Field(default=None, max_length=40)
    aliases: Optional[List[StrictStr]] = None
    active: Optional[StrictBool] = None

    @field_validator("symbol", "name", "name_my", mode="before")
    @classmethod
    def _text(cls, v: Any) -> Any:
        return _strip(v)


class CurrencyOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    codes: List[StrictStr] = Field(max_length=100)


# ---- views and errors ----

def _view(row: Dict[str, Any]) -> dict:
    return {"code": row["code"], "symbol": row["symbol"], "name": row["name"], "name_my": row.get("name_my"),
            "decimals": int(row["decimals"]), "position": int(row["position"]), "active": bool(row["active"]),
            "aliases": list(row.get("aliases") or []), "signup_default": row["code"] == currency_list.SIGNUP_CURRENCY}


def _refuse(http_status: int, code: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status_code=http_status, detail={"code": code, "message": message, **extra})


def _alias_taken(word: str, owner: str) -> HTTPException:
    return _refuse(status.HTTP_409_CONFLICT, "alias_taken",
                   f'"{word}" already belongs to {owner.upper()}. One word can only mean one currency.',
                   alias=word, currency=owner)


def _checked_aliases(words: Sequence[str], own_code: str, rows: Sequence[Dict[str, Any]]) -> List[str]:
    try:
        cleaned = clean_aliases(words, own_code)
    except ValueError as e:
        raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, "bad_aliases", str(e))
    for word in cleaned:
        owner = alias_owner(word, rows, own_code)
        if owner:
            raise _alias_taken(word, owner)
    return cleaned


def _shown(value: Optional[str]) -> str:
    return value if value else "(none)"


def _words(words: Sequence[str]) -> str:
    return ", ".join(words) if words else "(none)"


async def _log(admin: dict, action: str, details: str) -> None:
    if len(details) > MAX_LOG_DETAILS:
        details = details[:MAX_LOG_DETAILS - 3] + "..."
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action, details=details)


async def _reload() -> None:
    """Reload the server's own list after a commit. The table is the truth: if the reload fails the change is still saved,
    so log a warning and carry on (the next load or the 60 s refresh picks it up)."""
    try:
        await currency_list.load()
    except Exception:
        logger.warning("currency list reload failed after a saved change", exc_info=True)


# ---- routes ----

@router.get("")
async def list_currencies(current_admin: dict = Depends(require_moderator_or_above)):
    return {"items": [_view(r) for r in await currencies_db.all_rows()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_currency(body: CurrencyCreate, current_admin: dict = Depends(require_admin_or_super)):
    async with transaction():
        rows = await currencies_db.lock_all()
        if any(r["code"] == body.code for r in rows):
            raise _refuse(status.HTTP_409_CONFLICT, "currency_exists", f"{body.code.upper()} is already in the list.")
        word_owner = alias_owner(body.code, rows, body.code)  # the new code may not be another currency's word
        if word_owner:
            raise _alias_taken(body.code, word_owner)
        aliases = _checked_aliases(body.aliases, body.code, rows)
        row = {"code": body.code, "symbol": body.symbol, "name": body.name, "name_my": body.name_my,
               "decimals": body.decimals, "position": max((int(r["position"]) for r in rows), default=0) + 1,
               "active": body.active, "aliases": aliases}
        await currencies_db.insert(row)
    await _log(current_admin, "currency_created",
               f"{body.code.upper()}: {body.name}, {body.symbol}, {body.decimals} decimals")
    await _reload()
    return _view(row)


@router.patch("/{code}")
async def update_currency(body: CurrencyUpdate, code: str = Path(...),
                          current_admin: dict = Depends(require_admin_or_super)):
    sent = {k: getattr(body, k) for k in body.model_fields_set}
    if not sent:
        raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, "no_changes", "Send at least one field to change.")
    if any(sent.get(k) is None for k in ("symbol", "name", "aliases", "active") if k in sent):
        raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, "bad_value", "That field can't be empty.")
    code = code.strip().lower()
    edits: List[str] = []
    switched: Optional[bool] = None
    async with transaction():
        rows = await currencies_db.lock_all()
        before = next((r for r in rows if r["code"] == code), None)
        if before is None:
            raise _refuse(status.HTTP_404_NOT_FOUND, "currency_not_found", "This currency doesn't exist.")
        changes: Dict[str, Any] = {}
        if "symbol" in sent and sent["symbol"] != before["symbol"]:
            changes["symbol"] = sent["symbol"]
            edits.append(f"symbol {before['symbol']} -> {sent['symbol']}")
        if "name" in sent and sent["name"] != before["name"]:
            changes["name"] = sent["name"]
            edits.append(f"name {before['name']} -> {sent['name']}")
        if "name_my" in sent:
            new_my = sent["name_my"] or None
            if new_my != before.get("name_my"):
                changes["name_my"] = new_my
                edits.append(f"Myanmar name {_shown(before.get('name_my'))} -> {_shown(new_my)}")
        if "aliases" in sent:
            aliases = _checked_aliases(sent["aliases"], code, rows)
            old = list(before.get("aliases") or [])
            if aliases != old:
                changes["aliases"] = aliases
                edits.append(f"aliases {_words(old)} -> {_words(aliases)}")
        if "active" in sent and sent["active"] != bool(before["active"]):
            if not sent["active"]:
                why = switch_off_refusal(code, rows)
                if why == "signup_currency":
                    raise _refuse(status.HTTP_409_CONFLICT, "signup_currency",
                                  f"{code.upper()} is what every new person starts with, so it can't be switched off.")
                if why == "last_active":
                    raise _refuse(status.HTTP_409_CONFLICT, "last_active",
                                  "At least one currency has to stay switched on.")
            changes["active"] = switched = sent["active"]
        if changes:
            after = await currencies_db.update(code, changes)
        else:
            after = before
    if edits:
        await _log(current_admin, "currency_updated", f"{code.upper()}: {'; '.join(edits)}")
    if switched is not None:
        await _log(current_admin, "currency_switched_on" if switched else "currency_switched_off", code.upper())
    await _reload()  # also when nothing changed: the list is then re-read from the table
    return _view(after)


@router.put("/order")
async def reorder_currencies(body: CurrencyOrder, current_admin: dict = Depends(require_admin_or_super)):
    codes = [c.strip().lower() for c in body.codes]
    async with transaction():
        rows = await currencies_db.lock_all()
        old = [r["code"] for r in rows]
        if len(codes) != len(old) or set(codes) != set(old):
            raise _refuse(status.HTTP_422_UNPROCESSABLE_ENTITY, "bad_order",
                          "The order must list every currency exactly once.")
        changed = codes != old
        if changed:
            await currencies_db.set_order(codes)
        result = await currencies_db.all_rows()
    if changed:
        await _log(current_admin, "currencies_reordered",
                   f"{', '.join(c.upper() for c in old)} -> {', '.join(c.upper() for c in codes)}")
    await _reload()
    return {"items": [_view(r) for r in result]}
