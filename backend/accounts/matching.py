"""Which of a person's accounts an account name heard by the AI means ("kpay", "my AYA bank", "cash")."""
import unicodedata
from typing import Any, Dict, List, Optional


def _plain(name: str) -> str:
    """`name` lowercased with spaces and punctuation taken out (letters, marks and digits of any script stay: the
    vowel signs of a Myanmar name are marks)."""
    return "".join(ch for ch in (name or "").lower() if unicodedata.category(ch)[0] in "LMN")


# Names people say for a wallet or bank, as their plain form -> the one form both sides are compared in ("KPay" is what
# people call KBZPay).
_ALIASES = {"kpay": "kbzpay", "wave": "wavepay", "wavemoney": "wavepay", "aya": "ayapay", "cb": "cbpay"}


def _canonical(plain: str) -> str:
    return _ALIASES.get(plain, plain)


def match_account(name: str, accounts: List[Dict[str, Any]]) -> Optional[str]:
    """The id of the account `name` means, else None.

    1. the account whose name is the same ignoring case, spaces and punctuation;
    2. else the same, after both sides' well-known wallet aliases are made one form (kpay is kbzpay, wave and wavemoney
       are wavepay, aya is ayapay, cb is cbpay);
    3. else the single account whose name contains, or is contained in, the spoken name (in that form, or as said). A name of one
       character never counts as contained in another;
    4. else None. Two accounts that fit equally (the same name in two currencies, "pay" in two wallets, two names with
       one alias form) is None too.

    `accounts` are account dicts with "_id" and "name" (the caller leaves out the ones that can't be used)."""
    spoken = _plain(name)
    if not spoken:
        return None
    named = [(a["_id"], _plain(a["name"])) for a in accounts]
    for same in (lambda n: n == spoken, lambda n: _canonical(n) == _canonical(spoken)):
        exact = [i for i, n in named if same(n)]
        if exact:
            return exact[0] if len(exact) == 1 else None

    def near(n: str, said: str) -> bool:
        return len(n) > 1 and len(said) > 1 and (n in said or said in n)

    heard = _canonical(spoken)
    close = [i for i, n in named if near(_canonical(n), heard) or near(n, spoken)]
    return close[0] if len(close) == 1 else None
