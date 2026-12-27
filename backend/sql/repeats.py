"""Repeating payments (repeats, repeat_beneficiaries): the template of the entries a repeat makes and the schedule it
makes them on. A repeat's id is its first entry's id; its copies carry it as `repeat_id`.

A repeat doc: {_id, book_id, added_by_member_id, type, category_id, main_category, sub_category, main_category_my,
sub_category_my, amount (float), currency, account_id, description, payer_user_id, pay_from_account_id,
config: {frequency, day_of_week, day_of_month, month, day_of_year, end_date}, starts_at (naive datetime),
last_created_date, status, stopped_on, for_whom: [member ids], created_at, updated_at}. Callers pass doc-shaped values;
writes that touch more than one table (insert_repeat, update_repeat) join the caller's transaction() or make their own.
"""
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import delete, exists, func, insert, select, update

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction
from sql.docs import money, row_to_doc, wall_bound
from sql.tables import categories, family_members as fm, repeat_beneficiaries as rb, repeats as r, transactions as t
from tz_utils import as_calendar_date, as_wall_clock

# The names (English and Myanmar) are read from the category, as for entries, so a rename shows at once.
_sub = categories.alias("rp_sub")
_main = categories.alias("rp_main")
_FROM = r.join(_sub, _sub.c.id == r.c.category_id).join(_main, _main.c.id == _sub.c.parent_id)

_CONFIG_FIELDS = ("frequency", "day_of_week", "day_of_month", "month", "day_of_year", "end_date")
_COLUMNS = {c.name for c in r.columns}
_NAME_KEYS = ("main_category", "sub_category", "main_category_my", "sub_category_my")  # read-only, joined from categories


def _select_repeat():
    return select(*r.c, _main.c.name.label("main_category"), _sub.c.name.label("sub_category"),
                  _main.c.name_my.label("main_category_my"), _sub.c.name_my.label("sub_category_my")).select_from(_FROM)


def _plain(value: Any) -> Any:
    return getattr(value, "value", value)  # str enums (type, currency, frequency, status) -> str


def _values(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Doc-shaped fields -> column values (config spread into its columns; for_whom and _id are not columns)."""
    values: Dict[str, Any] = {}
    for key, value in fields.items():
        if key in ("for_whom", "_id"):
            continue
        if key == "config":
            for name in _CONFIG_FIELDS:
                if name in (value or {}):
                    values[name] = as_calendar_date(value[name]) if name == "end_date" else _plain(value[name])
            continue
        if key not in _COLUMNS:
            raise ValueError(f"a repeat has no field {key!r}")
        if key == "amount":
            value = money(value)
        elif key == "starts_at":
            value = as_wall_clock(value)
        elif key in ("last_created_date", "stopped_on"):
            value = as_calendar_date(value)
        values[key] = _plain(value)
    return values


def _doc(row: Dict[str, Any], for_whom: List[str]) -> Dict[str, Any]:
    doc = row_to_doc({k: v for k, v in row.items() if k not in _CONFIG_FIELDS})
    doc["config"] = {name: row[name] for name in _CONFIG_FIELDS}
    doc["for_whom"] = for_whom
    return doc


async def _docs(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Repeat rows -> docs, with who each is for in one query (members in join order, as entries' tags are)."""
    if not rows:
        return []
    tagged = await _tags([row["id"] for row in rows])
    return [_doc(row, tagged.get(row["id"], [])) for row in rows]


async def _tags(repeat_ids: List[str]) -> Dict[str, List[str]]:
    """{repeat_id: [member_id, ...]} in one query, members in join order; repeats with none are left out."""
    if not repeat_ids:
        return {}
    rows = await fetch_all(select(rb.c.repeat_id, rb.c.member_id).select_from(rb.join(fm, fm.c.id == rb.c.member_id))
                           .where(rb.c.repeat_id.in_(list(repeat_ids))).order_by(rb.c.repeat_id, fm.c.joined_at, fm.c.id))
    out: Dict[str, List[str]] = {}
    for row in rows:
        out.setdefault(row["repeat_id"], []).append(row["member_id"])
    return out


async def _set_for_whom(repeat_id: str, member_ids: List[str]) -> None:
    await execute(delete(rb).where(rb.c.repeat_id == repeat_id))
    if member_ids:
        await execute(insert(rb).values([{"repeat_id": repeat_id, "member_id": m} for m in member_ids]))


async def insert_repeat(doc: Dict[str, Any]) -> None:
    """Write the repeat and its for-whom rows. Call inside the caller's transaction() (a first entry that links to it
    is written after it, in the same transaction)."""
    row = _values({k: v for k, v in doc.items() if k != "_id"})
    row["id"] = doc["_id"]
    async with transaction():
        await execute(insert(r).values(**row))
        await _set_for_whom(doc["_id"], list(doc.get("for_whom") or []))


async def get_repeat(repeat_id: str, book_id: str) -> Optional[Dict[str, Any]]:
    row = await fetch_one(_select_repeat().where(r.c.id == repeat_id, r.c.book_id == book_id))
    return (await _docs([row]))[0] if row else None


async def list_repeats(book_id: str) -> List[Dict[str, Any]]:
    """Every repeat of the book, ordered by id."""
    return await _docs(await fetch_all(_select_repeat().where(r.c.book_id == book_id).order_by(r.c.id)))


async def active_for_book(book_id: str) -> List[Dict[str, Any]]:
    """The book's active repeats, ordered by id (the input of the book's repeats run)."""
    return await _docs(await fetch_all(
        _select_repeat().where(r.c.book_id == book_id, r.c.status == "active").order_by(r.c.id)))


async def active_schedules(book_ids: Sequence[str]) -> List[Dict[str, Any]]:
    """What decides when these books' active repeats make their next copy: {_id, book_id, config, starts_at,
    last_created_date} of each, as in its doc. One query for all the books."""
    config = [r.c[name] for name in _CONFIG_FIELDS]
    rows = await fetch_all(select(r.c.id, r.c.book_id, r.c.starts_at, r.c.last_created_date, *config)
                           .where(r.c.book_id.in_(list(book_ids)), r.c.status == "active"))
    return [{"_id": row["id"], "book_id": row["book_id"], "starts_at": row["starts_at"],
             "last_created_date": row["last_created_date"], "config": {name: row[name] for name in _CONFIG_FIELDS}}
            for row in rows]


async def update_repeat(repeat_id: str, book_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Change a repeat from doc-shaped fields (`config` and `for_whom` included); updated_at moves. Returns the
    re-read doc, or None when the book has no such repeat (nothing is written). A re-read doc can be passed back: the
    category name keys (read from the category, not stored) and `book_id` (a repeat never changes book; another
    book's id raises ValueError) are ignored."""
    fields = {k: v for k, v in fields.items() if k not in _NAME_KEYS}
    if "book_id" in fields and fields.pop("book_id") != book_id:
        raise ValueError("a repeat can't move to another book")
    async with transaction():
        values = {**_values(fields), "updated_at": func.now()}
        if await execute(update(r).where(r.c.id == repeat_id, r.c.book_id == book_id).values(**values)) == 0:
            return None
        if "for_whom" in fields:
            await _set_for_whom(repeat_id, list(fields["for_whom"] or []))
    return await get_repeat(repeat_id, book_id)


async def set_pointer(repeat_id: str, last_created: date) -> None:
    """Move the pointer: the date of the last occurrence handled."""
    await execute(update(r).where(r.c.id == repeat_id).values(last_created_date=as_calendar_date(last_created)))


async def set_status(repeat_id: str, book_id: str, status: str, stopped_on: Optional[date],
                     only_if_active: bool = True) -> bool:
    """Set the status and the date it was stopped (or ended) on; True when a row changed. By default only an active
    repeat changes, so of two callers stopping it at once one gets True."""
    stmt = update(r).where(r.c.id == repeat_id, r.c.book_id == book_id)
    if only_if_active:
        stmt = stmt.where(r.c.status == "active")
    return await execute(stmt.values(status=status, stopped_on=as_calendar_date(stopped_on),
                                     updated_at=func.now())) > 0


async def delete_repeat(repeat_id: str, book_id: str) -> bool:
    """Delete a repeat that makes no more copies (stopped or ended); True when a row went. An active one is left alone,
    also when it became active a moment ago. Its entries and notices stay, linked to nothing (SET NULL); who it was for
    goes with it (CASCADE)."""
    return await execute(delete(r).where(r.c.id == repeat_id, r.c.book_id == book_id, r.c.status != "active")) > 0


async def entry_exists_on(book_id: str, repeat_id: str, start: datetime, end: datetime) -> bool:
    """True when the repeat has a copy dated within [start, end]: an entry with its repeat_id other than the first
    entry (the one with the repeat's own id)."""
    return bool(await fetch_value(select(exists().where(
        t.c.book_id == book_id, t.c.repeat_id == repeat_id, t.c.id != repeat_id,
        t.c.date >= wall_bound(start), t.c.date <= wall_bound(end)))))


async def has_member_tags(member_id: str) -> bool:
    """True when some repeat is for this member."""
    return bool(await fetch_value(select(exists().where(rb.c.member_id == member_id))))
