"""Budget alerts, sent once. A budget's lines and the budget as a whole get an 80% and a 100% alert each; every one is
recorded (sql/budget_alerts) when it is sent, so it is sent once whatever the entries do later (an entry deleted or
edited never sends it again). Only a changed limit re-arms it (reset_for_edit).

Key: (budget, line, level). line is the line's category id, or '' for the whole budget. At 80% or more (below 100) the
80 alert is recorded and `budget_threshold` is sent; at 100% or more both are recorded and only `budget_exceeded` is
sent. A notice goes out only when its row was newly inserted, so two checks at the same moment send one.
"""
import logging
from datetime import timedelta, tzinfo
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from budget_categories import allocation_key, allocation_label
from notification_service import send_budget_alert
from sql import budget_alerts as alerts_db
from sql import budgets as budgets_db
from sql.db import transaction
from tz_utils import as_calendar_date, local_today, utc_now
from user_zones import book_zone

logger = logging.getLogger(__name__)

TOTAL = ""  # the `line` of the whole budget


async def _claim(budget_id: str, line: str, percentage: float) -> Tuple[Optional[int], List[int]]:
    """Record what the percentage calls for on one line (or the whole budget): (the level to send (80 or 100) or None
    when nothing is due or it was recorded before, the levels whose rows this call inserted: what to release if the
    send fails; an 80 sent earlier is never among them)."""
    if percentage < 80:
        return None, []
    inserted = [80] if await alerts_db.claim(budget_id, line, 80) else []
    if percentage < 100:
        return (80 if inserted else None), inserted
    if not await alerts_db.claim(budget_id, line, 100):
        return None, inserted
    return 100, inserted + [100]


def _is_due(budget: Dict[str, Any]) -> bool:
    return budget["percentage_used"] >= 80 or any(x["percentage_used"] >= 80 for x in budget["category_budgets"])


async def _check_budget(book_id: str, budget_id: str, tz, today) -> int:
    """One budget's alerts. The claims are made under the budget's row lock, on figures read after taking it, so a
    limit edit (which holds the same lock to clear the alerts and write the limits) can't fall between the reading and
    the claiming. The notices are sent after the lock is released; one that fails to send has its claim released, so a
    later check sends it."""
    claimed = []  # (line, level to send, label, the levels this check inserted)
    async with transaction():
        if not await budgets_db.lock_budget(budget_id):
            return 0
        fresh = await budgets_db.get_budget(budget_id, book_id, tz=tz)
        if not fresh or not as_calendar_date(fresh["start_date"]) <= today <= as_calendar_date(fresh["end_date"]):
            return 0
        lines = [(allocation_key(x), x["percentage_used"], allocation_label(x)) for x in fresh["category_budgets"]]
        for line, percentage, label in lines + [(TOTAL, fresh["percentage_used"], None)]:
            level, inserted = await _claim(budget_id, line, percentage)
            if level is not None:
                claimed.append((line, level, label, inserted))
    sent = 0
    for line, level, label, inserted in claimed:
        try:
            await send_budget_alert(book_id, fresh, level, label)
            sent += 1
        except Exception:
            logger.exception("Budget alert %s%% of budget %s (line %r) was not sent", level, budget_id, line)
            for lvl in inserted:  # not sent: forget what this check recorded (only that), so a later check sends it
                try:  # each on its own: one that fails must not keep the other claimed
                    await alerts_db.release(budget_id, line, lvl)
                except Exception:
                    logger.exception("Could not release the %s%% alert claim of budget %s (line %r)", lvl, budget_id, line)
    return sent


async def check_book(book_id: str, currency: Optional[str] = None) -> int:
    """Send the alerts that are due for the book's budgets running today (on the book's day; of one currency when given);
    the number of notices sent. A finished or upcoming budget is not checked. A line with no limit (Ks0) never alerts.
    Each budget is checked on its own: one that fails is logged and the others are still checked."""
    tz = await book_zone(book_id)
    today = local_today(tz)
    sent = 0
    for budget in await budgets_db.budgets_overlapping(book_id, today, today, currency, tz=tz):
        if not _is_due(budget):
            continue
        try:
            sent += await _check_budget(book_id, budget["_id"], tz, today)
        except Exception:
            logger.exception("Budget alert check of budget %s failed", budget.get("_id"))
    return sent


async def books_to_check(books: Sequence[Tuple[str, tzinfo]], slack: timedelta) -> Set[str]:
    """Of these (book id, its zone), the books for which check_book, run now or within `slack` from now, has an alert to
    record or send: a line or a whole budget at a level (80 or 100) that is not recorded. The figures are the ones
    check_book reads, for all the books at once."""
    now = utc_now()
    running = await budgets_db.running_figures([(book_id, local_today(tz, now), local_today(tz, now + slack))
                                                for book_id, tz in books])
    reached = {}  # (budget id, line, level) -> its book
    for budget in running:
        lines = [(allocation_key(x), x["percentage_used"]) for x in budget["category_budgets"]]
        for line, percentage in lines + [(TOTAL, budget["percentage_used"])]:
            for level in (80, 100):
                if percentage >= level:
                    reached[(budget["_id"], line, level)] = budget["book_id"]
    recorded = await alerts_db.recorded(list({budget_id for budget_id, _, _ in reached}))
    return {book_id for alert, book_id in reached.items() if alert not in recorded}


async def check_currencies(book_id: str, currencies: Iterable[str]) -> None:
    """check_book for each of the currencies (a background task after an entry edit): one that fails is logged and the
    others are still checked."""
    for currency in dict.fromkeys(currencies):
        try:
            await check_book(book_id, currency)
        except Exception:
            logger.exception("Budget alert check of book %s (%s) failed", book_id, currency)


async def reset_for_edit(budget_id: str, old_lines: Sequence[Dict[str, Any]], new_lines: Sequence[Dict[str, Any]],
                         old_total: float, new_total: float) -> None:
    """An edit of a budget's limits: forget the alerts of a line whose limit changed and of a line that was removed
    (lines matched by category id), and of the whole budget when its total changed, so they can be sent again. Other
    edits (a name, a description) and edits of entries never clear anything."""
    new_limits = {allocation_key(x): float(x["allocated_amount"] or 0) for x in new_lines}
    cleared = [allocation_key(x) for x in old_lines
               if allocation_key(x) not in new_limits
               or new_limits[allocation_key(x)] != float(x["allocated_amount"] or 0)]
    if float(old_total or 0) != float(new_total or 0):
        cleared.append(TOTAL)
    await alerts_db.clear(budget_id, cleared)
