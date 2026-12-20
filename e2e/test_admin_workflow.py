"""Admin redesign Step 2, Round E: workflow and messaging (docs/superpowers/specs/2026-12-21-admin-step2-round-e-design.md).

Sections (named on the command line, all by default):
  schema -- the round's one migration (b3f7d1e9a5c2): every new column with its type and nullability, the new tables'
    columns, the checks the database enforces (feedback status, a positive quoted price, a group broadcast needs its
    rules and only it has them, the change area, a schedule's end after its start, a group name's length and its
    uniqueness ignoring case, a reply's length), deleting an admin clears both assignees, every index and named
    constraint; then a real downgrade (a 'waiting' feedback goes back to 'pending', a sent group broadcast is deleted,
    the new tables and columns go) and upgrade, twice; the database is left at head.
  assign -- assignment (spec section 1): GET /api/admin/assignees; PUT /api/admin/upgrade-requests/{id}/assignee
    (assign, the same again is a no-op with no log, a take-over, unassign, not_assignable, 404, 409 once handled with
    the assignee kept), GET /upgrade-requests?mine=true and /upgrade-requests/counts (diffs on the test's own rows);
    PUT /api/admin/feedback/{id}/assignee and GET /api/admin/feedback?assigned=me|none|<id>; deleting an admin clears
    their request and feedback; demoting one to moderator clears their pending request and unresolved feedback only.
    Every route is called as moderator, admin, super admin and unauthenticated.
  feedback -- Waiting on user, counts, bulk and the reply (spec section 2): PUT /feedback/{id}/status waiting (logged,
    ?status=waiting, left out of pending_counts, stats.waiting and stats.mine, mine null for a moderator);
    POST /feedback/bulk (status, assign, unassign, not_found, not_assignable, limits); POST /feedback/{id}/reply (the
    notice in the person's language, the reply row, the log, the status after, 409 suspended, 404 held / gone);
    send_person_message without keywords. Every route as moderator, admin, super admin and unauthenticated.
  renew -- Renew as before and the quoted price (spec sections 3 and 7, R6-R8, R26): renew_rule.add_months_yangon
    (Yangon calendar months, the 31st clamped), offer() and sql.money.latest_paid_payments in-process on people made by
    SQL (from the current end, from now on Free or a trial, not for another paid plan, a lifetime plan, a 0 Ks gift or
    48 months; the latest payment wins); POST /api/admin/users/{id}/renew (today's listed price for an empty box, a
    typed amount, exactly 36 months, 409 changed / not_offered, validation, roles); a linked renewal request (closed
    and linked to the new period, reopened when the plan change fails, refusals); the list rows' renew_as_before,
    quoted_price_mmk and price_now_mmk (null for a moderator); the quoted price stored on send and update; renew_as_before
    on /growth/ending with kyat for a super admin only. Plus prices are set for the section and put back after.
  clean -- nothing this suite makes is left (scoped to its own wfl- marks).

Counts are never asserted globally: every check reads the suite's own rows (found by id) or a before/after diff.
Throwaway people, admins, tags, groups (names), broadcasts (titles), schedules (names) carry the prefix wfl-.
"""
import asyncio
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta, timezone

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")
PREFIX = "wfl-"
PW = "secret123"
YANGON = timezone(timedelta(hours=6, minutes=30))
HEAD = "b3f7d1e9a5c2"  # the round's migration
BEFORE_ROUND = "a2e6c9f4d7b1"  # the revision it revises


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _backend_async(coro_fn):
    """Run backend async code in-process (its DB engine binds to the loop: one asyncio.run per call, a fresh engine)."""
    async def go():
        from sql import db as sqldb
        try:
            return await coro_fn()
        finally:
            await sqldb.dispose_engine()
    return asyncio.run(go())


def _admin(c, role):
    """A throwaway admin of `role`, signed in -> (auth headers, id, email). Its name is "wfl <role> <4 hex>"."""
    import admin_utils
    tag = uuid.uuid4().hex[:8]
    email, pw = f"{PREFIX}{role}-{tag}@example.com", "wfl-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"wfl {role} {tag[:4]}", "email": email,
                          "password": admin_utils.get_password_hash(pw), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    r = c.post("/api/admin/login", json={"email": email, "password": pw})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}, aid, email


def _admin_name(aid):
    return db.sql("SELECT name FROM admins WHERE id = %s", aid)[0]["name"]


def _person(c, made, label, verified=True):
    """A person with a password (id, email, h: the auth header when verified), its id added to `made`."""
    email = f"{PREFIX}{label}-{uuid.uuid4().hex[:8]}@example.com"
    c.post("/api/auth/register", json={"name": label, "email": email, "password": PW})
    uid = db.users.find_one({"email": email})["_id"]
    made.append(uid)
    token = None
    if verified:
        db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        token = c.post("/api/auth/login", json={"email": email, "password": PW}).json().get("access_token")
    return {"id": uid, "email": email, "h": {"Authorization": f"Bearer {token}"}}


# Rows the suite names with its prefix in tables a person or admin delete doesn't reach (a table not there yet, before
# the migration, is skipped).
_PREFIXED = [
    ("admin_tags", "lower(name)"),
    ("saved_groups", "lower(name)"),
    ("broadcasts", "title"),
    ("plan_schedules", "name"),
    ("settings_changes", "lower(admin_email)"),
]


def _cleanup(made_users, made_admins):
    """Delete the throwaway people (their requests, feedback and replies go with them) and admins (and their log rows),
    then every wfl- tag, group, broadcast, schedule and change row."""
    if made_users:
        db.sql("DELETE FROM payments WHERE user_id = ANY(%s)", made_users)
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
        db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", made_admins)
    for table, column in _PREFIXED:
        if db.sql("SELECT to_regclass(%s) IS NOT NULL AS t", "public." + table)[0]["t"]:
            db.sql(f"DELETE FROM {table} WHERE {column} LIKE %s", PREFIX + "%")


# ----------------------------------------------------------------------------------------------- test-data helpers
def _yangon(y, m, d, hh=12, mm=0):
    """An aware datetime at that Yangon wall-clock time."""
    return datetime(y, m, d, hh, mm, tzinfo=YANGON)


def _payment(uid, plan, months, amount, at, source="entered"):
    """A payments row for the person (paid at `at`); a list_price or estimated row records `amount` as its listed price.
    Returns its id."""
    pid = str(uuid.uuid4())
    email = db.sql("SELECT email FROM users WHERE id = %s", uid)[0]["email"]
    db.sql("INSERT INTO payments (id, user_id, user_email, plan, months, amount_mmk, source, list_price_mmk, paid_at) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
           pid, uid, email, plan, months, amount, source, None if source == "entered" else amount, at)
    return pid


def _period(uid, plan, source, starts_at, ends_at, ended_at=None, end_reason=None, payment_amount=None, soon=None,
            last=None):
    """A plan_periods row (soon / last: its reminder stamps). With `payment_amount` also a typed payments row paid at
    `starts_at` for the period's length in months, linked by payment_id. Returns the period id."""
    payment_id = None
    if payment_amount is not None:
        months = max(1, round((ends_at - starts_at).days / 30.4)) if ends_at is not None else 0
        payment_id = _payment(uid, plan, months, payment_amount, starts_at)
    pid = str(uuid.uuid4())
    db.sql("INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at, ended_at, end_reason, payment_id, "
           "reminder_soon_at, reminder_last_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
           pid, uid, plan, source, starts_at, ends_at, ended_at, end_reason, payment_id, soon, last)
    return pid


def _feedback(uid, status="pending", category="bug"):
    """A feedback row from the person (their email and name copied in, as the app's route does). Returns its id."""
    fid = str(uuid.uuid4())
    u = db.sql("SELECT email, name FROM users WHERE id = %s", uid)[0]
    db.sql("INSERT INTO feedback (id, user_id, user_email, user_name, category, message, status) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s)", fid, uid, u["email"], u["name"], category, PREFIX + "feedback", status)
    return fid


def _tag(c, h, name):
    """A tag made through POST /api/admin/tags (name should start with wfl-). Returns its id."""
    r = c.post("/api/admin/tags", headers=h, json={"name": name, "tone": "grey"})
    if r.status_code != 200:
        raise RuntimeError(f"_tag: POST /api/admin/tags {r.status_code} {r.text[:200]}")
    return r.json()["id"]


def _logs(admin_id, action):
    """The admin's log rows of `action`, oldest first."""
    return db.sql("SELECT * FROM admin_action_logs WHERE admin_id = %s AND action = %s ORDER BY timestamp, id",
                  admin_id, action)


def _refused(query, *params):
    """None when the database takes the statement; when it refuses it, the name of the constraint it broke (psycopg's
    diag.constraint_name), or "<error class>: <message>" when no constraint was named (a missing table or column, a
    typo), so a refusal check can't pass for the wrong reason."""
    try:
        db.sql(query, *params)
    except Exception as e:  # noqa: BLE001
        diag = getattr(e, "diag", None)
        name = getattr(diag, "constraint_name", None) if diag is not None else None
        return name or f"{type(e).__name__}: {str(e)[:120]}"
    return None


def _alembic(*args):
    """Run an Alembic command against the e2e database -> (ok, tail of its output). As test_plans.alembic."""
    p = subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", *args], capture_output=True, text=True,
                       cwd=stubenv.BACKEND, env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=300)
    return p.returncode == 0, (p.stdout + p.stderr)[-500:]


def _revision():
    rows = db.sql("SELECT version_num FROM alembic_version")
    return rows[0]["version_num"] if rows else None


def _code(r):
    """The refusal code of an HTTP answer (detail.code), or None."""
    try:
        detail = r.json().get("detail")
    except Exception:  # noqa: BLE001
        return None
    return detail.get("code") if isinstance(detail, dict) else None


# -------------------------------------------------------------------------------------------------------------- schema
NEW_COLUMNS = {
    ("upgrade_requests", "assigned_to"): ("text", "YES"),
    ("upgrade_requests", "assigned_at"): ("timestamp with time zone", "YES"),
    ("upgrade_requests", "quoted_price_mmk"): ("integer", "YES"),
    ("feedback", "assigned_to"): ("text", "YES"),
    ("feedback", "assigned_at"): ("timestamp with time zone", "YES"),
    ("broadcasts", "group_id"): ("text", "YES"),
    ("broadcasts", "group_name"): ("text", "YES"),
    ("broadcasts", "group_rules"): ("jsonb", "YES"),
}
TS_TYPE = "timestamp with time zone"
NEW_TABLES = {
    "feedback_replies": {
        "id": ("text", "NO"), "feedback_id": ("text", "NO"), "admin_id": ("text", "YES"), "admin_email": ("text", "NO"),
        "message": ("text", "NO"), "sent_at": (TS_TYPE, "NO"), "devices": ("integer", "NO"),
    },
    "saved_groups": {
        "id": ("text", "NO"), "name": ("text", "NO"), "rules": ("jsonb", "NO"), "created_by_id": ("text", "YES"),
        "created_by_email": ("text", "NO"), "created_at": (TS_TYPE, "NO"), "updated_at": (TS_TYPE, "NO"),
        "updated_by_email": ("text", "YES"), "last_used_at": (TS_TYPE, "YES"),
    },
    "settings_changes": {
        "id": ("text", "NO"), "area": ("text", "NO"), "kind": ("text", "NO"), "items": ("jsonb", "NO"),
        "summary": ("text", "NO"), "admin_id": ("text", "YES"), "admin_email": ("text", "NO"),
        "created_at": (TS_TYPE, "NO"), "undoes_id": ("text", "YES"), "schedule_id": ("text", "YES"),
    },
    "plan_schedules": {
        "id": ("text", "NO"), "name": ("text", "NO"), "items": ("jsonb", "NO"), "before": ("jsonb", "YES"),
        "starts_at": (TS_TYPE, "NO"), "ends_at": (TS_TYPE, "YES"), "has_price": ("boolean", "NO"),
        "status": ("text", "NO"), "start_change_id": ("text", "YES"), "end_change_id": ("text", "YES"),
        "error": ("text", "YES"), "created_by_id": ("text", "YES"), "created_by_email": ("text", "NO"),
        "created_at": (TS_TYPE, "NO"), "cancelled_at": (TS_TYPE, "YES"), "cancelled_by_email": ("text", "YES"),
        "started_at": (TS_TYPE, "YES"), "finished_at": (TS_TYPE, "YES"),
    },
}
NEW_INDEXES = {
    "upgrade_requests": {"ix_upgrade_requests_assigned_pending"},
    "feedback": {"ix_feedback_assigned_status"},
    "feedback_replies": {"pk_feedback_replies", "ix_feedback_replies_feedback_sent"},
    "saved_groups": {"pk_saved_groups", "uq_saved_groups_lower_name"},
    "settings_changes": {"pk_settings_changes", "ix_settings_changes_area_created", "ix_settings_changes_undoes"},
    "plan_schedules": {"pk_plan_schedules", "ix_plan_schedules_status_starts", "ix_plan_schedules_status_ends"},
}
NEW_CONSTRAINTS = {
    "fk_upgrade_requests_assigned_to_admins", "ck_upgrade_requests_quoted_price_positive",
    "fk_feedback_assigned_to_admins", "ck_feedback_status",
    "fk_feedback_replies_feedback_id_feedback", "ck_feedback_replies_message_len",
    "ck_saved_groups_name_len", "ck_broadcasts_target", "ck_broadcasts_group_rules",
    "ck_settings_changes_area", "ck_settings_changes_kind", "ck_settings_changes_summary_len",
    "ck_plan_schedules_name_len", "ck_plan_schedules_ends_after_start", "ck_plan_schedules_status",
    "ck_plan_schedules_error_len",
}


def _columns(table):
    return {r["column_name"]: (r["data_type"], r["is_nullable"]) for r in db.sql(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = %s", table)}


def _round_schema():
    """(how many of the four new tables exist, how many of the eight new columns exist)."""
    tables = sum(1 for t in NEW_TABLES
                 if db.sql("SELECT to_regclass(%s) IS NOT NULL AS t", "public." + t)[0]["t"])
    columns = sum(1 for (t, col) in NEW_COLUMNS if col in _columns(t))
    return tables, columns


def _schema_columns():
    got = {key: _columns(key[0]).get(key[1]) for key in NEW_COLUMNS}
    check(got == NEW_COLUMNS, "schema: upgrade_requests, feedback and broadcasts have their new columns (type, null)",
          str({k: v for k, v in got.items() if v != NEW_COLUMNS[k]}))
    for table, want in NEW_TABLES.items():
        cols = _columns(table)
        check(cols == want, f"schema: {table} has its columns (type, null)", str(cols))
    defaults = {(r["table_name"], r["column_name"]): r["column_default"] for r in db.sql(
        "SELECT table_name, column_name, column_default FROM information_schema.columns WHERE table_schema = 'public' "
        "AND (table_name, column_name) IN (('feedback_replies','sent_at'), ('feedback_replies','devices'), "
        "('saved_groups','created_at'), ('saved_groups','updated_at'), ('settings_changes','created_at'), "
        "('plan_schedules','created_at'))")}
    check(len(defaults) == 6 and defaults[("feedback_replies", "devices")] == "0"
          and all(v == "now()" for k, v in defaults.items() if k != ("feedback_replies", "devices")),
          "schema: sent_at / created_at / updated_at default to now() and devices to 0", str(defaults))


def _schema_indexes():
    for table, want in NEW_INDEXES.items():
        got = {r["indexname"] for r in db.sql("SELECT indexname FROM pg_indexes WHERE tablename = %s", table)}
        check(want <= got, f"schema: {table} has its indexes {sorted(want)}", str(got))
    defs = {r["indexname"]: r["indexdef"] for r in db.sql(
        "SELECT indexname, indexdef FROM pg_indexes WHERE indexname = ANY(%s)",
        ["ix_upgrade_requests_assigned_pending", "uq_saved_groups_lower_name", "ix_settings_changes_area_created",
         "ix_feedback_assigned_status"])}
    check("(assigned_to)" in defs.get("ix_upgrade_requests_assigned_pending", "")
          and "WHERE (status = 'pending'::text)" in defs.get("ix_upgrade_requests_assigned_pending", ""),
          "schema: ix_upgrade_requests_assigned_pending is on assigned_to of pending requests", str(defs))
    check("UNIQUE" in defs.get("uq_saved_groups_lower_name", "") and "lower(name)" in defs.get(
        "uq_saved_groups_lower_name", ""), "schema: uq_saved_groups_lower_name is unique on lower(name)", str(defs))
    check("(area, created_at DESC)" in defs.get("ix_settings_changes_area_created", ""),
          "schema: ix_settings_changes_area_created is on (area, created_at DESC)", str(defs))
    check("(assigned_to, status)" in defs.get("ix_feedback_assigned_status", ""),
          "schema: ix_feedback_assigned_status is on (assigned_to, status)", str(defs))
    got = {r["conname"] for r in db.sql("SELECT conname FROM pg_constraint WHERE conname = ANY(%s)",
                                        sorted(NEW_CONSTRAINTS))}
    check(got == NEW_CONSTRAINTS, "schema: every new check and foreign key has its convention name",
          str(sorted(NEW_CONSTRAINTS - got)))
    rules = {r["conname"]: r["confdeltype"] for r in db.sql(
        "SELECT conname, confdeltype FROM pg_constraint WHERE contype = 'f' AND conname = ANY(%s)",
        ["fk_upgrade_requests_assigned_to_admins", "fk_feedback_assigned_to_admins",
         "fk_feedback_replies_feedback_id_feedback"])}
    check(rules == {"fk_upgrade_requests_assigned_to_admins": "n", "fk_feedback_assigned_to_admins": "n",
                    "fk_feedback_replies_feedback_id_feedback": "c"},
          "schema: both assignees are SET NULL and a reply CASCADEs with its feedback", str(rules))


def _schema_checks(person):
    uid = person["id"]
    fid = _feedback(uid)
    gid1, gid2 = PREFIX + uuid.uuid4().hex[:8], PREFIX + uuid.uuid4().hex[:8]
    bad = PREFIX + uuid.uuid4().hex[:8]
    now = datetime.now(UTC)
    request_sql = ("INSERT INTO upgrade_requests (id, user_id, plan, status, quoted_price_mmk) "
                   "VALUES (%s, %s, 'pro', 'dismissed', %s)")
    broadcast_sql = ("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, "
                     "created_by_email, group_id, group_name, group_rules) "
                     "VALUES (%s, %s, 'm', 'system_broadcast', %s, 'cancelled', now(), 'x@example.com', %s, %s, "
                     "%s::jsonb)")
    change_sql = ("INSERT INTO settings_changes (id, area, kind, items, summary, admin_email) "
                  "VALUES (%s, %s, 'edit', '[]'::jsonb, 's', %s)")
    schedule_sql = ("INSERT INTO plan_schedules (id, name, items, starts_at, ends_at, has_price, status, "
                    "created_by_email) VALUES (%s, %s, '[]'::jsonb, %s, %s, false, 'scheduled', 'x@example.com')")
    group_sql = "INSERT INTO saved_groups (id, name, rules, created_by_email) VALUES (%s, %s, '[]'::jsonb, 'x@example.com')"
    reply_sql = "INSERT INTO feedback_replies (id, feedback_id, admin_email, message) VALUES (%s, %s, 'x@example.com', %s)"
    # Each refusal with the constraint that must refuse it (a missing table or a typo names none, and fails the check).
    refusals = {
        "feedback.status 'x'": ("ck_feedback_status",
                                _refused("UPDATE feedback SET status = 'x' WHERE id = %s", fid)),
        "upgrade_requests.quoted_price_mmk 0": ("ck_upgrade_requests_quoted_price_positive",
                                                _refused(request_sql, bad, uid, 0)),
        "a group broadcast without rules": ("ck_broadcasts_group_rules",
                                            _refused(broadcast_sql, bad, PREFIX + "b", "group", gid1, "wfl-A", None)),
        "an 'all' broadcast with rules": ("ck_broadcasts_group_rules",
                                          _refused(broadcast_sql, bad, PREFIX + "b", "all", None, None, "[]")),
        "a broadcast target 'x'": ("ck_broadcasts_target",
                                   _refused(broadcast_sql, bad, PREFIX + "b", "x", None, None, None)),
        "settings_changes.area 'x'": ("ck_settings_changes_area",
                                      _refused(change_sql, bad, "x", PREFIX + "x@example.com")),
        "plan_schedules ends_at = starts_at": ("ck_plan_schedules_ends_after_start",
                                               _refused(schedule_sql, bad, PREFIX + "s", now, now)),
        "plan_schedules ends_at before starts_at": ("ck_plan_schedules_ends_after_start", _refused(
            schedule_sql, bad, PREFIX + "s", now, now - timedelta(hours=1))),
        "a 61-character group name": ("ck_saved_groups_name_len", _refused(group_sql, bad, PREFIX + "x" * 57)),
        "a 301-character reply": ("ck_feedback_replies_message_len", _refused(reply_sql, bad, fid, "r" * 301)),
        "an empty reply": ("ck_feedback_replies_message_len", _refused(reply_sql, bad, fid, "")),
    }
    accepted = {
        "feedback.status 'waiting'": _refused("UPDATE feedback SET status = 'waiting' WHERE id = %s", fid),
        "upgrade_requests.quoted_price_mmk 1": _refused(request_sql, bad, uid, 1),
        "a group named wfl-A": _refused(group_sql, gid1, "wfl-A"),
        "a group broadcast with its rules": _refused(broadcast_sql, bad, PREFIX + "b", "group", gid1, "wfl-A", "[]"),
        "settings_changes.area 'plans'": _refused(change_sql, bad, "plans", PREFIX + "x@example.com"),
        "plan_schedules ends_at after starts_at": _refused(schedule_sql, bad, PREFIX + "s", now,
                                                           now + timedelta(minutes=1)),
        "a 60-character group name": _refused(group_sql, gid2, PREFIX + "y" * 56),
        "a 300-character reply": _refused(reply_sql, bad, fid, "r" * 300),
    }
    # gid3: a fresh id, so the unique index on lower(name) (not the primary key) is what refuses it.
    refusals["two groups wfl-A and WFL-a"] = ("uq_saved_groups_lower_name",
                                              _refused(group_sql, PREFIX + uuid.uuid4().hex[:8], "WFL-a"))
    check(all(v is None for v in accepted.values()),
          "schema: the database takes " + ", ".join(accepted), str({k: v for k, v in accepted.items() if v is not None}))
    for label, (want, got) in refusals.items():
        check(got == want, f"schema: {want} refuses {label}", str(got))
    reply = db.sql("SELECT devices, sent_at FROM feedback_replies WHERE id = %s", bad)
    check(len(reply) == 1 and reply[0]["devices"] == 0 and reply[0]["sent_at"] is not None,
          "schema: a reply row gets devices 0 and sent_at now by default", str(reply))
    db.sql("DELETE FROM feedback WHERE id = %s", fid)
    left = db.sql("SELECT count(*) AS n FROM feedback_replies WHERE id = %s", bad)[0]["n"]
    check(left == 0, "schema: deleting a feedback deletes its replies", str(left))
    db.sql("DELETE FROM broadcasts WHERE id = %s", bad)
    db.sql("DELETE FROM saved_groups WHERE id = ANY(%s)", [gid1, gid2])
    db.sql("DELETE FROM upgrade_requests WHERE id = %s", bad)
    db.sql("DELETE FROM settings_changes WHERE id = %s", bad)
    db.sql("DELETE FROM plan_schedules WHERE id = %s", bad)


def _schema_admin_delete(person):
    """Deleting an admin (by SQL) sets upgrade_requests.assigned_to and feedback.assigned_to to NULL."""
    import admin_utils
    aid = str(uuid.uuid4())
    db.sql("INSERT INTO admins (id, name, email, password, role) VALUES (%s, 'wfl gone', %s, %s, 'admin')",
           aid, f"{PREFIX}gone-{aid[:8]}@example.com", admin_utils.get_password_hash("wfl-admin-pass-1"))
    rid = str(uuid.uuid4())
    fid = _feedback(person["id"])
    try:
        db.sql("INSERT INTO upgrade_requests (id, user_id, plan, status, assigned_to, assigned_at) "
               "VALUES (%s, %s, 'pro', 'dismissed', %s, now())", rid, person["id"], aid)
        db.sql("UPDATE feedback SET assigned_to = %s, assigned_at = now() WHERE id = %s", aid, fid)
        db.sql("DELETE FROM admins WHERE id = %s", aid)
        got = (db.sql("SELECT assigned_to FROM upgrade_requests WHERE id = %s", rid)[0]["assigned_to"],
               db.sql("SELECT assigned_to FROM feedback WHERE id = %s", fid)[0]["assigned_to"])
        check(got == (None, None), "schema: deleting an admin sets both assignees to NULL", str(got))
        refused = _refused("UPDATE feedback SET assigned_to = %s WHERE id = %s", "no-such-admin", fid)
        check(refused == "fk_feedback_assigned_to_admins", "schema: an assignee must be an admin (foreign key)",
              str(refused))
        refused = _refused("UPDATE upgrade_requests SET assigned_to = %s WHERE id = %s", "no-such-admin", rid)
        check(refused == "fk_upgrade_requests_assigned_to_admins",
              "schema: a request's assignee must be an admin (foreign key)", str(refused))
    finally:
        db.sql("DELETE FROM upgrade_requests WHERE id = %s", rid)
        db.sql("DELETE FROM feedback WHERE id = %s", fid)
        db.sql("DELETE FROM admins WHERE id = %s", aid)


def _schema_migration(person):
    """The real migration: a 'waiting' feedback and a sent group broadcast, down to the revision before (the new tables
    and columns go, the feedback is 'pending', the broadcast is gone, the old checks are back), up to head (all back),
    down and up once more. Whatever happens, the database is left at head."""
    at_head = _revision()
    check(at_head == HEAD, "schema: the e2e database is at the round's revision", str(at_head))
    if at_head != HEAD:
        return
    fid = _feedback(person["id"], status="waiting")
    bid = PREFIX + uuid.uuid4().hex[:8]
    db.sql("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_email, "
           "sent_at, group_id, group_name, group_rules) VALUES (%s, %s, 'm', 'system_broadcast', 'group', 'sent', now(), "
           "'x@example.com', now(), %s, 'wfl-g', %s::jsonb)", bid, PREFIX + "group broadcast", PREFIX + "g",
           json.dumps([{"field": "language", "op": "is", "value": "en"}]))
    try:
        ok, out = _alembic("downgrade", BEFORE_ROUND)
        check(ok and _revision() == BEFORE_ROUND and _round_schema() == (0, 0),
              "schema: downgrade drops the new tables and columns", f"{_round_schema()} {out}")
        status = db.sql("SELECT status FROM feedback WHERE id = %s", fid)
        check(status == [{"status": "pending"}], "schema: downgrade turns a 'waiting' feedback back to 'pending'",
              str(status))
        gone = db.sql("SELECT count(*) AS n FROM broadcasts WHERE id = %s", bid)[0]["n"]
        check(gone == 0, "schema: downgrade deletes the group broadcast", str(gone))
        old = (_refused("UPDATE feedback SET status = 'waiting' WHERE id = %s", fid),
               _refused("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, "
                        "created_by_email) VALUES (%s, %s, 'm', 'system_broadcast', 'group', 'cancelled', now(), "
                        "'x@example.com')", bid, PREFIX + "b"))
        check(old == ("ck_feedback_status", "ck_broadcasts_target"),
              "schema: after the downgrade the old checks refuse 'waiting' and 'group' again", str(old))
        ok, out = _alembic("upgrade", "head")
        check(ok and _revision() == HEAD and _round_schema() == (4, 8),
              "schema: upgrade to head brings the tables and columns back", f"{_round_schema()} {out}")
        ok1, out1 = _alembic("downgrade", BEFORE_ROUND)
        down = _round_schema()
        ok2, out2 = _alembic("upgrade", "head")
        check(ok1 and down == (0, 0) and ok2 and _revision() == HEAD and _round_schema() == (4, 8),
              "schema: down, up, down and up again: everything goes and comes back", f"{down} {out1} {out2}")
    finally:
        ok, out = _alembic("upgrade", "head")  # whatever happened above, leave the database at head
        db.sql("DELETE FROM feedback WHERE id = %s", fid)
        db.sql("DELETE FROM broadcasts WHERE id = %s", bid)
        check(ok and _revision() == HEAD, "schema: the e2e database is left at head", out)


def section_schema():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users = []
    try:
        person = _person(c, made_users, "schema", verified=False)
        for step in (_schema_columns, _schema_indexes, lambda: _schema_checks(person),
                     lambda: _schema_admin_delete(person), lambda: _schema_migration(person)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "schema: a step runs", repr(e)[:300])
    finally:
        _cleanup(made_users, [])


# -------------------------------------------------------------------------------------------------------------- assign
UR_URL = "/api/admin/upgrade-requests"
FB_URL = "/api/admin/feedback"


def _request_of(c, person, plan="pro"):
    """The person's pending upgrade request, made through POST /api/plan/upgrade-request. Returns its id."""
    r = c.post("/api/plan/upgrade-request", headers=person["h"], json={"plan": plan})
    if r.status_code != 200:
        raise RuntimeError(f"_request_of: {r.status_code} {r.text[:200]}")
    return db.sql("SELECT id FROM upgrade_requests WHERE user_id = %s AND status = 'pending'", person["id"])[0]["id"]


def _assigned(table, row_id):
    return db.sql(f"SELECT assigned_to, assigned_at FROM {table} WHERE id = %s", row_id)[0]


def _listed_request(c, h, status, rid):
    """The request's row in GET /upgrade-requests?status=..., paging through the whole list; None when not listed."""
    skip = 0
    while True:
        r = c.get(UR_URL, headers=h, params={"status": status, "skip": skip, "limit": 200})
        if r.status_code != 200:
            raise RuntimeError(f"_listed_request: {r.status_code} {r.text[:200]}")
        page = r.json()
        for x in page:
            if x["id"] == rid:
                return x
        if len(page) < 200:
            return None
        skip += 200


def _mine_ids(c, h):
    r = c.get(UR_URL, headers=h, params={"status": "pending", "mine": "true", "limit": 200})
    return {x["id"] for x in r.json()} if r.status_code == 200 else None


def _mine_count(c, h):
    r = c.get(UR_URL + "/counts", headers=h)
    return r.json().get("mine") if r.status_code == 200 else None


def _assignees(c, sh, adm_h, mod_h, sid, aid, mid):
    r = c.get("/api/admin/assignees", headers=adm_h)
    items = r.json().get("items") if r.status_code == 200 else None
    ids = {x["id"]: x for x in items or []}
    check(r.status_code == 200 and sid in ids and aid in ids and mid not in ids,
          "assign: GET /assignees as admin lists the test admin and super admin, never the moderator", r.text[:200])
    check(ids.get(aid) == {"id": aid, "name": _admin_name(aid), "role": "admin"}
          and ids.get(sid, {}).get("role") == "super_admin",
          "assign: each assignee is {id, name, role}", str(ids.get(aid)))
    roles = {x["role"] for x in items or []}
    check(roles <= {"admin", "super_admin"}, "assign: only admins and super admins are listed", str(roles))
    names = [(x["name"].lower(), x["id"]) for x in items or []]
    check(names == sorted(names), "assign: assignees are listed by name", str(names[:5]))
    codes = (c.get("/api/admin/assignees", headers=sh).status_code,
             c.get("/api/admin/assignees", headers=mod_h).status_code, c.get("/api/admin/assignees").status_code)
    check(codes == (200, 403, 401), "assign: GET /assignees is 200 for a super admin, 403 for a moderator, 401 "
                                    "unauthenticated", str(codes))


def _assign_requests(c, made, sh, adm_h, mod_h, sid, aid, mid):
    person = _person(c, made, "asker")
    rid = _request_of(c, person)
    url = f"{UR_URL}/{rid}/assignee"
    a_name, s_name = _admin_name(aid), _admin_name(sid)

    r = c.put(url, headers=adm_h, json={"admin_id": aid})
    row = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and row.get("id") == rid and row.get("assigned_to") == {"id": aid, "name": a_name},
          "assign: an admin assigns a pending request to themself -> the list row with assigned_to {id, name}",
          r.text[:300])
    check(row.get("status") == "pending" and "grant_until" in row and row.get("user_id") == person["id"],
          "assign: the answer is the row as the list shows it", str(sorted(row)))
    stamp = _assigned("upgrade_requests", rid)
    check(stamp["assigned_to"] == aid and stamp["assigned_at"] is not None, "assign: assigned_to and assigned_at stored",
          str(stamp))
    logs = _logs(aid, "upgrade_request_assigned")
    check(len(logs) == 1 and logs[0]["details"] == f"to {a_name}" and logs[0]["target_user_id"] == person["id"]
          and logs[0]["target_user_email"] == person["email"],
          "assign: one upgrade_request_assigned log 'to <name>' about the person", str(logs))

    r = c.put(url, headers=adm_h, json={"admin_id": aid})
    check(r.status_code == 200 and r.json().get("assigned_to", {}).get("id") == aid
          and len(_logs(aid, "upgrade_request_assigned")) == 1
          and _assigned("upgrade_requests", rid)["assigned_at"] == stamp["assigned_at"],
          "assign: the same admin again is 200, changes nothing and logs nothing", r.text[:200])

    mine = _mine_ids(c, adm_h)
    check(mine is not None and rid in mine, "assign: GET ?status=pending&mine=true as the admin lists it", str(mine))
    a_before = _mine_count(c, adm_h)
    check(isinstance(a_before, int) and a_before >= 1, "assign: /counts as the admin has mine >= 1", str(a_before))
    listed = _listed_request(c, sh, "pending", rid)
    check(listed is not None and listed["assigned_to"] == {"id": aid, "name": a_name},
          "assign: the plain pending list shows the assignee", str(listed))
    listed = _listed_request(c, mod_h, "pending", rid)
    check(listed is not None and listed["assigned_to"] == {"id": aid, "name": a_name},
          "assign: a moderator's list shows the assignee too", str(listed))

    r = c.put(url, headers=sh, json={"admin_id": sid})
    check(r.status_code == 200 and r.json().get("assigned_to") == {"id": sid, "name": s_name},
          "assign: a super admin takes it over", r.text[:200])
    logs = _logs(sid, "upgrade_request_assigned")
    check(len(logs) == 1 and logs[0]["details"] == f"to {s_name}", "assign: the take-over is a second log row",
          str(logs))
    mine = _mine_ids(c, adm_h)
    check(mine is not None and rid not in mine, "assign: after the take-over it is not in the admin's Mine", str(mine))
    check(_mine_count(c, adm_h) == a_before - 1, "assign: the admin's mine count drops by one",
          f"{_mine_count(c, adm_h)} vs {a_before}")
    s_before = _mine_count(c, sh)

    r = c.put(url, headers=sh, json={"admin_id": None})
    check(r.status_code == 200 and r.json().get("assigned_to") is None
          and _assigned("upgrade_requests", rid) == {"assigned_to": None, "assigned_at": None},
          "assign: unassign (null) -> assigned_to null, both columns cleared", r.text[:200])
    logs = _logs(sid, "upgrade_request_assigned")
    check(len(logs) == 2 and logs[-1]["details"] == "unassigned", "assign: unassign logs 'unassigned'", str(logs))
    check(isinstance(s_before, int) and _mine_count(c, sh) == s_before - 1,
          "assign: the super admin's mine count drops by one after unassign", f"{_mine_count(c, sh)} vs {s_before}")
    r = c.put(url, headers=sh, json={"admin_id": None})
    check(r.status_code == 200 and len(_logs(sid, "upgrade_request_assigned")) == 2,
          "assign: unassigning an unassigned request changes nothing and logs nothing", r.text[:200])

    for label, target in (("a moderator's id", mid), ("an unknown id", "no-such-admin")):
        r = c.put(url, headers=adm_h, json={"admin_id": target})
        check(r.status_code == 422 and _code(r) == "not_assignable", f"assign: {label} -> 422 not_assignable",
              f"{r.status_code} {r.text[:200]}")
    r = c.put(f"{UR_URL}/no-such-request/assignee", headers=adm_h, json={"admin_id": aid})
    check(r.status_code == 404, "assign: an unknown request -> 404", f"{r.status_code} {r.text[:200]}")
    r = c.put(url, headers=adm_h, json={"admin_id": aid, "extra": 1})
    check(r.status_code == 422, "assign: an extra body field -> 422", str(r.status_code))
    codes = (c.put(url, headers=mod_h, json={"admin_id": mid}).status_code,
             c.put(url, json={"admin_id": aid}).status_code)
    check(codes == (403, 401), "assign: PUT assignee is 403 for a moderator, 401 unauthenticated", str(codes))

    r = c.get(UR_URL, headers=mod_h, params={"status": "pending", "mine": "true"})
    check(r.status_code == 403, "assign: a moderator's mine=true is 403", str(r.status_code))
    r = c.get(UR_URL + "/counts", headers=mod_h)
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and body.get("mine", "missing") is None and isinstance(body.get("pending"), int)
          and set(body) == {"pending", "mine"},
          "assign: a moderator's /counts is {pending, mine: null}", r.text[:200])
    r = c.get(UR_URL + "/counts", headers=adm_h)
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and isinstance(body.get("pending"), int) and body["pending"] >= 1,
          "assign: /counts.pending counts the pending requests", r.text[:200])
    check(c.get(UR_URL + "/counts").status_code == 401, "assign: /counts unauthenticated is 401")

    # A handled request keeps its assignee and can't be reassigned.
    c.put(url, headers=adm_h, json={"admin_id": aid})
    r = c.post(f"{UR_URL}/{rid}/dismiss", headers=adm_h)
    check(r.status_code == 200, "assign: the request is dismissed", r.text[:200])
    check(_assigned("upgrade_requests", rid)["assigned_to"] == aid, "assign: a dismissed request keeps its assignee")
    done = _listed_request(c, adm_h, "dismissed", rid)
    check(done is not None and done["assigned_to"] == {"id": aid, "name": a_name},
          "assign: the Dismissed list shows the assignee", str(done))
    logs_before = len(_logs(sid, "upgrade_request_assigned"))
    for target in (sid, None):
        r = c.put(url, headers=sh, json={"admin_id": target})
        check(r.status_code == 409 and _code(r) == "request_already_handled",
              f"assign: reassigning a handled request ({target and 'to someone' or 'unassign'}) is 409 "
              "request_already_handled", f"{r.status_code} {r.text[:200]}")
    check(_assigned("upgrade_requests", rid)["assigned_to"] == aid
          and len(_logs(sid, "upgrade_request_assigned")) == logs_before,
          "assign: the refused reassign changes and logs nothing")


def _fb_rows(c, h, **params):
    r = c.get(FB_URL, headers=h, params={"limit": 100, **params})
    return {x["id"]: x for x in r.json()} if r.status_code == 200 else None


def _assign_feedback(c, made, sh, adm_h, mod_h, sid, aid, mid):
    person = _person(c, made, "writer")
    fid = _feedback(person["id"])
    url = f"{FB_URL}/{fid}/assignee"
    a_name, s_name = _admin_name(aid), _admin_name(sid)

    rows = _fb_rows(c, adm_h) or {}
    row = rows.get(fid, {})
    check(row.get("assigned_to", "missing") is None and row.get("reply_count") == 0
          and row.get("last_reply_at", "missing") is None,
          "assign: a feedback row has assigned_to null, reply_count 0 and last_reply_at null", str(row))

    r = c.put(url, headers=adm_h, json={"admin_id": aid})
    row = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and row.get("id") == fid and row.get("assigned_to") == {"id": aid, "name": a_name}
          and row.get("user_email") == person["email"] and row.get("status") == "pending"
          and row.get("reply_count") == 0,
          "assign: an admin assigns a feedback to themself -> the list row with assigned_to", r.text[:300])
    logs = _logs(aid, "feedback_assigned")
    check(len(logs) == 1 and logs[0]["details"] == f"to {a_name}" and logs[0]["target_user_id"] == person["id"],
          "assign: one feedback_assigned log 'to <name>'", str(logs))
    r = c.put(url, headers=adm_h, json={"admin_id": aid})
    check(r.status_code == 200 and len(_logs(aid, "feedback_assigned")) == 1,
          "assign: the same admin again logs nothing", r.text[:200])
    rows = _fb_rows(c, mod_h)
    check(rows is not None and fid in rows and rows[fid]["assigned_to"] == {"id": aid, "name": a_name},
          "assign: a moderator sees the feedback's assigned_to {id, name}", str(rows and rows.get(fid)))

    mine_a, mine_s = _fb_rows(c, adm_h, assigned="me"), _fb_rows(c, sh, assigned="me")
    check(mine_a is not None and fid in mine_a and mine_s is not None and fid not in mine_s,
          "assign: assigned=me lists it for the admin, not for the super admin", f"{mine_a is not None}")
    by_id = _fb_rows(c, sh, assigned=aid)
    check(by_id is not None and fid in by_id and all(x["assigned_to"]["id"] == aid for x in by_id.values()),
          "assign: assigned=<admin id> lists only that admin's feedback", str(by_id and len(by_id)))
    none = _fb_rows(c, sh, assigned="none")
    check(none is not None and fid not in none and all(x["assigned_to"] is None for x in none.values()),
          "assign: assigned=none leaves it out and lists only unassigned feedback", str(none and len(none)))

    r = c.put(url, headers=sh, json={"admin_id": sid})
    check(r.status_code == 200 and r.json().get("assigned_to") == {"id": sid, "name": s_name}
          and [x["details"] for x in _logs(sid, "feedback_assigned")] == [f"to {s_name}"],
          "assign: a super admin takes the feedback over (a second log)", r.text[:200])
    r = c.put(url, headers=sh, json={"admin_id": None})
    check(r.status_code == 200 and r.json().get("assigned_to") is None
          and _assigned("feedback", fid) == {"assigned_to": None, "assigned_at": None}
          and [x["details"] for x in _logs(sid, "feedback_assigned")] == [f"to {s_name}", "unassigned"],
          "assign: unassigning the feedback clears it and logs 'unassigned'", r.text[:200])
    none = _fb_rows(c, sh, assigned="none")
    check(none is not None and fid in none, "assign: assigned=none lists it again")

    for label, target in (("a moderator's id", mid), ("an unknown id", "no-such-admin")):
        r = c.put(url, headers=adm_h, json={"admin_id": target})
        check(r.status_code == 422 and _code(r) == "not_assignable",
              f"assign: feedback to {label} -> 422 not_assignable", f"{r.status_code} {r.text[:200]}")
    r = c.put(f"{FB_URL}/no-such-feedback/assignee", headers=adm_h, json={"admin_id": aid})
    check(r.status_code == 404, "assign: an unknown feedback -> 404", f"{r.status_code} {r.text[:200]}")
    codes = (c.put(url, headers=mod_h, json={"admin_id": aid}).status_code, c.put(url, json={"admin_id": aid}).status_code)
    check(codes == (403, 401), "assign: feedback PUT assignee is 403 for a moderator, 401 unauthenticated", str(codes))
    r = c.get(FB_URL, headers=mod_h, params={"assigned": "me"})
    check(r.status_code == 403, "assign: a moderator's assigned=me is 403", str(r.status_code))
    rows = _fb_rows(c, mod_h)
    check(rows is not None and fid in rows and rows[fid]["user_email"] != person["email"]
          and rows[fid]["assigned_to"] is None,
          "assign: a moderator still reads the list (masked emails) with assigned_to", str(rows and rows.get(fid)))


def _assign_held(c, made, adm_h, aid):
    """A held person's request (an admin's delete: users.deleted_at set) is hidden like the person: 404, nothing
    stored, nothing logged."""
    person = _person(c, made, "held")
    rid = _request_of(c, person)
    logs_before = len(_logs(aid, "upgrade_request_assigned"))
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", person["id"])
    try:
        r = c.put(f"{UR_URL}/{rid}/assignee", headers=adm_h, json={"admin_id": aid})
        check(r.status_code == 404 and _assigned("upgrade_requests", rid)["assigned_to"] is None
              and len(_logs(aid, "upgrade_request_assigned")) == logs_before,
              "assign: a held person's request -> 404, not assigned, not logged", f"{r.status_code} {r.text[:200]}")
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", person["id"])


def _assign_admin_gone(c, made, sh, adm_h, sid, b_id):
    """Admin B is deleted through the route: B's request and feedback become unassigned."""
    person = _person(c, made, "gone")
    rid = _request_of(c, person)
    fid = _feedback(person["id"])
    codes = (c.put(f"{UR_URL}/{rid}/assignee", headers=adm_h, json={"admin_id": b_id}).status_code,
             c.put(f"{FB_URL}/{fid}/assignee", headers=adm_h, json={"admin_id": b_id}).status_code)
    check(codes == (200, 200) and _assigned("upgrade_requests", rid)["assigned_to"] == b_id
          and _assigned("feedback", fid)["assigned_to"] == b_id, "assign: admin B gets a request and a feedback",
          str(codes))
    r = c.delete(f"/api/admin/admins/{b_id}", headers=sh)
    check(r.status_code == 200, "assign: the super admin deletes admin B", r.text[:200])
    got = (_assigned("upgrade_requests", rid)["assigned_to"], _assigned("feedback", fid)["assigned_to"])
    check(got == (None, None), "assign: deleting admin B clears B's request and feedback", str(got))


def _assign_demoted(c, made, sh, adm_h, c_id):
    """Admin C is made a moderator: C's pending request and C's reviewed / waiting feedback are cleared; C's resolved
    feedback and dismissed request keep C."""
    p1, p2 = _person(c, made, "demote1"), _person(c, made, "demote2")
    pending_rid, dismissed_rid = _request_of(c, p1), _request_of(c, p2)
    reviewed, waiting, resolved = (_feedback(p1["id"], status="reviewed"), _feedback(p1["id"], status="waiting"),
                                   _feedback(p1["id"], status="resolved"))
    codes = [c.put(f"{UR_URL}/{rid}/assignee", headers=adm_h, json={"admin_id": c_id}).status_code
             for rid in (pending_rid, dismissed_rid)]
    codes += [c.put(f"{FB_URL}/{fid}/assignee", headers=adm_h, json={"admin_id": c_id}).status_code
              for fid in (reviewed, waiting, resolved)]
    codes.append(c.post(f"{UR_URL}/{dismissed_rid}/dismiss", headers=adm_h).status_code)
    check(codes == [200] * 6, "assign: admin C gets two requests (one then dismissed) and three feedback", str(codes))
    r = c.put(f"/api/admin/admins/{c_id}/role", headers=sh, json={"role": "moderator"})
    check(r.status_code == 200 and r.json().get("role") == "moderator", "assign: C is made a moderator", r.text[:200])
    got = {
        "pending request": _assigned("upgrade_requests", pending_rid),
        "dismissed request": _assigned("upgrade_requests", dismissed_rid),
        "reviewed feedback": _assigned("feedback", reviewed),
        "waiting feedback": _assigned("feedback", waiting),
        "resolved feedback": _assigned("feedback", resolved),
    }
    cleared = {k: v for k, v in got.items() if v["assigned_to"] is None and v["assigned_at"] is None}
    kept = {k for k, v in got.items() if v["assigned_to"] == c_id and v["assigned_at"] is not None}
    check(set(cleared) == {"pending request", "reviewed feedback", "waiting feedback"}
          and kept == {"dismissed request", "resolved feedback"},
          "assign: the demotion clears C's pending request and unresolved feedback, keeps the dismissed request and "
          "the resolved feedback", str(got))
    r = c.put(f"{FB_URL}/{reviewed}/assignee", headers=adm_h, json={"admin_id": c_id})
    check(r.status_code == 422 and _code(r) == "not_assignable", "assign: the demoted C is no longer assignable",
          f"{r.status_code} {r.text[:200]}")


def section_assign():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        sh, sid, _ = _admin(c, "super_admin")
        adm_h, aid, _ = _admin(c, "admin")
        mod_h, mid, _ = _admin(c, "moderator")
        _, b_id, _ = _admin(c, "admin")
        _, c_id, _ = _admin(c, "admin")
        made_admins += [sid, aid, mid, b_id, c_id]
        for step in (lambda: _assignees(c, sh, adm_h, mod_h, sid, aid, mid),
                     lambda: _assign_requests(c, made_users, sh, adm_h, mod_h, sid, aid, mid),
                     lambda: _assign_feedback(c, made_users, sh, adm_h, mod_h, sid, aid, mid),
                     lambda: _assign_held(c, made_users, adm_h, aid),
                     lambda: _assign_admin_gone(c, made_users, sh, adm_h, sid, b_id),
                     lambda: _assign_demoted(c, made_users, sh, adm_h, c_id)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "assign: a step runs", repr(e)[:300])
    finally:
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------ feedback
def _fb_one(c, h, fid):
    """The feedback's row in the list (paging 100 at a time); None when not listed."""
    skip = 0
    while True:
        r = c.get(FB_URL, headers=h, params={"limit": 100, "skip": skip})
        if r.status_code != 200:
            raise RuntimeError(f"_fb_one: {r.status_code} {r.text[:200]}")
        page = r.json()
        for x in page:
            if x["id"] == fid:
                return x
        if len(page) < 100:
            return None
        skip += 100


def _fb_stats(c, h):
    r = c.get(FB_URL + "/stats", headers=h)
    return r.json() if r.status_code == 200 else {}


def _fb_status(fid):
    return db.sql("SELECT status FROM feedback WHERE id = %s", fid)[0]["status"]


def _pending_counts():
    async def go():
        from sql import feedback as feedback_db
        return await feedback_db.pending_counts()
    return _backend_async(go)


def _feedback_status(c, made, sh, adm_h, mod_h, aid):
    person = _person(c, made, "fbstatus")
    fid = _feedback(person["id"])
    pend0, stats0 = _pending_counts()["pending"], _fb_stats(c, adm_h)
    r = c.put(f"{FB_URL}/{fid}/status", headers=adm_h, params={"status_update": "waiting"})
    check(r.status_code == 200 and _fb_status(fid) == "waiting", "feedback: an admin sets 'waiting'", r.text[:200])
    logs = _logs(aid, "feedback_status_changed")
    check(len(logs) == 1 and logs[0]["details"] == "pending -> waiting",
          "feedback: one feedback_status_changed log 'pending -> waiting'", str(logs))
    row = _fb_one(c, adm_h, fid)
    check(row is not None and row["status"] == "waiting", "feedback: the list shows status waiting", str(row))
    check(fid in (_fb_rows(c, adm_h, status="waiting") or {}) and fid not in (_fb_rows(c, adm_h, status="pending") or {}),
          "feedback: ?status=waiting lists it and ?status=pending does not")
    check(c.get(FB_URL, headers=adm_h, params={"status": "bogus"}).status_code == 422,
          "feedback: an unknown status filter is 422")
    check(c.put(f"{FB_URL}/{fid}/status", headers=adm_h, params={"status_update": "bogus"}).status_code == 422,
          "feedback: an unknown status update is 422")
    pend1 = _pending_counts()["pending"]
    check(pend1 == pend0 - 1, "feedback: pending_counts no longer counts a waiting feedback", f"{pend0} -> {pend1}")
    stats1 = _fb_stats(c, adm_h)
    check(stats1.get("waiting") == stats0.get("waiting", 0) + 1 and stats1.get("pending") == stats0.get("pending") - 1,
          "feedback: stats.waiting grows by one and stats.pending drops by one", f"{stats0} -> {stats1}")
    # mine: counts an assigned unresolved row (waiting too), drops on resolved
    m0 = stats1.get("mine")
    c.put(f"{FB_URL}/{fid}/assignee", headers=adm_h, json={"admin_id": aid})
    m1 = _fb_stats(c, adm_h).get("mine")
    check(isinstance(m0, int) and m1 == m0 + 1, "feedback: stats.mine counts the admin's waiting feedback",
          f"{m0} -> {m1}")
    c.put(f"{FB_URL}/{fid}/status", headers=adm_h, params={"status_update": "resolved"})
    m2 = _fb_stats(c, adm_h).get("mine")
    check(m2 == m0, "feedback: stats.mine drops when it is resolved", f"{m0} -> {m2}")
    st = _fb_stats(c, mod_h)
    check(st.get("mine", "missing") is None and isinstance(st.get("waiting"), int),
          "feedback: a moderator's stats have mine null and a waiting count", str(st))
    sst = _fb_stats(c, sh)
    check(isinstance(sst.get("mine"), int), "feedback: a super admin's stats have a mine count", str(sst))
    check(c.put(f"{FB_URL}/{fid}/status", headers=mod_h, params={"status_update": "waiting"}).status_code == 403
          and c.put(f"{FB_URL}/{fid}/status", params={"status_update": "waiting"}).status_code == 401,
          "feedback: status is 403 for a moderator and 401 unauthenticated")


def _feedback_bulk(c, made, sh, adm_h, mod_h, aid, mid):
    people = [_person(c, made, f"fbbulk{i}", verified=False) for i in range(3)]
    fids = [_feedback(p["id"]) for p in people]
    unknown = "wfl-no-such-feedback"
    url = FB_URL + "/bulk"
    r = c.post(url, headers=adm_h, json={"ids": fids + [unknown], "action": "status", "status": "resolved"})
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and body.get("done") == fids
          and [f.get("id") for f in body.get("failed", [])] == [unknown]
          and body["failed"][0].get("reason") == "not_found" and body["failed"][0].get("message"),
          "feedback: bulk status resolves the three in order and fails the unknown id (not_found)", r.text[:300])
    check(all(_fb_status(f) == "resolved" for f in fids), "feedback: the three are resolved")
    logs = [x for x in _logs(aid, "feedback_status_changed") if x["details"] == "pending -> resolved"]
    check(len(logs) == 3 and {x["target_user_id"] for x in logs} == {p["id"] for p in people},
          "feedback: each bulk status change is logged on its own", str(len(logs)))
    status_logs = len(_logs(aid, "feedback_status_changed"))
    r = c.post(url, headers=adm_h, json={"ids": [fids[0], fids[0], fids[1]], "action": "status", "status": "resolved"})
    check(r.status_code == 200 and r.json().get("done") == [fids[0], fids[1]]
          and len(_logs(aid, "feedback_status_changed")) == status_logs,
          "feedback: a repeated id counts once and a no-change status logs nothing", r.text[:200])

    assign_logs = len(_logs(aid, "feedback_assigned"))
    r = c.post(url, headers=adm_h, json={"ids": fids, "action": "assign", "admin_id": aid})
    check(r.status_code == 200 and r.json().get("done") == fids and r.json().get("failed") == []
          and all(_assigned("feedback", f)["assigned_to"] == aid for f in fids),
          "feedback: bulk assign puts all three on the admin", r.text[:200])
    logs = _logs(aid, "feedback_assigned")[assign_logs:]
    check(len(logs) == 3 and all(x["details"] == f"to {_admin_name(aid)}" for x in logs),
          "feedback: each bulk assign is logged on its own", str(len(logs)))
    r = c.post(url, headers=adm_h, json={"ids": fids, "action": "assign", "admin_id": aid})
    check(r.status_code == 200 and len(_logs(aid, "feedback_assigned")) == assign_logs + 3,
          "feedback: bulk assign again logs nothing")
    r = c.post(url, headers=adm_h, json={"ids": fids, "action": "assign", "admin_id": None})
    check(r.status_code == 200 and r.json().get("done") == fids
          and all(_assigned("feedback", f)["assigned_to"] is None for f in fids),
          "feedback: bulk assign with admin_id null unassigns all three", r.text[:200])
    r = c.post(url, headers=adm_h, json={"ids": fids, "action": "assign", "admin_id": mid})
    check(r.status_code == 422 and _code(r) == "not_assignable"
          and all(_assigned("feedback", f)["assigned_to"] is None for f in fids),
          "feedback: bulk assign to a moderator is 422 not_assignable and changes nothing", f"{r.status_code} {r.text[:200]}")
    r = c.post(url, headers=adm_h, json={"ids": fids + [unknown], "action": "assign", "admin_id": "no-such-admin"})
    check(r.status_code == 422 and _code(r) == "not_assignable", "feedback: bulk assign to an unknown admin is 422")
    bad = {
        "101 ids": {"ids": [f"wfl-{i}" for i in range(101)], "action": "status", "status": "resolved"},
        "no ids": {"ids": [], "action": "status", "status": "resolved"},
        "an empty id": {"ids": [""], "action": "status", "status": "resolved"},
        "assign without admin_id": {"ids": fids, "action": "assign"},
        "status without status": {"ids": fids, "action": "status"},
        "an unknown status": {"ids": fids, "action": "status", "status": "x"},
        "an unknown action": {"ids": fids, "action": "delete"},
        "an extra field": {"ids": fids, "action": "status", "status": "resolved", "x": 1},
    }
    for label, payload in bad.items():
        r = c.post(url, headers=adm_h, json=payload)
        check(r.status_code == 422, f"feedback: bulk with {label} is 422", str(r.status_code))
    r = c.post(url, headers=sh, json={"ids": fids, "action": "status", "status": "waiting"})
    check(r.status_code == 200 and r.json().get("done") == fids and all(_fb_status(f) == "waiting" for f in fids),
          "feedback: a super admin can bulk too", r.text[:200])
    payload = {"ids": fids, "action": "status", "status": "pending"}
    check(c.post(url, headers=mod_h, json=payload).status_code == 403 and c.post(url, json=payload).status_code == 401
          and all(_fb_status(f) == "waiting" for f in fids),
          "feedback: bulk is 403 for a moderator and 401 unauthenticated, changing nothing")


def _notices(uid):
    return db.sql("SELECT type, title, message FROM notifications WHERE user_id = %s ORDER BY created_at", uid)


def _replies(fid):
    return db.sql("SELECT * FROM feedback_replies WHERE feedback_id = %s ORDER BY sent_at", fid)


def _feedback_reply(c, made, sh, adm_h, mod_h, aid, a_email):
    import re
    my_p, en_p = _person(c, made, "fbmy"), _person(c, made, "fben")
    db.sql("UPDATE users SET language = 'my' WHERE id = %s", my_p["id"])
    db.sql("UPDATE users SET language = 'en' WHERE id = %s", en_p["id"])
    fmy, fen = _feedback(my_p["id"]), _feedback(en_p["id"])
    text = "Thanks, fixed"
    r = c.post(f"{FB_URL}/{fmy}/reply", headers=adm_h, json={"message": text, "then": "waiting"})
    check(r.status_code == 200 and r.json() == {"devices": 0, "status": "waiting"},
          "feedback: a reply with then=waiting -> {devices: 0, status: waiting}", r.text[:200])
    n = _notices(my_p["id"])
    check(len(n) == 1 and n[0]["type"] == "system_broadcast" and n[0]["message"] == text
          and re.search("[က-႟]", n[0]["title"]),
          "feedback: the Myanmar person gets one system_broadcast notice, a Myanmar title and the exact text", str(n))
    check(_fb_status(fmy) == "waiting", "feedback: the status is waiting after the reply")
    rep = _replies(fmy)
    check(len(rep) == 1 and rep[0]["admin_email"] == a_email and rep[0]["message"] == text
          and rep[0]["admin_id"] == aid and rep[0]["devices"] == 0,
          "feedback: one feedback_replies row with the caller's email", str(rep))
    row = _fb_one(c, adm_h, fmy)
    check(row is not None and row["reply_count"] == 1 and row["last_reply_at"] is not None,
          "feedback: the list row shows reply_count 1 and last_reply_at", str(row))
    long_text = "x" * 79 + "y" * 100
    r = c.post(f"{FB_URL}/{fen}/reply", headers=adm_h, json={"message": "  " + long_text + "  "})
    check(r.status_code == 200 and r.json().get("status") == "reviewed" and _fb_status(fen) == "reviewed",
          "feedback: the default status after a reply is reviewed", r.text[:200])
    n = _notices(en_p["id"])
    check(len(n) == 1 and n[0]["title"] == "Reply to your feedback" and n[0]["message"] == long_text,
          "feedback: the English person gets 'Reply to your feedback' and the trimmed text", str(n))
    logs = _logs(aid, "feedback_reply_sent")
    check(len(logs) == 2 and logs[0]["details"] == text and logs[1]["details"] == long_text[:80]
          and logs[0]["target_user_id"] == my_p["id"],
          "feedback: one feedback_reply_sent log per reply with the first 80 characters", str([x["details"] for x in logs]))
    check(not _logs(aid, "user_message_sent"), "feedback: a reply writes no user_message_sent row")
    r = c.post(f"{FB_URL}/{fen}/reply", headers=adm_h, json={"message": "Done", "then": "resolved"})
    check(r.status_code == 200 and r.json().get("status") == "resolved" and len(_replies(fen)) == 2,
          "feedback: a second reply resolves it and is a second row", r.text[:200])
    check(_fb_one(c, adm_h, fen)["reply_count"] == 2, "feedback: reply_count is 2")

    for label, payload in (("301 characters", {"message": "x" * 301}), ("a blank text", {"message": "   "}),
                           ("no text", {}), ("an unknown then", {"message": "hi", "then": "pending"}),
                           ("an extra field", {"message": "hi", "x": 1})):
        r = c.post(f"{FB_URL}/{fen}/reply", headers=adm_h, json=payload)
        check(r.status_code == 422, f"feedback: a reply with {label} is 422", str(r.status_code))
    check(len(_replies(fen)) == 2 and len(_notices(en_p["id"])) == 2, "feedback: refused replies store nothing")

    sus, held = _person(c, made, "fbsus"), _person(c, made, "fbheld")
    fsus, fheld = _feedback(sus["id"]), _feedback(held["id"])
    db.sql("UPDATE users SET suspended_at = now() WHERE id = %s", sus["id"])
    r = c.post(f"{FB_URL}/{fsus}/reply", headers=adm_h, json={"message": "hello"})
    check(r.status_code == 409 and _code(r) == "user_suspended" and not _notices(sus["id"]) and not _replies(fsus)
          and _fb_status(fsus) == "pending", "feedback: a suspended person -> 409 user_suspended, nothing stored",
          f"{r.status_code} {r.text[:200]}")
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", held["id"])
    try:
        r = c.post(f"{FB_URL}/{fheld}/reply", headers=adm_h, json={"message": "hello"})
        check(r.status_code == 404 and not _notices(held["id"]) and not _replies(fheld),
              "feedback: a held person -> 404, nothing stored", f"{r.status_code} {r.text[:200]}")
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", held["id"])
    r = c.post(f"{FB_URL}/no-such-feedback/reply", headers=adm_h, json={"message": "hello"})
    check(r.status_code == 404, "feedback: an unknown feedback -> 404", str(r.status_code))
    payload = {"message": "hello"}
    check(c.post(f"{FB_URL}/{fen}/reply", headers=mod_h, json=payload).status_code == 403
          and c.post(f"{FB_URL}/{fen}/reply", json=payload).status_code == 401
          and c.post(f"{FB_URL}/{fen}/reply", headers=sh, json=payload).status_code == 200,
          "feedback: reply is 403 for a moderator, 401 unauthenticated, 200 for a super admin")


def _feedback_inprocess(admin_id, admin_email, person_id, person_email):
    """send_person_message without keywords still logs user_message_sent with the title."""
    async def go():
        from sql import users as users_db
        import user_admin_routes
        user = await users_db.get_user(person_id)
        admin = {"_id": admin_id, "email": admin_email}
        await user_admin_routes.send_person_message(admin, user, "wfl title", "wfl body", "system_broadcast")
    _backend_async(go)
    logs = _logs(admin_id, "user_message_sent")
    check(len(logs) == 1 and logs[0]["details"] == "wfl title" and logs[0]["target_user_email"] == person_email,
          "feedback: send_person_message without keywords logs user_message_sent with the title", str(logs))


def section_feedback():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        sh, sid, _ = _admin(c, "super_admin")
        adm_h, aid, a_email = _admin(c, "admin")
        mod_h, mid, _ = _admin(c, "moderator")
        _, a2, a2_email = _admin(c, "admin")
        made_admins += [sid, aid, mid, a2]
        person = _person(c, made_users, "inproc", verified=False)
        for step in (lambda: _feedback_status(c, made_users, sh, adm_h, mod_h, aid),
                     lambda: _feedback_bulk(c, made_users, sh, adm_h, mod_h, aid, mid),
                     lambda: _feedback_reply(c, made_users, sh, adm_h, mod_h, aid, a_email),
                     lambda: _feedback_inprocess(a2, a2_email, person["id"], person["email"])):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "feedback: a step runs", repr(e)[:300])
    finally:
        _cleanup(made_users, made_admins)


# --------------------------------------------------------------------------------------------------------------- renew
PLANS_URL = "/api/admin/plans"
ENDING_URL = "/api/admin/growth/ending"


def _renew_url(uid):
    return f"/api/admin/users/{uid}/renew"


def _iso(at):
    return at.isoformat() if at is not None else None


def _parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value


def _plans_body(snap):
    """A PUT /api/admin/plans body from a GET snapshot (only the keys PUT takes)."""
    return {k: snap[k] for k in ("plans", "upgrade_contact", "owner_contact")}


def _set_plus_prices(c, h, monthly, yearly):
    """Plus's monthly and yearly price through PUT /api/admin/plans (the rest as it is now)."""
    body = _plans_body(c.get(PLANS_URL, headers=h).json())
    body["plans"]["plus"].update(price_monthly_mmk=monthly, price_yearly_mmk=yearly)
    r = c.put(PLANS_URL, headers=h, json=body)
    if r.status_code != 200:
        raise RuntimeError(f"_set_plus_prices: {r.status_code} {r.text[:200]}")


def _plan_now(uid):
    return db.sql("SELECT subscription_type, subscription_expires_at, period_id FROM user_plan_now WHERE user_id = %s",
                  uid)[0]


def _payments_of(uid):
    return db.sql("SELECT * FROM payments WHERE user_id = %s ORDER BY paid_at, id", uid)


def _request_db(rid):
    return db.sql("SELECT status, handled_at, handled_by, billing, quoted_price_mmk FROM upgrade_requests WHERE id = %s",
                  rid)[0]


def _ask(c, person, plan="plus", billing=None):
    body = {"plan": plan} if billing is None else {"plan": plan, "billing": billing}
    r = c.post("/api/plan/upgrade-request", headers=person["h"], json=body)
    if r.status_code != 200:
        raise RuntimeError(f"_ask: {r.status_code} {r.text[:200]}")
    return db.sql("SELECT id FROM upgrade_requests WHERE user_id = %s AND status = 'pending'", person["id"])[0]["id"]


def _renew_people(c, made):
    """The rule's cases, made by SQL (dates far ahead, so the run date doesn't matter). Returns {key: person}."""
    now = datetime.now(UTC)
    paid = now - timedelta(days=10)
    p = {k: _person(c, made, f"rn-{k.lower()}") for k in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "RL", "R36")}
    _period(p["R1"]["id"], "plus", "admin", now - timedelta(days=10), _yangon(2031, 3, 15))
    _period(p["R3"]["id"], "plus", "trial", now - timedelta(days=1), now + timedelta(days=10))
    _period(p["R4"]["id"], "pro", "admin", now - timedelta(days=10), _yangon(2031, 3, 15))
    _period(p["R5"]["id"], "plus", "admin", now - timedelta(days=10), None)
    for k in ("R1", "R2", "R3", "R4", "R5"):
        p[k]["paid_at"] = paid
        p[k]["payment"] = _payment(p[k]["id"], "plus", 6, 27000, paid)
    _payment(p["R6"]["id"], "plus", 6, 0, paid)  # only a 0 Ks gift
    _payment(p["R7"]["id"], "plus", 48, 200000, paid)  # more than 36 months
    _payment(p["RL"]["id"], "plus", 3, 15000, now - timedelta(days=100))
    p["RL"]["paid_at"] = now - timedelta(days=50)
    _payment(p["RL"]["id"], "plus", 12, 50000, p["RL"]["paid_at"])  # the newest that counts
    _payment(p["RL"]["id"], "plus", 6, 0, now - timedelta(days=5))  # newer, but a gift
    _payment(p["RL"]["id"], "plus", 48, 200000, now - timedelta(days=4))  # newer, but too long
    _payment(p["R36"]["id"], "plus", 36, 150000, paid)
    return p


def _renew_rule(people):
    """renew_rule in-process: the Yangon month arithmetic and offer() on the people as the database reads them."""
    from renew_rule import MAX_MONTHS, add_months_yangon, offer
    import money_pricing
    check(MAX_MONTHS == 36, "renew: MAX_MONTHS is 36", str(MAX_MONTHS))
    for when, months, want, label in (
            (_yangon(2031, 1, 31, 12), 1, _yangon(2031, 2, 28, 12), "31 Jan + 1 month is 28 Feb (clamped)"),
            (_yangon(2032, 1, 31, 12), 1, _yangon(2032, 2, 29, 12), "31 Jan 2032 + 1 month is 29 Feb (leap year)"),
            (_yangon(2031, 1, 31, 1, 0), 1, _yangon(2031, 2, 28, 1, 0),
             "the month is counted on the Yangon calendar (01:00 Yangon is the day before in UTC)"),
            (_yangon(2031, 3, 15), 6, _yangon(2031, 9, 15), "15 Mar + 6 months is 15 Sep"),
            (_yangon(2031, 3, 15), 36, _yangon(2034, 3, 15), "+ 36 months is three years on"),
            (_yangon(2031, 8, 31), 6, _yangon(2032, 2, 29), "31 Aug + 6 months is 29 Feb 2032"),
            (_yangon(2031, 12, 31, 23, 59), 2, _yangon(2032, 2, 29, 23, 59), "a year boundary, late in the day")):
        got = add_months_yangon(when.astimezone(UTC), months)
        check(got == want and got.tzinfo is not None and got.utcoffset() == timedelta(0),
              f"renew: add_months_yangon -- {label}", f"{got} want {want}")

    now = datetime.now(UTC)

    async def go():
        from sql import money as money_db
        from sql import users as users_db
        ids = [x["id"] for x in people.values()]
        users = {k: await users_db.get_user(x["id"]) for k, x in people.items()}
        return users, await money_db.latest_paid_payments(ids), await money_db.load_prices()

    users, lasts, prices = _backend_async(go)
    check(set(lasts) == {people[k]["id"] for k in ("R1", "R2", "R3", "R4", "R5", "RL", "R36")},
          "renew: latest_paid_payments has a row for each person with a payment over 0 Ks of 1-36 months (not R6's gift, "
          "not R7's 48 months)", str(sorted(lasts)))
    rl = lasts.get(people["RL"]["id"], {})
    check(rl.get("months") == 12 and rl.get("amount_mmk") == 50000 and rl.get("plan") == "plus"
          and rl.get("paid_at") == people["RL"]["paid_at"],
          "renew: latest_paid_payments -- the newest payment that counts wins (a newer gift and a newer 48-month payment "
          "are skipped)", str(rl))

    def offer_of(k):
        return offer(users[k], lasts.get(people[k]["id"]), now, prices)

    o = offer_of("R1")
    check(o is not None and o["plan"] == "plus" and o["months"] == 6 and o["current_end"] == _yangon(2031, 3, 15)
          and o["new_end"] == _yangon(2031, 9, 15) and o["last_amount_mmk"] == 27000
          and o["last_paid_at"] == people["R1"]["paid_at"]
          and o["list_price_mmk"] == money_pricing.list_price_mmk("plus", 6, prices),
          "renew: offer R1 (Plus to 15 Mar 2031, last paid Plus 6 months 27,000 Ks) -> Plus, 6 months, from the current "
          "end to 15 Sep 2031, today's list price", str(o))
    check(o is not None and set(o) == {"plan", "months", "current_end", "new_end", "list_price_mmk", "last_amount_mmk",
                                       "last_paid_at"}, "renew: offer has its keys", str(o and sorted(o)))
    o = offer_of("R2")
    check(o is not None and o["plan"] == "plus" and o["months"] == 6 and o["current_end"] is None
          and o["new_end"] == add_months_yangon(now, 6),
          "renew: offer R2 (Free, same payment) -> from now", str(o))
    o = offer_of("R3")
    check(o is not None and o["current_end"] is None and o["new_end"] == add_months_yangon(now, 6),
          "renew: offer R3 (on a trial) -> from now", str(o))
    check(offer_of("R4") is None, "renew: offer R4 (on Pro, last paid Plus) -> None", str(offer_of("R4")))
    check(offer_of("R5") is None, "renew: offer R5 (lifetime Plus) -> None (ruling 9)", str(offer_of("R5")))
    check(offer_of("R6") is None, "renew: offer R6 (only a 0 Ks gift) -> None", str(offer_of("R6")))
    check(offer_of("R7") is None, "renew: offer R7 (a 48-month payment) -> None", str(offer_of("R7")))
    o = offer_of("RL")
    check(o is not None and o["months"] == 12 and o["last_amount_mmk"] == 50000,
          "renew: offer uses the latest payment that counts (12 months)", str(o))
    free = {"subscription_type": "free", "subscription_expires_at": None, "trial_ends_at": None}
    end36 = add_months_yangon(now, 36)
    q_days = money_pricing.quote_payment(free, "plus", end36, None, now, prices)
    q_months = money_pricing.quote_payment(free, "plus", end36, None, now, prices, months=36)
    q_typed = money_pricing.quote_payment(free, "plus", end36, 1000, now, prices, months=36)
    check(q_days.months == 37 and q_months.records and q_months.months == 36
          and q_months.amount_mmk == money_pricing.list_price_mmk("plus", 36, prices)
          and (q_typed.months, q_typed.amount_mmk, q_typed.source) == (36, 1000, "entered"),
          "renew: quote_payment counts 36 calendar months as 37 by days; the months override records exactly 36, at "
          "the listed price or as typed (ruling 8)", f"{q_days} {q_months} {q_typed}")
    expired = {"subscription_type": "plus", "subscription_expires_at": now - timedelta(days=3), "trial_ends_at": None}
    o = offer(expired, lasts.get(people["R1"]["id"]), now, prices)
    check(o is not None and o["current_end"] is None and o["new_end"] == add_months_yangon(now, 6),
          "renew: offer on an ended Plus (Free now) -> from now", str(o))


def _renew_route(c, people, sh, adm_h, mod_h, aid):
    r1, r2, r4 = people["R1"], people["R2"], people["R4"]
    end1 = _yangon(2031, 3, 15)
    before_pay = len(_payments_of(r1["id"]))
    r = c.post(_renew_url(r1["id"]), headers=adm_h,
               json={"months": 6, "amount_received_mmk": None, "expected_end": _iso(end1)})
    j = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and set(j) == {"plan", "ends_at", "payment"} and j.get("plan") == "plus"
          and _parse(j.get("ends_at")) == _yangon(2031, 9, 15),
          "renew: R1 as admin -> 200, Plus to 15 Sep 2031 12:00 Yangon", f"{r.status_code} {r.text[:300]}")
    check(j.get("payment") == {"months": 6, "amount_mmk": 30000, "source": "list_price"},
          "renew: an empty amount records today's listed price for exactly 6 months (R7)", str(j.get("payment")))
    pays = _payments_of(r1["id"])
    check(len(pays) == before_pay + 1 and pays[-1]["months"] == 6 and pays[-1]["amount_mmk"] == 30000
          and pays[-1]["admin_id"] == aid, "renew: one payment row stored", str(pays[-1:]))
    now_plan = _plan_now(r1["id"])
    check(now_plan["subscription_type"] == "plus" and now_plan["subscription_expires_at"] == _yangon(2031, 9, 15),
          "renew: the person's plan now runs to 15 Sep 2031", str(now_plan))
    logs = [x for x in _logs(aid, "updated_user_subscription") if x["target_user_id"] == r1["id"]]
    check(len(logs) == 1 and "renew as before" in (logs[0]["details"] or ""),
          "renew: one updated_user_subscription log with 'renew as before' in the details",
          str([x["details"] for x in logs]))

    r = c.post(_renew_url(r1["id"]), headers=adm_h,
               json={"months": 6, "amount_received_mmk": None, "expected_end": _iso(end1)})
    check(r.status_code == 409 and _code(r) == "changed"
          and r.json()["detail"].get("message") == "This person's plan changed. Reload and try again."
          and len(_payments_of(r1["id"])) == before_pay + 1,
          "renew: again with the old expected_end -> 409 changed, nothing recorded", f"{r.status_code} {r.text[:200]}")
    r = c.post(_renew_url(r1["id"]), headers=adm_h,
               json={"months": 5, "amount_received_mmk": None, "expected_end": _iso(_yangon(2031, 9, 15))})
    check(r.status_code == 409 and _code(r) == "changed", "renew: months other than the offer's -> 409 changed",
          f"{r.status_code} {r.text[:200]}")
    r = c.post(_renew_url(r4["id"]), headers=adm_h,
               json={"months": 6, "amount_received_mmk": None, "expected_end": _iso(end1)})
    check(r.status_code == 409 and _code(r) == "not_offered" and len(_payments_of(r4["id"])) == 1,
          "renew: R4 (on Pro, last paid Plus) -> 409 not_offered", f"{r.status_code} {r.text[:200]}")

    started = datetime.now(UTC)
    r = c.post(_renew_url(r2["id"]), headers=adm_h,
               json={"months": 6, "amount_received_mmk": 27000, "expected_end": None})
    j = r.json() if r.status_code == 200 else {}
    from renew_rule import add_months_yangon
    ends = _parse(j.get("ends_at"))
    check(r.status_code == 200 and j.get("payment") == {"months": 6, "amount_mmk": 27000, "source": "entered"}
          and ends is not None and add_months_yangon(started, 6) - timedelta(seconds=1) <= ends
          <= add_months_yangon(datetime.now(UTC), 6) + timedelta(seconds=1),
          "renew: R2 (Free) with a typed 27,000 -> recorded as typed, 6 calendar months from now",
          f"{r.status_code} {r.text[:300]}")
    r = c.post(_renew_url(r2["id"]), headers=adm_h,
               json={"months": 6, "amount_received_mmk": 27000, "expected_end": None})
    check(r.status_code == 409 and _code(r) == "changed" and len(_payments_of(r2["id"])) == 2,
          "renew: a second click on R2 (now on Plus) -> 409 changed, one renewal only", f"{r.status_code} {r.text[:200]}")

    r = c.post(_renew_url(people["R36"]["id"]), headers=adm_h,
               json={"months": 36, "amount_received_mmk": None, "expected_end": None})
    j = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and j.get("payment") == {"months": 36, "amount_mmk": 150000, "source": "list_price"},
          "renew: a 36-month renewal records exactly 36 months (ruling 8) at 3 x the yearly price",
          f"{r.status_code} {r.text[:300]}")

    for label, payload in (("months 0", {"months": 0}), ("months 37", {"months": 37}),
                           ("a negative amount", {"months": 6, "amount_received_mmk": -1}),
                           ("an amount over 100,000,000", {"months": 6, "amount_received_mmk": 100_000_001}),
                           ("an extra field", {"months": 6, "plan": "pro"}), ("no months", {})):
        r = c.post(_renew_url(people["R3"]["id"]), headers=adm_h, json=payload)
        check(r.status_code == 422, f"renew: {label} -> 422", f"{r.status_code} {r.text[:150]}")
    r = c.post(_renew_url("no-such-person"), headers=adm_h, json={"months": 6, "expected_end": None})
    check(r.status_code == 404, "renew: an unknown person -> 404", str(r.status_code))
    r5 = people["R5"]
    r = c.post(_renew_url(r5["id"]), headers=adm_h, json={"months": 6, "expected_end": None})
    check(r.status_code == 409 and _code(r) == "not_offered" and _plan_now(r5["id"])["subscription_expires_at"] is None,
          "renew: R5 (lifetime Plus) -> 409 not_offered, still lifetime", f"{r.status_code} {r.text[:200]}")

    body = {"months": 6, "amount_received_mmk": None, "expected_end": None}
    r3 = people["R3"]["id"]
    codes = (c.post(_renew_url(r3), headers=mod_h, json=body).status_code,
             c.post(_renew_url(r3), json=body).status_code)
    check(codes == (403, 401) and len(_payments_of(r3)) == 1,
          "renew: a moderator -> 403, unauthenticated -> 401, nothing recorded", str(codes))
    r = c.post(_renew_url(r3), headers=sh, json=body)
    check(r.status_code == 200 and (r.json().get("payment") or {}).get("months") == 6,
          "renew: a super admin renews R3 (on a trial) from now", f"{r.status_code} {r.text[:200]}")


def _request_row_of(c, h, rid):
    return _listed_request(c, h, "pending", rid)


def _renew_request(c, made, sh, adm_h, mod_h, aid):
    """A renewal request: the list row's renew_as_before, quoted_price_mmk and price_now_mmk; renew linked to it."""
    now = datetime.now(UTC)
    r8 = _person(c, made, "rn-r8")
    end8 = _yangon(2031, 5, 10)
    _period(r8["id"], "plus", "admin", now - timedelta(days=20), end8)
    _payment(r8["id"], "plus", 1, 4800, now - timedelta(days=20))
    rid = _ask(c, r8, "plus", "month")
    check(_request_db(rid)["quoted_price_mmk"] == 5000,
          "renew: the request stores the listed price shown when it was sent (5,000 a month)", str(_request_db(rid)))
    row = _request_row_of(c, adm_h, rid)
    ra = (row or {}).get("renew_as_before") or {}
    check(row is not None and row["is_renewal"] is True and ra.get("plan") == "plus" and ra.get("months") == 1
          and ra.get("list_price_mmk") == 5000 and ra.get("last_amount_mmk") == 4800
          and _parse(ra.get("current_end")) == end8 and _parse(ra.get("new_end")) == _yangon(2031, 6, 10)
          and ra.get("last_paid_at") is not None,
          "renew: the admin list row is a renewal with renew_as_before (Plus, 1 month, 5,000 Ks today, last 4,800 Ks, "
          "from 10 May to 10 Jun 2031)", str(row))
    check(row is not None and row.get("quoted_price_mmk") == 5000 and row.get("price_now_mmk") == 5000,
          "renew: the admin row has quoted_price_mmk and price_now_mmk", str(row))
    srow = _request_row_of(c, sh, rid)
    check(srow is not None and (srow.get("renew_as_before") or {}).get("list_price_mmk") == 5000,
          "renew: a super admin's row has renew_as_before too", str(srow))
    mrow = _request_row_of(c, mod_h, rid)
    check(mrow is not None and "renew_as_before" in mrow and mrow["renew_as_before"] is None
          and mrow.get("quoted_price_mmk", 0) is None and mrow.get("price_now_mmk", 0) is None,
          "renew: a moderator's row has renew_as_before, quoted_price_mmk and price_now_mmk all null", str(mrow))

    # the quoted price follows the request; today's price follows the plan
    _set_plus_prices(c, sh, 4500, 50000)
    row = _request_row_of(c, adm_h, rid)
    check(row is not None and row["quoted_price_mmk"] == 5000 and row["price_now_mmk"] == 4500
          and row["renew_as_before"]["list_price_mmk"] == 4500,
          "renew: after a price change the row keeps the quoted 5,000 and shows today's 4,500", str(row))
    _ask(c, r8, "plus", "month")
    check(_request_db(rid)["quoted_price_mmk"] == 4500, "renew: re-sending the request stores the new price (4,500)",
          str(_request_db(rid)))
    _ask(c, r8, "plus", "year")
    row = _request_row_of(c, adm_h, rid)
    check(_request_db(rid)["quoted_price_mmk"] == 50000 and row is not None and row["price_now_mmk"] == 50000,
          "renew: billing year stores and shows the yearly price (50,000)", str(row))
    _ask(c, r8, "plus")
    row = _request_row_of(c, adm_h, rid)
    check(_request_db(rid)["quoted_price_mmk"] is None and row is not None and row["price_now_mmk"] is None
          and row["quoted_price_mmk"] is None,
          "renew: no billing -> quoted_price_mmk and price_now_mmk null", str(row))
    _ask(c, r8, "plus", "month")

    # renew linked to the request
    other = _person(c, made, "rn-other")
    other_rid = _ask(c, other, "plus")
    body = {"months": 1, "amount_received_mmk": None, "expected_end": _iso(end8)}
    r = c.post(_renew_url(r8["id"]), headers=adm_h, json={**body, "upgrade_request_id": other_rid})
    check(r.status_code == 404 and _request_db(other_rid)["status"] == "pending",
          "renew: another person's request -> 404", f"{r.status_code} {r.text[:200]}")
    r = c.post(_renew_url(r8["id"]), headers=adm_h, json={**body, "upgrade_request_id": "no-such-request"})
    check(r.status_code == 404, "renew: an unknown request -> 404", f"{r.status_code} {r.text[:200]}")
    r = c.post(_renew_url(r8["id"]), headers=adm_h, json={**body, "upgrade_request_id": rid})
    j = r.json() if r.status_code == 200 else {}
    req = _request_db(rid)
    period = db.sql("SELECT upgrade_request_id, payment_id FROM plan_periods WHERE id = %s",
                    _plan_now(r8["id"])["period_id"])[0]
    check(r.status_code == 200 and j.get("payment") == {"months": 1, "amount_mmk": 4500, "source": "list_price"}
          and _parse(j.get("ends_at")) == _yangon(2031, 6, 10),
          "renew: with the request -> 200, today's 4,500 recorded (the quoted price is not)", f"{r.status_code} {r.text[:300]}")
    check(req["status"] == "done" and req["handled_by"] == aid and period["upgrade_request_id"] == rid,
          "renew: the request is done and the new plan period links to it", f"{req} {period}")
    r = c.post(_renew_url(r8["id"]), headers=adm_h,
               json={**body, "expected_end": _iso(_yangon(2031, 6, 10)), "upgrade_request_id": rid})
    check(r.status_code == 409 and _code(r) == "request_already_handled",
          "renew: a handled request -> 409 request_already_handled", f"{r.status_code} {r.text[:200]}")
    pro_rid = _ask(c, r8, "pro")
    r = c.post(_renew_url(r8["id"]), headers=adm_h,
               json={**body, "expected_end": _iso(_yangon(2031, 6, 10)), "upgrade_request_id": pro_rid})
    check(r.status_code == 409 and _code(r) == "not_offered" and _request_db(pro_rid)["status"] == "pending",
          "renew: a request for another plan (Pro) -> 409 not_offered, left pending", f"{r.status_code} {r.text[:200]}")

    # a failed plan change puts the request back
    r9 = _person(c, made, "rn-r9")
    end9 = _yangon(2031, 7, 1)
    _period(r9["id"], "plus", "admin", now - timedelta(days=20), end9)
    _payment(r9["id"], "plus", 1, 5000, now - timedelta(days=20))
    rid9 = _ask(c, r9, "plus", "month")
    a_email = db.sql("SELECT email FROM admins WHERE id = %s", aid)[0]["email"]

    async def go():
        import renew_routes
        saved = renew_routes.apply_plan

        async def boom(*a, **k):
            raise RuntimeError("wfl boom")
        renew_routes.apply_plan = boom
        try:
            await renew_routes.renew_as_before(
                body=renew_routes.RenewBody(months=1, amount_received_mmk=None, expected_end=end9,
                                            upgrade_request_id=rid9),
                user_id=r9["id"], current_admin={"_id": aid, "email": a_email, "role": "admin"})
        except RuntimeError as e:
            return str(e)
        finally:
            renew_routes.apply_plan = saved
        return None

    escaped = _backend_async(go)
    req = _request_db(rid9)
    check(escaped == "wfl boom" and req["status"] == "pending" and req["handled_at"] is None
          and req["handled_by"] is None and _plan_now(r9["id"])["subscription_expires_at"] == end9,
          "renew: when the plan change fails the request is pending again and the error escapes",
          f"{escaped} {req}")


def _ending_item(c, h, uid):
    skip = 0
    while True:
        r = c.get(ENDING_URL, headers=h, params={"days": 7, "skip": skip, "limit": 200})
        if r.status_code != 200:
            raise RuntimeError(f"_ending_item: {r.status_code} {r.text[:200]}")
        items = r.json()["items"]
        for x in items:
            if x["user_id"] == uid:
                return x
        if len(items) < 200:
            return None
        skip += 200


def _renew_growth(c, made, sh, adm_h, mod_h):
    from renew_rule import add_months_yangon
    now = datetime.now(UTC)
    g = _person(c, made, "rn-grow")
    ends = (now + timedelta(days=5)).replace(microsecond=0)
    _period(g["id"], "plus", "admin", now - timedelta(days=25), ends)
    _payment(g["id"], "plus", 1, 5200, now - timedelta(days=25))
    plus_now = db.sql("SELECT price_monthly_mmk FROM plan_settings WHERE plan = 'plus'")[0]["price_monthly_mmk"]
    s, a, m = (_ending_item(c, h, g["id"]) for h in (sh, adm_h, mod_h))
    sr = (s or {}).get("renew_as_before") or {}
    check(s is not None and sr.get("plan") == "plus" and sr.get("months") == 1 and _parse(sr.get("current_end")) == ends
          and _parse(sr.get("new_end")) == add_months_yangon(ends, 1) and sr.get("list_price_mmk") == plus_now
          and sr.get("last_amount_mmk") == 5200 and sr.get("last_paid_at") is not None,
          "renew: /growth/ending?days=7 as super -> renew_as_before with list price and last amount", str(s))
    ar = (a or {}).get("renew_as_before") or {}
    check(a is not None and ar.get("months") == 1 and ar.get("new_end") == sr.get("new_end")
          and "list_price_mmk" in ar and ar["list_price_mmk"] is None and "last_amount_mmk" in ar
          and ar["last_amount_mmk"] is None and ar.get("last_paid_at") is not None,
          "renew: an admin gets renew_as_before with no kyat (list_price_mmk and last_amount_mmk null)", str(a))
    check(m is not None and "renew_as_before" in m and m["renew_as_before"] is None,
          "renew: a moderator gets renew_as_before null", str(m))


def section_renew():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    snap = None
    try:
        sh, sid, _ = _admin(c, "super_admin")
        adm_h, aid, _ = _admin(c, "admin")
        mod_h, mid, _ = _admin(c, "moderator")
        made_admins += [sid, aid, mid]
        snap = c.get(PLANS_URL, headers=sh).json()
        _set_plus_prices(c, sh, 5000, 50000)
        people = _renew_people(c, made_users)
        for step in (lambda: _renew_rule(people),
                     lambda: _renew_route(c, people, sh, adm_h, mod_h, aid),
                     lambda: _renew_request(c, made_users, sh, adm_h, mod_h, aid),
                     lambda: _renew_growth(c, made_users, sh, adm_h, mod_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "renew: a step runs", repr(e)[:300])
    finally:
        if snap is not None and "plans" in snap:
            r = c.put(PLANS_URL, headers=sh, json=_plans_body(snap))
            check(r.status_code == 200, "renew: the plan prices are put back", f"{r.status_code} {r.text[:200]}")
        _cleanup(made_users, made_admins)


# --------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    """Nothing this suite makes is left. Scoped to its own marks: the wfl- prefix (people's and admins' emails, the log
    rows of wfl- admins, tag and group names, broadcast titles, schedule names, the feedback of wfl- people and the
    change rows of wfl- admins)."""
    like = PREFIX + "%"
    counts = {
        "users": "SELECT count(*) AS n FROM users WHERE lower(email) LIKE %s",
        "admins": "SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s",
        "admin logs": "SELECT count(*) AS n FROM admin_action_logs WHERE lower(admin_email) LIKE %s",
        "tags": "SELECT count(*) AS n FROM admin_tags WHERE lower(name) LIKE %s",
        "feedback": "SELECT count(*) AS n FROM feedback WHERE lower(user_email) LIKE %s",
        "broadcasts": "SELECT count(*) AS n FROM broadcasts WHERE title LIKE %s",
        "saved groups": "SELECT count(*) AS n FROM saved_groups WHERE lower(name) LIKE %s",
        "plan schedules": "SELECT count(*) AS n FROM plan_schedules WHERE name LIKE %s",
        "settings changes": "SELECT count(*) AS n FROM settings_changes WHERE lower(admin_email) LIKE %s",
    }
    left = {}
    for name, query in counts.items():
        try:
            n = db.sql(query, like)[0]["n"]
        except Exception as e:  # noqa: BLE001
            n = repr(e)[:120]
        if n:
            left[name] = n
    check(not left, "clean: no wfl- people, admins, log rows, tags, feedback, broadcasts, groups, schedules or change "
                    "rows are left", str(left))


SECTIONS = {"schema": section_schema, "assign": section_assign, "feedback": section_feedback, "renew": section_renew,
            "clean": section_clean}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        SECTIONS[name]()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
