"""Transaction categories (table `categories`: mains and subs in one table, each with a permanent id).

`get_categories_doc` still returns the document shape callers use until they move to ids:
{"_id": "outflow", "categories": [{"main_category": ..., "sub_categories": [...]}, ...]}, visible categories only.
"""
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import func, insert, select

from category_index import CategoryIndex
from category_defaults import DEFAULT_TREE, TRANSFER_ICON, TRANSFER_KEYS, TRANSFER_MAIN_NAME, TRANSFER_SUB_NAME
from sql.db import fetch_all, fetch_value, transaction
from sql.docs import categories_docs, category_rows
from sql.tables import categories


async def load_index() -> CategoryIndex:
    """The whole category list in one query. Never cached across requests: an admin change shows at once everywhere."""
    return CategoryIndex(await fetch_all(select(categories)))


async def get_categories_doc(tx_type: str) -> Optional[Dict[str, Any]]:
    rows = await fetch_all(select(categories).where(categories.c.type == tx_type))
    return categories_docs(rows).get(tx_type)


def _transfer_rows(type_: str, main_position: int) -> list:
    main_id = str(uuid.uuid4())
    main_key = TRANSFER_KEYS[type_].split("/")[0]
    return [
        {"id": main_id, "type": type_, "parent_id": None, "name": TRANSFER_MAIN_NAME, "position": main_position,
         "icon": TRANSFER_ICON, "key": main_key},
        {"id": str(uuid.uuid4()), "type": type_, "parent_id": main_id, "name": TRANSFER_SUB_NAME, "position": 0,
         "icon": None, "key": TRANSFER_KEYS[type_]},
    ]


async def seed_default_categories() -> bool:
    """Insert the default tree and the transfer categories if the table is empty. Never changes existing rows.
    Returns True if seeded."""
    if await fetch_value(select(func.count()).select_from(categories)):
        return False
    rows = []
    for type_, mains in DEFAULT_TREE.items():
        rows += category_rows(type_, mains)
        rows += _transfer_rows(type_, len(mains))
    async with transaction() as conn:
        await conn.execute(insert(categories), rows)
    return True
