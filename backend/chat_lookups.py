"""What Ko Toe Pwar may look up in a book while he answers (spec: docs/superpowers/specs/2026-12-31-chat-look-ups-design.md):
find_entries lists entries, add_up totals them. Both only read, and the book is the server's: no look-up names one.

The answers are plain text for the model to write from. Every figure in them is worked out here, so it never adds up
entries itself, and each answer says which entries it is about, how many there are and what it leaves out. Nothing but
this module checks the input: what is clear is taken as meant (an empty value as left out, a number as text, a date with a
time), and input the model can correct (a name nobody has, a date that isn't one) gets an answer that says how, marked as
an error. What people typed (descriptions, names) is data: it comes on one line, a description inside quotes, a name
without the | between an entry's fields.

A family's look-ups never read an account or anyone's personal book: they have no `account`, and neither an answer nor an
error mentions one. In a personal book there is no `person` or `added_by`.
"""
import asyncio
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import (Annotated, Any, Callable, Dict, Iterable, List, Literal, Mapping, Optional, Sequence, Set, Tuple,
                    Type)

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, ValidationError

import currency_list
import entry_search
from ai_providers.types import LookupCall, Lookups, ToolSpec
from category_index import Category, CategoryIndex
from families.breakdown import WHOLE_FAMILY, entry_shares
from sql import accounts as accounts_db
from sql import categories as categories_db
from sql import entry_lookups as lookups_db
from sql import families as families_db
from sql.db import shared_reads
from sql.entry_lookups import EntryFilter

MAX_LISTED, DEFAULT_LISTED = 50, 20
MAX_GROUPS = 40
MAX_DESCRIPTION = 120
MAX_ANSWER = 8000
MAX_READING = 2        # look-ups of one question that may read at a time: each holds a connection of the server's pool
_ROOM_FOR_NOTE = 200   # kept free of an answer's lines, for the note that says it was cut
_MAX_NAMED = 8         # categories named when one word covers several

_TYPES = {"spending": "outflow", "income": "inflow"}
_TYPE_NAMES = {v: k for k, v in _TYPES.items()}


class BadInput(Exception):
    """Input the model can correct; the text says how."""


# ------------------------------------------------------------------------------------------------- text
def _one_line(value: Any) -> str:
    """What someone typed, on one line without control characters, cut at MAX_DESCRIPTION characters."""
    text = " ".join(str(value or "").split())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cc")
    return text if len(text) <= MAX_DESCRIPTION else text[:MAX_DESCRIPTION] + "…"


def _name(value: Any) -> str:
    """The name of a member or an account, on one line and without the | that parts the fields of an entry."""
    return _one_line(value).replace("|", "/")


def _quoted(value: Any) -> str:
    """The same inside quotes, which the text itself can't close."""
    return '"' + _one_line(value).replace('"', "'") + '"'


def _key(name: Any) -> str:
    """A name as it is compared: ignoring case and how it is spaced."""
    return " ".join(unicodedata.normalize("NFC", str(name or "")).casefold().split())


def _entries(count: int) -> str:
    return "1 entry" if count == 1 else f"{count:,} entries"


def _cut(text: str) -> str:
    note = "\n(Cut: the answer reached its length limit.)"
    return text if len(text) <= MAX_ANSWER else text[:MAX_ANSWER - len(note)] + note


def _that_fit(head: str, lines: Sequence[str]) -> int:
    """How many of `lines` fit in an answer after `head`."""
    left = MAX_ANSWER - _ROOM_FOR_NOTE - len(head)
    for n, line in enumerate(lines):
        left -= len(line) + 1
        if left < 0:
            return n
    return len(lines)


# ------------------------------------------------------------------------------------------------- the input
_DAY = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})"
                  r"(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:?[0-9]{2})?)?")   # a time: left out


def _given(value: Any) -> Any:
    """A value of a look-up's input as it was meant: without spaces around it, None when nothing is in it."""
    return (value.strip() or None) if isinstance(value, str) else value


def _day(value: Any) -> Optional[date]:
    """A date written YYYY-MM-DD (date.fromisoformat takes other ways to write one too); the date of one with a time."""
    value = _given(value)
    if value is None:
        return None
    written = _DAY.fullmatch(value) if isinstance(value, str) else None
    if written is None:
        raise ValueError("not a date")
    return date.fromisoformat(written[1])


def _storable(text: str) -> str:
    """Refuses what the database can't be asked about: a NUL character, half a surrogate pair."""
    if "\x00" in text:
        raise ValueError("not text")
    text.encode("utf-8")  # UnicodeEncodeError is a ValueError
    return text


Day = Annotated[Optional[date], BeforeValidator(_day)]
Amount = Annotated[Decimal, Field(ge=0, le=Decimal("9999999999999999.99"))]  # what the amount column can hold
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), AfterValidator(_storable)]


class _Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Optional[Annotated[entry_search.SearchText, AfterValidator(_storable)]] = None  # blank: no search
    type: Optional[Literal["spending", "income"]] = None
    category: Optional[Name] = None
    currency: Optional[Name] = None
    min_amount: Optional[Amount] = None
    max_amount: Optional[Amount] = None
    date_from: Day = None
    date_to: Day = None


class _Find(_Filters):
    sort: Optional[Literal["newest", "oldest", "largest"]] = None
    limit: Optional[Annotated[int, Field(ge=1, le=MAX_LISTED)]] = None


class _FindPersonal(_Find):
    account: Optional[Name] = None


class _FindFamily(_Find):
    person: Optional[Name] = None
    added_by: Optional[Name] = None


class _AddPersonal(_Filters):
    account: Optional[Name] = None
    group_by: Optional[Literal["none", "category", "main_category", "month", "day", "account"]] = None


class _AddFamily(_Filters):
    person: Optional[Name] = None
    added_by: Optional[Name] = None
    group_by: Optional[Literal["none", "category", "main_category", "month", "day", "person"]] = None


_MODELS: Dict[Tuple[str, bool], Type[_Filters]] = {
    ("find_entries", False): _FindPersonal, ("find_entries", True): _FindFamily,
    ("add_up", False): _AddPersonal, ("add_up", True): _AddFamily}

# What a refused field should have been; any other is a name.
_A_DATE = "must be a real date written YYYY-MM-DD"
_AN_AMOUNT = "must be a plain number, 0 or more, without a currency or commas"
_HINTS = {"date_from": _A_DATE, "date_to": _A_DATE, "min_amount": _AN_AMOUNT, "max_amount": _AN_AMOUNT,
          "limit": f"must be a whole number from 1 to {MAX_LISTED}",
          "text": "must be plain text of at most 100 characters",
          "type": "must be spending or income", "sort": "must be newest, oldest or largest"}


def _parse(name: str, family: bool, values: Any) -> _Filters:
    model = _MODELS.get((name, family))
    if model is None:
        raise BadInput(f"There is no look-up called {_quoted(name)}. There are: find_entries, add_up.")
    takes = ", ".join(model.model_fields)
    if not isinstance(values, dict):
        raise BadInput(f"{name} takes an object with any of: {takes}.")
    given = {field: _given(value) for field, value in values.items()}
    try:
        asked = model.model_validate({field: value for field, value in given.items() if value is not None})
    except ValidationError as e:
        hints = {**_HINTS, "group_by": "must be none, category, main_category, month, day or "
                                       + ("person" if family else "account")}
        problems = []
        for error in e.errors(include_url=False, include_context=False, include_input=False):
            field = str(error["loc"][0])
            if error["type"] == "extra_forbidden":
                problems.append(f"{_quoted(field)} is not something {name} takes here; it takes: {takes}.")
            else:
                problems.append(f"{field} {hints.get(field, 'must be a name')}.")
        raise BadInput("\n".join(dict.fromkeys(problems))) from None
    if asked.date_from and asked.date_to and asked.date_from > asked.date_to:
        raise BadInput(f"date_from ({asked.date_from}) is after date_to ({asked.date_to}).")
    if asked.min_amount is not None and asked.max_amount is not None and asked.min_amount > asked.max_amount:
        raise BadInput("min_amount is more than max_amount.")
    return asked


# ------------------------------------------------------------------------------------------------- the book
def _member_labels(members: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """Each member's name as the answers write it (by id): their display name, with what tells them apart when it is
    also someone else's (or "Whole family")."""
    names = {m["id"]: _name(m["display_name"]) for m in members}
    used = [_key(n) for n in names.values()] + [_key(WHOLE_FAMILY)]
    out: Dict[str, str] = {}
    taken: Set[str] = set()
    for m in members:
        name, former = names[m["id"]], m["status"] == "former"
        what = "former member" if former else "no app account" if m["kind"] == "placeholder" else m["role"] or "member"
        label = base = f"{name} ({what})" if former or used.count(_key(name)) > 1 else name
        n = 1
        while _key(label) in taken:
            n += 1
            label = f"{base} no. {n}"
        taken.add(_key(label))
        out[m["id"]] = label
    return out


@dataclass(frozen=True)
class _Book:
    """The one book the look-ups of a question read, with what they need to know of it."""
    id: str
    is_family: bool
    members: Tuple[Mapping[str, Any], ...]   # a family's, former ones too, in join order
    member_labels: Mapping[str, str]
    account_names: Mapping[str, str]         # a personal book's, by id; never read for a family
    account_labels: Mapping[str, str]        # the same, saying which are archived

    def member(self, asked: str, or_whole_family: bool = False) -> Optional[str]:
        """The id of the member called `asked`; None for "Whole family", where that is an answer."""
        key, labels = _key(_name(asked)), self.member_labels
        if or_whole_family and key == _key(WHOLE_FAMILY):
            return None
        found = ([i for i in labels if _key(labels[i]) == key]
                 or [m["id"] for m in self.members if _key(_name(m["display_name"])) == key]
                 or [m["id"] for m in self.members if key in _key(_name(m["display_name"]))])
        if len(found) == 1:
            return found[0]
        if found:
            raise BadInput(f"{_quoted(asked)} could be: {', '.join(labels[i] for i in found)}. "
                           "Use one of these names in full.")
        names = ([WHOLE_FAMILY] if or_whole_family else []) + list(labels.values())
        raise BadInput(f"Nobody in this family is called {_quoted(asked)}. The names are: {', '.join(names)}.")

    def accounts(self, asked: str) -> List[str]:
        """The ids of the accounts called `asked`: one name can be an account in each currency, and an archived one."""
        key, names, labels = _key(_name(asked)), self.account_names, self.account_labels
        found = ([i for i in names if _key(names[i]) == key] or [i for i in labels if _key(labels[i]) == key]
                 or [i for i in names if key in _key(names[i])])
        listed = ", ".join(dict.fromkeys(names[i] for i in (found or names)))
        if len({_key(names[i]) for i in found}) == 1:
            return found
        if found:
            raise BadInput(f"{_quoted(asked)} could be any of these accounts: {listed}. Use one name in full.")
        raise BadInput(f"There is no account called {_quoted(asked)}. "
                       + (f"The accounts are: {listed}." if listed else "This book has no accounts yet."))


def _category(index: CategoryIndex, asked: str, type_: Optional[str]) -> Tuple[Set[str], List[str]]:
    """The categories a name covers: the ids of the subs, and the names to say so. A whole name (a main's, a sub's, or
    both as "Main > Sub", English or Myanmar) wins over a part of one. Nothing: (set(), []). The categories of moves are
    never covered, since moves are in no answer; BadInput says so when only they have the name."""
    key = " > ".join(_key(part) for part in asked.split(">"))

    def names(c: Category) -> List[str]:
        return [_key(n) for n in (c.name, c.name_my) if n]

    def in_full(c: Category) -> List[str]:
        main = index.main_of(c.id)
        return [f"{_key(m)} > {_key(s)}" for m, s in ((main.name, c.name), (main.name_my, c.name_my))
                if m and s and c.parent_id is not None]

    def called(cats: List[Category]) -> List[Category]:
        return ([c for c in cats if key in names(c) + in_full(c)]
                or [c for c in cats if any(key in name for name in names(c))])

    every = [c for one in _TYPE_NAMES for c in index.all_of(one)]
    kept = [c for c in every if not index.is_transfer(c.id)]
    # A name of the type asked about first: "gift" as spending is not the income category called exactly that.
    found = called([c for c in kept if c.type == type_]) or called(kept)
    if not found and called(every):
        raise BadInput(f"{_quoted(asked)} is only a category of moves. Moves between accounts are neither spending nor "
                       "income: they are not in these look-ups.")
    mains = {c.id: c for c in found if c.parent_id is None}
    subs = [c for c in found if c.parent_id is not None and c.parent_id not in mains]
    ids = {s.id for m in mains for s in index.subs_of(m, include_hidden=True)} | {s.id for s in subs}
    return ids, list(dict.fromkeys([f"all of {_one_line(m.name)}" for m in mains.values()]
                                   + [_one_line(index.label(s.id)) for s in subs]))


async def _used_categories(book_id: str, index: CategoryIndex) -> str:
    used = [i for i in await lookups_db.used_categories(book_id) if not index.is_transfer(i)]
    by_main: Dict[str, List[str]] = {}
    for main, sub in sorted((index.main_of(i).name, index.get(i).name) for i in used):
        by_main.setdefault(_one_line(main), []).append(_one_line(sub))
    return "\n".join(f"- {main}: {', '.join(subs)}" for main, subs in by_main.items())


# ------------------------------------------------------------------------------------------------- one look-up
@dataclass(frozen=True)
class _Question:
    """A checked look-up: which entries, the same in words, and whose share of them counts (`split`: a person was asked
    for, so the figures are shares; `person` None is then the whole family's own entries)."""
    entries: EntryFilter
    words: str
    split: bool = False
    person: Optional[str] = None


async def _question(book: _Book, asked: _Filters) -> _Question:
    type_ = _TYPES.get(asked.type) if asked.type else None
    person = getattr(asked, "person", None)
    if person or getattr(asked, "group_by", None) == "person":
        if type_ == "inflow":
            raise BadInput("Who it was for is counted for spending only: leave type out, or use spending.")
        type_ = "outflow"
    words = [_TYPE_NAMES[type_] if type_ else "spending and income"]
    values: Dict[str, Any] = {"type_": type_, "date_from": asked.date_from, "date_to": asked.date_to,
                              "min_amount": asked.min_amount, "max_amount": asked.max_amount}

    text = entry_search.clean(asked.text)
    if text:
        values |= {"text": text, "text_amount": entry_search.amount_in(text)}
        words.append(f"with {_quoted(text)} in the description or category"
                     + (" or as the amount" if values["text_amount"] is not None else ""))
    if asked.category:
        index = await categories_db.load_index()
        ids, covers = _category(index, asked.category, type_)
        if not covers:
            used = await _used_categories(book.id, index)
            raise BadInput(f"There is no category called {_quoted(asked.category)}. "
                           + (f"The categories used in this book are:\n{used}" if used else "This book has no entries yet."))
        values["category_ids"] = tuple(sorted(ids))
        more = f" and {len(covers) - _MAX_NAMED} more" if len(covers) > _MAX_NAMED else ""
        words.append(f"category {'; '.join(covers[:_MAX_NAMED])}{more}")
    if asked.currency:
        info = currency_list.get(asked.currency)
        if info is None:
            raise BadInput(f"There is no currency {_quoted(asked.currency)}. The codes are: "
                           f"{', '.join(currency_list.codes())}.")
        values["currency"] = info.code
        words.append(f"in {currency_list.display_code(info.code)}")
    if asked.min_amount is not None:
        words.append(f"amount at least {asked.min_amount:,f}")
    if asked.max_amount is not None:
        words.append(f"amount at most {asked.max_amount:,f}")
    if getattr(asked, "account", None):
        values["account_ids"] = tuple(book.accounts(asked.account))
        words.append("account " + " and ".join(dict.fromkeys(book.account_labels[i] for i in values["account_ids"])))
    member = None
    if person:
        member = book.member(person, or_whole_family=True)
        values |= {"for_member": member} if member else {"whole_family": True}
        words.append(f"for {book.member_labels[member]}" if member else f"for {WHOLE_FAMILY} (nobody in particular)")
    if getattr(asked, "added_by", None):
        values["added_by"] = book.member(asked.added_by)
        words.append(f"added by {book.member_labels[values['added_by']]}")
    if asked.date_from and asked.date_to:
        words.append(str(asked.date_from) if asked.date_from == asked.date_to
                     else f"{asked.date_from} to {asked.date_to}")
    elif asked.date_from or asked.date_to:
        words.append(f"from {asked.date_from} on" if asked.date_from else f"up to {asked.date_to}")
    else:
        words.append("all dates")
    return _Question(EntryFilter(book.id, **values), ", ".join(words), bool(person), member)


# Sums and counts by a key: (currency, type) for the totals, a group's name inside one of those.
Sums = Dict[Any, Tuple[Decimal, int]]


def _add(sums: Sums, key: Any, amount: Decimal, count: int = 1) -> None:
    before = sums.get(key, (Decimal(0), 0))
    sums[key] = (before[0] + amount, before[1] + count)


def _currency_order(code: str) -> Tuple[int, str]:
    """Sorts currencies by the currency list's order, one it doesn't have (added a moment ago) last."""
    codes = currency_list.codes()
    return codes.index(code) if code in codes else len(codes), code


def _in_order(keys: Iterable[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """(currency, type) keys as the answers list them: by currency, spending before income."""
    return sorted(keys, key=lambda k: (_currency_order(k[0]), k[1] != "outflow"))


def _total_lines(totals: Sums) -> List[str]:
    return [f"Total {_TYPE_NAMES[k[1]]}: {currency_list.prompt_amount(totals[k][0], k[0])} ({_entries(totals[k][1])})"
            for k in _in_order(totals)]


_ROUNDED = ("The amounts are shown rounded: added up, the lines can differ a little from the total. The total is the right "
            "figure.")


def _seem_wrong(currency: str, amounts: Iterable[Decimal], total: Decimal) -> bool:
    """Whether the amounts as they are shown don't add up to the total as it is shown."""
    unit = Decimal(1).scaleb(-currency_list.decimals(currency))
    shown = (a.quantize(unit, rounding=ROUND_HALF_UP) for a in amounts)
    return sum(shown, Decimal(0)) != total.quantize(unit, rounding=ROUND_HALF_UP)


async def _totals(f: EntryFilter) -> Sums:
    return {(r["currency"], r["type"]): (r["total"], r["count"]) for r in await lookups_db.totals(f)}


def _split_entries(book: _Book, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> List[Dict[str, Any]]:
    """The entries sql.entry_lookups.shares read, split between who they were for as the "Who we spent on" card splits them
    (families.breakdown.entry_shares): the entry's columns, "amount" (at the currency's precision), "for" and "split"."""
    by_currency: Dict[str, List[Mapping[str, Any]]] = {}
    for values in rows:
        row = dict(zip(columns, values))
        by_currency.setdefault(row["currency"], []).append(row)
    return [{**e["row"], "amount": e["amount"], "for": e["for"], "split": e["split"]}
            for currency, rows in by_currency.items()
            for e in entry_shares(currency, rows, list(book.members)).values()]


# What a look-up gives when it has read what it needs: writes the answer, without the database.
Writer = Callable[[], str]


async def _nothing(book: _Book, words: str) -> Writer:
    span = await lookups_db.first_and_last(book.id)
    if span is None:
        return lambda: "This book has no entries yet."
    return lambda: f"No entries match ({words}). This book's first entry is dated {span[0]}, its last {span[1]}."


# ---- find_entries
def _first(items: List[Dict[str, Any]], sort: str, limit: int) -> List[Dict[str, Any]]:
    """What sql.entry_lookups.entries does, for entries already read, by their "share"."""
    items = sorted(items, key=lambda e: (e["date"], e["created_at"], e["id"]), reverse=sort != "oldest")
    if sort == "largest":
        by_currency: Dict[str, List[Dict[str, Any]]] = {}
        for e in sorted(items, key=lambda e: -e["share"]):
            by_currency.setdefault(e["currency"], []).append(e)
        ranked = [((rank, -len(own), currency), e) for currency, own in by_currency.items() for rank, e in enumerate(own)]
        items = [e for _, e in sorted(ranked, key=lambda r: r[0])]
    return items[:limit]


def _entry_line(book: _Book, entry: Mapping[str, Any], whom: Sequence[str], share_of: Optional[str]) -> str:
    currency = entry["currency"]
    sign = "-" if entry["type"] == "outflow" else "+"
    amount = sign + currency_list.prompt_amount(entry["amount"], currency)
    if share_of and len(whom) > 1:
        amount = (f"{sign}{currency_list.prompt_amount(entry['share'], currency)} ({share_of}'s share of "
                  f"{currency_list.prompt_amount(entry['amount'], currency)})")
    parts = [str(entry["date"].date()), amount, _TYPE_NAMES[entry["type"]],
             f"{_one_line(entry['main_category'])} > {_one_line(entry['sub_category'])}",
             _quoted(entry["description"]) if _one_line(entry["description"]) else "no description"]
    if book.is_family:
        if whom or entry["type"] == "outflow":
            parts.append("for " + (", ".join(book.member_labels[m] for m in whom if m in book.member_labels)
                                   or WHOLE_FAMILY))
        if entry["added_by_member_id"] in book.member_labels:
            parts.append(f"added by {book.member_labels[entry['added_by_member_id']]}")
    else:
        parts.append(f"account {book.account_labels.get(entry['account_id'], 'not known')}")
    return "- " + " | ".join(parts)


async def _find_entries(book: _Book, asked: _Find) -> Writer:
    q = await _question(book, asked)
    sort, limit = asked.sort or "newest", asked.limit or DEFAULT_LISTED
    if q.split:
        columns, rows = await lookups_db.shares(q.entries)
        if not rows:
            return await _nothing(book, q.words)

        def split() -> str:
            found = [{**e, "share": e["split"][q.person]} for e in _split_entries(book, columns, rows)]
            totals: Sums = {}
            for e in found:
                _add(totals, (e["currency"], e["type"]), e["share"])
            listed = _first(found, sort, limit)
            return _found(book, q, sort, totals, listed, {e["id"]: e["for"] for e in listed})
        return split
    totals = await _totals(q.entries)
    if not totals:
        return await _nothing(book, q.words)
    listed = await lookups_db.entries(q.entries, sort, limit)
    whom = await families_db.beneficiaries_for([e["id"] for e in listed]) if book.is_family else {}
    return lambda: _found(book, q, sort, totals, listed, whom)


def _found(book: _Book, q: _Question, sort: str, totals: Sums, listed: List[Dict[str, Any]],
           whom: Mapping[str, Sequence[str]]) -> str:
    """The answer of find_entries: the totals of all matches, and `listed` of them (`whom`: who each was for)."""
    count = sum(n for _, n in totals.values())
    share_of = book.member_labels[q.person] if q.person else None
    head = [f"{_entries(count)} {'matches' if count == 1 else 'match'} ({q.words}).", *_total_lines(totals)]
    if share_of:
        head.append(f"Of an entry for several people, only {share_of}'s share is counted.")
    lines = [(e["currency"], _entry_line(book, e, whom.get(e["id"], ()), share_of)) for e in listed]
    shown = _that_fit("\n".join(head), [line for _, line in lines])
    lines, order = lines[:shown], f"{sort} first"
    if sort == "largest" and len({currency for currency, _ in totals}) > 1:
        order += " in each currency"
        lines.sort(key=lambda line: _currency_order(line[0]))
    if shown < count:
        head.append(f"Listed: {shown:,} of the {count:,}, {order}"
                    + (" (the answer reached its length limit)" if shown < len(listed) else "")
                    + ". The totals above are of all of them.")
    else:
        if any(_seem_wrong(key[0], [e.get("share", e["amount"]) for e in listed if (e["currency"], e["type"]) == key], total)
               for key, (total, _) in totals.items()):
            head.append(_ROUNDED)
        head.append(f"Listed: all of them, {order}.")
    return "\n".join(head + [line for _, line in lines])


# ---- add_up
def _group_name(book: _Book, by: str, row: Mapping[str, Any]) -> str:
    """The name of the group a row is in: a row of sql.entry_lookups.groups, or an entry of the split."""
    if by == "category":
        return f"{_one_line(row['main_category'])} > {_one_line(row['sub_category'])}"
    if by == "main_category":
        return _one_line(row["main_category"])
    if by == "account":
        return book.account_labels.get(row["account_id"], "not known")
    return row.get(by) or str(row["date"].date())[:7 if by == "month" else 10]


def _allowance(sizes: Sequence[int]) -> List[int]:
    """How many of its groups each block may list: MAX_GROUPS in all, the small blocks whole and the rest alike."""
    allowed, left = [0] * len(sizes), MAX_GROUPS
    smallest_first = sorted(range(len(sizes)), key=lambda i: sizes[i])
    for done, i in enumerate(smallest_first):
        allowed[i] = min(sizes[i], left // (len(sizes) - done))
        left -= allowed[i]
    return allowed


# Per (currency, type): the sums of its groups.
Groups = Dict[Tuple[str, str], Sums]


def _group_lines(by: str, groups: Groups) -> Tuple[List[str], bool]:
    """A block per currency and type: its groups, largest first (months and days by date), and one line for the smallest
    ones when there are too many. And whether rounding makes the lines of a block seem not to add up to its total."""
    lines, rounded = [], False
    in_date_order = by in ("month", "day")
    title = "who it was for" if by == "person" else by.replace("_", " ")
    keys = _in_order(groups)
    for key, allowed in zip(keys, _allowance([len(groups[k]) for k in keys])):
        currency, type_ = key
        ranked = sorted(groups[key].items(), key=lambda g: (-g[1][0], g[0]))
        kept, rest = ranked[:allowed], ranked[allowed:]
        lines.append(f"{_TYPE_NAMES[type_].capitalize()} in {currency_list.display_code(currency)} by {title}, "
                     + (f"the {len(kept)} largest of {len(ranked)}, " if rest else "")
                     + ("in date order:" if in_date_order else "largest first:"))
        for name, (total, count) in sorted(kept) if in_date_order else kept:
            lines.append(f"- {name}: {currency_list.prompt_amount(total, currency)} ({_entries(count)})")
        others = sum((g[1][0] for g in rest), Decimal(0))
        amounts = [g[1][0] for g in kept] + [others]
        rounded |= _seem_wrong(currency, amounts, sum(amounts, Decimal(0)))
        if rest:
            total, count = others, sum(g[1][1] for g in rest)
            lines.append(f"- others ({len(rest)} smaller, together): {currency_list.prompt_amount(total, currency)} "
                         f"({_entries(count)})")
    return lines, rounded


async def _add_up(book: _Book, asked: _Filters) -> Writer:
    q = await _question(book, asked)
    by = asked.group_by or "none"
    if q.split or by == "person":
        columns, rows = await lookups_db.shares(q.entries)
        return (lambda: _added_up_split(book, q, by, columns, rows)) if rows else await _nothing(book, q.words)
    totals: Sums = {}
    groups: Groups = {}
    if by == "none":
        totals = await _totals(q.entries)
    else:
        for row in await lookups_db.groups(q.entries, by):
            key = (row["currency"], row["type"])
            _add(totals, key, row["total"], row["count"])
            _add(groups.setdefault(key, {}), _group_name(book, by, row), row["total"], row["count"])
    return (lambda: _added_up(book, q, by, totals, groups)) if totals else await _nothing(book, q.words)


def _added_up_split(book: _Book, q: _Question, by: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """add_up when it matters who the entries were for: one person's shares, or everybody's as the groups."""
    totals: Sums = {}
    groups: Groups = {}
    for e in _split_entries(book, columns, rows):
        key = (e["currency"], e["type"])
        split = {q.person: e["split"][q.person]} if q.split else e["split"]
        counted = sum(split.values(), Decimal(0))
        _add(totals, key, counted)
        if by == "person":
            for member, share in split.items():
                _add(groups.setdefault(key, {}), book.member_labels[member] if member else WHOLE_FAMILY, share)
        elif by != "none":
            _add(groups.setdefault(key, {}), _group_name(book, by, e), counted)
    return _added_up(book, q, by, totals, groups)


def _added_up(book: _Book, q: _Question, by: str, totals: Sums, groups: Groups) -> str:
    """The answer of add_up."""
    head = [f"{_entries(sum(n for _, n in totals.values()))} added up ({q.words}).", *_total_lines(totals)]
    if q.person:
        head.append(f"Of an entry for several people, only {book.member_labels[q.person]}'s share is counted.")
    elif by == "person" and not q.split:
        head.append(f"An entry for several people is split between them; {WHOLE_FAMILY} is what was for nobody in "
                    "particular.")
    lines, rounded = _group_lines(by, groups)
    if rounded:
        head.append(_ROUNDED)
    shown = _that_fit("\n".join(head), lines)
    if shown < len(lines):
        lines = lines[:shown] + [f"(Cut: the answer reached its length limit, {len(lines) - shown} more lines are not "
                                 "shown. The totals above are of everything.)"]
    return "\n".join(head + lines)


# ------------------------------------------------------------------------------------------------- what the model sees
def _specs(family: bool) -> Tuple[ToolSpec, ToolSpec]:
    """The look-ups of a personal or a family book. Limits are in the descriptions, not in schema keywords (minimum,
    maximum ...): the provider doesn't hold the model to the schema, _parse does and says what is wrong. Nothing of the
    book itself is in a schema."""
    def text(description: str, **more: Any) -> dict:
        return {"type": "string", "description": description, **more}

    filters = {
        "text": text("Words to find in the description or the category name (English or Myanmar), or an exact amount. "
                     "Account names are not searched" + ("." if family else ": use account for those.")),
        "type": text("Only spending or only income. Leave out for both.", enum=list(_TYPES)),
        "category": text("A main or sub category, in English or Myanmar. Part of a name covers every category with it."),
        "currency": text("Only entries in this currency.", enum=list(currency_list.codes())),
        "min_amount": {"type": "number", "description": "Only entries of at least this amount (the whole entry's), as a "
                                                        "plain number."},
        "max_amount": {"type": "number", "description": "Only entries of at most this amount (the whole entry's), as a "
                                                        "plain number."},
        "date_from": text("First day, YYYY-MM-DD, included. Leave out both dates for all time.", format="date"),
        "date_to": text("Last day, YYYY-MM-DD, included.", format="date"),
    }
    if family:
        filters |= {
            "person": text("Only spending for this family member, by name, counting only their share of what was for "
                           f"several people. \"{WHOLE_FAMILY}\" is what was for nobody in particular."),
            "added_by": text("Only entries this family member recorded, by name."),
        }
        book, own_group = "the family book", "person"
    else:
        filters["account"] = text("Only entries on this account, by its name.")
        book, own_group = "the person's own book", "account"
    left_out = ("Moves of money between accounts and wallets are neither spending nor income: they are never included "
                "here.")
    find = ToolSpec(
        "find_entries",
        f"List single entries of {book}. Use it to find a particular entry, when something was last bought or paid, the "
        "largest ones, or what is behind a total. It answers how many entries match, their exact totals over all "
        f"matches, and the first of them. For totals, comparisons or a breakdown use add_up. {left_out}",
        {"type": "object", "required": [], "properties": filters | {
            "sort": text("Which entries to list first; newest when left out.", enum=["newest", "oldest", "largest"]),
            "limit": {"type": "integer", "description": f"How many entries to list, 1 to {MAX_LISTED}; {DEFAULT_LISTED} "
                                                        "when left out. The totals always cover every match."}}})
    add = ToolSpec(
        "add_up",
        f"Exact totals of {book} for any dates and filters, in one sum per currency or in groups. Use it for how much was "
        "spent or earned, on what, in which month, and to compare periods (one look-up for each period). Never add up "
        f"entries yourself. It lists at most {MAX_GROUPS} groups and sums the smaller ones in one line. {left_out}",
        {"type": "object", "required": [], "properties": filters | {
            "group_by": text("A total for each of these too; none when left out."
                             + (" person is who the spending was for." if family else ""),
                             enum=["none", "category", "main_category", "month", "day", own_group])}})
    return find, add


async def _run(book: _Book, reading: asyncio.Semaphore, name: str, values: Any) -> Tuple[str, bool]:
    try:
        asked = _parse(name, book.is_family, values)
        async with reading, shared_reads():
            write = await (_find_entries if name == "find_entries" else _add_up)(book, asked)
        # With the connection given back, and in a thread: splitting 20,000 entries takes a few tenths of a second.
        return _cut(await asyncio.to_thread(write)), False
    except BadInput as e:
        return _cut(str(e)), True


async def lookups_for(book_id: str, max_rounds: int) -> Lookups:
    """The look-ups of one question about `book_id`, which the caller has checked the person may read."""
    async with shared_reads():
        family = await families_db.family_for_book(book_id)
        members = await families_db.list_members(family["id"]) if family else []
        accounts = [] if family else await accounts_db.list_accounts(book_id)
    names = {a["_id"]: _name(a["name"]) for a in accounts}
    book = _Book(book_id, family is not None, tuple(members), _member_labels(members), names,
                 {a["_id"]: names[a["_id"]] + (" (archived)" if a["archived_at"] else "") for a in accounts})

    reading = asyncio.Semaphore(MAX_READING)

    async def run(name: str, values: dict) -> Tuple[str, bool]:
        return await _run(book, reading, name, values)

    return Lookups(specs=_specs(book.is_family), run=run, max_rounds=max_rounds)


def period_of(calls: Sequence[LookupCall]) -> Tuple[Optional[date], Optional[date]]:
    """The dates a round of look-ups is about, for the person who waits: those of all its calls (one end may be None),
    or (None, None) when they differ or can't be read. A call without dates is about all time."""
    periods = set()
    for call in calls:
        values = call.input if isinstance(call.input, dict) else {}
        try:
            start, end = _day(values.get("date_from")), _day(values.get("date_to"))
        except ValueError:
            return None, None
        periods.add((None, None) if start and end and start > end else (start, end))
    return periods.pop() if len(periods) == 1 else (None, None)
