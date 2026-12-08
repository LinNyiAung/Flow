"""Turning what a request names (a category id, or English names from an older app) into a category of the list.

One resolver for entries and budget lines. Errors are 422 with `{"code": "unknown_category" | "category_hidden",
"message": ...}`; the app reads the code.
"""
from typing import Collection, Optional

from fastapi import HTTPException, status

from category_index import Category, CategoryIndex


def category_refusal(code: str, message: str, prefix: str = "") -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                         detail={"code": code, "message": f"{prefix}{message}"})


def pick_category(index: CategoryIndex, type_: str, category_id: Optional[str], main: Optional[str],
                  sub: Optional[str], prefix: str = "", *, noun: str = "transactions", allow_main: bool = False,
                  keep: Collection[str] = ()) -> Category:
    """The category a NEW entry or budget line (or a changed one) goes in. `category_id` wins over the names, which are
    resolved for older apps. 422 unknown_category when it is not a category of this type (a sub; with `allow_main` a
    main too, and a blank sub then means the main), 422 category_hidden when it is hidden (or its main is) -- unless its
    id is in `keep` (what an edited entry or budget already has)."""
    if category_id:
        found = index.get(category_id)
        what = f"category_id '{category_id}'"
    else:
        if not (main and main.strip()):
            raise category_refusal("unknown_category", f"A category is needed for {type_} {noun}", prefix)
        has_sub = bool(sub and sub.strip())
        found = index.resolve(type_, main, sub, keep) if main and (has_sub or allow_main) else None
        what = f"category '{main} / {sub}'" if has_sub or not allow_main else f"category '{main}'"
    if found is not None and found.type == type_ and found.id in keep:
        return found  # what an edited entry or budget already has stays, even hidden or a built-in transfer category
    is_main = found is not None and found.parent_id is None
    if found is None or found.type != type_ or (is_main and not allow_main) or index.is_transfer(found.id):
        raise category_refusal("unknown_category", f"Unknown {what} for {type_} {noun}", prefix)
    if not index.selectable(found.id):
        raise category_refusal("category_hidden", f"The category '{index.label(found.id)}' is hidden", prefix)
    return found
