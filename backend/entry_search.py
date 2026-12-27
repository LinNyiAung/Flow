"""What a search in the entries list looks for (GET /api/transactions?search=): the text itself, and the amount it may be."""
import re
import unicodedata
from decimal import Decimal
from typing import Annotated, Optional

from pydantic import StringConstraints

import currency_list

SearchText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]

# Digits with or without thousands commas (4500, 4,500), and at most two after the point.
_AMOUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
_MAX_LENGTH = 24  # no stored amount is longer; a longer number would not fit the column it is compared with


def clean(text: Optional[str]) -> Optional[str]:
    """The text to look for, None when there is nothing to look for."""
    return (text or "").strip() or None


def _currency_words() -> list:
    """The signs, codes and names an amount may be written with, longest first (US$ before $). Not a lone "k": after a
    number that is how people write thousands."""
    words = {w.lower() for i in currency_list.all() for w in (i.code, i.symbol, *i.aliases) if w}
    return sorted(words - {"k"}, key=len, reverse=True)


def amount_in(text: str) -> Optional[Decimal]:
    """The amount `text` is, or None when it is no amount: "4,500", "Ks 4500", "4500 MMK", in Myanmar digits too."""
    # Every script's digits as 0-9; spaces are only how it was typed.
    plain = "".join(str(unicodedata.decimal(ch, ch)) for ch in text if not ch.isspace()).lower()
    for word in _currency_words():
        if plain.startswith(word):
            plain = plain[len(word):]
            break
        if plain.endswith(word):
            plain = plain[:-len(word)]
            break
    if len(plain) > _MAX_LENGTH or not _AMOUNT.fullmatch(plain):
        return None
    amount = Decimal(plain.replace(",", ""))
    return amount if amount < Decimal(10) ** 16 else None  # the column is NUMERIC(18, 2)
