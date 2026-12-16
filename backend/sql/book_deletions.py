"""What family members deleted from a family book (book_deletions): append-only, so there is no update or delete here.

Rows come back as plain dicts with `id`. Every helper joins the caller's transaction() when inside one.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, insert, or_, select

from sql.db import execute, fetch_all, fetch_one, fetch_value
from sql.docs import money
from sql.tables import book_deletions as bd, family_members as fm


async def insert_deletion(deletion_id: str, book_id: str, member_id: str, item_type: str, item_id: str, title: str,
                          amount: Optional[float], currency: Optional[str], snapshot: Dict[str, Any]) -> None:
    await execute(insert(bd).values(
        id=deletion_id, book_id=book_id, deleted_by_member_id=member_id, item_type=item_type, item_id=item_id,
        title=title, amount=money(amount), currency=currency, snapshot=snapshot))


async def cursor_of(book_id: str, deletion_id: str) -> Optional[Tuple[datetime, str]]:
    """The paging key (deleted_at, id) of a record of this book, or None when it isn't one."""
    row = await fetch_one(select(bd.c.deleted_at, bd.c.id).where(bd.c.id == deletion_id, bd.c.book_id == book_id))
    return (row["deleted_at"], row["id"]) if row else None


async def list_page(book_id: str, limit: int, before: Optional[Tuple[datetime, str]]) -> List[Dict[str, Any]]:
    """The book's records, newest first (deleted_at, id), after `before` when given, each with the member's current name
    as deleted_by_name."""
    stmt = (select(bd, fm.c.display_name.label("deleted_by_name"))
            .join(fm, fm.c.id == bd.c.deleted_by_member_id)
            .where(bd.c.book_id == book_id))
    if before is not None:
        at, last_id = before
        stmt = stmt.where(or_(bd.c.deleted_at < at, and_(bd.c.deleted_at == at, bd.c.id < last_id)))
    stmt = stmt.order_by(bd.c.deleted_at.desc(), bd.c.id.desc()).limit(limit)
    rows = await fetch_all(stmt)
    for r in rows:
        if r["amount"] is not None:
            r["amount"] = float(r["amount"])
    return rows


async def count_since(book_id: str, since: datetime) -> int:
    return int(await fetch_value(select(func.count()).select_from(bd).where(bd.c.book_id == book_id,
                                                                            bd.c.deleted_at > since)) or 0)
