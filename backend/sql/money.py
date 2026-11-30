"""Money records for the admin Money tab: the plan prices the payments are worked out from, and the payments."""
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import insert, select

from sql.db import fetch_all, write_returning
from sql.tables import payments, plan_settings


async def load_prices() -> Dict[str, Dict[str, Optional[int]]]:
    """{plan: {"monthly": kyat | None, "yearly": kyat | None}} from plan_settings."""
    rows = await fetch_all(select(plan_settings.c.plan, plan_settings.c.price_monthly_mmk,
                                  plan_settings.c.price_yearly_mmk))
    return {r["plan"]: {"monthly": r["price_monthly_mmk"], "yearly": r["price_yearly_mmk"]} for r in rows}


async def insert_payment(row: Dict[str, Any]) -> Dict[str, Any]:
    """Insert one payment (joins the open transaction() when there is one) and return it. `id` is made when missing."""
    values = {"id": str(uuid.uuid4()), **row}
    return await write_returning(insert(payments).values(**values).returning(payments))
