"""Which budget alerts were sent (budget_alerts): one row per (budget, line, level), where line is a line's category id
or '' for the whole budget and level is 80 or 100."""
from typing import Sequence

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert

from sql.db import execute
from sql.tables import budget_alerts as al


async def claim(budget_id: str, line: str, level: int) -> bool:
    """Record the alert as sent; True only when this call inserted the row (two callers at once: one gets True)."""
    stmt = (pg_insert(al).values(budget_id=budget_id, line=line, level=level)
            .on_conflict_do_nothing(index_elements=[al.c.budget_id, al.c.line, al.c.level]))
    return await execute(stmt) > 0


async def release(budget_id: str, line: str, level: int) -> None:
    """Forget one alert (this level of this line only), so it can be claimed and sent again."""
    await execute(delete(al).where(al.c.budget_id == budget_id, al.c.line == line, al.c.level == level))


async def clear(budget_id: str, lines: Sequence[str]) -> None:
    """Forget the alerts of these lines ('' is the whole budget), so they can be sent again."""
    if lines:
        await execute(delete(al).where(al.c.budget_id == budget_id, al.c.line.in_(list(lines))))
