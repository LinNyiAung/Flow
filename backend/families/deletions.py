"""The record of what family members delete from a family book (book_deletions).

record_deletion is called by the delete routes inside the transaction that deletes the item, so the delete and its record
stand or fall together. It imports sql modules only (never families.service or families.book), so service.overview can
import it.
"""
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sql import book_deletions as deletions_db
from sql.db import in_transaction

ITEM_TYPES = ("entry", "move", "goal", "budget")
SNAPSHOT_VERSION = 1
PAGE_SIZE = 30      # records per page of the list
RECENT_DAYS = 30    # the Family screen's "recently deleted" count


def entry_title(description: Optional[str], sub_category: str) -> str:
    """An entry's title: its stripped description, else its category."""
    return (description or "").strip() or sub_category


async def record_deletion(book_id: str, member_id: str, item_type: str, item_id: str, title: str,
                          amount: Optional[float], currency: Optional[str], snapshot: Dict[str, Any]) -> str:
    """Write the record of a deleted item; returns its id. Must run inside the delete's transaction()."""
    if not in_transaction():
        raise RuntimeError("record_deletion must run inside the transaction that deletes the item")
    if item_type not in ITEM_TYPES:
        raise ValueError(f"unknown item type {item_type!r}")
    deletion_id = str(uuid.uuid4())
    await deletions_db.insert_deletion(
        deletion_id, book_id, member_id, item_type, item_id, title, amount, currency,
        {"version": SNAPSHOT_VERSION, **snapshot})
    return deletion_id


def _item_json(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "item_type": row["item_type"], "title": row["title"], "amount": row["amount"],
            "currency": row["currency"], "deleted_at": row["deleted_at"].isoformat(),
            "deleted_by": {"member_id": row["deleted_by_member_id"], "display_name": row["deleted_by_name"]},
            "snapshot": row["snapshot"]}


async def page(book_id: str, limit: int, before: Optional[str]) -> Dict[str, Any]:
    """One page of the book's records, newest first: {"items", "next_before"}. next_before is the last item's id when the
    page is full, else None. Raises LookupError when before is not a record of this book."""
    cursor = None
    if before is not None:
        cursor = await deletions_db.cursor_of(book_id, before)
        if cursor is None:
            raise LookupError(before)
    rows = await deletions_db.list_page(book_id, limit, cursor)
    items = [_item_json(r) for r in rows]
    return {"items": items, "next_before": items[-1]["id"] if len(items) == limit else None}


async def recent_count(book_id: str, now: datetime) -> int:
    return await deletions_db.count_since(book_id, now - timedelta(days=RECENT_DAYS))
