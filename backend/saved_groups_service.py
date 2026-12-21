"""Saved groups as the rest of the server uses them (spec section 4): the Users list's group filter, a broadcast's
audience and a group's counts. The rules are worked out each time (R9, R12)."""
from datetime import UTC, datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple

from fastapi import HTTPException, status

import saved_groups
from sql import saved_groups as groups_db
from sql import users as users_db

GROUP_NOT_FOUND = {"code": "group_not_found", "message": "That saved group no longer exists."}


def not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GROUP_NOT_FOUND)


async def filter_conditions(group_id: Optional[str], now: datetime) -> Tuple[Optional[Dict[str, Any]], list]:
    """The Users list's `group` filter -> (the group row, its conditions): (None, []) when there is none; 404
    group_not_found when the group is gone."""
    if not group_id:
        return None, []
    group = await groups_db.get(group_id)
    if group is None:
        raise not_found()
    return group, saved_groups.conditions(group["rules"], now)


def audience(rules: List[Mapping[str, Any]], now: datetime) -> list:
    """Who a broadcast to these rules reaches: the rules, and never a suspended person (held people never match)."""
    return [*saved_groups.conditions(rules, now), users_db.not_suspended()]


async def group_counts(group: Mapping[str, Any], now: Optional[datetime] = None) -> Dict[str, int]:
    """{count: the people a broadcast to the group would reach now (audience: suspended people left out), with_push:
    those of them with a device}. (The groups list's own count is the rules' match, as the Users list shows it.)"""
    now = now or datetime.now(UTC)
    rules = group["rules"]
    return {"count": await groups_db.count(audience(rules, now)),
            "with_push": await groups_db.count_with_push(saved_groups.conditions(rules, now))}
