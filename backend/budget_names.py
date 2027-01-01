"""What the next budget of a renewing one is called.

People name a budget after its time ("December spending", "ဒီဇင်ဘာလ အသုံးစရိတ်", and the ideas' own "Monthly Budget -
Dec 2026"). Copied as it is, January's budget would be called December. next_name moves the month and the year in a name
on, and leaves every name alone that it can't be sure about: a wrong new name is worse than an old one.
"""
import re
from datetime import date
from typing import Collection, NamedTuple, Optional, Tuple

from models import MAX_NAME_LENGTH
from plans.access import MONTHS_MY

_FULL = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
         "December")
_SHORT = tuple(name[:3] for name in _FULL)
_MONTH_OF = {**{n.lower(): i for i, n in enumerate(_SHORT, 1)}, **{n.lower(): i for i, n in enumerate(_FULL, 1)}, "sept": 9,
             **{n: i for i, n in enumerate(MONTHS_MY, 1)}, "ဩဂုတ်": 8}
# Also people's names or everyday words (May Thu, Mar Mar, မေလင်း, "we may need", ဇွန်း "spoon"): a month only when the
# rest of the name is made of _BUDGET_WORDS.
_ALSO_OTHER = {"jan", "march", "mar", "april", "apr", "may", "june", "jun", "august", "aug", "မတ်", "ဧပြီ", "မေ", "ဇွန်"}

_ENGLISH = "|".join(sorted((n for n in _MONTH_OF if n.isascii()), key=len, reverse=True))
_MYANMAR = "|".join(re.escape(n) for n in _MONTH_OF if not n.isascii()).replace("ဝ", "[ဝ၀]")  # ၀ (zero) is often typed for ဝ
_MONTH = re.compile(rf"(?<![A-Za-z])(?:{_ENGLISH})(?![A-Za-z])|{_MYANMAR}", re.IGNORECASE)
_YEAR = re.compile(r"(?<![\d.,])\d{4}(?![\d]|[.,]\d)")  # \d takes Myanmar digits too
_MY_DIGITS = str.maketrans("0123456789", "၀၁၂၃၄၅၆၇၈၉")
_MY_LETTER = re.compile("[\u1000-\u103f\u104c-\u104f]")  # a letter or a vowel sign, not a digit or ၊ ။

_BUDGET_WORDS = re.compile(
    r"\b(?:a|all|and|bills?|budgets?|clothes|costs?|daily|eating|education|expenses?|family|food|for|fuel|fun|general|"
    r"groceries|grocery|health|home|house|household|in|living|main|money|month|monthly|my|of|our|personal|plan|rent|"
    r"savings?|school|shopping|spending|spendings|the|total|transport|transportation|travel|utilities|weekly|year|yearly)\b"
    "|" + "|".join(sorted((
        "အသုံးစရိတ်", "ကုန်ကျစရိတ်", "စားစရိတ်", "စရိတ်", "အသုံး", "သုံးငွေ", "ဘတ်ဂျက်", "အစားအသောက်", "အစားအစာ",
        "စားသောက်", "ဈေးဖိုး", "စျေးဖိုး", "အိမ်", "မိသားစု", "ခရီး", "လစဉ်", "အတွက်", "ငွေ", "ကျောင်း", "ကျန်းမာရေး"),
        key=len, reverse=True)), re.IGNORECASE)
_M, _Y = "\x00", "\x01"  # where the month and the year stood


class _Read(NamedTuple):
    """A name with at most one month and one year in it, and no other number."""
    month: str  # as written; "" without one
    year: str
    shape: str  # the name with _M and _Y in their places

    def fits(self, start: date) -> bool:
        return ((not self.month or _number(self.month) == start.month)
                and (not self.year or int(self.year) == start.year))

    def only_budget_words(self) -> bool:
        """Nothing in the name but the month, the year and words of _BUDGET_WORDS."""
        rest = re.sub(f"{_M}လ?", " ", self.shape).replace(_Y, " ")
        rest = _BUDGET_WORDS.sub(" ", rest)
        return not (re.search(r"\w", rest) or _MY_LETTER.search(rest))

    def named_after_time(self, yearly: bool) -> bool:
        if not self.month:  # "Food 2026"; "Christmas 2026" is a yearly budget's name, not a monthly one's
            return yearly or self.only_budget_words()
        if self.month.lower() not in _ALSO_OTHER:
            return True
        before = self.shape[:self.shape.index(_M)]
        return not _MY_LETTER.match(before[-1:]) and self.only_budget_words()


def _number(month: str) -> int:
    return _MONTH_OF[month.lower().replace("၀", "ဝ")]


def _read(name: str) -> Optional[_Read]:
    months, years = _MONTH.findall(name), _YEAR.findall(name)
    if len(months) > 1 or len(years) > 1 or not (months or years):
        return None
    shape = _YEAR.sub(_Y, _MONTH.sub(_M, name))
    return None if re.search(r"\d", shape) else _Read("".join(months), "".join(years), shape)


def _month_like(old: str, month: int, short: bool) -> str:
    if not old.isascii():
        return MONTHS_MY[month - 1]
    new = (_SHORT if short else _FULL)[month - 1]
    return new.upper() if old.isupper() else new.lower() if old.islower() else new


def next_name(name: str, starts: Collection[date], new_start: date, *, yearly: bool = False,
              before: Optional[Tuple[str, date]] = None) -> Optional[str]:
    """The name for the budget starting on `new_start` after one called `name`, or None to keep the name. `starts`: the
    first days of every budget of the book that has had this name (the finished one's too); the month and the year must
    fit all of them, or the name isn't the time's. `before`: the name and first day of the budget that the finished one
    followed; when only the month or year differs between the two, the name is the time's whatever its other words."""
    read = _read(name)
    if read is None or not all(read.fits(start) for start in starts):
        return None
    earlier = _read(before[0]) if before and before[0] != name else None
    followed = earlier is not None and earlier.shape == read.shape and earlier.fits(before[1])
    if not followed and not read.named_after_time(yearly):
        return None

    short = len(read.month) <= 4 and read.month.lower() not in ("june", "july")
    if read.month.lower() == "may":  # the same long and short: as the one before, else as the ideas write it
        short = len(earlier.month) <= 4 if followed else f"- {_M} {_Y}" in read.shape
    new = read.shape
    if read.month:
        new = new.replace(_M, _month_like(read.month, new_start.month, short))
    if read.year:
        year = str(new_start.year)
        new = new.replace(_Y, year if read.year.isascii() else year.translate(_MY_DIGITS))
    return new if new != name and len(new) <= MAX_NAME_LENGTH else None
