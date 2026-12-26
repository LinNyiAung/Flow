"""The accounts API: a person's accounts (cash, mobile wallets, banks), their balances, corrections and history
(spec: docs/superpowers/specs/2026-12-11-accounts-design.md). Logic is in accounts.service."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query, status
from pydantic import BaseModel

from accounts import service
from models import CurrencyCode, FiniteAmount
from save_once import SaveOnce, save_once
from transaction_routes import _entry_people, _transaction_response
from tz_utils import CalendarDate
from utils import get_current_user

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


class AccountCreate(BaseModel):
    name: str
    kind: str
    currency: CurrencyCode
    opening_balance: FiniteAmount = 0


class AccountUpdate(BaseModel):
    name: Optional[str] = None
    kind: Optional[str] = None
    opening_balance: Optional[FiniteAmount] = None
    currency: Optional[CurrencyCode] = None


class AccountOrder(BaseModel):
    ids: List[str]


class BalanceSet(BaseModel):
    balance: FiniteAmount


AccountId = Path(min_length=1, max_length=64)


@router.get("")
async def list_accounts(user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """The caller's personal accounts (X-Book is ignored), the last used per currency, the family wallets."""
    return await service.list_for(user)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_account(body: AccountCreate, user: dict = Depends(get_current_user),
                         once: SaveOnce = Depends(save_once)) -> Dict[str, Any]:
    return await once.answer(
        body, None, lambda: service.create(user, body.name, body.kind, body.currency, body.opening_balance, once),
        lambda ids: service.stored(user, ids["account"]))


@router.put("/order")
async def order_accounts(body: AccountOrder, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """The non-archived accounts in the given order: exactly the caller's ids, else 422 account_order_mismatch."""
    return await service.reorder(user, body.ids)


@router.patch("/{account_id}")
async def update_account(body: AccountUpdate, account_id: str = AccountId,
                         user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    return await service.update(user, account_id, body.name, body.kind, body.opening_balance,
                                body.currency)


@router.post("/{account_id}/archive")
async def archive_account(account_id: str = AccountId, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    return await service.set_archived(user, account_id, True)


@router.post("/{account_id}/restore")
async def restore_account(account_id: str = AccountId, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    return await service.set_archived(user, account_id, False)


@router.delete("/{account_id}")
async def delete_account(account_id: str = AccountId, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    await service.delete(user, account_id)
    return {"deleted": account_id}


@router.post("/{account_id}/set-balance")
async def set_balance(body: BalanceSet, background_tasks: BackgroundTasks, account_id: str = AccountId,
                      user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """Correct the account's balance to `balance` with an entry for the difference (none when equal)."""
    book, account, entry = await service.set_balance(user, account_id, body.balance, background_tasks)
    correction = None
    if entry is not None:
        correction = _transaction_response(entry, await _entry_people(book, [entry])).model_dump(mode="json")
    return {"account": account, "correction": correction}


@router.get("/{account_id}/analysis")
async def account_analysis(account_id: str = AccountId, start_date: Optional[CalendarDate] = None,
                           end_date: Optional[CalendarDate] = None,
                           user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """Income, spending, moves and balances of one of the caller's own accounts over the dates (both inclusive; neither
    given: the current month). Not gated by plan."""
    return await service.analysis(user, account_id, start_date, end_date)


@router.get("/{account_id}/history")
async def account_history(account_id: str = AccountId, limit: int = Query(50, ge=1, le=200),
                          before: Optional[str] = None, user: dict = Depends(get_current_user)) -> Dict[str, Any]:
    """The account's entries newest first with `running_balance`; `next` is the cursor of the next page or null."""
    book, docs, next_cursor = await service.history(user, account_id, limit, before)
    people = await _entry_people(book, docs)
    items = [{**_transaction_response(d, people).model_dump(mode="json"), "running_balance": round(d["running_balance"], 2)}
             for d in docs]
    return {"items": items, "next": next_cursor}