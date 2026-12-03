"""Delivering an admin broadcast: the notices and the pushes. Shared by send-now and (later) the scheduled job."""
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Dict

from starlette.concurrency import run_in_threadpool

from admin_utils import log_admin_action
from firebase_service import send_fcm_to_multiple
from notification_service import should_send_notification
from sql import broadcasts as broadcasts_db
from sql import devices as devices_db
from sql import notifications as notifications_db
from sql import users as users_db
from subscription_service import active_paid_filter, active_plan_filter, effectively_free_filter

logger = logging.getLogger(__name__)

EMPTY_AUDIENCE_ERROR = "Nobody matched the audience when it was due"
MISSED_AFTER = timedelta(hours=6)
STUCK_AFTER = timedelta(minutes=15)
MISSED_ERROR = "The server was not running at the time; not sent over 6 hours late"
STUCK_ERROR = "Sending was interrupted (the server restarted); some people may have got it"


def audience_conditions(target: str) -> list:
    """The user filters for a broadcast's audience (`all`, `free`, `plus`, `pro` or `paid`)."""
    conditions = []
    # Expired Plus/Pro users are effectively free: target them with the free group.
    if target == "free":
        conditions.append(effectively_free_filter())
    elif target == "paid":
        conditions.append(active_paid_filter())
    elif target in ("plus", "pro"):
        conditions.append(active_plan_filter(target))

    # A suspended person gets no broadcast (the notice or the push).
    conditions.append(users_db.not_suspended())
    return conditions


async def deliver(title: str, message: str, notification_type: str, target: str, now: datetime) -> Dict[str, int]:
    """Store the notice for everyone in the audience who wants it and push it to their devices.

    Returns {"total_users", "notifications_sent", "fcm_sent", "fcm_failed"}; with nobody in the audience,
    total_users is 0 and nothing is sent."""
    users = await users_db.list_fields([], *audience_conditions(target))
    total_users = len(users)

    if total_users == 0:
        return {"total_users": 0, "notifications_sent": 0, "fcm_sent": 0, "fcm_failed": 0}

    notifications_sent = 0
    recipients = []
    pending_docs = []

    for user in users:
        user_id = user["_id"]

        if not await should_send_notification(user_id, notification_type):
            continue

        pending_docs.append({
            "_id": str(uuid.uuid4()),
            "user_id": user_id,
            "type": notification_type,
            "title": title,
            "message": message,
            "goal_name": None,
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
        try:
            counts = await deliver(row["title"], row["message"], row["notification_type"], row["target"], now)
        except Exception as e:  # noqa: BLE001
            logger.exception("Scheduled broadcast %s failed", row["id"])
            await _finish(row["id"], f"Sending broke ({type(e).__name__}); some people may have got it", now)
            result["failed"] += 1
            continue
        if counts["total_users"] == 0:
            await _finish(row["id"], EMPTY_AUDIENCE_ERROR, now)
            result["failed"] += 1
            continue
        # People already got it: a failure from here on is logged, never turned into `failed` (that invites a re-send).
        try:
            await broadcasts_db.mark_sent(row["id"], counts, now)
            await log_admin_action(
                admin_id=row["created_by_id"], admin_email=row["created_by_email"], action="broadcast_notification",
                details=f"Sent scheduled '{row['title']}' to {row['target']} users "
                        f"({counts['notifications_sent']} notifications, {counts['fcm_sent']} FCM sent)")
        except Exception:  # noqa: BLE001
            logger.exception("Scheduled broadcast %s went out but its record could not be finished", row["id"])
        result["sent"] += 1
    return result


async def _finish(broadcast_id: str, error: str, now: datetime) -> None:
    """Mark a claimed row failed; if even that fails the row stays `sending` and the stuck sweep ends it."""
    try:
        await broadcasts_db.mark_failed(broadcast_id, error, now)
    except Exception:  # noqa: BLE001
        logger.exception("Scheduled broadcast %s: could not record the failure", broadcast_id)
