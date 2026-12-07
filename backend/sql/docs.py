"""Convert between PostgreSQL rows and the document shapes the backend code uses.

The rest of the backend was written against MongoDB documents ("_id", a nested
"recurrence" dict, an embedded "category_budgets" list, ...). These helpers keep that
shape so business logic stays unchanged while storage moves to normalized tables.
Money comes back as float (what the code and API expect) and is written as exact
NUMERIC. Transaction dates are written as naive wall-clock datetimes and calendar dates as dates (tz_utils).
"""
import uuid
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Iterable, List, Optional

from tz_utils import as_calendar_date, as_wall_clock

_CENT = Decimal("0.01")


def wall_bound(value: Optional[datetime]) -> Optional[datetime]:
    """A bound on transaction dates (local date-times, no timezone) as a naive datetime: an aware value keeps its clock
    fields. A plain date is refused: as a bound it would mean its 00:00 (use tz_utils.day_bounds for whole days)."""
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise TypeError(f"transaction dates are bounded by date-times, not {value!r}")
    return value.replace(tzinfo=None)


def money(value: Any) -> Optional[Decimal]:
    """float/int/str -> Decimal rounded to cents (for NUMERIC(18,2) columns)."""
    if value is None:
        return None
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _plain(value: Any) -> Any:
    return float(value) if isinstance(value, Decimal) else value


def row_to_doc(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Generic: id -> _id, Decimal -> float."""
    if row is None:
        return None
    doc = {("_id" if k == "id" else k): _plain(v) for k, v in row.items()}
    return doc


def rows_to_docs(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [row_to_doc(r) for r in rows]


# ---------------------------------------------------------------- transactions
_RECURRENCE_COLUMNS = {
    "recurrence_enabled", "recurrence_frequency", "recurrence_day_of_week", "recurrence_day_of_month",
    "recurrence_month", "recurrence_day_of_year", "recurrence_end_date", "recurrence_last_created_date",
    "parent_transaction_id",
}


def transaction_doc(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    doc = {("_id" if k == "id" else k): _plain(v) for k, v in row.items() if k not in _RECURRENCE_COLUMNS}
    frequency = row.get("recurrence_frequency")
    config = None
    if frequency:
        config = {
            "frequency": frequency,
            "day_of_week": row.get("recurrence_day_of_week"),
            "day_of_month": row.get("recurrence_day_of_month"),
            "month": row.get("recurrence_month"),
            "day_of_year": row.get("recurrence_day_of_year"),
            "end_date": row.get("recurrence_end_date"),
        }
    doc["recurrence"] = {
        "enabled": bool(row.get("recurrence_enabled")),
        "config": config,
        "last_created_date": row.get("recurrence_last_created_date"),
        "parent_transaction_id": row.get("parent_transaction_id"),
    }
    return doc


def recurrence_columns(recurrence: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Flatten a recurrence dict into transaction columns (missing -> not recurring)."""
    recurrence = recurrence or {}
    config = recurrence.get("config") or {}
    return {
        "recurrence_enabled": bool(recurrence.get("enabled")) and bool(config.get("frequency")),
        "recurrence_frequency": config.get("frequency"),
        "recurrence_day_of_week": config.get("day_of_week"),
        "recurrence_day_of_month": config.get("day_of_month"),
        "recurrence_month": config.get("month"),
        "recurrence_day_of_year": config.get("day_of_year"),
        "recurrence_end_date": as_calendar_date(config.get("end_date")),
        "recurrence_last_created_date": as_calendar_date(recurrence.get("last_created_date")),
        "parent_transaction_id": recurrence.get("parent_transaction_id"),
    }


def transaction_row(doc: Dict[str, Any]) -> Dict[str, Any]:
    row = {("id" if k == "_id" else k): v for k, v in doc.items() if k != "recurrence"}
    row["amount"] = money(row.get("amount"))
    if "date" in row:
        row["date"] = as_wall_clock(row["date"])
    row.update(recurrence_columns(doc.get("recurrence")))
    return row


# ---------------------------------------------------------------- budgets
_BUDGET_MONEY = ("total_budget", "total_spent", "remaining_budget")


def budget_doc(row: Optional[Dict[str, Any]], allocations: Iterable[Dict[str, Any]] = ()) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    doc = row_to_doc(row)
    doc["category_budgets"] = [
        {
            "category_id": a["category_id"],
            "main_category_id": a["main_category_id"],
            "main_category": a["main_category"],
            "sub_category": a["sub_category"],
            "main_category_my": a["main_category_my"],
            "sub_category_my": a["sub_category_my"],
            "allocated_amount": _plain(a["allocated_amount"]),
            "spent_amount": _plain(a["spent_amount"]),
            "percentage_used": _plain(a["percentage_used"]),
            "is_exceeded": a["is_exceeded"],
        }
        for a in sorted(allocations, key=lambda a: a["position"])
    ]
    return doc


def budget_row(doc: Dict[str, Any]) -> Dict[str, Any]:
    row = {("id" if k == "_id" else k): v for k, v in doc.items() if k != "category_budgets"}
    for key in _BUDGET_MONEY:
        if key in row:
            row[key] = money(row[key])
    for key in ("start_date", "end_date"):
        if key in row:
            row[key] = as_calendar_date(row[key])
    if row.get("percentage_used") is not None:
        row["percentage_used"] = Decimal(str(round(float(row["percentage_used"]), 2)))
    return row


def allocation_rows(budget_id: str, category_budgets: Iterable[Any]) -> List[Dict[str, Any]]:
    rows = []
    for position, cat in enumerate(category_budgets or []):
        cat = cat.model_dump() if hasattr(cat, "model_dump") else dict(cat)
        if not cat.get("category_id"):
            raise ValueError("a budget line needs its category_id")  # the name columns alone would leave it unlinked
        rows.append({
            "budget_id": budget_id,
            "position": position,
            "category_id": cat["category_id"],
            "main_category": cat.get("main_category"),  # still written with the id (dropped later)
            "sub_category": (cat.get("sub_category") or "").strip() or None,  # blank / whitespace-only -> NULL
            "allocated_amount": money(cat.get("allocated_amount") or 0),
            "spent_amount": money(cat.get("spent_amount") or 0),
            "percentage_used": Decimal(str(round(float(cat.get("percentage_used") or 0), 2))),
            "is_exceeded": bool(cat.get("is_exceeded")),
        })
    return rows


# ---------------------------------------------------------------- insights
_TOKEN_COLUMNS = ("input_tokens", "output_tokens", "total_tokens")
_INSIGHT_BOUNDS = ("week_start", "week_end", "month_start", "month_end")  # calendar dates


def insight_doc(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    doc = {("_id" if k == "id" else k): _plain(v) for k, v in row.items() if k not in _TOKEN_COLUMNS}
    if any(row.get(k) is not None for k in _TOKEN_COLUMNS):
        doc["token_usage"] = {k: row.get(k) or 0 for k in _TOKEN_COLUMNS}
    return doc


def insight_row(doc: Dict[str, Any]) -> Dict[str, Any]:
    row = {("id" if k == "_id" else k): v for k, v in doc.items() if k not in ("token_usage", "is_reused")}
    for key in _INSIGHT_BOUNDS:
        if key in row:
            row[key] = as_calendar_date(row[key])
    usage = doc.get("token_usage") or {}
    for k in _TOKEN_COLUMNS:
        if k in usage:
            row[k] = usage[k]
    return row


# ---------------------------------------------------------------- categories
def categories_docs(rows: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Category rows -> {"inflow": {"_id": "inflow", "categories": [main, ...]}, ...}, a main being {"id", "main_category",
    "name_my", "icon", "sub_categories": [str], "subs": [{"id", "name", "name_my"}]}.
    Only what a person can pick: hidden categories, the subs of a hidden main and the built-in transfer categories are
    left out, and so is a main left with no visible sub."""
    from category_index import CategoryIndex
    rows = list(rows)
    index = CategoryIndex(rows)
    docs: Dict[str, Dict[str, Any]] = {}
    for type_ in sorted({r["type"] for r in rows}):
        mains = []
        for m in index.tree(type_, include_hidden=False):
            subs = [s for s in index.subs_of(m.id) if index.selectable(s.id)]
            if subs:
                mains.append({"id": m.id, "main_category": m.name, "name_my": m.name_my, "icon": m.icon,
                              "sub_categories": [s.name for s in subs],
                              "subs": [{"id": s.id, "name": s.name, "name_my": s.name_my} for s in subs]})
        if mains:
            docs[type_] = {"_id": type_, "categories": mains}
    return docs


def category_rows(type_: str, mains: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A default tree of one type ([{name, key, icon, subs: [{name, key}]}]) -> rows with fresh ids, mains first."""
    rows = []
    for mi, main in enumerate(mains):
        main_id = str(uuid.uuid4())
        rows.append({"id": main_id, "type": type_, "parent_id": None, "name": main["name"], "position": mi,
                     "icon": main.get("icon"), "key": main.get("key")})
        for si, sub in enumerate(main["subs"]):
            rows.append({"id": str(uuid.uuid4()), "type": type_, "parent_id": main_id, "name": sub["name"],
                         "position": si, "icon": None, "key": sub.get("key")})
    return rows
