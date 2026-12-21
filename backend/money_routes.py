"""The Money tab's API: money in, AI cost, bills and profit by month, the payments behind them, the bills, and the
dollar-to-kyat rate. Super admins only, except `preview` (the plan editor's hint, open to admins who can grant plans).
See docs/superpowers/specs/2026-11-30-money-and-trends-design.md.
"""
import dataclasses
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

import money_bookkeeping as bookkeeping
import money_per_plan
from admin_utils import log_admin_action, require_admin_or_super, require_super_admin
from money_periods import add_months, build_summary, month_label, month_start_of
from money_pricing import MAX_AMOUNT_MMK, list_price_mmk, quote_payment
from month_query import month_bounds, parse_month
from sql import money as money_db
from sql import users as users_db
from sql.db import transaction

router = APIRouter(prefix="/api/admin/money", tags=["admin", "money"])

MAX_NAME = 60
MIN_YEAR, MAX_YEAR = 2000, 2100  # the months a bill or a rate may name


def _month(value: str) -> str:
    year = int(value[:4])
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ValueError(f"the year must be {MIN_YEAR} to {MAX_YEAR}")
    return value


Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"), AfterValidator(_month)]  # "YYYY-MM"


def _to_date(month: str) -> date:
    return date(int(month[:4]), int(month[5:7]), 1)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


def _log(admin: dict, action: str, details: str, payment: Optional[dict] = None):
    return log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action=action,
                            target_user_id=payment["user_id"] if payment else None,
                            target_user_email=payment["user_email"] if payment else None, details=details)


# ------------------------------------------------------------------------------------------------------------ preview
@router.get("/preview")
async def preview(user_id: str = Query(...), plan: Literal["free", "plus", "pro"] = Query(...),
                  expires_at: Optional[datetime] = Query(None), admin: dict = Depends(require_admin_or_super)):
    """What the plan editor would record for this person now, with an empty "amount received" box."""
    user = await users_db.get_user(user_id)
    if not user:
        raise _not_found("User")
    quote = quote_payment(user, plan, expires_at, None, datetime.now(UTC), await money_db.load_prices())
    return dataclasses.asdict(quote)


# ------------------------------------------------------------------------------------------------------------ summary
@router.get("/summary")
async def summary(admin: dict = Depends(require_super_admin)):
    current = month_start_of(datetime.now(UTC))
    result = build_summary(current, await money_db.payment_totals_by_month(), await money_db.ai_cost_by_month(),
                           await money_db.list_bills(), await money_db.list_rates())
    result["estimated_rows"] = await money_db.count_estimated()   # lets the panel offer "Re-price estimates"
    return result


# ----------------------------------------------------------------------------------------------------------- per plan
@router.get("/per-plan")
async def per_plan(month: Optional[str] = Query(None), admin: dict = Depends(require_super_admin)):
    """Profit per plan for a Yangon month (default this month; spec section 4): people counted at the month's end (the
    next month's start; now for this month), money in, AI cost, a share of the bills and profit, per plan."""
    now = datetime.now(UTC)
    current = month_start_of(now)
    chosen = parse_month(month, now, "current")
    start, end = month_bounds(chosen)
    at = now if chosen == current else end
    return money_per_plan.per_plan(chosen, current, at, await money_db.people_by_plan_at(at),
                                   await money_db.money_in_by_plan(start, end),
                                   await money_db.ai_cost_by_plan(start, end), await money_db.list_bills(),
                                   await money_db.list_rates())


# -------------------------------------------------------------------------------------------------------- bookkeeping
@router.get("/bookkeeping.csv")
async def bookkeeping_csv(month: Optional[str] = Query(None), admin: dict = Depends(require_super_admin)):
    """A Yangon month's bookkeeping file for the accountant (default the last full month; this month "so far"; spec
    section 6): payments, bills, AI cost and totals, with no name, email or person id (R13). Logged as
    bookkeeping_exported."""
    now = datetime.now(UTC)
    current = month_start_of(now)
    chosen = parse_month(month, now, "last")
    start, end = month_bounds(chosen)
    body = bookkeeping.bookkeeping_csv(chosen, current, now, await money_db.payments_between(start, end),
                                       await money_db.list_bills(), await money_db.ai_cost_by_provider(start, end),
                                       await money_db.list_rates())
    await _log(admin, "bookkeeping_exported", month_label(chosen) + (" (so far)" if chosen == current else ""))
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{bookkeeping.bookkeeping_filename(chosen)}"',
                             "Cache-Control": "no-store"})


# ---------------------------------------------------------------------------------------------------------- payments
def _payment_json(p: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": p["id"], "user_id": p["user_id"], "user_email": p["user_email"], "plan": p["plan"],
            "months": p["months"], "amount_mmk": p["amount_mmk"], "source": p["source"],
            "list_price_mmk": p["list_price_mmk"], "paid_at": p["paid_at"]}


class AmountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_mmk: int = Field(ge=0, le=MAX_AMOUNT_MMK, strict=True)


@router.get("/payments")
async def payments(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                   admin: dict = Depends(require_super_admin)):
    rows = await money_db.list_payments(skip, limit)
    return {"items": [_payment_json(p) for p in rows], "total": await money_db.count_payments()}


@router.post("/payments/reprice-estimates")
async def reprice_estimates(admin: dict = Depends(require_super_admin)):
    """Set the amount of every row still `estimated` from today's listed prices (rows that would pass the limit are
    skipped). Edited rows are never touched."""
    prices, now, updated = await money_db.load_prices(), datetime.now(UTC), 0
    async with transaction():
        for p in await money_db.estimated_payments():
            price = list_price_mmk(p["plan"], p["months"], prices)
            if price > MAX_AMOUNT_MMK or (price == p["amount_mmk"] and price == p["list_price_mmk"]):
                continue
            await money_db.set_estimate(p["id"], price, price, now)
            updated += 1
    await _log(admin, "estimates_repriced", f"Re-priced {updated} estimated payment{'' if updated == 1 else 's'}")
    return {"updated": updated}


@router.put("/payments/{payment_id}")
async def edit_payment(body: AmountBody, payment_id: str = Path(...), admin: dict = Depends(require_super_admin)):
    old = await money_db.get_payment(payment_id)
    row = await money_db.set_payment_amount(payment_id, body.amount_mmk, datetime.now(UTC)) if old else None
    if not old or not row:
        raise _not_found("Payment")
    await _log(admin, "payment_edited", f"{old['user_email']}: {old['amount_mmk']} -> {body.amount_mmk} Ks", old)
    return _payment_json(row)


@router.delete("/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_payment(payment_id: str = Path(...), admin: dict = Depends(require_super_admin)):
    old = await money_db.get_payment(payment_id)
    if not old or not await money_db.delete_payment(payment_id):
        raise _not_found("Payment")
    await _log(admin, "payment_removed",
               f"{old['user_email']}: {old['plan']}, {old['months']} months, {old['amount_mmk']} Ks ({old['source']})", old)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------------------------------------------------- bills
def _bill_json(b: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": b["id"], "name": b["name"], "amount": float(b["amount"]), "currency": b["currency"], "every": b["every"],
            "from_month": month_label(b["from_month"]), "to_month": month_label(b["to_month"]) if b["to_month"] else None}


class BillPrice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(gt=0, lt=Decimal(10) ** 9)
    currency: Literal["usd", "mmk"]
    every: Literal["month", "year"]

    @field_validator("amount")
    @classmethod
    def _two_places(cls, v: Decimal) -> Decimal:
        v = v.quantize(Decimal("0.01"))
        if v <= 0:
            raise ValueError("must be more than 0")
        return v


class BillBody(BillPrice):
    name: str
    from_month: Month

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= MAX_NAME:
            raise ValueError(f"must be 1 to {MAX_NAME} characters")
        return v


class StopBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to_month: Month


def _price_text(amount, currency: str, every: str) -> str:
    return f"{Decimal(amount):.2f} {currency} a {every}"


@router.get("/bills")
async def list_bills(admin: dict = Depends(require_super_admin)):
    return [_bill_json(b) for b in await money_db.list_bills()]


@router.post("/bills")
async def add_bill(body: BillBody, admin: dict = Depends(require_super_admin)):
    row = await money_db.insert_bill({"name": body.name, "amount": body.amount, "currency": body.currency,
                                      "every": body.every, "from_month": _to_date(body.from_month)})
    await _log(admin, "bill_added", f"{body.name}: {_price_text(body.amount, body.currency, body.every)} from {body.from_month}")
    return _bill_json(row)


@router.post("/bills/{bill_id}/change")
async def change_bill(body: BillPrice, bill_id: str = Path(...), admin: dict = Depends(require_super_admin)):
    """A new price from this month: the old row ends last month and a new one with the same name starts this month, so
    past months keep the old amount. A bill that starts this month (or later) is updated in place instead."""
    this_month = month_start_of(datetime.now(UTC))
    async with transaction():
        old = await money_db.get_bill(bill_id, lock=True)
        if not old:
            raise _not_found("Bill")
        if old["to_month"] is not None and old["to_month"] < this_month:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This bill has already ended")
        values = {"amount": body.amount, "currency": body.currency, "every": body.every}
        if old["from_month"] >= this_month:
            row = await money_db.update_bill(bill_id, values)
        else:
            await money_db.update_bill(bill_id, {"to_month": add_months(this_month, -1)})
            row = await money_db.insert_bill({"name": old["name"], "from_month": this_month, "to_month": old["to_month"],
                                              **values})
    await _log(admin, "bill_changed", f"{old['name']}: {_price_text(old['amount'], old['currency'], old['every'])} -> "
                                      f"{_price_text(body.amount, body.currency, body.every)} from {month_label(this_month)}")
    return _bill_json(row)


@router.post("/bills/{bill_id}/stop")
async def stop_bill(body: StopBody, bill_id: str = Path(...), admin: dict = Depends(require_super_admin)):
    bill = await money_db.get_bill(bill_id)
    if not bill:
        raise _not_found("Bill")
    to_month = _to_date(body.to_month)
    if to_month < bill["from_month"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="The last month cannot be before the bill's first month")
    row = await money_db.update_bill(bill_id, {"to_month": to_month})
    if not row:
        raise _not_found("Bill")
    await _log(admin, "bill_ended", f"{bill['name']}: last month {body.to_month}")
    return _bill_json(row)


@router.delete("/bills/{bill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_bill(bill_id: str = Path(...), admin: dict = Depends(require_super_admin)):
    bill = await money_db.get_bill(bill_id)
    if not bill or not await money_db.delete_bill(bill_id):
        raise _not_found("Bill")
    await _log(admin, "bill_removed", f"{bill['name']}: {_price_text(bill['amount'], bill['currency'], bill['every'])}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------------------------------------------------- rates
class RateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mmk_per_usd: Decimal = Field(gt=0, lt=Decimal(10) ** 6)
    from_month: Optional[Month] = None  # default: this month

    @field_validator("mmk_per_usd")
    @classmethod
    def _four_places(cls, v: Decimal) -> Decimal:
        v = v.quantize(Decimal("0.0001"))
        if v <= 0:
            raise ValueError("must be more than 0")
        return v


def _rate_answer(r: Dict[str, Any]) -> Dict[str, Any]:
    """What POST /rates answers (unchanged)."""
    return {"id": r["id"], "mmk_per_usd": float(r["mmk_per_usd"]), "from_month": month_label(r["from_month"])}


def _rate_json(r: Dict[str, Any]) -> Dict[str, Any]:
    """A row of GET /rates: the answer's keys, who set it (email, and name while that admin exists), when, and how many
    saved changes its month has."""
    return {**_rate_answer(r), "set_by": r["set_by"], "set_by_name": r["set_by_name"], "set_at": r["created_at"],
            "changes": int(r["changes"])}


def _change_json(c: Dict[str, Any]) -> Dict[str, Any]:
    previous = c["previous_mmk_per_usd"]
    return {"id": c["id"], "from_month": month_label(c["from_month"]), "mmk_per_usd": float(c["mmk_per_usd"]),
            "previous_mmk_per_usd": float(previous) if previous is not None else None,
            "admin_email": c["admin_email"], "admin_name": c["admin_name"], "changed_at": c["changed_at"],
            "before_history": c["before_history"]}


@router.get("/rates")
async def list_rates(admin: dict = Depends(require_super_admin)):
    return [_rate_json(r) for r in await money_db.list_rates_with_names()]


@router.get("/rates/changes")
async def rate_changes(month: Optional[Month] = Query(None), admin: dict = Depends(require_super_admin)):
    """Every saved change of a rate (of one month, or of all), newest first, at most 100."""
    rows = await money_db.rate_changes(_to_date(month) if month else None, limit=100)
    return {"items": [_change_json(c) for c in rows]}


@router.post("/rates")
async def set_rate(body: RateBody, admin: dict = Depends(require_super_admin)):
    month = _to_date(body.from_month) if body.from_month else month_start_of(datetime.now(UTC))
    row, _change = await money_db.set_rate(body.mmk_per_usd, month, admin["_id"], admin["email"])
    await _log(admin, "exchange_rate_set", f"{body.mmk_per_usd.normalize():f} Ks per dollar from {month_label(month)}")
    return _rate_answer(row)
