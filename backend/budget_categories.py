"""Budget line categories: one key and one display label for every reader.

A budget line is stored with the id of its category (`category_id`: a main for a main-only line, else a sub); its names
are read from the category list, so a rename shows on every line at once. This module is the only place that joins the
names into the "Main - Sub" label or splits that label back (the AI still answers in the label shape).
"""
from typing import Any, Dict, Mapping, Optional, Tuple

from category_index import Category, CategoryIndex

SEPARATOR = " - "


def allocation_key(cat: Mapping) -> str:
    """What identifies a budget line: its category id (a main's for a main-only line, a sub's otherwise)."""
    return cat["category_id"]


def allocation_label(cat: Mapping) -> str:
    """"Main - Sub" for a sub line, "Main" for a main-only line (from the line's current names)."""
    sub = cat.get("sub_category") or None
    return f"{cat['main_category']}{SEPARATOR}{sub}" if sub else cat["main_category"]


def is_main_line(cat: Mapping) -> bool:
    """A main-only line: its category is a main (it counts every sub of that main)."""
    return cat["category_id"] == cat["main_category_id"]


def line_fields(index: CategoryIndex, category: Category) -> Dict[str, Any]:
    """What a budget line carries for its category: the ids and the current names in both languages."""
    main = index.main_of(category.id)
    is_sub = category.parent_id is not None
    return {"category_id": category.id, "main_category_id": main.id, "main_category": main.name,
            "sub_category": category.name if is_sub else None, "main_category_my": main.name_my,
            "sub_category_my": category.name_my if is_sub else None}


def split_legacy_label(text: str) -> Tuple[str, Optional[str]]:
    """Split a "Main - Sub" label on its first " - " -> (main, sub); a label without one -> (text, None)."""
    main, sep, sub = text.partition(SEPARATOR)
    return (main, sub) if sep else (text, None)
