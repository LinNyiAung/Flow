"""The record of what family members delete from a family book (book_deletions).

record_deletion is called by the delete routes inside the transaction that deletes the item, so the delete and its record
stand or fall together. It imports sql modules only (never families.service or families.book), so service.overview can
import it.
"""
import uuid
from typing import Any, Dict, Optional

from sql import book_deletions as deletions_db
from sql.db import in_transaction
from sql.docs import money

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
