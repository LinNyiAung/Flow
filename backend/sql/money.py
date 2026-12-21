"""Money records for the admin Money tab: the plan prices, the payments, the bills and the dollar-to-kyat rates."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import case, cast, delete, desc, func, insert, nullsfirst, select, true, update, Date
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ai_providers.features import PROVIDERS as AI_PROVIDERS  # ai_providers never imports sql.money: no cycle
from money_per_plan import ROWS as PER_PLAN_ROWS  # pure (no database): no import cycle
from renew_rule import MAX_MONTHS as RENEW_MAX_MONTHS  # pure (no database): no import cycle
from sql import users as users_db
from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.growth import covers
from sql.tables import (admins, ai_usage, bills, books, exchange_rate_changes, exchange_rates, family_members, payments,
                        plan_periods, plan_settings, users)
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


async def payments_between(start: datetime, end: datetime) -> List[Dict[str, Any]]:
    """The payments with paid_at in [start, end), oldest first, for the bookkeeping file. No person field (user id or
    email) is selected: the file holds none (R13)."""
    return await fetch_all(select(payments.c.id, payments.c.plan, payments.c.months, payments.c.amount_mmk,
                                  payments.c.list_price_mmk, payments.c.source, payments.c.paid_at)
                           .where(payments.c.paid_at >= start, payments.c.paid_at < end)
                           .order_by(payments.c.paid_at, payments.c.id))


async def latest_paid_payments(user_ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """{user_id: {plan, months, amount_mmk, paid_at}}: each person's newest payment (by paid_at) over 0 Ks of 1 to 36
    months, the one Renew as before repeats (renew_rule.offer). People with none are left out."""
    if not user_ids:
        return {}
    p = payments.c
    rows = await fetch_all(select(p.user_id, p.plan, p.months, p.amount_mmk, p.paid_at)
                           .where(p.user_id.in_(list(user_ids)), p.amount_mmk > 0,
                                  p.months.between(1, RENEW_MAX_MONTHS))
                           .distinct(p.user_id).order_by(p.user_id, p.paid_at.desc(), p.id.desc()))
    return {r["user_id"]: {k: r[k] for k in ("plan", "months", "amount_mmk", "paid_at")} for r in rows}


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


async def ai_cost_by_provider(start: datetime, end: datetime) -> Dict[str, Decimal]:
    """{provider: dollars} of the AI calls in [start, end): openai, gemini and claude always (0 when none), then any
    other provider name as stored."""
    rows = await fetch_all(select(ai_usage.c.provider, func.sum(ai_usage.c.estimated_cost_usd).label("usd"))
                           .where(ai_usage.c.created_at >= start, ai_usage.c.created_at < end)
                           .group_by(ai_usage.c.provider))
    out = {p: Decimal(0) for p in AI_PROVIDERS}  # openai, gemini, claude
    out.update({r["provider"]: Decimal(r["usd"]) for r in sorted(rows, key=lambda r: r["provider"])})
    return out


# ------------------------------------------------------------------------------- profit per plan (spec section 4, R11)
def _plan_at(person_id, at):
    """Lateral subquery: the plan and source of the period of `person_id` covering the instant `at` (the latest started
    when more than one does); no row when none does."""
    pp = plan_periods.alias("cover")
    return (select(pp.c.plan, pp.c.source).where(pp.c.user_id == person_id, covers(pp, at))
            .order_by(pp.c.starts_at.desc(), pp.c.id.desc()).limit(1).lateral("plan_at"))


def _row_of(plan_at):
    """free / trial / plus / pro from a _plan_at row: a trial period is `trial`; any other period its plan, a gift
    included; no period is `free`."""
    return case((plan_at.c.source == "trial", "trial"), (plan_at.c.plan.is_(None), "free"), else_=plan_at.c.plan)


async def people_by_plan_at(at: datetime) -> Dict[str, int]:
    """{free, trial, plus, pro}: the current accounts (held ones left out) created at or before `at`, each by the
    period covering `at` (R11: gifts on their plan; a trial period is trial; no period is free)."""
    plan_at = _plan_at(users.c.id, at)
    row = _row_of(plan_at)
    rows = await fetch_all(select(row.label("row"), func.count().label("n"))
                           .select_from(users.outerjoin(plan_at, true()))
                           .where(users_db.not_deleted(), users.c.created_at <= at).group_by(row))
    out = {k: 0 for k in PER_PLAN_ROWS}
    out.update({r["row"]: int(r["n"]) for r in rows})
    return out


async def money_in_by_plan(start: datetime, end: datetime) -> Dict[str, int]:
    """{plus, pro}: kyat received with paid_at in [start, end), by payments.plan."""
    rows = await fetch_all(select(payments.c.plan, func.sum(payments.c.amount_mmk).label("mmk"))
                           .where(payments.c.paid_at >= start, payments.c.paid_at < end).group_by(payments.c.plan))
    out = {"plus": 0, "pro": 0}
    out.update({r["plan"]: int(r["mmk"]) for r in rows})
    return out


async def ai_cost_by_plan(start: datetime, end: datetime) -> Dict[str, Decimal]:
    """{free, trial, plus, pro, unlinked}: dollars of the AI calls in [start, end), each under the plan its person had
    at the moment of the call; a family book's call (no person) under its active owner's plan at that moment (R11);
    a call with no person and no active owner is unlinked. Held accounts keep their cost (money never drops rows)."""
    owner = (select(family_members.c.user_id)
             .select_from(books.join(family_members, family_members.c.family_id == books.c.family_id))
             .where(books.c.id == ai_usage.c.book_id, family_members.c.role == "owner",
                    family_members.c.status == "active", family_members.c.user_id.is_not(None))
             .order_by(family_members.c.id).limit(1).scalar_subquery())
    calls = (select(ai_usage.c.created_at, ai_usage.c.estimated_cost_usd.label("usd"),
                    func.coalesce(ai_usage.c.user_id, owner).label("who"))
             .where(ai_usage.c.created_at >= start, ai_usage.c.created_at < end).subquery("calls"))
    plan_at = _plan_at(calls.c.who, calls.c.created_at)
    row = case((calls.c.who.is_(None), "unlinked"), else_=_row_of(plan_at))
    rows = await fetch_all(select(row.label("row"), func.sum(calls.c.usd).label("usd"))
                           .select_from(calls.outerjoin(plan_at, true())).group_by(row))
    out = {k: Decimal(0) for k in (*PER_PLAN_ROWS, "unlinked")}
    out.update({r["row"]: Decimal(r["usd"]) for r in rows})
    return out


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
