"""The one way an e2e suite puts a person on a plan (Task 3 of the plan-history work).

A person's plan lives in plan_periods (the view user_plan_now derives it). Suites used to poke the nine plan columns of
`users`; pgcompat now refuses that, and every fixture calls these helpers instead. Plain psycopg on the same database,
autocommit, one transaction per call.

While `users.subscription_type` still exists (the server has not been moved off the old columns yet, or has been and the
columns are not dropped yet) each helper also mirrors the old columns, so the suites pass against either server. The
mirroring goes when the columns are dropped.
"""
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Optional

import psycopg
from psycopg.rows import dict_row

import pgcompat

PLANS = ("free", "plus", "pro")
MARKER_AT = datetime(2000, 1, 1, tzinfo=UTC)  # a closed marker period: it never ranks latest


def in_days(days: float) -> datetime:
    """Now plus `days` (negative: in the past): the plan end of most fixtures."""
    return datetime.now(UTC) + timedelta(days=days)


def _old_columns(conn) -> bool:
    """Do the old plan columns still exist? Asked per call (a migration suite downgrades past their drop and back)."""
    return conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                        "AND table_name = 'users' AND column_name = 'subscription_type'").fetchone() is not None


def _insert(conn, user_id: str, plan: str, source: str, starts_at, ends_at, ended_at=None, end_reason=None) -> None:
    conn.execute(
        "INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at, ended_at, end_reason) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (str(uuid.uuid4()), user_id, plan, source, starts_at, ends_at, ended_at, end_reason))


def _insert_marker(conn, user_id: str) -> None:
    """A closed trial: the person claimed the free trial (and it ended). On conflict a trial row already exists."""
    conn.execute(
        "INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at, ended_at, end_reason) "
        "VALUES (%s, %s, 'plus', 'trial', %s, %s, %s, 'ended_by_admin') ON CONFLICT DO NOTHING",
        (str(uuid.uuid4()), user_id, MARKER_AT, MARKER_AT, MARKER_AT))


def set_plan_sql(user_id: str, plan: str, expires_at: Optional[datetime] = None, trial: bool = False) -> None:
    """Make `plan` the person's current plan, ending `expires_at` (None = lifetime). A past `expires_at` is allowed: it
    builds the state "the plan ran out and the expiry job has not closed it yet" (or, for free, "it ended then")."""
    if plan not in PLANS:
        raise ValueError(f"unknown plan {plan!r}")
    if trial and (plan == "free" or expires_at is None):
        raise ValueError("a trial is a paid plan with an end date")
    if plan == "free" and expires_at is not None and expires_at > datetime.now(UTC):
        raise ValueError("a free plan has no future end date")
    with psycopg.connect(pgcompat.PG_DSN, autocommit=True) as conn, conn.transaction():
        had_trial = conn.execute("SELECT 1 FROM plan_periods WHERE user_id = %s AND source = 'trial'",
                                 (user_id,)).fetchone() is not None
        conn.execute("DELETE FROM plan_periods WHERE user_id = %s", (user_id,))
        if trial:
            conn.execute(
                "INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at) "
                "VALUES (%s, %s, %s, 'trial', LEAST(now(), %s::timestamptz), %s)",
                (str(uuid.uuid4()), user_id, plan, expires_at, expires_at))
        else:
            if had_trial:
                _insert_marker(conn, user_id)
            if plan != "free":
                conn.execute(
                    "INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at) "
                    "VALUES (%s, %s, %s, 'admin', LEAST(now(), %s::timestamptz), %s)",
                    (str(uuid.uuid4()), user_id, plan, expires_at, expires_at))
            elif expires_at is not None:
                _insert(conn, user_id, "plus", "admin", expires_at, expires_at, expires_at, "expired")
        if _old_columns(conn):
            conn.execute(
                "UPDATE users SET subscription_type = %s, subscription_expires_at = %s, trial_ends_at = %s, "
                "has_claimed_free_trial = has_claimed_free_trial OR %s WHERE id = %s",
                (plan, expires_at, expires_at if trial else None, trial, user_id))


def move_plan_end_sql(user_id: str, ends_at: datetime) -> int:
    """Move the end of the person's current plan to `ends_at` (a lapsed, soon-ending or longer plan). Moving a paid
    plan's end re-arms its reminders, as the old date-keyed ones were; trial reminders were not. Returns the number of
    periods changed (0 when the person has no current period)."""
    with psycopg.connect(pgcompat.PG_DSN, autocommit=True) as conn, conn.transaction():
        cur = conn.execute(
            "UPDATE plan_periods SET ends_at = %s, starts_at = LEAST(starts_at, %s), "
            "reminder_soon_at = CASE WHEN source <> 'trial' THEN NULL ELSE reminder_soon_at END, "
            "reminder_last_at = CASE WHEN source <> 'trial' THEN NULL ELSE reminder_last_at END "
            "WHERE user_id = %s AND ended_at IS NULL", (ends_at, ends_at, user_id))
        n = cur.rowcount
        if _old_columns(conn):
            conn.execute(
                "UPDATE users SET subscription_expires_at = %(e)s, "
                "plan_reminder_3d_for = CASE WHEN trial_ends_at IS NULL THEN NULL ELSE plan_reminder_3d_for END, "
                "plan_reminder_last_for = CASE WHEN trial_ends_at IS NULL THEN NULL ELSE plan_reminder_last_for END, "
                "trial_ends_at = CASE WHEN trial_ends_at IS NOT NULL THEN %(e)s END WHERE id = %(u)s",
                {"e": ends_at, "u": user_id})
        return n


def mark_trial_claimed_sql(user_id: str) -> None:
    """The person has claimed the free trial (it is over): a closed trial marker, unless a trial row exists."""
    with psycopg.connect(pgcompat.PG_DSN, autocommit=True) as conn, conn.transaction():
        _insert_marker(conn, user_id)
        if _old_columns(conn):
            conn.execute("UPDATE users SET has_claimed_free_trial = true WHERE id = %s", (user_id,))


def plan_fields(user_id: str) -> Optional[Dict[str, Any]]:
    """The person's plan as the server derives it (the view user_plan_now): subscription_type, subscription_expires_at,
    trial_ends_at and has_claimed_free_trial. None when there is no such person."""
    with psycopg.connect(pgcompat.PG_DSN, autocommit=True) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial "
                    "FROM user_plan_now WHERE user_id = %s", (user_id,))
        return cur.fetchone()


def periods_of(user_id: str) -> List[dict]:
    """Every period of the person, newest first (the order user_plan_now picks the latest in)."""
    with psycopg.connect(pgcompat.PG_DSN, autocommit=True) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM plan_periods WHERE user_id = %s "
                    "ORDER BY ended_at DESC NULLS FIRST, starts_at DESC, id DESC", (user_id,))
        return cur.fetchall()
