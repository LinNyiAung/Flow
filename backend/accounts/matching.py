"""Which of a person's accounts an account name heard by the AI means ("kpay", "my AYA bank", "cash")."""
import unicodedata
from typing import Any, Dict, List, Optional


def _plain(name: str) -> str:
    """`name` lowercased with spaces and punctuation taken out (letters, marks and digits of any script stay: the
    vowel signs of a Myanmar name are marks)."""
    return "".join(ch for ch in (name or "").lower() if unicodedata.category(ch)[0] in "LMN")


def match_account(name: str, accounts: List[Dict[str, Any]]) -> Optional[str]:
    """The id of the account `name` means, else None.

    1. the account whose name is the same ignoring case, spaces and punctuation;
    2. else the single account whose name contains, or is contained in, the spoken name (ignoring the same). A name
       of one character never counts as contained in another;
    3. else None. Two accounts that fit equally (the same name in two currencies, "pay" in two wallets) is None too.

    `accounts` are account dicts with "_id" and "name" (the caller leaves out the ones that can't be used)."""
    spoken = _plain(name)
    if not spoken:
        return None
    named = [(a["_id"], _plain(a["name"])) for a in accounts]
    exact = [i for i, n in named if n == spoken]
    if exact:
        return exact[0] if len(exact) == 1 else None
    close = [i for i, n in named if len(n) > 1 and len(spoken) > 1 and (n in spoken or spoken in n)]
    return close[0] if len(close) == 1 else None
