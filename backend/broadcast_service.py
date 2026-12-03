"""Delivering an admin broadcast: the notices and the pushes. Shared by send-now and (later) the scheduled job."""
import logging
import uuid
from datetime import datetime
from typing import Dict

from starlette.concurrency import run_in_threadpool

from firebase_service import send_fcm_to_multiple
from notification_service import should_send_notification
from sql import devices as devices_db
from sql import notifications as notifications_db
from sql import users as users_db
from subscription_service import active_paid_filter, active_plan_filter, effectively_free_filter

logger = logging.getLogger(__name__)

MAX_TITLE = 100
MAX_MESSAGE = 500
EMPTY_AUDIENCE_ERROR = "Nobody matched the audience when it was due"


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
