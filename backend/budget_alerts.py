"""Budget alerts, sent once. A budget's lines and the budget as a whole get an 80% and a 100% alert each; every one is
recorded (sql/budget_alerts) when it is sent, so it is sent once whatever the entries do later (an entry deleted or
edited never sends it again). Only a changed limit re-arms it (reset_for_edit).

Key: (budget, line, level). line is the line's category id, or '' for the whole budget. At 80% or more (below 100) the
80 alert is recorded and `budget_threshold` is sent; at 100% or more both are recorded and only `budget_exceeded` is
sent. A notice goes out only when its row was newly inserted, so two checks at the same moment send one.
"""
from typing import Any, Dict, Optional, Sequence

from budget_categories import allocation_key, allocation_label
from notification_service import send_budget_alert
from sql import budget_alerts as alerts_db
from sql import budgets as budgets_db
from tz_utils import local_today
from user_zones import book_zone

TOTAL = ""  # the `line` of the whole budget


async def _alert(book_id: str, budget: Dict[str, Any], line: str, percentage: float, label: Optional[str]) -> int:
    """Record and send what the percentage calls for on one line (or the whole budget); the number of notices sent."""
    if percentage < 80:
        return 0
    budget_id = budget["_id"]
    got_80 = await alerts_db.claim(budget_id, line, 80)
    if percentage < 100:
        if not got_80:
            return 0
        await send_budget_alert(book_id, budget, 80, label)
        return 1
    if not await alerts_db.claim(budget_id, line, 100):
        return 0
    await send_budget_alert(book_id, budget, 100, label)
    return 1


async def check_book(book_id: str, currency: Optional[str] = None) -> int:
    """Send the alerts that are due for the book's budgets running today (on the book's day; of one currency when given);
    the number of notices sent. A finished or upcoming budget is not checked. A line with no limit (K0) never alerts."""
    tz = await book_zone(book_id)
    today = local_today(tz)
    sent = 0
    for budget in await budgets_db.budgets_overlapping(book_id, today, today, currency, tz=tz):
        for line in budget["category_budgets"]:
            sent += await _alert(book_id, budget, allocation_key(line), line["percentage_used"], allocation_label(line))
        sent += await _alert(book_id, budget, TOTAL, budget["percentage_used"], None)
    return sent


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
