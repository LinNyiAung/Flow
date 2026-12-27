import logging
from datetime import timezone
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler  # [CHANGED]
from apscheduler.triggers.cron import CronTrigger
import job_events
from account_hold import purge_due
from alert_rules import run_checks
from broadcast_service import run_due_broadcasts
from custom_insights_service import fail_stuck_reports
from local_jobs import DAILY_JOBS, INSIGHT_JOBS, run_due_local_jobs
from plan_schedules_service import run_due as run_due_plan_schedules
from subscription_service import expire_paid_plans, send_plan_renewal_reminders, send_trial_reminders
from device_jobs import delete_stale_devices, send_sign_in_reminders
from tidy import tidy_records
from tz_utils import default_zone

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_current: Optional[AsyncIOScheduler] = None


def current() -> Optional[AsyncIOScheduler]:
    """The scheduler start_scheduler made in this process (None before it ran)."""
    return _current


def start_scheduler():
    """Start the async scheduler for notifications"""
    # [CHANGED] Use AsyncIOScheduler instead of BackgroundScheduler
    # This allows jobs to run on the MAIN event loop, reusing the global DB client.
    # The daily jobs that follow a person's or a book's clock (reminders, rollovers, recurring transactions, insights)
    # run from two 15-minute ticks (local_jobs). The jobs below work on instants; the one that runs at a time of day
    # keeps the default zone (SCHEDULER_TIMEZONE, default Asia/Yangon).
    app_tz = default_zone()
    scheduler = AsyncIOScheduler(timezone=app_tz)

    # --- NO WRAPPERS NEEDED ---
    # We can now pass the async functions directly to the scheduler.

    # --- ADD JOBS ---

    # The local-time jobs (local_jobs.LOCAL_JOBS: goal, budget and payment reminders, unusual spending, weekly and monthly
    # insights at the admin-set job times (defaults 09:00, 08:00, Monday 05:00, the 1st 06:00; tunables, 15-minute
    # steps), budget rollovers at 00:30, recurring transactions at 06:00, the daily reminder at each person's own time;
    # local_jobs.LAST_TICK is the last of these ticks in a day), every 15 minutes
    # in UTC (every zone's offset is a multiple of 15 minutes). Each run is claimed per subject and local date, so a
    # late, missed or overlapping tick never runs one twice; one tick at a time, a missed one runs once.
    # The insight jobs call the AI and can run for minutes, so they tick on their own: a long insight run never delays
    # the reminders, rollovers and recurring transactions.
    for job_id, name, jobs in (
        ("local_jobs_tick", "Run the reminders, rollovers and recurring transactions due on each clock", DAILY_JOBS),
        ("local_insights_tick", "Run the weekly and monthly insights due on each book's clock", INSIGHT_JOBS),
    ):
        scheduler.add_job(
            run_due_local_jobs,
            trigger=CronTrigger(minute="*/15", timezone=timezone.utc),
            kwargs={"jobs": jobs},
            id=job_id,
            name=name,
            replace_existing=True,
            coalesce=True,
            misfire_grace_time=15 * 60,
            max_instances=1,
        )

    # Downgrade expired Plus/Pro plans to free and notify the user, hourly so the "plan has ended"
    # notification arrives soon after the expiry time.
    # (Paid features already stop at the exact expiry: plans.access.effective_plan checks it.)
    scheduler.add_job(
        expire_paid_plans,
        trigger=CronTrigger(timezone=app_tz, minute=5),
        id="expire_paid_plans",
        name="Downgrade expired Plus and Pro plans",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )

    # Remind Plus-trial users the "ends soon" number of days (an admin setting, 3 by default) before the trial ends and on its last day, hourly. Each
    # reminder is claimed in the database first, so it goes out at most once however often this runs.
    scheduler.add_job(
        send_trial_reminders,
        trigger=CronTrigger(timezone=app_tz, minute=20),
        id="send_trial_reminders",
        name="Send Plus trial reminders",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )

    # Remind paying Plus / Pro users whose plan has an end date, the "ends soon" number of days (admin setting) before it ends and on its last day, on the
    # same hourly schedule. Each reminder is claimed in the database for that end date first, so it goes out at most
    # once per end date however often this runs (an admin extension to a new end date re-arms it).
    scheduler.add_job(
        send_plan_renewal_reminders,
        trigger=CronTrigger(timezone=app_tz, minute=20),
        id="send_plan_renewal_reminders",
        name="Send paid plan renewal reminders",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )

    # Tell each device whose sign-in has expired that it was signed out, hourly. The reminder is stamped in the database
    # as it is claimed, so each device gets at most one however often this runs (registering again re-arms it).
    scheduler.add_job(
        send_sign_in_reminders,
        trigger=CronTrigger(timezone=app_tz, minute=35),
        id="sign_in_reminders",
        name="Send sign-in reminders to signed-out devices",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )

    # Forget devices not seen for 60 days, daily at 03:15 (default zone).
    scheduler.add_job(
        delete_stale_devices,
        trigger=CronTrigger(timezone=app_tz, hour=3, minute=15),
        id="stale_devices",
        name="Delete stale devices",
        replace_existing=True,
        misfire_grace_time=6 * 3600,
        coalesce=True,
    )

    # Fail custom insights still pending 20 minutes after they were created (a job lost to a restart), every
    # 5 minutes: the use is given back and the user told it was not created.
    scheduler.add_job(
        fail_stuck_reports,
        trigger=CronTrigger(timezone=app_tz, minute="*/5"),
        id="custom_insight_sweeper",
        name="Fail stuck custom insights",
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=300,
    )

    # Send the scheduled admin broadcasts that are due, every minute. Each row is claimed in the database first, so it
    # goes out once however many runs overlap; rows over 6 hours late become `missed`, interrupted ones `failed`.
    scheduler.add_job(
        run_due_broadcasts,
        trigger=CronTrigger(minute="*", timezone=timezone.utc),
        id="due_broadcasts",
        name="Send scheduled broadcasts that are due",
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=60,
        max_instances=1,
    )

    # Start and end the scheduled plan changes that are due, every minute (spec section 7). Each start and end claims its
    # row by a conditional update inside the plans lock, so overlapping runs, Run now and End now never apply one twice.
    scheduler.add_job(
        run_due_plan_schedules,
        trigger=CronTrigger(minute="*", timezone=timezone.utc),
        id="plan_schedules",
        name="Start and end scheduled plan changes",
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=60,
        max_instances=1,
    )

    # Remove for good the accounts an admin deleted 30 or more days ago (account_hold), hourly. Each account is locked
    # and re-checked in its own transaction (still held and due), so overlapping runs, a restore or a "Remove now"
    # at the same moment never remove one twice or remove a restored account.
    scheduler.add_job(
        purge_due,
        trigger=CronTrigger(timezone=app_tz, minute=50),
        id="purge_held_accounts",
        name="Remove accounts held for 30 days",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )

    # Delete job records older than 14 days, alert events resolved over 90 days ago, all but the newest 50 server starts,
    # notifications older than 183 days and failed admin sign-ins older than 365, daily at 03:25 (default zone).
    scheduler.add_job(
        tidy_records,
        trigger=CronTrigger(timezone=app_tz, hour=3, minute=25),
        id="tidy_records",
        name="Tidy old job records, alerts, notifications and failed sign-ins",
        replace_existing=True,
        misfire_grace_time=6 * 3600,
        coalesce=True,
        max_instances=1,
    )

    # Check the alert rules and send alerts (and the daily summary once its time has passed), every 5 minutes in UTC.
    # A cron trigger, so a Run now returns to this schedule; every message is claimed in the database before it is
    # sent, so overlapping checks, a restart or a Run now never send one twice.
    scheduler.add_job(
        run_checks,
        trigger=CronTrigger(minute="*/5", timezone=timezone.utc),
        id="alert_checks",
        name="Check for problems and send alerts",
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=300,
        max_instances=1,
    )

    # Every run of every job above is recorded in job_runs by the scheduler's own events (job_events): no job function
    # is wrapped, and a job added later is recorded too.
    scheduler.add_listener(job_events.on_event, job_events.MASK)

    scheduler.start()
    logger.info(f"✅ Async Notification scheduler started (timezone: {app_tz})")

    global _current
    _current = scheduler
    return scheduler
