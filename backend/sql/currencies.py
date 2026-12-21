"""The currencies table: the one list of currencies (code, symbol, names, decimals, position, switched on or off, aliases).

The admin editor's writes call `lock_all` first (inside `transaction()`), re-read what it returned, then `insert`,
`update` or `set_order`, so two admins never both pass a check on the same rows.
"""
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, insert as sa_insert, select, update as sa_update

from sql.db import execute, fetch_all, write_returning
from sql.tables import currencies as c

_EDITOR_LOCK = 7_243_202  # held (transaction-level) by every editor write: also orders two inserts of new codes


async def all_rows() -> List[Dict[str, Any]]:
    """Every row, switched-off ones included, in position order."""
    return await fetch_all(select(c).order_by(c.c.position, c.c.code))


async def lock_all() -> List[Dict[str, Any]]:
    """Lock every row (SELECT ... FOR UPDATE, position order) and return them. Call inside `transaction()`."""
    await execute(select(func.pg_advisory_xact_lock(_EDITOR_LOCK)))
    return await fetch_all(select(c).order_by(c.c.position, c.c.code).with_for_update())


async def insert(row: Dict[str, Any]) -> None:
    await execute(sa_insert(c).values(**row))


async def update(code: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Change the given columns of one currency; the new row, or None when there is no such currency."""
    return await write_returning(sa_update(c).where(c.c.code == code).values(**fields).returning(*c.c))


async def set_order(codes: Sequence[str]) -> None:
    """Positions 1..n in the given order."""
    for position, code in enumerate(codes, start=1):
        await execute(sa_update(c).where(c.c.code == code).values(position=position))
