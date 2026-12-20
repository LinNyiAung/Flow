"""Money records for the admin Money tab: the plan prices, the payments, the bills and the dollar-to-kyat rates."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import cast, delete, desc, func, insert, nullsfirst, select, update, Date
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.tables import admins, ai_usage, bills, exchange_rate_changes, exchange_rates, payments, plan_settings
from tz_utils import DEFAULT_APP_TIMEZONE

_RATES_LOCK = "exchange_rates"  # pg_advisory_xact_lock(hashtext(...)) held by every rate save


async def load_prices() -> Dict[str, Dict[str, Optional[int]]]:
    """{plan: {"monthly": kyat | None, "yearly": kyat | None}} from plan_settings."""
    rows = await fetch_all(select(plan_settings.c.plan, plan_settings.c.price_monthly_mmk,
                                  plan_settings.c.price_yearly_mmk))
    return {r["plan"]: {"monthly": r["price_monthly_mmk"], "yearly": r["price_yearly_mmk"]} for r in rows}


async def insert_payment(row: Dict[str, Any]) -> Dict[str, Any]:
    """Insert one payment (joins the open transaction() when there is one) and return it. `id` is made when missing."""
    values = {"id": str(uuid.uuid4()), **row}
    return await write_returning(insert(payments).values(**values).returning(payments))


def _month_of(column):
    """The Yangon calendar month (its 1st, a date) of a timestamp column."""
    return cast(func.date_trunc("month", func.timezone(DEFAULT_APP_TIMEZONE, column)), Date)


# ---------------------------------------------------------------------------------------------------------- payments
async def payment_totals_by_month() -> Dict[date, Dict[str, int]]:
    """{month: {"money_in": kyat, "estimated": kyat}} for every Yangon month that has a payment."""
    month = _month_of(payments.c.paid_at)
    rows = await fetch_all(select(
        month.label("month"), func.sum(payments.c.amount_mmk).label("money_in"),
        func.coalesce(func.sum(payments.c.amount_mmk).filter(payments.c.source == "estimated"), 0).label("estimated"),
    ).group_by(month))
    return {r["month"]: {"money_in": int(r["money_in"]), "estimated": int(r["estimated"])} for r in rows}


async def list_payments(skip: int, limit: int) -> List[Dict[str, Any]]:
    """Newest first."""
    return await fetch_all(select(payments).order_by(desc(payments.c.paid_at), desc(payments.c.id)).offset(skip).limit(limit))


async def count_payments() -> int:
    return int(await fetch_value(select(func.count()).select_from(payments)) or 0)


async def count_estimated() -> int:
    return int(await fetch_value(select(func.count()).select_from(payments).where(payments.c.source == "estimated")) or 0)


async def get_payment(payment_id: str) -> Optional[Dict[str, Any]]:
    return await fetch_one(select(payments).where(payments.c.id == payment_id))


async def set_payment_amount(payment_id: str, amount_mmk: int, now: datetime) -> Optional[Dict[str, Any]]:
    """Change what a payment brought in; it is then `entered` (the listed price snapshot stays)."""
    return await write_returning(update(payments).where(payments.c.id == payment_id).values(
        amount_mmk=amount_mmk, source="entered", updated_at=now).returning(payments))


async def delete_payment(payment_id: str) -> bool:
    return await execute(delete(payments).where(payments.c.id == payment_id)) > 0


async def estimated_payments() -> List[Dict[str, Any]]:
    """The rows still `estimated` (never edited)."""
    return await fetch_all(select(payments).where(payments.c.source == "estimated"))


async def set_estimate(payment_id: str, amount_mmk: int, list_price_mmk: int, now: datetime) -> None:
    """Re-price one still-estimated row (the source is checked again, so a row edited meanwhile is left alone)."""
    await execute(update(payments).where(payments.c.id == payment_id, payments.c.source == "estimated").values(
        amount_mmk=amount_mmk, list_price_mmk=list_price_mmk, updated_at=now))


# ------------------------------------------------------------------------------------------------------------ AI cost
async def ai_cost_by_month() -> Dict[date, Any]:
    """{month: dollars (Decimal)} of AI spend per Yangon month."""
    month = _month_of(ai_usage.c.created_at)
    rows = await fetch_all(select(month.label("month"), func.sum(ai_usage.c.estimated_cost_usd).label("cost")).group_by(month))
    return {r["month"]: r["cost"] for r in rows}


# ----------------------------------------------------------------------------------------------------------------- bills
async def list_bills() -> List[Dict[str, Any]]:
    """Still-running bills first (no end month), then the ended ones newest end first; by name within each."""
    return await fetch_all(select(bills).order_by(
        nullsfirst(desc(bills.c.to_month)), bills.c.name, desc(bills.c.from_month), bills.c.id))


async def get_bill(bill_id: str, lock: bool = False) -> Optional[Dict[str, Any]]:
    """One bill; with `lock` (inside a transaction()) the row stays locked until it ends, so two changes can't both run."""
    stmt = select(bills).where(bills.c.id == bill_id)
    return await fetch_one(stmt.with_for_update() if lock else stmt)


async def insert_bill(row: Dict[str, Any]) -> Dict[str, Any]:
    return await write_returning(insert(bills).values(id=str(uuid.uuid4()), **row).returning(bills))


async def update_bill(bill_id: str, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return await write_returning(update(bills).where(bills.c.id == bill_id).values(**values).returning(bills))


async def delete_bill(bill_id: str) -> bool:
    return await execute(delete(bills).where(bills.c.id == bill_id)) > 0


# ---------------------------------------------------------------------------------------------------------------- rates
async def list_rates() -> List[Dict[str, Any]]:
    """Newest month first."""
    return await fetch_all(select(exchange_rates).order_by(desc(exchange_rates.c.from_month)))


def _admin_by_email(email_column):
    """Join condition: the admin with this email, any case (admins' emails are unique ignoring case)."""
    return func.lower(admins.c.email) == func.lower(email_column)


async def list_rates_with_names() -> List[Dict[str, Any]]:
    """Every rate, newest month first, with set_by_name (the name of the admin whose email is set_by; None when that
    admin is gone) and changes (how many change rows its month has)."""
    changes = (select(func.count()).select_from(exchange_rate_changes)
               .where(exchange_rate_changes.c.from_month == exchange_rates.c.from_month).scalar_subquery())
    return await fetch_all(
        select(exchange_rates, admins.c.name.label("set_by_name"), changes.label("changes"))
        .select_from(exchange_rates.outerjoin(admins, _admin_by_email(exchange_rates.c.set_by)))
        .order_by(desc(exchange_rates.c.from_month)))


async def rate_changes(month: Optional[date] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """The saved rate changes (of one month, or of all), newest first, each with admin_name (None when that admin is
    gone)."""
    stmt = (select(exchange_rate_changes, admins.c.name.label("admin_name"))
            .select_from(exchange_rate_changes.outerjoin(admins, _admin_by_email(exchange_rate_changes.c.admin_email))))
    if month is not None:
        stmt = stmt.where(exchange_rate_changes.c.from_month == month)
    return await fetch_all(stmt.order_by(desc(exchange_rate_changes.c.changed_at), desc(exchange_rate_changes.c.id))
                           .limit(limit))


async def set_rate(mmk_per_usd: Decimal, from_month: date, admin_id: str,
                   admin_email: str) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """A rate from a month; a rate already set for that month is replaced. Returns (the rate row, the change row saved,
    or None when the month already had this value: then nothing is written).

    One transaction under an advisory lock, so two saves at once run one after the other and each change row's previous
    value is the value the other one saved. The time (the rate's created_at, the change's changed_at) is taken after the
    lock, so the newer change is the one that ran last."""
    async with transaction():
        await execute(select(func.pg_advisory_xact_lock(func.hashtext(_RATES_LOCK))))
        old = await fetch_one(select(exchange_rates).where(exchange_rates.c.from_month == from_month))
        if old is not None and old["mmk_per_usd"] == mmk_per_usd:
            return old, None
        stmt = pg_insert(exchange_rates).values(id=str(uuid.uuid4()), mmk_per_usd=mmk_per_usd, from_month=from_month,
                                                set_by=admin_email, created_at=func.clock_timestamp())
        stmt = stmt.on_conflict_do_update(
            index_elements=["from_month"],
            set_={"mmk_per_usd": stmt.excluded.mmk_per_usd, "set_by": stmt.excluded.set_by,
                  "created_at": stmt.excluded.created_at},
        ).returning(exchange_rates)
        row = await write_returning(stmt)
        change = await write_returning(insert(exchange_rate_changes).values(
            id=str(uuid.uuid4()), from_month=from_month, mmk_per_usd=row["mmk_per_usd"],
            previous_mmk_per_usd=old["mmk_per_usd"] if old is not None else None, admin_id=admin_id,
            admin_email=admin_email, changed_at=row["created_at"], before_history=False,
        ).returning(exchange_rate_changes))
    return row, change
