"""Which of a book's accounts a report or an insight shows, and with which figures
(spec: docs/superpowers/specs/2026-12-24-account-analysis-design.md)."""
from datetime import datetime
from typing import Dict, List

from report_models import AccountBreakdown
from sql import accounts as accounts_db
from sql import books as books_db


async def accounts_by_currency(book_id: str, start: datetime, end: datetime) -> Dict[str, List[AccountBreakdown]]:
    """{currency: rows} for the inclusive naive window: the accounts with any movement in it or an end balance, in the
    person's order. Only a personal book has any: a family book never shows personal accounts, and an unknown book gives
    nothing."""
    book = await books_db.get_book_row(book_id)
    if book is None or book["kind"] != "personal":
        return {}
    figures = await accounts_db.period_figures(book_id, start, end)
    result = {}
    for account in await accounts_db.list_accounts(book_id):
        f = figures.get(account["_id"])
        if f is None or not any(f[key] for key in ("income_count", "spending_count", "moved_in", "moved_out",
                                                   "paid_for_family", "end_balance")):
            continue
        result.setdefault(account["currency"], []).append(AccountBreakdown(
            account_id=account["_id"], name=account["name"], kind=account["kind"],
            archived=account["archived_at"] is not None, **{k: v for k, v in f.items() if k != "start_balance"}))
    return result
