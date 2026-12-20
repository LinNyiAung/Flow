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
    """The error class name when the database refuses the statement, else None (it was accepted)."""
    try:
        db.sql(query, *params)
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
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
    refusals = {
        "feedback.status 'x'": _refused("UPDATE feedback SET status = 'x' WHERE id = %s", fid),
        "upgrade_requests.quoted_price_mmk 0": _refused(
            "INSERT INTO upgrade_requests (id, user_id, plan, status, quoted_price_mmk) VALUES (%s, %s, 'pro', "
            "'dismissed', 0)", bad, uid),
        "a group broadcast without rules": _refused(
            "INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_email) "
            "VALUES (%s, %s, 'm', 'system_broadcast', 'group', 'cancelled', now(), 'x@example.com')", bad, PREFIX + "b"),
        "an 'all' broadcast with rules": _refused(
            "INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_email, "
            "group_rules) VALUES (%s, %s, 'm', 'system_broadcast', 'all', 'cancelled', now(), 'x@example.com', "
            "'[]'::jsonb)", bad, PREFIX + "b"),
        "settings_changes.area 'x'": _refused(
            "INSERT INTO settings_changes (id, area, kind, items, summary, admin_email) "
            "VALUES (%s, 'x', 'edit', '[]'::jsonb, 's', %s)", bad, PREFIX + "x@example.com"),
        "plan_schedules ends_at = starts_at": _refused(
            "INSERT INTO plan_schedules (id, name, items, starts_at, ends_at, has_price, status, created_by_email) "
            "VALUES (%s, %s, '[]'::jsonb, %s, %s, false, 'scheduled', 'x@example.com')", bad, PREFIX + "s", now, now),
        "plan_schedules ends_at before starts_at": _refused(
            "INSERT INTO plan_schedules (id, name, items, starts_at, ends_at, has_price, status, created_by_email) "
            "VALUES (%s, %s, '[]'::jsonb, %s, %s, false, 'scheduled', 'x@example.com')", bad, PREFIX + "s", now,
            now - timedelta(hours=1)),
        "a 61-character group name": _refused(
            "INSERT INTO saved_groups (id, name, rules, created_by_email) VALUES (%s, %s, '[]'::jsonb, 'x@example.com')",
            bad, PREFIX + "x" * 57),
        "a 301-character reply": _refused(
            "INSERT INTO feedback_replies (id, feedback_id, admin_email, message) VALUES (%s, %s, 'x@example.com', %s)",
            bad, fid, "r" * 301),
        "an empty reply": _refused(
            "INSERT INTO feedback_replies (id, feedback_id, admin_email, message) VALUES (%s, %s, 'x@example.com', '')",
            bad, fid),
    }
    accepted = {
        "feedback.status 'waiting'": _refused("UPDATE feedback SET status = 'waiting' WHERE id = %s", fid),
        "a group named wfl-A": _refused(
            "INSERT INTO saved_groups (id, name, rules, created_by_email) VALUES (%s, %s, '[]'::jsonb, 'x@example.com')",
            gid1, "wfl-A"),
        "a group broadcast with its rules": _refused(
            "INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_email, "
            "group_id, group_name, group_rules) VALUES (%s, %s, 'm', 'system_broadcast', 'group', 'cancelled', now(), "
            "'x@example.com', %s, 'wfl-A', '[]'::jsonb)", bad, PREFIX + "b", gid1),
        "a 300-character reply": _refused(
            "INSERT INTO feedback_replies (id, feedback_id, admin_email, message) VALUES (%s, %s, 'x@example.com', %s)",
            bad, fid, "r" * 300),
    }
    refusals["two groups wfl-A and WFL-a"] = _refused(
        "INSERT INTO saved_groups (id, name, rules, created_by_email) VALUES (%s, %s, '[]'::jsonb, 'x@example.com')",
        gid2, "WFL-a")
    check(all(v is None for v in accepted.values()), "schema: the database takes a 'waiting' feedback, a group, a "
                                                     "group broadcast with its rules and a 300-character reply",
          str({k: v for k, v in accepted.items() if v is not None}))
    check(all(v is not None for v in refusals.values()), "schema: the database refuses " + ", ".join(refusals),
          str([k for k, v in refusals.items() if v is None]))
    reply = db.sql("SELECT devices, sent_at FROM feedback_replies WHERE id = %s", bad)
    check(len(reply) == 1 and reply[0]["devices"] == 0 and reply[0]["sent_at"] is not None,
          "schema: a reply row gets devices 0 and sent_at now by default", str(reply))
    db.sql("DELETE FROM feedback WHERE id = %s", fid)
    left = db.sql("SELECT count(*) AS n FROM feedback_replies WHERE id = %s", bad)[0]["n"]
    check(left == 0, "schema: deleting a feedback deletes its replies", str(left))
    db.sql("DELETE FROM broadcasts WHERE id = %s", bad)
    db.sql("DELETE FROM saved_groups WHERE id = ANY(%s)", [gid1, gid2])
    db.sql("DELETE FROM upgrade_requests WHERE id = %s", bad)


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
        check(refused is not None, "schema: an assignee must be an admin (foreign key)", str(refused))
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
        check(all(old), "schema: after the downgrade the old checks refuse 'waiting' and 'group' again", str(old))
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
    listed = [x for x in c.get(UR_URL, headers=sh, params={"status": "pending", "limit": 200}).json() if x["id"] == rid]
    if listed:
        check(listed[0]["assigned_to"] == {"id": aid, "name": a_name}, "assign: the plain list shows the assignee",
              str(listed[0]))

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
    done = [x for x in c.get(UR_URL, headers=adm_h, params={"status": "dismissed", "limit": 200}).json()
            if x["id"] == rid]
    check(len(done) == 1 and done[0]["assigned_to"] == {"id": aid, "name": a_name},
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
                     lambda: _assign_admin_gone(c, made_users, sh, adm_h, sid, b_id),
                     lambda: _assign_demoted(c, made_users, sh, adm_h, c_id)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "assign: a step runs", repr(e)[:300])
    finally:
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


SECTIONS = {"schema": section_schema, "assign": section_assign, "clean": section_clean}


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
