"""Saved groups as the rest of the server uses them (spec section 4): the Users list's group filter, a broadcast's
audience and a group's counts. The rules are worked out each time (R9, R12)."""
from datetime import UTC, datetime
from typing import Any, Dict, List, Mapping, Optional

from fastapi import HTTPException, status

import saved_groups
from sql import saved_groups as groups_db
from sql import users as users_db

GROUP_NOT_FOUND = {"code": "group_not_found", "message": "That saved group no longer exists."}


def not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GROUP_NOT_FOUND)


async def filter_conditions(group_id: Optional[str], now: datetime) -> list:
    """The conditions of the Users list's `group` filter: [] when there is none; 404 group_not_found when the group is
    gone."""
    if not group_id:
        return []
    group = await groups_db.get(group_id)
    if group is None:
        raise not_found()
    return saved_groups.conditions(group["rules"], now)


def audience(rules: List[Mapping[str, Any]], now: datetime) -> list:
    """Who a broadcast to these rules reaches: the rules, and never a suspended person (held people never match)."""
    return [*saved_groups.conditions(rules, now), users_db.not_suspended()]


async def group_counts(group: Mapping[str, Any], now: Optional[datetime] = None) -> Dict[str, int]:
    """{count: the people who match now (as the Users list shows them), with_push: those of them not suspended and with
    a device}."""
    conds = saved_groups.conditions(group["rules"], now or datetime.now(UTC))
    return {"count": await groups_db.count(conds), "with_push": await groups_db.count_with_push(conds)}
