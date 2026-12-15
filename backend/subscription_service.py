"""Paid-plan state: one definition of "on a paid plan", the expiry job and the plan-ending reminders.

A person's plan is a history of plan periods (sql.plan_periods); the open one is their plan now, and user documents
carry it as subscription_type / subscription_expires_at / trial_ends_at / has_claimed_free_trial (the view
user_plan_now). A user is on a paid plan while subscription_type is "plus" or "pro" and subscription_expires_at is
unset (lifetime) or in the future. Feature access (plans.access.effective_plan, utils.ensure_paid) checks that live;
expire_paid_plans() additionally closes each lapsed period ('expired', at its own end) so the plan shows as "free" in
the stored data, admin counts and broadcast targeting, and tells the person.

A trial is a period of source 'trial' (trial_ends_at is its end while it is open; see plans.access.is_trial).
send_trial_reminders() tells trial users, and send_plan_renewal_reminders() every other plan with an end date, when it
is about to end, so they can ask to renew. Each reminder is sent at most once per period (stamped on the period); a
renewal is a new period, so it re-arms them.
"""
import asyncio
import logging
from datetime import datetime, timedelta, UTC
from typing import Optional

import tunables
from plans import store
from plans.contact import link_display
from sql import devices as devices_db
from sql import plan_periods as periods_db
from sql import users as users_db
from firebase_service import send_push
from notification_service import create_notification, translate
from plans.access import format_date, user_language
from user_zones import user_zone
from utils import ensure_utc_datetime

logger = logging.getLogger(__name__)

# Only plans that ended this recently get a "plan has ended" notification.
# Older ones (e.g. everything already expired when this job first ships) are downgraded
# silently instead of flooding long-lapsed users with stale notices.
NOTIFY_IF_ENDED_WITHIN = timedelta(days=7)

# Trial reminders: "trial ends soon" once the trial has at most `ends_soon_days` (the admin setting, read on every run;
# 3 by default) days left, "last day" once it has at most 1 day. The paid-plan renewal reminders use the same two windows.
TRIAL_REMINDER_LAST = timedelta(days=1)
PLAN_REMINDER_LAST = TRIAL_REMINDER_LAST


def _ends_soon_window() -> timedelta:
    return timedelta(days=tunables.get("ends_soon_days"))


def active_paid_filter(now: Optional[datetime] = None):
    """SQL condition: users who are currently on a paid plan (lifetime or not yet expired)."""
    return users_db.active_paid(now or datetime.now(UTC))


def active_plan_filter(plan: str, now: Optional[datetime] = None):
    """SQL condition: users currently on this paid plan ("plus" or "pro")."""
    return users_db.active_plan(plan, now or datetime.now(UTC))


def effectively_free_filter(now: Optional[datetime] = None):
    """SQL condition: users without an active paid plan (free, or a paid plan that has expired)."""
    return users_db.effectively_free(now or datetime.now(UTC))


def _format_end_date(expired_at: datetime, user: dict) -> str:
    """The end date as the user reads it: their language, the calendar date in their zone."""
    return format_date(expired_at, user_language(user), user_zone(user))


def _plan_name(plan: str) -> str:
    return plan.capitalize()


async def expire_paid_plans(now: Optional[datetime] = None) -> int:
    """Close every lapsed Plus/Pro period (the person is on free), notify them and refresh their app.

    Each close is conditional on the period still being open with the same end date, so an admin change that lands
    meanwhile wins and overlapping runs can't notify twice. The period keeps its end date (the derived expiry), and
    its ended_at is that end. Returns the number of periods closed.
    """
    now = now or datetime.now(UTC)
    candidates = await periods_db.due_to_expire(now)

    downgraded = 0
    for user in candidates:
        expired_at = ensure_utc_datetime(user["ends_at"])
        if not await periods_db.expire_if_unchanged(user["period_id"], user["ends_at"]):
            continue
        downgraded += 1
        plan = _plan_name(user["plan"])
        logger.info(f"{plan} plan expired for user {user['_id']} (ended {expired_at.isoformat()}); downgraded to free")

        if now - expired_at > NOTIFY_IF_ENDED_WITHIN:
            continue  # long-lapsed: silent downgrade, no notice (and nothing paid to refresh)

        try:
            lang = user_language(user)
            await create_notification(
                user_id=user["_id"],
                notification_type="subscription_expired",
                title=translate("subscription_expired_title", lang, plan=plan),
                message=translate("subscription_expired_msg", lang, plan=plan, date=_format_end_date(expired_at, user)),
            )
        except Exception as e:
            logger.error(f"Could not create plan-ended notification for user {user['_id']}: {e}")

        # Silent data message to every signed-in device: the app reloads the profile and drops paid UI at once.
        try:
            tokens = await devices_db.active_tokens(user["_id"], datetime.now(UTC))
            if tokens:
                result = await asyncio.to_thread(
                    send_push, tokens, None, None, {"type": "subscription_updated", "subscription_type": "free"},
                )
                await devices_db.delete_tokens(result.get("unregistered") or [])
        except Exception as e:
            logger.warning(f"Could not send subscription refresh push to user {user['_id']}: {e}")

    if downgraded:
        logger.info(f"Plan expiry job: downgraded {downgraded} user(s)")
    return downgraded


async def send_trial_reminders(now: Optional[datetime] = None) -> int:
    """Remind trial users that their Plus trial is ending; returns the number of reminders sent.

    Two reminders, each sent at most once per trial and only while the trial period is open and its end still in the
    future: "ends soon" when the ends-soon setting's days or less are left (3 by default; but more than 1 day),
    and "last day" when 1 day or less is left. A user first seen inside the last day gets only the last-day one.
    A plan an admin granted or changed is a period of its own (not a trial), so it gets no trial reminder. Each reminder
    is claimed on the period before it is sent, so overlapping runs or a re-run cannot send it twice.
    """
    now = now or datetime.now(UTC)
    candidates = await periods_db.ending_soon(now, now + _ends_soon_window(), trial=True)

    sent = 0
    for user in candidates:
        ends_at = ensure_utc_datetime(user["ends_at"])
        kind = "last" if ends_at - now <= TRIAL_REMINDER_LAST else "soon"
        if not await periods_db.claim_reminder(user["period_id"], kind, now):
            continue
        sent += 1
        try:
            lang = user_language(user)
            plan = _plan_name(user["plan"])
            key = "trial_ends_today" if kind == "last" else "trial_ending_soon"
            await create_notification(
                user_id=user["_id"],
                notification_type=key,
                title=translate(f"{key}_title", lang, plan=plan),
                message=translate(f"{key}_msg", lang, plan=plan, date=_format_end_date(ends_at, user)),
            )
        except Exception as e:
            logger.error(f"Could not create trial reminder for user {user['_id']}: {e}")

    if sent:
        logger.info(f"Trial reminder job: sent {sent} reminder(s)")
    return sent


async def send_plan_renewal_reminders(now: Optional[datetime] = None) -> int:
    """Remind paying users that their Plus / Pro plan is ending; returns the number of reminders sent.

    Same windows as the trial reminders: "plan_ending_soon" when the ends-soon setting's days or less are left (but more than 1 day), and
    "plan_ends_today" when 1 day or less is left; a user first seen inside the last day gets only the last-day one.
    Only open periods with an end date still in the future that are not a free trial (trial users get the trial
    reminders instead); lifetime plans (no end date) are never reminded. Each reminder is claimed on the period before
    it is sent, so overlapping runs or a re-run cannot send it twice. An admin extension to a new end date is a new
    period, which re-arms both; a plan change that keeps the end date keeps the stamps (sql.plan_periods.change_plan).
    """
    now = now or datetime.now(UTC)
    candidates = await periods_db.ending_soon(now, now + _ends_soon_window(), trial=False)

    sent = 0
    for user in candidates:
        ends_at = ensure_utc_datetime(user["ends_at"])
        kind = "last" if ends_at - now <= PLAN_REMINDER_LAST else "soon"
        if not await periods_db.claim_reminder(user["period_id"], kind, now):
            continue
        sent += 1
        try:
            lang = user_language(user)
            plan = _plan_name(user["plan"])
            key = "plan_ends_today" if kind == "last" else "plan_ending_soon"
            await create_notification(
                user_id=user["_id"],
                notification_type=key,
                title=translate(f"{key}_title", lang, plan=plan),
                message=translate(f"{key}_msg", lang, plan=plan, date=_format_end_date(ends_at, user)),
            )
        except Exception as e:
            logger.error(f"Could not create plan renewal reminder for user {user['_id']}: {e}")

    if sent:
        logger.info(f"Plan renewal reminder job: sent {sent} reminder(s)")
    return sent


async def notify_plan_activated(user: dict, plan: str, expires_at: Optional[datetime]) -> None:
    """Tell the user an admin has put them on Plus or Pro ("plan_activated"), with the end date when the plan has one.

    Goes through create_notification like the trial reminders (stored, pushed where the user has a token, and skipped
    when the user's stored preference for the type is off). A failure is logged and swallowed: the admin's plan change
    has already happened and must not fail because the notice could not be sent.
    """
    try:
        lang = user_language(user)
        name = _plan_name(plan)
        if expires_at is None:
            message = translate("plan_activated_msg", lang, plan=name)
        else:
            message = translate("plan_activated_msg_until", lang, plan=name, date=_format_end_date(expires_at, user))
        await create_notification(
            user_id=user["_id"],
            notification_type="plan_activated",
            title=translate("plan_activated_title", lang, plan=name),
            message=message,
        )
    except Exception as e:
        logger.error(f"Could not create plan-activated notification for user {user.get('_id')}: {e}")


async def notify_upgrade_request_declined(user: dict, plan: str) -> None:
    """Tell the user their upgrade request for `plan` was closed without a plan change ("upgrade_request_declined"):
    the owner's contact message (in the user's language) when one is set, otherwise a generic "contact us" sentence,
    then the owner's contact details that are set, each on its own line, in this order: "Email: …", "Viber: …",
    "Telegram: …" (the number or @name), "Facebook: …" and "Messenger: …" (the link without `https://`).
    A failure is logged and swallowed, like notify_plan_activated."""
    try:
        lang = user_language(user)
        contact = (store.upgrade_contact().get(lang) or "").strip() or translate("upgrade_request_contact_default", lang)
        owner = store.owner_contact()
        for key in store.OWNER_KEYS:
            if owner.get(key):
                value = link_display(owner[key]) if key in ("facebook", "messenger") else owner[key]
                contact += f"\n{translate(f'contact_{key}_label', lang)}: {value}"
        await create_notification(
            user_id=user["_id"],
            notification_type="upgrade_request_declined",
            title=translate("upgrade_request_declined_title", lang),
            message=translate("upgrade_request_declined_msg", lang, plan=_plan_name(plan), contact=contact),
        )
    except Exception as e:
        logger.error(f"Could not create request-declined notification for user {user.get('_id')}: {e}")
