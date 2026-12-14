"""The currencies table: the one list of currencies (code, symbol, names, decimals, position, switched on or off, aliases)."""
from typing import Any, Dict, List

from sqlalchemy import select

from sql.db import fetch_all
from sql.tables import currencies as c


async def all_rows() -> List[Dict[str, Any]]:
    """Every row, switched-off ones included, in position order."""
    return await fetch_all(select(c).order_by(c.c.position, c.c.code))
