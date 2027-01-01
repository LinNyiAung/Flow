"""What the next budget of a renewing one is called.

People name a budget after its time ("December spending", "ဒီဇင်ဘာလ အသုံးစရိတ်", and the ideas' own "Monthly Budget -
Dec 2026"). Copied as it is, January's budget would be called December. next_name moves the month and the year in a name
on, and leaves every name alone that it can't be sure about: a wrong new name is worse than an old one.
"""
import re
from datetime import date
from typing import Collection, Optional

from models import MAX_NAME_LENGTH
from plans.access import MONTHS_MY

_FULL = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
         "December")
_SHORT = tuple(name[:3] for name in _FULL)
_MONTH_OF = {**{n.lower(): i for i, n in enumerate(_SHORT, 1)}, **{n.lower(): i for i, n in enumerate(_FULL, 1)}, "sept": 9}
_ENGLISH = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted(_MONTH_OF, key=len, reverse=True)) + r")(?![A-Za-z])",
                      re.IGNORECASE)
# Written small these are everyday words ("things we may need").
_ALSO_WORDS = {"may", "march", "mar"}
# "May's allowance" is more likely a person's than a month's.
_PERSON = re.compile(r"(?<![A-Za-z])(april|may|june)['’]s(?![A-Za-z])", re.IGNORECASE)

# A Myanmar letter or vowel sign (not a digit or ၊ ။). Myanmar has no spaces between words, and March, May and June are
# also parts of other words (မေမေ "mum", ဇွန်း "spoon"): those three count only on their own or before လ "month".
_LETTER = "[\u1000-\u103f\u104c-\u104f]"
_PART_OF_WORDS = {3, 5, 6}
_SPELLINGS = {8: ("သြဂုတ်", "ဩဂုတ်")}


def _myanmar(month: int) -> str:
    names = "|".join(re.escape(n).replace("ဝ", "[ဝ၀]") for n in _SPELLINGS.get(month, (MONTHS_MY[month - 1],)))
    if month not in _PART_OF_WORDS:
        return f"(?:{names})"
    return f"(?<!{_LETTER})(?:{names})(?=လ(?![\u102b-\u103e])|(?!{_LETTER}))"


_MYANMAR = re.compile("|".join(f"(?P<m{i}>{_myanmar(i)})" for i in range(1, 13)))
_YEAR = re.compile(r"(?<![\d.,])\d{4}(?![\d]|[.,]\d)")  # \d takes Myanmar digits too
_MY_DIGITS = str.maketrans("0123456789", "၀၁၂၃၄၅၆၇၈၉")


def _month_like(old: str, month: int) -> str:
    new = (_FULL if old.lower() in (n.lower() for n in _FULL) else _SHORT)[month - 1]
    return new.upper() if old.isupper() else new.lower() if old.islower() else new


def next_name(name: str, starts: Collection[date], new_start: date) -> Optional[str]:
    """The name for the budget starting on `new_start` after one called `name`, or None to keep the name. `starts`: the
    first days of every budget of the book that has had this name (the finished one's too). The month and the year in the
    name are moved on only when they fit all of those: a name with another month in it, or one used in several months
    ("May" may be a person), isn't named after its time. Kept too when the new name would be too long."""
    if _PERSON.search(name):
        return None
    english = [m for m in _ENGLISH.finditer(name) if not (m.group().islower() and m.group() in _ALSO_WORDS)]
    months = {_MONTH_OF[m.group().lower()] for m in english}
    months |= {int(m.lastgroup[1:]) for m in _MYANMAR.finditer(name)}
    years = {int(y) for y in _YEAR.findall(name) if 2000 <= int(y) < 2100}
    if any(not months <= {d.month} or not years <= {d.year} for d in starts):
        return None

    counted = {m.start() for m in english}
    new = _ENGLISH.sub(lambda m: _month_like(m.group(), new_start.month) if m.start() in counted else m.group(), name)
    new = _MYANMAR.sub(MONTHS_MY[new_start.month - 1], new)

    def year(m: "re.Match[str]") -> str:
        if int(m.group()) not in years:
            return m.group()
        text = str(new_start.year)
        return text if m.group().isascii() else text.translate(_MY_DIGITS)
    new = _YEAR.sub(year, new)
    return new if new != name and len(new) <= MAX_NAME_LENGTH else None
