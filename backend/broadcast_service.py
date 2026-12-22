"""Delivering an admin broadcast: the notices and the pushes. Shared by send-now, the held send's timer and the
scheduled job.

The held send (spec section 5, R14, ruling 24): POST /api/admin/broadcasts/send stores a `scheduled` row due HOLD from
now and calls hold_timer, an in-process timer that runs send_one once HOLD has passed. send_one claims the row with a
conditional `scheduled -> sending` (sql.broadcasts.claim_one): an Undo (cancel) that lands first wins, and the minute
job's claim_due can't send it a second time. The timer does not survive a restart; the minute job is the fallback (at
most a minute late)."""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional

from starlette.concurrency import run_in_threadpool

import saved_groups
from admin_utils import log_admin_action
from firebase_service import send_fcm_to_multiple
from sql import broadcasts as broadcasts_db
from sql import devices as devices_db
from sql import notification_prefs as prefs_db
from sql import notifications as notifications_db
from sql import users as users_db
from subscription_service import active_paid_filter, active_plan_filter, effectively_free_filter

logger = logging.getLogger(__name__)

EMPTY_AUDIENCE_ERROR = "Nobody matched the audience when it was due"
MISSED_AFTER = timedelta(hours=6)
STUCK_AFTER = timedelta(minutes=15)
MISSED_ERROR = "The server was not running at the time; not sent over 6 hours late"
STUCK_ERROR = "Sending was interrupted (the server restarted); some people may have got it"
HOLD = timedelta(seconds=10)  # Send now waits this long for an Undo

_HELD_SENDS: set = set()  # the running send_one tasks of held sends, kept until done (the loop holds tasks weakly)


def audience_conditions(target: str, group_rules: Optional[List[Mapping[str, Any]]] = None,
                        now: Optional[datetime] = None) -> list:
    """The user filters for a broadcast's audience (`all`, `free`, `plus`, `pro`, `paid`, or `group` with the rules
    copied into the broadcast). Suspended people are always left out; held people never match (sql.users)."""
    conditions = []
    if target == "group":
        # Never fall through to everyone: a group broadcast without its rules is a bug, not "all".
        if not group_rules:
            raise ValueError("A group broadcast needs its rules")
        conditions.extend(saved_groups.conditions(group_rules, now or datetime.now(UTC)))
    # Expired Plus/Pro users are effectively free: target them with the free group.
    elif target == "free":
        conditions.append(effectively_free_filter())
    elif target == "paid":
        conditions.append(active_paid_filter())
    elif target in ("plus", "pro"):
        conditions.append(active_plan_filter(target))

    # A suspended person gets no broadcast (the notice or the push).
    conditions.append(users_db.not_suspended())
    return conditions


async def deliver(title: str, message: str, notification_type: str, target: str, now: datetime, *,
                  group_rules: Optional[List[Mapping[str, Any]]] = None) -> Dict[str, int]:
    """Store the notice for everyone in the audience who wants it and push it to their devices. `group_rules`: the
    rules a `group` broadcast copied (the people are found from them now).

    Returns {"total_users", "notifications_sent", "fcm_sent", "fcm_failed"}; with nobody in the audience,
    total_users is 0 and nothing is sent."""
    # The audience and each person's wish for this type of notice, in one query (not one preferences read each).
    audience = await prefs_db.audience_wants(notification_type, audience_conditions(target, group_rules, now))
    total_users = len(audience)

    if total_users == 0:
        return {"total_users": 0, "notifications_sent": 0, "fcm_sent": 0, "fcm_failed": 0}

    notifications_sent = 0
    recipients = []
    pending_docs = []

    for user_id, wants in audience:
        if not wants:
            continue

        pending_docs.append({
            "_id": str(uuid.uuid4()),
            "user_id": user_id,
            "type": notification_type,
            "title": title,
            "message": message,
            "currency": None,
            "created_at": now,
            "is_read": False
        })

        recipients.append(user_id)

        if len(pending_docs) >= 500:
            notifications_sent += await notifications_db.insert_many(pending_docs)
            pending_docs = []

    if pending_docs:
        notifications_sent += await notifications_db.insert_many(pending_docs)

    fcm_result = {"success": 0, "failure": 0}
    # Every signed-in device of every recipient (active_tokens_for lists each token once).
    # The notifications are already stored: a device read or clean-up that fails must not turn this into a 500
    # (the admin would retry and every user would be notified twice).
    try:
        fcm_tokens = await devices_db.active_tokens_for(recipients, now)
    except Exception as e:
        logger.warning(f"Could not read device tokens for broadcast: {e}")
        fcm_tokens = []
    if fcm_tokens:
        fcm_data = {
            "type": notification_type,
            "is_broadcast": "true"
        }
        # Blocking firebase calls (chunked by 500 inside) run in a threadpool
        fcm_result = await run_in_threadpool(
            send_fcm_to_multiple,
            fcm_tokens=fcm_tokens,
            title=title,
            body=message,
            data=fcm_data
        )
        try:
            await devices_db.delete_tokens(fcm_result.get("unregistered") or [])
        except Exception as e:
            logger.warning(f"Could not remove dead device tokens after broadcast: {e}")

    return {
        "total_users": total_users,
        "notifications_sent": notifications_sent,
        "fcm_sent": fcm_result["success"],
        "fcm_failed": fcm_result["failure"],
    }


async def run_due_broadcasts(now: datetime | None = None) -> dict:
    """Every minute: end missed and stuck rows, claim the due ones and send each, once.
    Returns {"missed", "stuck", "sent", "failed"}."""
    now = now or datetime.now(UTC)
    result = {"missed": 0, "stuck": 0, "sent": 0, "failed": 0}
    try:
        result["missed"] = len(await broadcasts_db.mark_missed(now - MISSED_AFTER, MISSED_ERROR, now))
        result["stuck"] = len(await broadcasts_db.fail_stuck(now - STUCK_AFTER, STUCK_ERROR, now))
        claimed = await broadcasts_db.claim_due(now)
    except Exception:  # noqa: BLE001 - a database outage must not kill the scheduler; the next run tries again
        logger.exception("Scheduled broadcasts: could not read the due broadcasts")
        return result

    for row in claimed:
        result[await _send_claimed(row, now)] += 1
    return result


def audience_text(row: Mapping[str, Any]) -> str:
    """Who a broadcast row (or the fields of one) goes to, for the Activity log: "all users", "group <name>"."""
    if row["target"] == "group":
        return f"group {row.get('group_name')}"
    return f"{row['target']} users"


async def _send_claimed(row: Mapping[str, Any], now: datetime) -> str:
    """Deliver a row this process has claimed (`sending`) and finish it: "sent" or "failed"."""
    try:
        counts = await deliver(row["title"], row["message"], row["notification_type"], row["target"], now,
                               group_rules=row.get("group_rules"))
    except Exception as e:  # noqa: BLE001
        logger.exception("Scheduled broadcast %s failed", row["id"])
        await _finish(row["id"], f"Sending broke ({type(e).__name__}); some people may have got it", now)
        return "failed"
    if counts["total_users"] == 0:
        await _finish(row["id"], EMPTY_AUDIENCE_ERROR, now)
        return "failed"
    # People already got it: a failure from here on is logged, never turned into `failed` (that invites a re-send).
    try:
        await broadcasts_db.mark_sent(row["id"], counts, now)
        await log_admin_action(
            admin_id=row["created_by_id"], admin_email=row["created_by_email"], action="broadcast_notification",
            details=f"Sent scheduled '{row['title']}' to {audience_text(row)} "
                    f"({counts['notifications_sent']} notifications, {counts['fcm_sent']} FCM sent)")
    except Exception:  # noqa: BLE001
        logger.exception("Scheduled broadcast %s went out but its record could not be finished", row["id"])
    return "sent"


async def send_one(broadcast_id: str) -> Optional[str]:
    """A held send's timer: claim this row (still scheduled and due) and send it as the minute job would. "sent" or
    "failed"; None when the claim missed (undone, already claimed, not due yet -- the minute job then has it) or the
    claim itself broke (the row stays scheduled and the minute job sends it)."""
    now = datetime.now(UTC)
    try:
        row = await broadcasts_db.claim_one(broadcast_id, now)
    except Exception:  # noqa: BLE001 - left scheduled: the minute job sends it
        logger.exception("Held broadcast %s: could not claim it; the minute job will", broadcast_id)
        return None
    if row is None:
        return None
    return await _send_claimed(row, now)


def hold_timer(broadcast_id: str) -> None:
    """Run send_one(broadcast_id) once HOLD has passed, on the running loop. In-process only: a restart drops it, and
    the minute job sends the row instead."""
    loop = asyncio.get_running_loop()

    def fire() -> None:
        task = loop.create_task(send_one(broadcast_id))
        _HELD_SENDS.add(task)
        task.add_done_callback(_HELD_SENDS.discard)

    # A little after HOLD: a timer that fires early would miss the row's due time and leave the send to the minute job.
    loop.call_later(HOLD.total_seconds() + 0.5, fire)


async def _finish(broadcast_id: str, error: str, now: datetime) -> None:
    """Mark a claimed row failed; if even that fails the row stays `sending` and the stuck sweep ends it."""
    try:
        await broadcasts_db.mark_failed(broadcast_id, error, now)
    except Exception:  # noqa: BLE001
        logger.exception("Scheduled broadcast %s: could not record the failure", broadcast_id)
