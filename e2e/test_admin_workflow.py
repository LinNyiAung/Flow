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
  groups -- Saved groups (spec section 4, R9-R12): every field and op of a rule on the test's own people (made by API
    and SQL, all with a wfl- tag so a check is restricted to them), through POST /api/admin/groups/preview and
    saved_groups.conditions in-process; all rules must match; held people never match; a suspended person matches the
    rules but is left out of saved_groups_service.audience; validation messages name the rule; create, the live count,
    a name taken ignoring case, the 51st group, update and delete (logged with the name and the rule text), GET
    /{id}/count (who a broadcast reaches: suspended people left out) with with_push; plan_ends' exclusive upper bound
    in-process; every refusal of the name or the rules is 422 invalid_rules; the Users list, /users/count and
    /users/export.csv with ?group= (moderator masking, the export log names the group, a deleted group 404, combined
    with the plan filter); every route as moderator, admin, super admin and unauthenticated.
  broadcast -- Broadcast to a saved group, the test send and the 10-second held send (spec sections 4-5, R10, R13, R14,
    rulings 22-25; every broadcast targets the section's own group wfl-bc of wfl- tagged people, never "all"):
    scheduling with group_id copies the group's name and rules (editing the group later changes nothing; last_used_at;
    the list row); POST /broadcast-notification refuses group_id (422); POST /broadcasts/send (202, undo_until, the
    audience without the suspended person, sent after 10 s to exactly B1 and B2, an Undo at once sends nothing, empty
    group 400); the restart path (a due row with no timer, run_due_broadcasts, once); claim_one twice, Undo after a
    claim 409, Undo before it wins; hold_timer in-process; POST /broadcasts/test (only the account whose email equals
    the admin's, ignoring case; no account / held 409 no_app_account; suspended 409; 20 an hour 429); every new route
    as moderator, super admin and unauthenticated.
  history -- change history with Undo (spec section 6, R15-R19, rulings 26-34): PUT /api/admin/plans writes one
    settings_changes row per save with each field's before (read from the database, not the cache) and after, the
    head_change_id moves, an unchanged save writes no row and no log; base_change_id (older -> 409 changed_since naming
    the admin, explicit null -> 409, the head or left out -> 200); two saves at once are chained by the lock; undo (a
    new undo row, undone_by on the list, undo of the undo, 409 changed_since with the field and the later admin after a
    later change, 422 for a key that is no longer a setting, 404); App control (a pause and its undo, the base check,
    tester emails masked for a moderator, who gets can_undo false and 403 on undo); announcements (create / edit /
    delete rows, undo of the delete brings it back with its id, undo of the create after an edit 409, undo of the
    edit); the lists (moderator, both areas newest first, the other area's id 404, 401). Plans and App control are put
    back through the API at the end.
  schedules -- scheduled plan changes (spec section 7, R20-R27, rulings 35-39): POST /api/admin/plans/schedules keeps
    only the fields that differ (Pro monthly 9,000 -> 7,500 with a last day two Yangon days after the start: ends 00:00
    Yangon three days later), refuses a contact (not_schedulable), no difference (no_changes), a start without an
    offset, 30 s or 367 days ahead, a last day before the start's day, a result the price rules refuse, an overlap on
    the same field (schedule_overlap naming the first), a price from an admin (price_needs_super_admin); start and end
    through the stub (Run now, then polling; never in-process): before captured at the start (a hand edit before it),
    the value applied, one schedule_start row by the creator "(by schedule)", claimed once, undo of the start ->
    use_end_now; the end puts back only fields still at the scheduled value (a hand edit kept and named in the end row),
    a partial revert that breaks the price rules -> stays running with the reason, nothing put back, tried again every
    run (a problem run each time), End now 422, ended once fixed by hand; back-to-back schedules on one field (the end
    runs before the start: no offer price left for good); a stale base_change_id -> 409 changed_since; a start the
    rules refuse -> failed; a last day too far -> 422; missed; cancel; end now; no last day -> done; the list
    (moderator masking, 401); the catalogue's text. Plans are put back and the suite's schedules cancelled at the end.
  clean -- nothing this suite makes is left (scoped to its own wfl- marks).

Counts are never asserted globally: every check reads the suite's own rows (found by id) or a before/after diff.
Throwaway people, admins, tags, groups (names), broadcasts (titles), schedules (names) carry the prefix wfl-.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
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
ROUND_REVISION = "b3f7d1e9a5c2"  # the round's migration (later migrations may sit on top of it)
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


def _admin(c, made, role, email=None):
    """A throwaway admin of `role`, signed in -> (auth headers, id, email). Its name is "wfl <role> <4 hex>"; its email
    `email` when given (it should start with wfl-, any case). Its id is added to `made` as soon as the row exists, so a
    failure after it (the sign-in, a later admin) can't leak it."""
    import admin_utils
    tag = uuid.uuid4().hex[:8]
    email, pw = email or f"{PREFIX}{role}-{tag}@example.com", "wfl-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"wfl {role} {tag[:4]}", "email": email,
                          "password": admin_utils.get_password_hash(pw), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    made.append(aid)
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
    if r.status_code not in (200, 201):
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
    from plans_subscription_checks import head_revision
    HEAD = head_revision()
    at_head = _revision()
    check(at_head == HEAD, "schema: the e2e database is at head", str(at_head))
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
        sh, sid, _ = _admin(c, made_admins, "super_admin")
        adm_h, aid, _ = _admin(c, made_admins, "admin")
        mod_h, mid, _ = _admin(c, made_admins, "moderator")
        _, b_id, _ = _admin(c, made_admins, "admin")
        _, c_id, _ = _admin(c, made_admins, "admin")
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
        sh, sid, _ = _admin(c, made_admins, "super_admin")
        adm_h, aid, a_email = _admin(c, made_admins, "admin")
        mod_h, mid, _ = _admin(c, made_admins, "moderator")
        _, a2, a2_email = _admin(c, made_admins, "admin")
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
    # The person asks at 5,000; the price then drops to 4,500: the renewal below must record 4,500, not the quote.
    _set_plus_prices(c, sh, 5000, 50000)
    _ask(c, r8, "plus", "month")
    _set_plus_prices(c, sh, 4500, 50000)
    row = _request_row_of(c, adm_h, rid)
    check(_request_db(rid)["quoted_price_mmk"] == 5000 and row is not None and row["price_now_mmk"] == 4500
          and row["renew_as_before"]["list_price_mmk"] == 4500,
          "renew: setup -- asked at 5,000, today's price 4,500", str(row))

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
    pay = db.sql("SELECT amount_mmk, list_price_mmk, source FROM payments WHERE id = %s", period["payment_id"])
    check(r.status_code == 200 and j.get("payment") == {"months": 1, "amount_mmk": 4500, "source": "list_price"}
          and _parse(j.get("ends_at")) == _yangon(2031, 6, 10) and req["quoted_price_mmk"] == 5000
          and pay == [{"amount_mmk": 4500, "list_price_mmk": 4500, "source": "list_price"}],
          "renew: with the request (asked at 5,000) -> 200, today's 4,500 recorded, not the quoted 5,000 (R26)",
          f"{r.status_code} {r.text[:300]} {req} {pay}")
    check(req["status"] == "done" and req["handled_by"] == aid and period["upgrade_request_id"] == rid,
          "renew: the request is done and the new plan period links to it", f"{req} {period}")
    granted = [x for x in _logs(aid, "upgrade_request_granted") if x["target_user_id"] == r8["id"]]
    check(len(granted) == 1 and "(renew as before)" in (granted[0]["details"] or ""),
          "renew: one upgrade_request_granted log with '(renew as before)'", str([x["details"] for x in granted]))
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


def _renew_seconds(c, made, adm_h):
    """expected_end is matched to the whole second (a JavaScript Date keeps milliseconds only); a real change is still
    refused."""
    now = datetime.now(UTC)
    out = {}
    for key in ("ms", "s"):
        p = _person(c, made, f"rn-{key}")
        end = _yangon(2031, 4, 20) + timedelta(microseconds=123456)
        _period(p["id"], "plus", "admin", now - timedelta(days=20), end)
        _payment(p["id"], "plus", 1, 5000, now - timedelta(days=20))
        out[key] = (p, end)
    p, end = out["ms"]
    r = c.post(_renew_url(p["id"]), headers=adm_h,
               json={"months": 1, "expected_end": _iso(end.replace(microsecond=123000))})
    check(r.status_code == 200 and _parse(r.json().get("ends_at")) == _yangon(2031, 5, 20) + timedelta(microseconds=123456),
          "renew: current_end sent back with milliseconds only (a JavaScript Date) -> 200", f"{r.status_code} {r.text[:200]}")
    p, end = out["s"]
    r = c.post(_renew_url(p["id"]), headers=adm_h, json={"months": 1, "expected_end": _iso(end + timedelta(seconds=1))})
    check(r.status_code == 409 and _code(r) == "changed" and len(_payments_of(p["id"])) == 1,
          "renew: an end one second off is still a change -> 409 changed", f"{r.status_code} {r.text[:200]}")
    r = c.post(_renew_url(p["id"]), headers=adm_h, json={"months": 1, "expected_end": _iso(end.replace(microsecond=0))})
    check(r.status_code == 200 and len(_payments_of(p["id"])) == 2,
          "renew: current_end sent back with the microseconds dropped -> 200", f"{r.status_code} {r.text[:200]}")


def _renew_lock(c, made, aid):
    """The guard apply_plan runs under the person's row lock (renew_routes._renew_guard), on its own and through the
    route with a linked request."""
    from fastapi import HTTPException
    from renew_rule import offer
    import renew_routes
    now = datetime.now(UTC)
    end = _yangon(2031, 8, 1)
    last = {"plan": "plus", "months": 1, "amount_mmk": 5000, "paid_at": now - timedelta(days=20)}
    prices = {"plus": {"monthly": 5000, "yearly": 50000}, "pro": {"monthly": 9000, "yearly": None}}

    def user(plan, ends, trial=None):
        return {"subscription_type": plan, "subscription_expires_at": ends, "trial_ends_at": trial}

    o = offer(user("plus", end), last, now, prices)
    guard = renew_routes._renew_guard(o, last, prices)

    def outcome(u):
        try:
            guard(u)
        except HTTPException as e:
            return e.status_code, (e.detail or {}).get("code") if isinstance(e.detail, dict) else e.detail
        return "passes"

    for label, u, want in (
            ("the same plan and end", user("plus", end), "passes"),
            ("the same end, stored with microseconds", user("plus", end + timedelta(microseconds=999)), "passes"),
            ("an end that has moved", user("plus", end + timedelta(days=1)), (409, "changed")),
            ("now on Free (from now: no current end)", user("free", None), (409, "changed")),
            ("now on Pro", user("pro", end), (409, "not_offered")),
            ("now lifetime Plus", user("plus", None), (409, "not_offered"))):
        got = outcome(u)
        check(got == want, f"renew: the guard under the lock -- {label} -> {want}", str(got))

    # Through the route: the person changes between the route's read and the lock; the request is put back.
    p = _person(c, made, "rn-lock")
    _period(p["id"], "plus", "admin", now - timedelta(days=20), end)
    _payment(p["id"], "plus", 1, 5000, now - timedelta(days=20))
    rid = _ask(c, p, "plus", "month")
    a_email = db.sql("SELECT email FROM admins WHERE id = %s", aid)[0]["email"]
    open_period = "UPDATE plan_periods SET {} WHERE user_id = %s AND ended_at IS NULL"
    for label, change, expected_end, want in (
            ("the end moved", "ends_at = ends_at + interval '1 day'", end, "changed"),
            ("now on Pro", "plan = 'pro'", end + timedelta(days=1), "not_offered")):
        async def go(change=change, expected_end=expected_end):
            saved = renew_routes.apply_plan

            async def change_first(*a, **k):
                db.sql(open_period.format(change), p["id"])  # after the route's checks, before the lock
                return await saved(*a, **k)
            renew_routes.apply_plan = change_first
            try:
                await renew_routes.renew_as_before(
                    body=renew_routes.RenewBody(months=1, expected_end=expected_end, upgrade_request_id=rid),
                    user_id=p["id"], current_admin={"_id": aid, "email": a_email, "role": "admin"})
            except HTTPException as e:
                return e.status_code, e.detail.get("code") if isinstance(e.detail, dict) else e.detail
            finally:
                renew_routes.apply_plan = saved
            return "no error"

        got = _backend_async(go)
        req = _request_db(rid)
        check(got == (409, want) and req["status"] == "pending" and req["handled_at"] is None
              and len(_payments_of(p["id"])) == 1,
              f"renew: {label} under the lock -> 409 {want}; the linked request is pending again, nothing recorded",
              f"{got} {req}")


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
        sh, sid, _ = _admin(c, made_admins, "super_admin")
        adm_h, aid, _ = _admin(c, made_admins, "admin")
        mod_h, mid, _ = _admin(c, made_admins, "moderator")
        snap = c.get(PLANS_URL, headers=sh).json()
        _set_plus_prices(c, sh, 5000, 50000)
        people = _renew_people(c, made_users)
        for step in (lambda: _renew_rule(people),
                     lambda: _renew_route(c, people, sh, adm_h, mod_h, aid),
                     lambda: _renew_request(c, made_users, sh, adm_h, mod_h, aid),
                     lambda: _renew_seconds(c, made_users, adm_h),
                     lambda: _renew_lock(c, made_users, aid),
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


# -------------------------------------------------------------------------------------------------------------- groups
GROUPS_URL = "/api/admin/groups"
MASK = "\u2022\u2022\u2022"
G_KEYS = ("free_new", "trial2", "plus3", "plus20", "pro_life", "old40", "act_old", "act_chat", "ent2", "hit", "near",
          "susp", "held", "expired")
ITEM_KEYS = {"id", "name", "rules", "count", "last_used_at", "created_by_name", "updated_at", "scheduled_broadcasts"}


def _rule(field, op, value=None):
    return {"field": field, "op": op, "value": value}


def _g_device(uid):
    db.sql("INSERT INTO user_devices (id, user_id, token, session_expires_at) VALUES (%s, %s, %s, %s)",
           str(uuid.uuid4()), uid, PREFIX + "token-" + uuid.uuid4().hex, datetime.now(UTC) + timedelta(days=30))


def _g_counter(uid, feature, period, start, used):
    db.sql("INSERT INTO usage_counters (user_id, feature, period, period_start, used) VALUES (%s, %s, %s, %s, %s)",
           uid, feature, period, start, used)


def _g_period_start(period, now, back=0):
    """The first Yangon day of the week (Monday) / month holding `now`; `back` periods earlier."""
    today = now.astimezone(YANGON).date()
    if period == "week":
        return today - timedelta(days=today.weekday() + 7 * back)
    start = today.replace(day=1)
    for _ in range(back):
        start = (start - timedelta(days=1)).replace(day=1)
    return start


def _g_entry(c, person, at=None):
    """An entry in the person's book through the API; with `at`, made to look created then."""
    local = datetime.now(UTC).astimezone(YANGON).replace(tzinfo=None)
    r = c.post("/api/transactions", headers=person["h"], json={
        "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "amount": 1000,
        "currency": "mmk", "date": local.isoformat(timespec="seconds"), "description": PREFIX + "entry"})
    if r.status_code != 200:
        raise RuntimeError(f"_g_entry: POST /api/transactions {r.status_code} {r.text[:200]}")
    if at is not None:
        db.sql("UPDATE transactions SET created_at = %s WHERE id = %s", at, r.json()["id"])


def _g_tag_on(uid, tag_id):
    db.sql("INSERT INTO user_tags (user_id, tag_id) VALUES (%s, %s)", uid, tag_id)


def _groups_people(c, made, sh, families):
    """The test's people, each tagged with the section's tag T, and a model of what each is (plan, end in days, joined
    40 days ago, last active days ago, language, currency, tags, family, limits hit, entries, suspended, held).
    Returns the context dict."""
    now = datetime.now(UTC)
    t_name = f"{PREFIX}g-{uuid.uuid4().hex[:8]}"
    T = _tag(c, sh, t_name)
    X = _tag(c, sh, f"{PREFIX}gx-{uuid.uuid4().hex[:8]}")
    D = _tag(c, sh, f"{PREFIX}gd-{uuid.uuid4().hex[:8]}")
    P = {k: _person(c, made, f"{PREFIX}g-{k.replace('_', '-')}") for k in G_KEYS}
    M = {k: {"plan": "free", "ends": None, "old": False, "active": None, "lang": "en", "cur": "usd", "tags": {T},
             "family": False, "hit": set(), "entries": 0, "susp": False, "held": False} for k in G_KEYS}
    for k in G_KEYS:
        db.sql("UPDATE users SET language = 'en', default_currency = 'usd' WHERE id = %s", P[k]["id"])
        _g_tag_on(P[k]["id"], T)
    # Plans (by SQL): a trial ending in 2 days, Plus ending in 3 and 20 days, lifetime Pro, a Plus that ended.
    _period(P["trial2"]["id"], "plus", "trial", now - timedelta(days=1), now + timedelta(days=2))
    _period(P["plus3"]["id"], "plus", "admin", now - timedelta(days=10), now + timedelta(days=3))
    _period(P["plus20"]["id"], "plus", "admin", now - timedelta(days=10), now + timedelta(days=20))
    _period(P["pro_life"]["id"], "pro", "admin", now - timedelta(days=10), None)
    _period(P["expired"]["id"], "plus", "admin", now - timedelta(days=40), now - timedelta(days=5))
    M["trial2"].update(plan="trial", ends=2)
    M["plus3"].update(plan="plus", ends=3)
    M["plus20"].update(plan="plus", ends=20)
    M["pro_life"].update(plan="pro")
    # Joined 40 days ago, Myanmar, kyat, tag X.
    db.sql("UPDATE users SET created_at = %s, language = 'my', default_currency = 'mmk' WHERE id = %s",
           now - timedelta(days=40), P["old40"]["id"])
    M["old40"].update(old=True, lang="my", cur="mmk")
    for k in ("old40", "plus3"):
        _g_tag_on(P[k]["id"], X)
        M[k]["tags"].add(X)
    _g_tag_on(P["plus3"]["id"], D)  # D is deleted below: it then matches nobody
    # Activity: an entry 10 days ago; a chat yesterday; two entries now. The entries' counter rows are removed so the
    # only counters are the ones set below.
    _g_entry(c, P["act_old"], now - timedelta(days=10))
    M["act_old"].update(active=10, entries=1)
    _g_entry(c, P["ent2"])
    _g_entry(c, P["ent2"])
    M["ent2"].update(active=0, entries=2)
    db.sql("DELETE FROM usage_counters WHERE user_id = ANY(%s)", [P["act_old"]["id"], P["ent2"]["id"]])
    book = db.sql("SELECT id FROM books WHERE person_id = %s", P["act_chat"]["id"])[0]["id"]
    db.sql("INSERT INTO chat_sessions (id, user_id, book_id, created_at, updated_at) VALUES (%s, %s, %s, %s, %s)",
           str(uuid.uuid4()), P["act_chat"]["id"], book, now - timedelta(days=1), now - timedelta(days=1))
    M["act_chat"].update(active=1)
    # A family (by SQL, as test_admin_growth's per-plan seed): ent2 an active account member; act_chat a former one.
    fam = str(uuid.uuid4())
    db.sql("INSERT INTO families (id, name) VALUES (%s, %s)", fam, PREFIX + "family")
    families.append(fam)
    db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", str(uuid.uuid4()), fam)
    db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role, status) "
           "VALUES (%s, %s, %s, 'g owner', 'account', 'owner', 'active')", str(uuid.uuid4()), fam, P["ent2"]["id"])
    db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role, status, left_at) "
           "VALUES (%s, %s, %s, 'g former', 'account', 'member', 'former', %s)", str(uuid.uuid4()), fam,
           P["act_chat"]["id"], now)
    M["ent2"]["family"] = True
    # Limits: a Free person at the quota of a counted Free feature this Yangon period; one a use short (and at the quota
    # in the period before); Plus at Free's quota (in only if Plus's own quota is no higher).
    snap = c.get(PLANS_URL, headers=sh).json()["plans"]
    free_l = snap["free"]["limits"]
    counted = [f for f, lim in free_l.items() if lim["mode"] == "counted" and (lim["quota"] or 0) >= 1]
    feat = "chat" if "chat" in counted else (counted[0] if counted else None)
    if feat is not None:
        lim = free_l[feat]
        _g_counter(P["hit"]["id"], feat, lim["period"], _g_period_start(lim["period"], now), lim["quota"])
        M["hit"]["hit"].add(feat)
        _g_counter(P["near"]["id"], feat, lim["period"], _g_period_start(lim["period"], now), lim["quota"] - 1)
        _g_counter(P["near"]["id"], feat, lim["period"], _g_period_start(lim["period"], now, back=1), lim["quota"])
        _g_counter(P["plus3"]["id"], feat, lim["period"], _g_period_start(lim["period"], now), lim["quota"])
        plus_l = snap["plus"]["limits"][feat]
        if plus_l["mode"] == "counted" and plus_l["period"] == lim["period"] and plus_l["quota"] <= lim["quota"]:
            M["plus3"]["hit"].add(feat)
    # Suspended; held; devices.
    db.sql("UPDATE users SET suspended_at = %s, suspended_reason = 'wfl' WHERE id = %s", now, P["susp"]["id"])
    M["susp"]["susp"] = True
    db.sql("UPDATE users SET deleted_at = %s WHERE id = %s", now, P["held"]["id"])
    M["held"]["held"] = True
    for k in ("free_new", "susp", "plus3"):
        _g_device(P[k]["id"])
    r = c.delete(f"/api/admin/tags/{D}", headers=sh)
    if r.status_code != 200:
        raise RuntimeError(f"_groups_people: deleting tag D {r.status_code} {r.text[:200]}")
    return {"P": P, "M": M, "T": T, "t_name": t_name, "X": X, "D": D, "feat": feat,
            "trule": _rule("tag", "has", T)}


def _g_keys(ctx, ids):
    by_id = {p["id"]: k for k, p in ctx["P"].items()}
    return {by_id[i] for i in ids if i in by_id}


def _g_expect(ctx, pred):
    return {k for k, m in ctx["M"].items() if not m["held"] and pred(m)}


def _preview(c, h, rules):
    return c.post(GROUPS_URL + "/preview", headers=h, json={"rules": rules})


_PLAN_IS = {"free": lambda m: m["plan"] == "free", "trial": lambda m: m["plan"] == "trial",
            "plus": lambda m: m["plan"] == "plus", "pro": lambda m: m["plan"] == "pro",
            "paid": lambda m: m["plan"] in ("plus", "pro")}


def _groups_cases(ctx):
    """[(label, rules without the T rule, the keys that must match)]."""
    e = lambda pred: _g_expect(ctx, pred)  # noqa: E731
    X, D, feat = ctx["X"], ctx["D"], ctx["feat"]
    cases = []
    for v, pred in _PLAN_IS.items():
        cases.append((f"plan is {v}", [_rule("plan", "is", v)], e(pred)))
        cases.append((f"plan is_not {v}", [_rule("plan", "is_not", v)], e(lambda m, p=pred: not p(m))))
    cases += [
        ("plan_ends within_days 7 (Plus in 3 days and a trial in 2 days in; Plus in 20 days, lifetime, ended out)",
         [_rule("plan_ends", "within_days", 7)], e(lambda m: m["ends"] is not None and m["ends"] <= 7)),
        ("plan_ends within_days 90", [_rule("plan_ends", "within_days", 90)], e(lambda m: m["ends"] is not None)),
        ("joined within_days 30", [_rule("joined", "within_days", 30)], e(lambda m: not m["old"])),
        ("joined more_than_days 30 (back-dated 40 days)", [_rule("joined", "more_than_days", 30)], e(lambda m: m["old"])),
        ("last_active within_days 7 (entries now, a chat yesterday)", [_rule("last_active", "within_days", 7)],
         e(lambda m: m["active"] is not None and m["active"] <= 7)),
        ("last_active more_than_days 7 (an entry 10 days ago)", [_rule("last_active", "more_than_days", 7)],
         e(lambda m: m["active"] is not None and m["active"] > 7)),
        ("last_active never", [_rule("last_active", "never")], e(lambda m: m["active"] is None)),
        ("language is my", [_rule("language", "is", "my")], e(lambda m: m["lang"] == "my")),
        ("language is en", [_rule("language", "is", "en")], e(lambda m: m["lang"] == "en")),
        ("currency is mmk", [_rule("currency", "is", "mmk")], e(lambda m: m["cur"] == "mmk")),
        ("currency is MMK (normalised)", [_rule("currency", "is", "MMK")], e(lambda m: m["cur"] == "mmk")),
        ("tag has X", [_rule("tag", "has", X)], e(lambda m: X in m["tags"])),
        ("tag has_not X", [_rule("tag", "has_not", X)], e(lambda m: X not in m["tags"])),
        ("tag has <a deleted tag> matches nobody", [_rule("tag", "has", D)], set()),
        ("tag has_not <a deleted tag> matches everybody", [_rule("tag", "has_not", D)], e(lambda m: True)),
        ("family in_one (an active account member; a former one is out)", [_rule("family", "in_one")],
         e(lambda m: m["family"])),
        ("family in_none", [_rule("family", "in_none")], e(lambda m: not m["family"])),
        ("entries at_least 2", [_rule("entries", "at_least", 2)], e(lambda m: m["entries"] >= 2)),
        ("entries fewer_than 2", [_rule("entries", "fewer_than", 2)], e(lambda m: m["entries"] < 2)),
        ("entries at_least 1", [_rule("entries", "at_least", 1)], e(lambda m: m["entries"] >= 1)),
        ("entries at_least 0 (everybody)", [_rule("entries", "at_least", 0)], e(lambda m: True)),
        ("entries fewer_than 0 (taken, matches nobody)", [_rule("entries", "fewer_than", 0)], set()),
        ("two rules narrow: plan is paid and plan_ends within_days 7 (the trial is out)",
         [_rule("plan", "is", "paid"), _rule("plan_ends", "within_days", 7)],
         e(lambda m: m["plan"] in ("plus", "pro") and m["ends"] is not None and m["ends"] <= 7)),
        ("two rules narrow: language is my and joined more_than_days 30",
         [_rule("language", "is", "my"), _rule("joined", "more_than_days", 30)],
         e(lambda m: m["lang"] == "my" and m["old"])),
        ("two rules that exclude each other match nobody",
         [_rule("language", "is", "my"), _rule("joined", "within_days", 30)], set()),
    ]
    if feat is not None:
        other = next(f for f in ("reports", "insight_custom", "chat_advanced", "budget_suggestion") if f != feat)
        cases += [
            ("hit_limit this_period any (at the quota this period; a use short or last period's is out)",
             [_rule("hit_limit", "this_period", "any")], e(lambda m: bool(m["hit"]))),
            (f"hit_limit this_period {feat}", [_rule("hit_limit", "this_period", feat)], e(lambda m: feat in m["hit"])),
            (f"hit_limit this_period {other} (no one at it)", [_rule("hit_limit", "this_period", other)],
             e(lambda m: other in m["hit"])),
            ("hit_limit any and plan is free", [_rule("hit_limit", "this_period", "any"), _rule("plan", "is", "free")],
             e(lambda m: bool(m["hit"]) and m["plan"] == "free")),
        ]
    else:
        print("[INFO] groups: no counted Free feature with a quota on the stub; hit_limit cases skipped", flush=True)
    return cases


def _groups_fields(c, sh, ctx):
    P, trule = ctx["P"], ctx["trule"]
    cases = _groups_cases(ctx)
    held_seen = False
    for label, rules, want in cases:
        r = _preview(c, sh, rules + [trule])
        body = r.json() if r.status_code == 200 else {}
        ids = [s.get("id") for s in body.get("sample", [])]
        held_seen = held_seen or P["held"]["id"] in ids
        got = _g_keys(ctx, ids)
        check(r.status_code == 200 and got == want and body.get("count") == len(want),
              f"groups: preview -- {label}",
              f"{r.status_code} got {sorted(got)} want {sorted(want)} count {body.get('count')} {r.text[:200]}")
    check(not held_seen, "groups: a held person never matches (preview)")

    free_rules = [trule, _rule("plan", "is", "free")]

    async def go():
        import currency_list
        import saved_groups
        import saved_groups_service
        from plans import store
        from sql import users as users_db
        await store.load()
        await currency_list.load()
        now = datetime.now(UTC)
        sets = {}
        for label, rules, _ in cases:
            sets[label] = set(await users_db.user_ids(*saved_groups.conditions(saved_groups.validate(rules + [trule]),
                                                                                 now)))
        free = set(await users_db.user_ids(*saved_groups.conditions(saved_groups.validate(free_rules), now)))
        aud = set(await users_db.user_ids(*saved_groups_service.audience(saved_groups.validate(free_rules), now)))
        return sets, free, aud

    sets, free, aud = _backend_async(go)
    for label, _, want in cases:
        got = _g_keys(ctx, sets[label])
        check(got == want, f"groups: saved_groups.conditions in-process -- {label}",
              f"got {sorted(got)} want {sorted(want)}")
    check(not any(P["held"]["id"] in s for s in sets.values()), "groups: a held person never matches (in-process)")
    free_k, aud_k = _g_keys(ctx, free), _g_keys(ctx, aud)
    check("susp" in free_k and "susp" not in aud_k and "free_new" in aud_k and aud_k == free_k - {"susp"},
          "groups: a suspended person matches the rules (as on the Users list) but not audience(...)",
          f"conditions {sorted(free_k)} audience {sorted(aud_k)}")


def _groups_boundary(c, made, sh):
    """plan_ends' upper bound is exclusive, as on Renewals: an end at exactly growth.ending_until(now, 7) is out, one a
    microsecond before it is in (in-process, at one fixed `now`). Two people with their own tag B, apart from the
    section's tag T."""
    import growth
    now = datetime.now(UTC)
    until = growth.ending_until(now, 7)
    B = _tag(c, sh, f"{PREFIX}gb-{uuid.uuid4().hex[:8]}")
    at, before = _person(c, made, f"{PREFIX}gb-at"), _person(c, made, f"{PREFIX}gb-before")
    for p, end in ((at, until), (before, until - timedelta(microseconds=1))):
        _g_tag_on(p["id"], B)
        _period(p["id"], "plus", "admin", now - timedelta(days=10), end)
    rules = [_rule("tag", "has", B), _rule("plan_ends", "within_days", 7)]

    async def go():
        import saved_groups
        from sql import users as users_db
        return set(await users_db.user_ids(*saved_groups.conditions(saved_groups.validate(rules), now)))

    got = _backend_async(go)
    check(got == {before["id"]},
          "groups: plan_ends within_days 7 -- an end at exactly ending_until(now, 7) is out, a microsecond before is in",
          f"at {at['id'] in got} before {before['id'] in got}")


def _groups_inprocess_rules(ctx):
    """validate's messages and normalising, rule_text and the module's numbers, in-process."""
    import saved_groups
    check((saved_groups.MAX_RULES, saved_groups.MAX_GROUPS, saved_groups.NAME_MAX) == (10, 50, 60),
          "groups: MAX_RULES 10, MAX_GROUPS 50, NAME_MAX 60")
    check(set(saved_groups.FIELDS) == {"plan", "plan_ends", "joined", "last_active", "language", "currency", "tag",
                                       "family", "hit_limit", "entries"}, "groups: FIELDS is the spec's ten fields",
          str(sorted(saved_groups.FIELDS)))
    text = saved_groups.rule_text([_rule("plan", "is", "plus"), _rule("plan_ends", "within_days", 7)], {})
    check(text == "Plan is Plus \u00b7 ends within 7 days", "groups: rule_text -- 'Plan is Plus · ends within 7 days'",
          text)
    text = saved_groups.rule_text([_rule("tag", "has", "t1"), _rule("tag", "has_not", "gone"),
                                   _rule("last_active", "never"), _rule("entries", "at_least", 10)], {"t1": "VIP"})
    check("VIP" in text and "deleted tag" in text and text.startswith("Tag is VIP"),
          "groups: rule_text names tags and says when one is deleted", text)
    norm = saved_groups.validate([{"field": "currency", "op": "is", "value": " MMK "}, {"field": "family", "op": "in_one"}])
    check(norm == [_rule("currency", "is", "mmk"), _rule("family", "in_one", None)],
          "groups: validate normalises (code lowercased, a missing value is null)", str(norm))
    try:
        saved_groups.validate([_rule("plan", "is", "plus"), _rule("joined", "within_days", 0)])
        msg = None
    except ValueError as e:
        msg = str(e)
    check(msg == "Rule 2: joined within_days must be a whole number from 1 to 3650",
          "groups: validate's message names the rule ('Rule 2: joined within_days must be a whole number from 1 to "
          "3650')", str(msg))


def _groups_validation(c, sh, ctx):
    trule = ctx["trule"]
    for label, rules, want_rule in (
            ("no rules", [], None),
            ("11 rules", [trule] * 11, None),
            ("an unknown field", [trule, {"field": "phone", "op": "is", "value": "android"}], 2),
            ("an op of another field", [trule, _rule("plan", "within_days", 7)], 2),
            ("plan_ends within_days 0", [trule, _rule("plan_ends", "within_days", 0)], 2),
            ("plan_ends within_days 91", [trule, _rule("plan_ends", "within_days", 91)], 2),
            ("entries at_least -1", [trule, _rule("entries", "at_least", -1)], 2),
            ("entries at_least 1,000,001", [trule, _rule("entries", "at_least", 1_000_001)], 2),
            ("joined within_days 7.5", [trule, _rule("joined", "within_days", 7.5)], 2),
            ("joined within_days true", [trule, _rule("joined", "within_days", True)], 2),
            ("an unknown currency", [trule, _rule("currency", "is", "zzz")], 2),
            ("plan is gold", [trule, _rule("plan", "is", "gold")], 2),
            ("language is fr", [trule, _rule("language", "is", "fr")], 2),
            ("hit_limit of no feature", [trule, _rule("hit_limit", "this_period", "voice")], 2),
            ("a tag rule with no tag", [trule, _rule("tag", "has", "")], 2),
            ("a rule that is not an object", [trule, "plan is plus"], 2),
            ("rules not a list", None, None)):
        body = {"rules": rules} if rules is not None else {"rules": "plan is plus"}
        r = _preview(c, sh, body["rules"])
        detail = r.json().get("detail") if r.status_code == 422 else None
        msg = detail.get("message", "") if isinstance(detail, dict) else str(detail)
        ok = r.status_code == 422
        if want_rule is not None:
            ok = ok and _code(r) == "invalid_rules" and f"Rule {want_rule}" in msg
        else:  # no rules, 11 rules, or not a list at all: the same readable 422
            ok = ok and _code(r) == "invalid_rules" and "1 to 10" in msg
        check(ok, f"groups: preview refuses {label} (422 invalid_rules"
                  f"{', the message names rule ' + str(want_rule) if want_rule else ', a readable message'})",
              f"{r.status_code} {r.text[:200]}")
    r = c.post(GROUPS_URL + "/preview", headers=sh, json={})
    check(r.status_code == 422 and _code(r) == "invalid_rules", "groups: preview without rules -> 422 invalid_rules",
          f"{r.status_code} {r.text[:200]}")
    r = _preview(c, sh, [trule] + [_rule("plan_ends", "within_days", 90)] * 9)
    check(r.status_code == 200, "groups: 10 rules and plan_ends within_days 90 are taken", f"{r.status_code} {r.text[:200]}")
    r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "bad", "rules": [trule, _rule("entries", "at_least", -1)]})
    check(r.status_code == 422 and _code(r) == "invalid_rules", "groups: POST refuses bad rules with the same 422",
          f"{r.status_code} {r.text[:200]}")
    for label, body in (("rules that are not a list", {"name": PREFIX + "bad", "rules": {"field": "plan"}}),
                        ("no rules key", {"name": PREFIX + "bad"})):
        r = c.post(GROUPS_URL, headers=sh, json=body)
        detail = r.json().get("detail") if r.status_code == 422 else None
        check(r.status_code == 422 and _code(r) == "invalid_rules" and "1 to 10" in (detail or {}).get("message", ""),
              f"groups: POST with {label} -> 422 invalid_rules with a readable message", f"{r.status_code} {r.text[:200]}")
    for label, name in (("blank", "   "), ("61 characters", PREFIX + "x" * 57), ("non-text", 42), ("missing", None)):
        body = {"rules": [trule]} if name is None else {"name": name, "rules": [trule]}
        for verb, call in (("POST", lambda b: c.post(GROUPS_URL, headers=sh, json=b)),
                           ("PUT", lambda b: c.put(f"{GROUPS_URL}/no-such-group", headers=sh, json=b))):
            r = call(body)
            detail = r.json().get("detail") if r.status_code == 422 else None
            check(r.status_code == 422 and _code(r) == "invalid_rules"
                  and (detail or {}).get("message") == "A group name is 1 to 60 characters",
                  f"groups: {verb} refuses a {label} name -> 422 invalid_rules 'A group name is 1 to 60 characters'",
                  f"{r.status_code} {r.text[:200]}")
    r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "extra", "rules": [trule], "people": ["x"]})
    check(r.status_code == 422, "groups: POST refuses an unknown key (no stored list of people)", f"{r.status_code}")
    _groups_inprocess_rules(ctx)


def _g_item(c, h, gid):
    r = c.get(GROUPS_URL, headers=h)
    return next((x for x in r.json().get("items", []) if x.get("id") == gid), None) if r.status_code == 200 else None


def _groups_crud(c, made, sh, adm_h, mod_h, sid, aid, ctx):
    import saved_groups
    P, M, trule, t_name = ctx["P"], ctx["M"], ctx["trule"], ctx["t_name"]
    rules = [trule, _rule("plan", "is", "plus"), _rule("plan_ends", "within_days", 7)]
    r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "plus-ending", "rules": rules})
    item = r.json() if r.status_code == 201 else {}
    gid = item.get("id")
    want = _g_expect(ctx, lambda m: m["plan"] == "plus" and m["ends"] is not None and m["ends"] <= 7)
    check(r.status_code == 201 and set(item) == ITEM_KEYS and item.get("name") == PREFIX + "plus-ending"
          and item.get("rules") == rules and item.get("count") == len(want) and item.get("last_used_at") is None
          and item.get("scheduled_broadcasts") == 0 and item.get("created_by_name") == _admin_name(sid)
          and item.get("updated_at"),
          "groups: create wfl-plus-ending -> 201, the item with its live count and who made it",
          f"{r.status_code} {r.text[:300]}")
    rows = db.sql("SELECT * FROM saved_groups WHERE id = %s", gid) if gid else []
    check(len(rows) == 1 and rows[0]["rules"] == rules and rows[0]["created_by_id"] == sid,
          "groups: the row stores the rules (never a list of people)", str(rows)[:300])
    text = saved_groups.rule_text(rules, {ctx["T"]: t_name})
    logs = _logs(sid, "group_created")
    check(len(logs) == 1 and logs[0]["details"] == f"{PREFIX}plus-ending: {text}" and "ends within 7 days" in text,
          "groups: create is logged with the name and the rule text", str([x["details"] for x in logs]))
    # Live count: a new matching person.
    new = _person(c, made, f"{PREFIX}g-new")
    P["new"] = new
    M["new"] = {"plan": "plus", "ends": 4, "old": False, "active": None, "lang": "en", "cur": "usd",
                "tags": {ctx["T"]}, "family": False, "hit": set(), "entries": 0, "susp": False, "held": False}
    db.sql("UPDATE users SET language = 'en', default_currency = 'usd' WHERE id = %s", new["id"])
    _g_tag_on(new["id"], ctx["T"])
    now = datetime.now(UTC)
    _period(new["id"], "plus", "admin", now - timedelta(days=5), now + timedelta(days=4))
    item2 = _g_item(c, sh, gid) or {}
    check(item2.get("count") == len(want) + 1, "groups: counts are live (one more matching person -> one more)",
          f"{item.get('count')} -> {item2.get('count')}")
    r = c.post(GROUPS_URL, headers=adm_h, json={"name": "WFL-PLUS-ENDING", "rules": rules})
    check(r.status_code == 409 and _code(r) == "group_exists", "groups: a name taken ignoring case -> 409 group_exists",
          f"{r.status_code} {r.text[:200]}")
    # An admin may create; a rename onto a taken name is refused.
    r = c.post(GROUPS_URL, headers=adm_h, json={"name": PREFIX + "other", "rules": [trule]})
    other = r.json().get("id") if r.status_code == 201 else None
    check(r.status_code == 201, "groups: an admin creates a group", f"{r.status_code} {r.text[:200]}")
    r = c.put(f"{GROUPS_URL}/{other}", headers=adm_h, json={"name": "wfl-PLUS-ending", "rules": [trule]})
    check(r.status_code == 409 and _code(r) == "group_exists", "groups: renaming onto a taken name -> 409 group_exists",
          f"{r.status_code} {r.text[:200]}")
    # Update.
    rules14 = [trule, _rule("plan", "is", "plus"), _rule("plan_ends", "within_days", 14)]
    r = c.put(f"{GROUPS_URL}/{gid}", headers=adm_h, json={"name": f"  {PREFIX}plus-ending  ", "rules": rules14})
    up = r.json() if r.status_code == 200 else {}
    want14 = _g_expect(ctx, lambda m: m["plan"] == "plus" and m["ends"] is not None and m["ends"] <= 14)
    check(r.status_code == 200 and up.get("name") == PREFIX + "plus-ending" and up.get("rules") == rules14
          and up.get("count") == len(want14) and set(up) == ITEM_KEYS,
          "groups: update -> 200 with the new rules and count (the name stripped)", f"{r.status_code} {r.text[:300]}")
    row = db.sql("SELECT updated_by_email FROM saved_groups WHERE id = %s", gid)
    adm_email = db.sql("SELECT email FROM admins WHERE id = %s", aid)[0]["email"]
    check(row and row[0]["updated_by_email"] == adm_email, "groups: update records who changed it", str(row))
    logs = _logs(aid, "group_updated")
    check(len(logs) == 1 and logs[0]["details"].startswith(f"{PREFIX}plus-ending: ")
          and "ends within 14 days" in logs[0]["details"] and t_name in logs[0]["details"],
          "groups: update is logged with the name and the new rule text", str([x["details"] for x in logs]))
    r = c.put(f"{GROUPS_URL}/no-such-group", headers=adm_h, json={"name": PREFIX + "x", "rules": [trule]})
    check(r.status_code == 404 and _code(r) == "group_not_found", "groups: update of an unknown group -> 404",
          f"{r.status_code} {r.text[:200]}")
    # GET /{id}/count is who a broadcast would reach: the new person is suspended now, so they leave `count` (and the
    # list's own count, which matches the Users list, keeps them); with_push counts only people with a device (plus3).
    db.sql("UPDATE users SET suspended_at = %s, suspended_reason = 'wfl' WHERE id = %s", datetime.now(UTC), new["id"])
    M["new"]["susp"] = True
    reach = {k for k in want14 if not M[k]["susp"]}
    push = {k for k in reach if k in ("free_new", "susp", "plus3")}
    check("new" in want14 and "new" not in reach, "groups: (the update's group holds the suspended new person)")
    for who, h in (("super admin", sh), ("moderator", mod_h)):
        r = c.get(f"{GROUPS_URL}/{gid}/count", headers=h)
        check(r.status_code == 200 and r.json() == {"count": len(reach), "with_push": len(push)},
              f"groups: GET /{{id}}/count as {who} -> count leaves the suspended person out, with_push only people "
              f"with a device", f"{r.status_code} {r.text[:200]} want {len(reach)} / {len(push)}")
    item3 = _g_item(c, mod_h, gid) or {}
    check(item3.get("count") == len(want14), "groups: the list's count still holds the suspended person (as the Users "
          "list does)", f"{item3.get('count')} want {len(want14)}")
    # (Small-leftovers MU-4) The list counts every group in one pass; each must equal the single-group count that
    # POST /preview gives for the same rules (the per-group path the list used before).
    listed = c.get(GROUPS_URL, headers=mod_h).json().get("items", [])
    diffs = []
    for g in listed:
        pv = c.post(f"{GROUPS_URL}/preview", headers=sh, json={"rules": g["rules"]})
        if pv.status_code != 200 or pv.json().get("count") != g["count"]:
            diffs.append((g["name"], g["count"], pv.status_code, pv.text[:60]))
    check(listed and not diffs, "groups: the list's one-pass counts equal each group's own preview count",
          str(diffs[:3]))
    # The 51st group.
    total = db.sql("SELECT count(*) AS n FROM saved_groups")[0]["n"]
    ours = db.sql("SELECT count(*) AS n FROM saved_groups WHERE lower(name) LIKE %s", PREFIX + "%")[0]["n"]
    if total - ours >= 50:
        print(f"[INFO] groups: the stub already has {total - ours} saved groups not of this suite; 51st check skipped",
              flush=True)
    else:
        for i in range(max(0, 50 - total)):
            db.sql("INSERT INTO saved_groups (id, name, rules, created_by_email) VALUES (%s, %s, %s::jsonb, %s)",
                   str(uuid.uuid4()), f"{PREFIX}seed-{i:02d}", json.dumps([trule]), PREFIX + "seed@example.com")
        r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "fifty-one", "rules": [trule]})
        check(r.status_code == 409 and _code(r) == "too_many_groups", "groups: the 51st group -> 409 too_many_groups",
              f"{r.status_code} {r.text[:200]}")
        r = c.get(GROUPS_URL, headers=mod_h)
        check(r.status_code == 200 and len(r.json().get("items", [])) == max(50, total), "groups: GET lists every group",
              f"{r.status_code} {len(r.json().get('items', [])) if r.status_code == 200 else r.text[:200]}")
        db.sql("DELETE FROM saved_groups WHERE name LIKE %s", PREFIX + "seed-%")
    # Delete.
    r = c.delete(f"{GROUPS_URL}/{gid}", headers=adm_h)
    check(r.status_code == 200 and not db.sql("SELECT id FROM saved_groups WHERE id = %s", gid),
          "groups: delete -> 200 and the row is gone", f"{r.status_code} {r.text[:200]}")
    logs = _logs(aid, "group_deleted")
    check(len(logs) == 1 and logs[0]["details"].startswith(f"{PREFIX}plus-ending: ")
          and "ends within 14 days" in logs[0]["details"],
          "groups: delete is logged with the name and the rule text", str([x["details"] for x in logs]))
    for label, resp in (("GET /{id}/count", c.get(f"{GROUPS_URL}/{gid}/count", headers=sh)),
                        ("DELETE again", c.delete(f"{GROUPS_URL}/{gid}", headers=sh)),
                        ("PUT", c.put(f"{GROUPS_URL}/{gid}", headers=sh, json={"name": PREFIX + "x", "rules": [trule]}))):
        check(resp.status_code == 404 and _code(resp) == "group_not_found", f"groups: a deleted group -> 404 on {label}",
              f"{resp.status_code} {resp.text[:200]}")
    if other:
        c.delete(f"{GROUPS_URL}/{other}", headers=sh)


def _csv_emails(text):
    import csv
    import io
    return {row["Email"] for row in csv.DictReader(io.StringIO(text))}


def _groups_users(c, sh, mod_h, sid, ctx):
    P, trule = ctx["P"], ctx["trule"]
    r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "g-users", "rules": [trule, _rule("plan", "is", "free")]})
    gid = r.json().get("id") if r.status_code == 201 else None
    check(gid is not None, "groups: the Users-list group is made", f"{r.status_code} {r.text[:200]}")
    want = _g_expect(ctx, lambda m: m["plan"] == "free")
    check("susp" in want, "groups: (the free group holds the suspended person)")
    r = c.get("/api/admin/users", headers=mod_h, params={"group": gid, "search": PREFIX + "g-", "limit": 100})
    rows = r.json() if r.status_code == 200 else []
    got = _g_keys(ctx, [x["id"] for x in rows])
    check(r.status_code == 200 and got == want, "groups: GET /users?group= as moderator lists exactly the matching "
          "people (the suspended one too, never the held one)", f"{r.status_code} got {sorted(got)} want {sorted(want)}")
    check(rows and all(MASK in (x.get("email") or "") for x in rows), "groups: ... with masked emails",
          str([x.get("email") for x in rows][:3]))
    r = c.get("/api/admin/users/count", headers=sh, params={"group": gid})
    check(r.status_code == 200 and r.json().get("count") == len(want), "groups: /users/count?group= agrees",
          f"{r.status_code} {r.text[:200]} want {len(want)}")
    r = c.get("/api/admin/users/export.csv", headers=sh, params={"group": gid})
    emails = _csv_emails(r.content.decode("utf-8-sig")) if r.status_code == 200 else set()
    check(r.status_code == 200 and emails == {P[k]["email"] for k in want},
          "groups: /users/export.csv?group= holds exactly the matching people", f"{r.status_code} {len(emails)}")
    logs = _logs(sid, "users_exported")
    check(logs and f"group={PREFIX}g-users" in logs[-1]["details"], "groups: the export log names the group",
          str([x["details"] for x in logs]))
    r = c.get(f"{GROUPS_URL}/{gid}/count", headers=sh)
    reach = {k for k in want if not ctx["M"][k]["susp"]}
    check(r.status_code == 200 and r.json() == {"count": len(reach), "with_push": 1} and len(reach) == len(want) - 1,
          "groups: GET /{id}/count leaves out the suspended person (count one under the Users list's) and with_push "
          "leaves out a suspended person with a device", f"{r.status_code} {r.text[:200]} want {len(reach)} / 1")
    item = _g_item(c, sh, gid) or {}
    check(item.get("count") == len(want), "groups: the list's count equals the Users list's /users/count",
          f"{item.get('count')} want {len(want)}")
    # Combined with the plan filter (the list's own Plus filter counts trials as Plus).
    r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "g-all", "rules": [trule]})
    gall = r.json().get("id") if r.status_code == 201 else None
    want_plus = _g_expect(ctx, lambda m: m["plan"] in ("plus", "trial"))
    r = c.get("/api/admin/users", headers=sh, params={"group": gall, "subscription_type": "plus", "limit": 100})
    got = _g_keys(ctx, [x["id"] for x in r.json()]) if r.status_code == 200 else set()
    r2 = c.get("/api/admin/users/count", headers=sh, params={"group": gall, "subscription_type": "plus"})
    r3 = c.get("/api/admin/users/count", headers=sh, params={"group": gall})
    check(r.status_code == 200 and got == want_plus and r2.json().get("count") == len(want_plus)
          and r3.json().get("count") == len(_g_expect(ctx, lambda m: True)),
          "groups: group combined with subscription_type narrows (list and count)",
          f"got {sorted(got)} want {sorted(want_plus)} {r2.text[:100]} {r3.text[:100]}")
    # A deleted group: 404 on all three.
    c.delete(f"{GROUPS_URL}/{gid}", headers=sh)
    for label, url, h in (("/users", "/api/admin/users", mod_h), ("/users/count", "/api/admin/users/count", sh),
                          ("/users/export.csv", "/api/admin/users/export.csv", sh)):
        r = c.get(url, headers=h, params={"group": gid})
        check(r.status_code == 404 and _code(r) == "group_not_found",
              f"groups: {label}?group=<deleted> -> 404 group_not_found", f"{r.status_code} {r.text[:200]}")
    if gall:
        c.delete(f"{GROUPS_URL}/{gall}", headers=sh)


def _groups_roles(c, sh, adm_h, mod_h, ctx):
    P, trule = ctx["P"], ctx["trule"]
    r = c.post(GROUPS_URL, headers=sh, json={"name": PREFIX + "g-roles", "rules": [trule]})
    gid = r.json().get("id") if r.status_code == 201 else "missing"
    body = {"name": PREFIX + "g-roles2", "rules": [trule]}
    calls = {
        "GET": lambda h: c.get(GROUPS_URL, headers=h),
        "POST": lambda h: c.post(GROUPS_URL, headers=h, json=body),
        "PUT": lambda h: c.put(f"{GROUPS_URL}/{gid}", headers=h, json=body),
        "preview": lambda h: _preview(c, h, [trule]),
        "count": lambda h: c.get(f"{GROUPS_URL}/{gid}/count", headers=h),
        "DELETE": lambda h: c.delete(f"{GROUPS_URL}/{gid}", headers=h),
    }
    for name, call in calls.items():
        want = 200 if name in ("GET", "count") else 403
        r = call(mod_h)
        check(r.status_code == want, f"groups: {name} as moderator -> {want}", f"{r.status_code} {r.text[:150]}")
        r = call({})
        check(r.status_code == 401, f"groups: {name} unauthenticated -> 401", f"{r.status_code}")
    r = _preview(c, adm_h, [trule, _rule("plan", "is", "plus")])
    sample = r.json().get("sample", []) if r.status_code == 200 else []
    by_id = {s["id"]: s for s in sample}
    plus3 = by_id.get(P["plus3"]["id"], {})
    check(r.status_code == 200 and plus3.get("email") == P["plus3"]["email"] and plus3.get("name")
          and all(set(s) == {"id", "name", "email"} for s in sample),
          "groups: preview as admin -> sample of {id, name, email} with full emails (through email_for)",
          f"{r.status_code} {str(sample)[:200]}")
    r = c.get(GROUPS_URL, headers=mod_h)
    item = next((x for x in r.json().get("items", []) if x.get("id") == gid), {}) if r.status_code == 200 else {}
    check(set(item) == ITEM_KEYS and "@" not in json.dumps(item), "groups: a moderator's list has no emails",
          str(item)[:200])
    c.delete(f"{GROUPS_URL}/{gid}", headers=sh)


def section_groups():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins, families = [], [], []
    try:
        db.sql("DELETE FROM saved_groups WHERE lower(name) LIKE %s", PREFIX + "%")  # a failed run's leftovers
        sh, sid, _ = _admin(c, made_admins, "super_admin")
        adm_h, aid, _ = _admin(c, made_admins, "admin")
        mod_h, mid, _ = _admin(c, made_admins, "moderator")
        ctx = _groups_people(c, made_users, sh, families)
        for step in (lambda: _groups_fields(c, sh, ctx),
                     lambda: _groups_boundary(c, made_users, sh),
                     lambda: _groups_validation(c, sh, ctx),
                     lambda: _groups_crud(c, made_users, sh, adm_h, mod_h, sid, aid, ctx),
                     lambda: _groups_users(c, sh, mod_h, sid, ctx),
                     lambda: _groups_roles(c, sh, adm_h, mod_h, ctx)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "groups: a step runs", repr(e)[:300])
    finally:
        # First, on its own: seeded wfl- groups left behind would hold later sections at the 50-group cap.
        db.sql("DELETE FROM saved_groups WHERE lower(name) LIKE %s", PREFIX + "%")
        _cleanup(made_users, made_admins)
        if families:
            db.sql("DELETE FROM families WHERE id = ANY(%s)", families)


# ----------------------------------------------------------------------------------------------------------- broadcast
BC_URL = "/api/admin/broadcasts"
BC_SEND_NOW = "/api/admin/broadcast-notification"
NO_USERS = "No users found matching the criteria"


def _bc_title(label):
    return f"{PREFIX}bc-{label}-{uuid.uuid4().hex[:8]}"


def _bc_row(bid):
    rows = db.sql("SELECT * FROM broadcasts WHERE id = %s", bid) if bid else []
    return rows[0] if rows else {}


def _bc_rows_titled(title):
    return db.sql("SELECT * FROM broadcasts WHERE title = %s", title)


def _bc_reached(title):
    """{user id: how many notices with this title}: everyone who got it, the suite's people or anyone else."""
    out = {}
    for r in db.sql("SELECT user_id FROM notifications WHERE title = %s", title):
        out[r["user_id"]] = out.get(r["user_id"], 0) + 1
    return out


def _bc_wait(bid, statuses, seconds):
    """Poll the row until its status is one of `statuses` or `seconds` pass; the row."""
    import time
    end = time.monotonic() + seconds
    row = _bc_row(bid)
    while row.get("status") not in statuses and time.monotonic() < end:
        time.sleep(1)
        row = _bc_row(bid)
    return row


def _bc_group_rules(gid):
    return db.sql("SELECT rules FROM saved_groups WHERE id = %s", gid)[0]["rules"]


def _bc_insert(title, aid, a_email, ctx, send_at):
    """A scheduled group broadcast by SQL (no timer is started for it) -> its id."""
    bid = str(uuid.uuid4())
    db.sql("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_id, "
           "created_by_email, group_id, group_name, group_rules) VALUES (%s, %s, 'wfl by sql', 'system_broadcast', "
           "'group', 'scheduled', %s, %s, %s, %s, %s, %s::jsonb)", bid, title, send_at, aid, a_email, ctx["gid"],
           PREFIX + "bc", json.dumps(_bc_group_rules(ctx["gid"])))
    return bid


def _bc_setup(c, made, sh):
    """Ruling 25: B1-B3 carry a fresh wfl- tag; the group wfl-bc is "tag has" it (B3 suspended, so a broadcast reaches
    B1 and B2); wfl-bc-empty adds "plan is Pro" (nobody: they are Free)."""
    tag = _tag(c, sh, f"{PREFIX}bc-{uuid.uuid4().hex[:8]}")
    B = [_person(c, made, f"bc{i}") for i in (1, 2, 3)]
    for b in B:
        _g_tag_on(b["id"], tag)
    db.sql("UPDATE users SET suspended_at = now(), suspended_reason = 'wfl' WHERE id = %s", B[2]["id"])
    ids = {}
    for name, rules in ((PREFIX + "bc", [_rule("tag", "has", tag)]),
                        (PREFIX + "bc-empty", [_rule("tag", "has", tag), _rule("plan", "is", "pro")])):
        r = c.post(GROUPS_URL, headers=sh, json={"name": name, "rules": rules})
        if r.status_code != 201:
            raise RuntimeError(f"_bc_setup: POST {GROUPS_URL} {r.status_code} {r.text[:200]}")
        ids[name] = r.json()["id"]
    return {"B": B, "tag": tag, "gid": ids[PREFIX + "bc"], "empty": ids[PREFIX + "bc-empty"]}


def _bc_schedule(c, sh, adm_h, aid, ctx):
    gid = ctx["gid"]
    g_rules = _bc_group_rules(gid)
    db.sql("UPDATE saved_groups SET last_used_at = NULL WHERE id = %s", gid)
    title = _bc_title("sched")
    send_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    bid = None
    try:
        r = c.post(BC_URL, headers=adm_h, json={"title": title, "message": "wfl scheduled", "target_users": "pro",
                                                "group_id": gid, "send_at": send_at})
        row = r.json() if r.status_code == 201 else {}
        bid = row.get("id")
        check(r.status_code == 201 and row.get("status") == "scheduled" and row.get("target") == "group"
              and row.get("group_id") == gid and row.get("group_name") == PREFIX + "bc"
              and row.get("group_rules") == g_rules,
              "broadcast: scheduling with group_id (target_users ignored) copies the group: target group, its id, name "
              "and rules", f"{r.status_code} {r.text[:300]}")
        used = db.sql("SELECT last_used_at FROM saved_groups WHERE id = %s", gid)[0]["last_used_at"]
        check(used is not None, "broadcast: scheduling with a group sets the group's last_used_at")
        logs = [x["details"] for x in _logs(aid, "broadcast_scheduled") if title in x["details"]]
        check(len(logs) == 1 and logs[0].startswith(f"Scheduled '{title}' to group {PREFIX}bc for "),
              "broadcast: the schedule is logged once, naming the group", str(logs))
        other = [_rule("tag", "has", ctx["tag"]), _rule("plan", "is", "pro")]
        r = c.put(f"{GROUPS_URL}/{gid}", headers=adm_h, json={"name": PREFIX + "bc", "rules": other})
        after = _bc_row(bid)
        check(r.status_code == 200 and after.get("group_rules") == g_rules and after.get("group_name") == PREFIX + "bc"
              and after.get("status") == "scheduled",
              "broadcast: editing the group to match nobody leaves the scheduled row's copied rules as they were",
              f"{r.status_code} {after.get('group_rules')}")
        item = _g_item(c, adm_h, gid) or {}
        check(item.get("scheduled_broadcasts") == 1, "broadcast: the group shows 1 scheduled broadcast", str(item)[:200])
        r = c.get(BC_URL, headers=adm_h)
        listed = next((x for x in r.json().get("scheduled", []) if x.get("id") == bid), {}) if r.status_code == 200 \
            else {}
        check(listed.get("group_name") == PREFIX + "bc" and listed.get("group_rules") == g_rules
              and listed.get("target") == "group", "broadcast: the list's scheduled row carries group_name and "
              "group_rules", str(listed)[:300])
    finally:
        c.put(f"{GROUPS_URL}/{gid}", headers=sh, json={"name": PREFIX + "bc", "rules": g_rules})
        if bid:
            c.post(f"{BC_URL}/{bid}/cancel", headers=adm_h)
    check(_bc_row(bid).get("status") == "cancelled", "broadcast: the scheduled group broadcast is cancelled")
    title = _bc_title("sched-gone")
    r = c.post(BC_URL, headers=adm_h, json={"title": title, "message": "x", "group_id": "wfl-no-such-group",
                                            "send_at": send_at})
    check(r.status_code == 404 and _code(r) == "group_not_found" and not _bc_rows_titled(title),
          "broadcast: scheduling with an unknown group -> 404 group_not_found, no row", f"{r.status_code} {r.text[:200]}")
    # Ruling 23: the synchronous send refuses a group (it must never become "all").
    title = _bc_title("sync")
    r = c.post(BC_SEND_NOW, headers=adm_h, json={"title": title, "message": "x", "group_id": gid})
    check(r.status_code == 422 and not _bc_rows_titled(title) and not _bc_reached(title),
          "broadcast: POST /broadcast-notification with group_id -> 422, nothing stored or sent",
          f"{r.status_code} {r.text[:200]}")


def _bc_held(c, adm_h, aid, ctx):
    import time
    B1, B2, _B3 = ctx["B"]
    gid = ctx["gid"]
    db.sql("UPDATE saved_groups SET last_used_at = NULL WHERE id = %s", gid)
    title = _bc_title("held")
    t0 = datetime.now(UTC)
    r = c.post(BC_URL + "/send", headers=adm_h, json={"title": title, "message": "wfl held", "group_id": gid})
    body = r.json() if r.status_code == 202 else {}
    bid = body.get("id")
    until, send_at = _parse(body.get("undo_until")), _parse(body.get("send_at"))
    check(r.status_code == 202 and body.get("status") == "scheduled" and body.get("target") == "group"
          and body.get("group_name") == PREFIX + "bc" and body.get("audience") == 2 and until is not None
          and until == send_at and abs((until - (t0 + timedelta(seconds=10))).total_seconds()) < 3,
          "broadcast: a held send -> 202, scheduled, undo_until = send_at = now + 10 s, audience 2 (the suspended B3 "
          "is out)", f"{r.status_code} {r.text[:400]}")
    check(not _bc_reached(title), "broadcast: nothing is stored during the hold")
    check(db.sql("SELECT last_used_at FROM saved_groups WHERE id = %s", gid)[0]["last_used_at"] is not None,
          "broadcast: a held send sets the group's last_used_at")
    logs = [x["details"] for x in _logs(aid, "broadcast_scheduled") if title in x["details"]]
    check(logs == [f"Send now (held 10 s) '{title}' to group {PREFIX}bc"],
          "broadcast: a held send logs broadcast_scheduled 'Send now (held 10 s) ...' once", str(logs))
    # A second one undone at once.
    title2 = _bc_title("undo")
    r = c.post(BC_URL + "/send", headers=adm_h, json={"title": title2, "message": "wfl undone", "group_id": gid})
    t2 = datetime.now(UTC)
    bid2 = r.json().get("id") if r.status_code == 202 else None
    r = c.post(f"{BC_URL}/{bid2}/cancel", headers=adm_h)
    check(r.status_code == 200 and r.json().get("status") == "cancelled",
          "broadcast: Undo (cancel) right after a held send -> cancelled", f"{r.status_code} {r.text[:200]}")
    row = _bc_wait(bid, {"sent", "failed", "missed"}, 75)
    if row.get("started_at") and row.get("send_at"):
        lag = (row["started_at"] - row["send_at"]).total_seconds()
        print(f"[INFO] broadcast: the held send was claimed {lag:.1f} s after send_at "
              f"({'the timer' if lag < 5 else 'probably the minute job'})")
    if row.get("started_at") and row.get("send_at"):
        check(0 <= (row["started_at"] - row["send_at"]).total_seconds() < 5,
              "broadcast: the held send is claimed by the timer (within 5 s of send_at), not left to the minute job",
              str((row["started_at"] - row["send_at"]).total_seconds()))
    check(row.get("status") == "sent" and row.get("total_users") == 2 and row.get("notifications_sent") == 2,
          "broadcast: the held send goes out after 10 s (sent, 2 people)", str({k: row.get(k) for k in (
              "status", "total_users", "notifications_sent", "send_at", "started_at", "error")}))
    reached = _bc_reached(title)
    check(reached == {B1["id"]: 1, B2["id"]: 1},
          "broadcast: B1 and B2 get one notice each; not the suspended B3, nobody else", str(reached))
    sent_logs = [x for x in _logs(aid, "broadcast_notification") if title in (x["details"] or "")]
    check(len(sent_logs) == 1, "broadcast: one broadcast_notification log for it", str(sent_logs))
    wait = 15 - (datetime.now(UTC) - t2).total_seconds()
    if wait > 0:
        time.sleep(wait)
    check(_bc_row(bid2).get("status") == "cancelled" and not _bc_reached(title2),
          "broadcast: the undone send is still cancelled 15 s later and stored no notice", str(_bc_row(bid2))[:200])
    # Refusals: an empty group, an unknown group, a blank title.
    for label, payload, want in (
            ("an empty group", {"message": "x", "group_id": ctx["empty"]}, 400),
            ("an unknown group", {"message": "x", "group_id": "wfl-no-such-group"}, 404),
            ("a blank title", {"message": "x", "group_id": gid, "title": "   "}, 422)):
        t = _bc_title("refused")
        r = c.post(BC_URL + "/send", headers=adm_h, json={"title": t, **payload})
        ok = r.status_code == want and not _bc_rows_titled(t)
        if want == 400:
            ok = ok and r.json().get("detail") == NO_USERS
        if want == 404:
            ok = ok and _code(r) == "group_not_found"
        check(ok, f"broadcast: a held send to {label} -> {want}, no row", f"{r.status_code} {r.text[:200]}")


def _bc_restart(c, aid, a_email, ctx):
    """The restart path: a due held row with no timer is sent by the minute job's run_due_broadcasts, once. The stub's
    own minute job may claim it first; both claim conditionally, so either finishing it passes."""
    B1, B2, _B3 = ctx["B"]
    title = _bc_title("restart")
    bid = _bc_insert(title, aid, a_email, ctx, datetime.now(UTC) - timedelta(seconds=5))

    async def run():
        import broadcast_service as bs
        return await bs.run_due_broadcasts(now=datetime.now(UTC))
    res = _backend_async(run)
    row = _bc_wait(bid, {"sent", "failed", "missed"}, 75)
    print(f"[INFO] broadcast: restart row sent by {'this run' if res.get('sent') else 'the stub job'}: {res}")
    check(row.get("status") == "sent" and row.get("total_users") == 2 and _bc_reached(title) == {B1["id"]: 1, B2["id"]: 1},
          "broadcast: run_due_broadcasts sends a due group row with no timer to B1 and B2 only",
          f"{res} {row.get('status')} {row.get('error')} {_bc_reached(title)}")
    logs = [x["details"] for x in _logs(aid, "broadcast_notification") if title in (x["details"] or "")]
    check(len(logs) == 1 and logs[0].startswith(f"Sent scheduled '{title}' to group {PREFIX}bc "),
          "broadcast: the job's send is logged once, naming the group", str(logs))
    _backend_async(run)
    check(_bc_reached(title) == {B1["id"]: 1, B2["id"]: 1} and _bc_row(bid).get("status") == "sent",
          "broadcast: a second run sends nothing more")


def _bc_claim(c, adm_h, aid, a_email, ctx):
    """claim_one in-process on rows a day ahead (neither the stub's timer nor its job touches them)."""
    far = datetime.now(UTC) + timedelta(days=1)
    title = _bc_title("claim")
    bid = _bc_insert(title, aid, a_email, ctx, far)

    async def claims():
        from sql import broadcasts as bsql
        early = await bsql.claim_one(bid, far - timedelta(minutes=1))
        first = await bsql.claim_one(bid, far + timedelta(seconds=1))
        second = await bsql.claim_one(bid, far + timedelta(seconds=1))
        return early, first, second
    early, first, second = _backend_async(claims)
    check(early is None and _bc_row(bid).get("status") is not None,
          "broadcast: claim_one before send_at -> None", str(early))
    check(first is not None and first.get("id") == bid and first.get("status") == "sending" and second is None
          and _bc_row(bid).get("status") == "sending",
          "broadcast: claim_one twice on a due row -> the row (sending), then None", f"{first} {second}")
    r = c.post(f"{BC_URL}/{bid}/cancel", headers=adm_h)
    check(r.status_code == 409 and _bc_row(bid).get("status") == "sending",
          "broadcast: Undo after the claim -> 409, the row stays sending", f"{r.status_code} {r.text[:200]}")

    async def send_claimed():
        import broadcast_service as bs
        return await bs.send_one(bid)
    out = _backend_async(send_claimed)
    check(out is None and not _bc_reached(title), "broadcast: send_one on a claimed row sends nothing (None)", str(out))
    db.sql("DELETE FROM broadcasts WHERE id = %s", bid)
    # Undo before the claim wins: the claim then misses.
    title = _bc_title("undo-first")
    bid = _bc_insert(title, aid, a_email, ctx, far)
    r = c.post(f"{BC_URL}/{bid}/cancel", headers=adm_h)

    async def claim_after():
        from sql import broadcasts as bsql
        return await bsql.claim_one(bid, far + timedelta(seconds=1))
    out = _backend_async(claim_after)
    check(r.status_code == 200 and out is None and _bc_row(bid).get("status") == "cancelled",
          "broadcast: Undo before the claim -> cancelled, and claim_one then misses", f"{r.status_code} {out}")


def _bc_timer():
    """hold_timer calls send_one with the id once HOLD has passed (not before) and lets go of the task when done."""
    async def go():
        import broadcast_service as bs
        calls = []

        async def fake(bid):
            calls.append(bid)
            return "sent"
        real_send, real_hold = bs.send_one, bs.HOLD
        bs.send_one, bs.HOLD = fake, timedelta(seconds=0.3)
        try:
            bs.hold_timer("wfl-timer")
            await asyncio.sleep(0.1)
            early = list(calls)
            await asyncio.sleep(0.5)   # past HOLD (0.3 s) but before HOLD + 0.5 s: the timer waits a little longer
            early += list(calls)
            await asyncio.sleep(0.6)
            return early, list(calls), len(bs._HELD_SENDS)
        finally:
            bs.send_one, bs.HOLD = real_send, real_hold
    early, calls, kept = _backend_async(go)
    check(early == [] and calls == ["wfl-timer"] and kept == 0,
          "broadcast: hold_timer runs send_one(id) half a second after HOLD, never before, and drops the finished task",
          f"{early} {calls} {kept}")


def _bc_test(c, made_admins, ctx):
    B1, B2, _B3 = ctx["B"]
    th, tid, t_email = _admin(c, made_admins, "admin", email=B1["email"].upper())
    title = _bc_title("test")
    r = c.post(BC_URL + "/test", headers=th, json={"title": title, "message": "wfl test"})
    check(r.status_code == 200 and r.json() == {"devices": 0},
          "broadcast: a test send by the admin whose email is B1's (other case) -> 200 {devices: 0}",
          f"{r.status_code} {r.text[:200]}")
    n = db.sql("SELECT type, title, message FROM notifications WHERE user_id = %s AND title = %s", B1["id"], title)
    check(_bc_reached(title) == {B1["id"]: 1} and n and n[0]["title"] == title and n[0]["message"] == "wfl test"
          and n[0]["type"] == "system_broadcast",
          "broadcast: only B1 gets the test, with the exact title (no 'Test' prefix)", f"{_bc_reached(title)} {n}")
    check(not _bc_rows_titled(title), "broadcast: a test send is not a broadcast row")
    logs = _logs(tid, "broadcast_test_sent")
    check(len(logs) == 1 and logs[0]["details"] == title and logs[0]["target_user_id"] == B1["id"]
          and not _logs(tid, "user_message_sent"),
          "broadcast: one broadcast_test_sent log with the title (no user_message_sent)", str(logs)[:300])
    # An admin with no app account.
    nh, _nid, n_email = _admin(c, made_admins, "admin")
    t = _bc_title("test-none")
    r = c.post(BC_URL + "/test", headers=nh, json={"title": t, "message": "x"})
    want = {"code": "no_app_account", "message": f"No app account uses your email ({n_email}). Sign up in the app "
                                                 "with it to get test messages."}
    check(r.status_code == 409 and r.json().get("detail") == want and not _bc_reached(t),
          "broadcast: a test by an admin with no app account -> 409 no_app_account naming their email",
          f"{r.status_code} {r.text[:300]}")
    # B1 suspended; then held.
    t = _bc_title("test-susp")
    db.sql("UPDATE users SET suspended_at = now(), suspended_reason = 'wfl' WHERE id = %s", B1["id"])
    try:
        r = c.post(BC_URL + "/test", headers=th, json={"title": t, "message": "x"})
        check(r.status_code == 409 and _code(r) == "user_suspended" and not _bc_reached(t),
              "broadcast: a test when the admin's account is suspended -> 409 user_suspended, nothing stored",
              f"{r.status_code} {r.text[:200]}")
    finally:
        db.sql("UPDATE users SET suspended_at = NULL, suspended_reason = NULL WHERE id = %s", B1["id"])
    t = _bc_title("test-held")
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", B1["id"])
    try:
        r = c.post(BC_URL + "/test", headers=th, json={"title": t, "message": "x"})
        check(r.status_code == 409 and _code(r) == "no_app_account" and f"({t_email})" in r.json()["detail"]["message"]
              and not _bc_reached(t), "broadcast: a test when the admin's account is held -> 409 no_app_account",
              f"{r.status_code} {r.text[:200]}")
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", B1["id"])
    # 20 an hour, counted from the Activity log: 1 real + 18 by SQL = 19 -> one more goes; at 20 -> 429. Rows over an
    # hour old don't count.
    now = datetime.now(UTC)
    for i in range(18):
        db.sql("INSERT INTO admin_action_logs (id, admin_id, admin_email, action, details, timestamp) "
               "VALUES (%s, %s, %s, 'broadcast_test_sent', 'wfl', %s)", str(uuid.uuid4()), tid, t_email,
               now - timedelta(minutes=50))
    for i in range(5):
        db.sql("INSERT INTO admin_action_logs (id, admin_id, admin_email, action, details, timestamp) "
               "VALUES (%s, %s, %s, 'broadcast_test_sent', 'wfl', %s)", str(uuid.uuid4()), tid, t_email,
               now - timedelta(minutes=65))
    t = _bc_title("test-19")
    r = c.post(BC_URL + "/test", headers=th, json={"title": t, "message": "x"})
    check(r.status_code == 200 and _bc_reached(t) == {B1["id"]: 1},
          "broadcast: the 20th test in an hour still goes (19 before it; older ones don't count)",
          f"{r.status_code} {r.text[:200]}")
    t = _bc_title("test-21")
    r = c.post(BC_URL + "/test", headers=th, json={"title": t, "message": "x"})
    check(r.status_code == 429 and r.json().get("detail") == {
        "code": "too_many_tests", "message": "You can send 20 tests an hour. Try again later."} and not _bc_reached(t),
          "broadcast: the 21st test in an hour -> 429 too_many_tests, nothing stored", f"{r.status_code} {r.text[:200]}")
    for label, payload in (("a blank title", {"title": " ", "message": "x"}),
                           ("no message", {"title": _bc_title("v")}),
                           ("a bad type", {"title": _bc_title("v"), "message": "x", "notification_type": "nope"})):
        r = c.post(BC_URL + "/test", headers=th, json=payload)
        check(r.status_code == 422, f"broadcast: a test with {label} -> 422", f"{r.status_code} {r.text[:200]}")


def _bc_masking(c, sh, mod_h, s_email, ctx):
    """GET /broadcasts: a moderator sees created_by_email and cancelled_by_email masked, a super admin in full."""
    t = _bc_title("mask")
    r = c.post(BC_URL, headers=sh, json={"title": t, "message": "wfl mask", "target_users": "all",
                                         "send_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()})
    bid = r.json().get("id") if r.status_code == 201 else None
    check(bid is not None, "broadcast: a broadcast to look at is scheduled", f"{r.status_code} {r.text[:200]}")
    if not bid:
        return

    def row_of(h, key):
        body = c.get(BC_URL, headers=h, params={"limit": 200}).json()
        return next((x for x in body.get(key, []) if x["id"] == bid), {})
    m, s = row_of(mod_h, "scheduled"), row_of(sh, "scheduled")
    check("\u2022" in (m.get("created_by_email") or "") and m.get("created_by_email") != s_email
          and s.get("created_by_email") == s_email,
          "broadcast: GET /broadcasts masks created_by_email for a moderator, full for a super admin",
          f"{m.get('created_by_email')} / {s.get('created_by_email')}")
    r = c.post(f"{BC_URL}/{bid}/cancel", headers=sh)
    m, s = row_of(mod_h, "items"), row_of(sh, "items")
    check(r.status_code == 200 and "\u2022" in (m.get("cancelled_by_email") or "")
          and "\u2022" in (m.get("created_by_email") or "") and s.get("cancelled_by_email") == s_email,
          "broadcast: a cancelled one lists cancelled_by_email masked for a moderator, full for a super admin",
          f"{r.status_code} {m.get('cancelled_by_email')} / {s.get('cancelled_by_email')}")


def _bc_roles(c, sh, mod_h, ctx):
    t = _bc_title("roles")
    send = {"title": t, "message": "x", "group_id": ctx["gid"]}
    test = {"title": t, "message": "x"}
    for name, path, payload in (("send", "/send", send), ("test", "/test", test)):
        r = c.post(BC_URL + path, headers=mod_h, json=payload)
        check(r.status_code == 403, f"broadcast: /{name} as moderator -> 403", f"{r.status_code}")
        r = c.post(BC_URL + path, json=payload)
        check(r.status_code == 401, f"broadcast: /{name} unauthenticated -> 401", f"{r.status_code}")
    check(not _bc_rows_titled(t) and not _bc_reached(t), "broadcast: refused role calls store nothing")
    t = _bc_title("roles-super")
    r = c.post(BC_URL + "/send", headers=sh, json={"title": t, "message": "x", "group_id": ctx["empty"]})
    check(r.status_code == 400, "broadcast: /send as super admin passes the guard (an empty group -> 400)",
          f"{r.status_code} {r.text[:200]}")
    r = c.post(BC_URL + "/test", headers=sh, json={"title": t, "message": "x"})
    check(r.status_code == 409 and _code(r) == "no_app_account",
          "broadcast: /test as super admin passes the guard (no app account -> 409)", f"{r.status_code} {r.text[:200]}")


def section_broadcast():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        db.sql("DELETE FROM saved_groups WHERE lower(name) LIKE %s", PREFIX + "%")  # a failed run's leftovers
        sh, _sid, s_email = _admin(c, made_admins, "super_admin")
        adm_h, aid, a_email = _admin(c, made_admins, "admin")
        mod_h, _mid, _ = _admin(c, made_admins, "moderator")
        ctx = _bc_setup(c, made_users, sh)
        for step in (lambda: _bc_schedule(c, sh, adm_h, aid, ctx),
                     lambda: _bc_held(c, adm_h, aid, ctx),
                     lambda: _bc_restart(c, aid, a_email, ctx),
                     lambda: _bc_claim(c, adm_h, aid, a_email, ctx),
                     _bc_timer,
                     lambda: _bc_test(c, made_admins, ctx),
                     lambda: _bc_masking(c, sh, mod_h, s_email, ctx),
                     lambda: _bc_roles(c, sh, mod_h, ctx)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "broadcast: a step runs", repr(e)[:300])
    finally:
        # Nothing of this section may still go out: cancel any wfl- broadcast still waiting, then clean up.
        db.sql("UPDATE broadcasts SET status = 'cancelled', cancelled_at = now() WHERE title LIKE %s "
               "AND status = 'scheduled'", PREFIX + "%")
        db.sql("DELETE FROM saved_groups WHERE lower(name) LIKE %s", PREFIX + "%")
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------- history
AC_URL = "/api/admin/app-control"
ANN_URL = AC_URL + "/announcements"
PLANS_CH_URL = PLANS_URL + "/changes"
AC_CH_URL = AC_URL + "/changes"


def _change(cid):
    rows = db.sql("SELECT * FROM settings_changes WHERE id = %s", cid) if cid else []
    return rows[0] if rows else {}


def _changes_of(admin_id):
    return db.sql("SELECT * FROM settings_changes WHERE admin_id = %s ORDER BY created_at, id", admin_id)


def _put_plans(c, h, mutate, body=None, **extra):
    """PUT /api/admin/plans with `body` (default: what GET shows now) changed by `mutate(body)`, plus `extra` fields."""
    body = json.loads(json.dumps(body)) if body is not None else _plans_body(c.get(PLANS_URL, headers=h).json())
    mutate(body)
    body.update(extra)
    return c.put(PLANS_URL, headers=h, json=body)


def _plan_value(c, h, plan, *path):
    v = c.get(PLANS_URL, headers=h).json()["plans"][plan]
    for p in path:
        v = v[p]
    return v


def _other_quota(lim, avoid=()):
    """A counted monthly limit whose quota differs from `lim`'s and from `avoid`."""
    q = 701
    while (lim.get("mode") == "counted" and lim.get("quota") == q) or q in avoid:
        q += 1
    return {"mode": "counted", "quota": q, "period": "month"}


def _listed(c, url, h, cid, limit=100):
    r = c.get(url, headers=h, params={"limit": limit})
    return next((x for x in (r.json().get("items", []) if r.status_code == 200 else []) if x["id"] == cid), None)


def _undo(c, url, h, cid):
    return c.post(f"{url}/{cid}/undo", headers=h)


def _hist_plans_edit(c, a_h, a_id, a_email, ctx):
    """An edit writes one row (before read from the database), the head moves, an unchanged save writes nothing."""
    logs0 = len(_logs(a_id, "plans_update"))
    body = _plans_body(c.get(PLANS_URL, headers=a_h).json())
    old = body["plans"]["pro"]["limits"]["chat"]
    new = _other_quota(old)
    r = _put_plans(c, a_h, lambda b: b["plans"]["pro"]["limits"].update(chat=new), body=body)
    cid = r.json().get("change_id") if r.status_code == 200 else None
    check(r.status_code == 200 and cid and r.json()["plans"]["pro"]["limits"]["chat"] == new
          and r.json().get("head_change_id") == cid,
          "history: PUT /plans answers the plans, change_id and head_change_id", f"{r.status_code} {r.text[:300]}")
    row = _change(cid)
    check(row.get("area") == "plans" and row.get("kind") == "edit" and row.get("admin_email") == a_email
          and row.get("admin_id") == a_id and row.get("items") == [{"key": "pro.limits.chat", "before": old, "after": new}]
          and row.get("undoes_id") is None and "pro.chat" in (row.get("summary") or ""),
          "history: the edit's row is plans / edit / [pro.limits.chat old -> new] by the admin", str(row)[:400])
    g = c.get(PLANS_URL, headers=a_h).json()
    check(cid and g.get("head_change_id") == cid, "history: GET /plans head_change_id is the new change",
          g.get("head_change_id"))
    check(len(_logs(a_id, "plans_update")) == logs0 + 1, "history: the edit is logged plans_update once")
    ctx.update(edit_id=cid, chat_old=old, chat_new=new, stale_body=body)

    # "before" comes from the database: Plus's cap changed behind the server's back (its cache is stale).
    cap0 = body["plans"]["plus"]["cost_cap_usd"]
    by_sql = round(cap0 + 0.37, 2)
    db.sql("UPDATE plan_settings SET cost_cap_usd = %s WHERE plan = 'plus'", by_sql)
    new_cap = round(by_sql + 0.5, 2)
    body2 = json.loads(json.dumps(body))
    body2["plans"]["pro"]["limits"]["chat"] = new  # the page's own edit is already saved
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=new_cap), body=body2)
    cid2 = r.json().get("change_id") if r.status_code == 200 else None
    row = _change(cid2)
    check(r.status_code == 200 and row.get("items") == [{"key": "plus.cost_cap_usd", "before": by_sql, "after": new_cap}],
          "history: a change's before is read from the database, not the 60-second cache",
          f"{r.status_code} {str(row.get('items'))[:300]}")
    ctx.update(cap_id=cid2, cap=new_cap)

    # the same body again: nothing changes, no row, no log
    n_rows, n_logs = len(_changes_of(a_id)), len(_logs(a_id, "plans_update"))
    body3 = json.loads(json.dumps(body2))
    body3["plans"]["plus"]["cost_cap_usd"] = new_cap
    r = c.put(PLANS_URL, headers=a_h, json=body3)
    check(r.status_code == 200 and "change_id" in r.json() and r.json()["change_id"] is None
          and r.json().get("head_change_id") == cid2,
          "history: an unchanged save answers change_id null (head unchanged)", f"{r.status_code} {r.text[:200]}")
    check(len(_changes_of(a_id)) == n_rows and len(_logs(a_id, "plans_update")) == n_logs,
          "history: an unchanged save writes no change row and no plans_update log")


def _hist_plans_base(c, a_h, a_id, ctx):
    """R17: a stale base_change_id is refused (naming who saved and when); the head or no base passes."""
    a_name = _admin_name(a_id)
    n_rows = len(_changes_of(a_id))
    cap = _plan_value(c, a_h, "plus", "cost_cap_usd")
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=round(cap + 1, 2)),
                   base_change_id=ctx["edit_id"])
    detail = r.json().get("detail") if r.status_code == 409 else {}
    check(r.status_code == 409 and _code(r) == "changed_since" and a_name in detail.get("message", "")
          and detail["message"].startswith("Someone saved Plans since you opened it (")
          and detail["message"].endswith("Reload to see it, then make your change again."),
          "history: PUT /plans with an older base_change_id -> 409 changed_since naming the admin",
          f"{r.status_code} {r.text[:300]}")
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=round(cap + 1, 2)), base_change_id=None)
    check(r.status_code == 409 and _code(r) == "changed_since",
          "history: base_change_id sent as null while a change exists -> 409", f"{r.status_code} {r.text[:200]}")
    check(_plan_value(c, a_h, "plus", "cost_cap_usd") == cap and len(_changes_of(a_id)) == n_rows,
          "history: a refused save changes nothing and writes no row")
    head = c.get(PLANS_URL, headers=a_h).json()["head_change_id"]
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=round(cap + 1, 2)), base_change_id=head)
    check(r.status_code == 200 and r.json().get("change_id") and r.json()["plans"]["plus"]["cost_cap_usd"] == round(cap + 1, 2),
          "history: PUT /plans with the head as base_change_id -> 200", f"{r.status_code} {r.text[:200]}")
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=cap))
    check(r.status_code == 200 and r.json().get("change_id"), "history: PUT /plans without base_change_id -> 200",
          f"{r.status_code} {r.text[:200]}")


def _hist_plans_race(a_h, b_h, a_id, b_id):
    """Two saves at once on different fields: the lock chains them, so the later row's before for the first one's
    field is the first one's after."""
    import threading
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    snap = _plans_body(c.get(PLANS_URL, headers=a_h).json())
    chat = _other_quota(snap["plans"]["free"]["limits"]["chat"], avoid=(701,))
    cap = round(snap["plans"]["plus"]["cost_cap_usd"] + 0.25, 2)
    bodies = []
    for mutate in (lambda b: b["plans"]["free"]["limits"].update(chat=chat),
                   lambda b: b["plans"]["plus"].update(cost_cap_usd=cap)):
        b = json.loads(json.dumps(snap))
        mutate(b)
        bodies.append(b)
    gate, answers = threading.Barrier(2), {}

    def go(i, h):
        with httpx.Client(base_url=BASE, timeout=60) as cc:
            gate.wait()
            answers[i] = cc.put(PLANS_URL, headers=h, json=bodies[i])

    threads = [threading.Thread(target=go, args=(0, a_h)), threading.Thread(target=go, args=(1, b_h))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    ids = [answers[i].json().get("change_id") if i in answers and answers[i].status_code == 200 else None for i in (0, 1)]
    check(all(ids), "history: two saves at once both answer 200 with a change", str([answers.get(i) for i in (0, 1)]))
    rows = sorted([_change(i) for i in ids if i], key=lambda r: r["created_at"])
    if len(rows) == 2:
        first, later = rows
        later_items = {it["key"]: it for it in later["items"]}
        chained = all(it["key"] in later_items and later_items[it["key"]]["before"] == it["after"]
                      for it in first["items"])
        check(chained, "history: the later row's before for the first one's field is the first one's after",
              f"first {first['items']} later {later['items']}")
    c.close()


def _hist_plans_undo(c, a_h, b_h, a_id, b_id, mod_h, ctx):
    """Undo puts the old value back as a new row; the list shows undone_by; undo of the undo; a later change refuses
    it (all or nothing); a key that is no longer a setting is 422."""
    logs0 = len(_logs(a_id, "plans_change_undone"))
    r = _undo(c, PLANS_CH_URL, a_h, ctx["edit_id"])
    undo = r.json() if r.status_code == 200 else {}
    row = _change(undo.get("id"))
    check(r.status_code == 200 and row.get("kind") == "undo" and row.get("undoes_id") == ctx["edit_id"]
          and row.get("items") == [{"key": "pro.limits.chat", "before": ctx["chat_new"], "after": ctx["chat_old"]}]
          and undo.get("can_undo") is True and undo.get("undoes_id") == ctx["edit_id"],
          "history: undo -> a new row (undo, undoes_id, the items reversed)", f"{r.status_code} {r.text[:300]}")
    check(_plan_value(c, a_h, "pro", "limits", "chat") == ctx["chat_old"], "history: the undone value is back (GET /plans)")
    check(len(_logs(a_id, "plans_change_undone")) == logs0 + 1, "history: the undo is logged plans_change_undone")
    item = _listed(c, PLANS_CH_URL, a_h, ctx["edit_id"])
    check(item is not None and (item.get("undone_by") or {}).get("id") == undo.get("id")
          and item["undone_by"].get("admin_name") == _admin_name(a_id) and item.get("can_undo") is False,
          "history: the list shows the change with undone_by and can_undo false", str(item)[:300])
    r = _undo(c, PLANS_CH_URL, a_h, undo.get("id"))
    check(r.status_code == 200 and _plan_value(c, a_h, "pro", "limits", "chat") == ctx["chat_new"],
          "history: undo of the undo puts the values back again", f"{r.status_code} {r.text[:200]}")
    n_before = len(_changes_of(a_id))
    r = _undo(c, PLANS_CH_URL, a_h, ctx["edit_id"])
    check(r.status_code == 409 and _code(r) == "already_undone"
          and r.json()["detail"]["message"] == "This change was already undone."
          and len(_changes_of(a_id)) == n_before,
          "history: undoing a change that was already undone -> 409 already_undone, nothing written",
          f"{r.status_code} {r.text[:200]}")

    # changed again later by B: refused with the field, nothing changes
    cap = _plan_value(c, a_h, "plus", "cost_cap_usd")
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=round(cap + 2, 2)))
    x1 = r.json().get("change_id")
    later = round(cap + 3, 2)
    _put_plans(c, b_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=later))
    n_rows = len(_changes_of(a_id))
    r = _undo(c, PLANS_CH_URL, a_h, x1)
    detail = r.json().get("detail") if r.status_code == 409 else {}
    f0 = (detail.get("fields") or [{}])[0]
    check(r.status_code == 409 and _code(r) == "changed_since" and f0.get("key") == "plus.cost_cap_usd"
          and f0.get("now") == later and f0.get("changed_by") == _admin_name(b_id) and f0.get("changed_at"),
          "history: undo after a later change -> 409 changed_since naming the field and the later admin",
          f"{r.status_code} {r.text[:300]}")
    check(_plan_value(c, a_h, "plus", "cost_cap_usd") == later and len(_changes_of(a_id)) == n_rows,
          "history: the refused undo changed nothing")
    check((_listed(c, PLANS_CH_URL, a_h, x1) or {}).get("can_undo") is False,
          "history: that change is listed with can_undo false")

    # a key that is no longer a Plans setting (a removed feature): 422, nothing changes
    bad = str(uuid.uuid4())
    db.sql("INSERT INTO settings_changes (id, area, kind, items, summary, admin_id, admin_email) VALUES "
           "(%s, 'plans', 'edit', %s::jsonb, 'wfl by sql', %s, %s)", bad, json.dumps(
               [{"key": "free.limits.nope", "before": {"mode": "locked", "quota": None, "period": None},
                 "after": {"mode": "included", "quota": None, "period": None}}]), a_id, ctx["a_email"])
    n_rows = len(_changes_of(a_id))
    r = _undo(c, PLANS_CH_URL, a_h, bad)
    check(r.status_code == 422 and len(_changes_of(a_id)) == n_rows,
          "history: undo of a change to a setting that no longer exists -> 422, nothing written",
          f"{r.status_code} {r.text[:200]}")
    r = _undo(c, PLANS_CH_URL, a_h, str(uuid.uuid4()))
    check(r.status_code == 404, "history: undo of an unknown change -> 404", r.status_code)
    r = _undo(c, PLANS_CH_URL, mod_h, ctx["edit_id"])
    check(r.status_code == 403, "history: a moderator can't undo a Plans change (403)", r.status_code)
    r = c.post(f"{PLANS_CH_URL}/{ctx['edit_id']}/undo")
    check(r.status_code == 401, "history: undo unauthenticated -> 401", r.status_code)


def _hist_rollback(a_id, a_email):
    """In-process: when the change row can't be written, the save rolls back and neither the database nor the cache
    holds the new value (the cache is refreshed only after the commit, ruling 27)."""
    async def go():
        import settings_changes_service as svc
        from plans import store
        from sql import settings_changes as changes_db
        await store.load()
        cache0 = store.snapshot()

        async def boom(*_a, **_k):
            raise RuntimeError("wfl: the change row can't be written")

        def bump(s):
            s["plans"]["plus"]["cost_cap_usd"] = round(s["plans"]["plus"]["cost_cap_usd"] + 4.44, 2)
            return s

        real, changes_db.insert = changes_db.insert, boom
        try:
            try:
                await svc.save_plans(bump, {"_id": a_id, "email": a_email})
                raised = False
            except RuntimeError:
                raised = True
        finally:
            changes_db.insert = real
        return raised, cache0, store.snapshot(), await store.stored_snapshot()

    raised, cache0, cache1, stored = _backend_async(go)
    check(raised and cache1 == cache0 and stored["plans"]["plus"]["cost_cap_usd"] == cache0["plans"]["plus"]["cost_cap_usd"],
          "history: a save whose change row fails rolls back: the database and the cache keep the old value",
          f"{raised} {cache1['plans']['plus']['cost_cap_usd']} {stored['plans']['plus']['cost_cap_usd']}")


def _hist_head_race(a_id, a_email):
    """In-process: a save that changes nothing, raced by a real save, answers the head under which its values were
    read (taken under the lock), never the racer's newer head with the older values."""
    async def go():
        import contextvars
        import settings_changes_service as svc
        from sql import settings_changes as changes_db
        admin = {"_id": a_id, "email": a_email}
        loop = asyncio.get_running_loop()
        head0 = (await changes_db.head("plans") or {}).get("id")
        racer = {}

        def bump(s):
            s["plans"]["plus"]["cost_cap_usd"] = round(s["plans"]["plus"]["cost_cap_usd"] + 0.11, 2)
            return s

        def same(s):
            # Inside the no-change save's transaction, under its lock: a real save starts on its own connection (an
            # empty context: it must not join this transaction) and waits for the lock.
            racer["task"] = loop.create_task(svc.save_plans(bump, admin), context=contextvars.Context())
            return s

        after, row, head = await svc.save_plans(same, admin)
        after2, row2, head2 = await racer["task"]
        newest = (await changes_db.head("plans") or {}).get("id")
        cap_back = after["plans"]["plus"]["cost_cap_usd"]
        await svc.save_plans(lambda s: (s["plans"]["plus"].update(cost_cap_usd=cap_back), s)[1], admin)
        return head0, after, row, head, after2, row2, head2, newest

    head0, after, row, head, after2, row2, head2, newest = _backend_async(go)
    check(row is None and head == head0 and row2 is not None and head2 == row2["id"] and newest == row2["id"]
          and head != newest,
          "history: a no-change save raced by a real one answers the head its values were read under (not the "
          "racer's newer head)", f"head0 {head0} head {head} racer {row2 and row2['id']} newest {newest}")
    check(after2["plans"]["plus"]["cost_cap_usd"] != after["plans"]["plus"]["cost_cap_usd"],
          "history: the racer's values are newer than the no-change save's answer (the pairing matters)")


def _hist_price_undo(c, sh, a_h, a_id):
    """Undoing a change with a price needs a super admin (403 price_needs_super_admin for an admin, can_undo false on
    their list); an admin still undoes a limits-only change."""
    plus = c.get(PLANS_URL, headers=sh).json()["plans"]["plus"]
    m = plus["price_monthly_mmk"]
    new_m = (m or 5000) + 111
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(price_monthly_mmk=new_m))
    pid = r.json().get("change_id") if r.status_code == 200 else None
    check(r.status_code == 200 and pid and any(it["key"] == "plus.price_monthly_mmk" for it in _change(pid)["items"]),
          "history: an admin changes Plus's monthly price (a direct edit, as before)", f"{r.status_code} {r.text[:200]}")
    check((_listed(c, PLANS_CH_URL, a_h, pid) or {}).get("can_undo") is False
          and (_listed(c, PLANS_CH_URL, sh, pid) or {}).get("can_undo") is True,
          "history: a price change lists can_undo false for an admin, true for a super admin")
    n_rows = len(_changes_of(a_id))
    r = _undo(c, PLANS_CH_URL, a_h, pid)
    check(r.status_code == 403 and _code(r) == "price_needs_super_admin"
          and r.json()["detail"]["message"] == "Only a super admin can undo a price change."
          and _plan_value(c, sh, "plus", "price_monthly_mmk") == new_m and len(_changes_of(a_id)) == n_rows,
          "history: an admin undoing a price change -> 403 price_needs_super_admin, nothing changed",
          f"{r.status_code} {r.text[:200]}")
    r = _undo(c, PLANS_CH_URL, sh, pid)
    check(r.status_code == 200 and _plan_value(c, sh, "plus", "price_monthly_mmk") == m,
          "history: a super admin undoes the price change", f"{r.status_code} {r.text[:200]}")
    chat = _plan_value(c, a_h, "plus", "limits", "chat")
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"]["limits"].update(chat=_other_quota(chat)))
    lid = r.json().get("change_id") if r.status_code == 200 else None
    r = _undo(c, PLANS_CH_URL, a_h, lid)
    check(r.status_code == 200 and _plan_value(c, a_h, "plus", "limits", "chat") == chat,
          "history: an admin undoes a limits-only change", f"{r.status_code} {r.text[:200]}")


def _hist_masking(c, made_admins, a_h, a_id, mod_h):
    """Moderators get every admin email in the lists masked (the change's admin_email and an email shown for a gone
    admin's name in undone_by); names stay."""
    c_h, c_id, c_email = _admin(c, made_admins, "admin")
    doc = c.get(AC_URL, headers=c_h).json()["settings"]
    body = json.loads(json.dumps(doc))
    body["switches"]["receipts"]["paused"] = not doc["switches"]["receipts"]["paused"]
    cid = c.put(AC_URL, headers=c_h, json=body).json().get("change_id")
    uid = _undo(c, AC_CH_URL, c_h, cid).json().get("id")
    db.sql("DELETE FROM admins WHERE id = %s", c_id)  # gone: the lists fall back to the email
    m_item, a_item = _listed(c, AC_CH_URL, mod_h, cid), _listed(c, AC_CH_URL, a_h, cid)
    m_undo = _listed(c, AC_CH_URL, mod_h, uid)
    check(m_item is not None and m_item["admin_email"] != c_email and "\u2022" in m_item["admin_email"]
          and m_item["admin_name"] is None and "\u2022" in ((m_item.get("undone_by") or {}).get("admin_name") or "")
          and m_undo is not None and "\u2022" in m_undo["admin_email"],
          "history: a moderator sees the admin's email and a gone admin's email in undone_by masked", str(m_item)[:300])
    check(a_item is not None and a_item["admin_email"] == c_email
          and (a_item.get("undone_by") or {}).get("admin_name") == c_email,
          "history: an admin sees them in full", str(a_item)[:300])
    a_row = next((x for x in c.get(PLANS_CH_URL, headers=mod_h, params={"limit": 100}).json()["items"]
                  if x["admin_name"] == _admin_name(a_id)), None)
    check(a_row is not None and "\u2022" in a_row["admin_email"],
          "history: a moderator still sees the admin's name, with the email masked", str(a_row)[:200])
    # An announcement carries its creator's email (created_by): masked for a moderator in the change items and in
    # GET /announcements, in full for an admin.
    a_email = db.sql("SELECT email FROM admins WHERE id = %s", a_id)[0]["email"]
    made = c.post(ANN_URL, headers=a_h, json=_ann_body(PREFIX + "mask-" + uuid.uuid4().hex[:6])).json()
    ann_id, ann_change = made.get("id"), made.get("change_id")
    try:
        m_item, a_item = _listed(c, AC_CH_URL, mod_h, ann_change), _listed(c, AC_CH_URL, a_h, ann_change)
        m_after = ((m_item or {}).get("items") or [{}])[0].get("after") or {}
        a_after = ((a_item or {}).get("items") or [{}])[0].get("after") or {}
        check(m_after.get("created_by") not in (None, a_email) and "\u2022" in (m_after.get("created_by") or "")
              and a_after.get("created_by") == a_email,
              "history: an announcement's created_by is masked in the change items for a moderator, full for an admin",
              f"{m_after.get('created_by')} / {a_after.get('created_by')}")
        m_list = next((x for x in c.get(ANN_URL, headers=mod_h).json() if x["id"] == ann_id), {})
        a_list = next((x for x in c.get(ANN_URL, headers=a_h).json() if x["id"] == ann_id), {})
        check("\u2022" in (m_list.get("created_by") or "") and m_list.get("created_by") != a_email
              and a_list.get("created_by") == a_email,
              "app control: GET /announcements masks created_by for a moderator, full for an admin",
              f"{m_list.get('created_by')} / {a_list.get('created_by')}")
    finally:
        if ann_id:
            c.delete(f"{ANN_URL}/{ann_id}", headers=a_h)


def _hist_app_control(c, a_h, a_id, mod_h, sh, ctx):
    """Switches: a pause is one row, undo resumes it; testers are masked for a moderator, who can't undo; the base
    check; announcements don't move App control's head (ruling 29)."""
    g = c.get(AC_URL, headers=a_h).json()
    doc = g["settings"]
    was = doc["switches"]["voice"]["paused"]
    body = json.loads(json.dumps(doc))
    body["switches"]["voice"]["paused"] = not was
    r = c.put(AC_URL, headers=a_h, json=body)
    cid = r.json().get("change_id") if r.status_code == 200 else None
    check(r.status_code == 200 and cid and r.json().get("head_change_id") == cid
          and r.json()["switches"]["voice"]["paused"] is (not was),
          "history: PUT /app-control answers the document, change_id and head_change_id", f"{r.status_code} {r.text[:300]}")
    row = _change(cid)
    check(row.get("area") == "app_control" and row.get("kind") == "edit"
          and row.get("items") == [{"key": "switches.voice.paused", "before": was, "after": not was}],
          "history: pausing voice is the row switches.voice.paused false -> true", str(row.get("items")))
    check(cid and c.get(AC_URL, headers=mod_h).json().get("head_change_id") == cid,
          "history: GET /app-control head_change_id is the new change")
    n_logs = len(_logs(a_id, "app_control_update"))
    r = c.put(AC_URL, headers=a_h, json=body)
    check(r.status_code == 200 and "change_id" in r.json() and r.json()["change_id"] is None
          and len(_logs(a_id, "app_control_update")) == n_logs,
          "history: the same App control save -> change_id null, no log")
    r = _undo(c, AC_CH_URL, a_h, cid)
    check(r.status_code == 200 and c.get(AC_URL, headers=a_h).json()["settings"]["switches"]["voice"]["paused"] is was
          and _change(r.json().get("id")).get("undoes_id") == cid,
          "history: undo puts the switch back (resumed)", f"{r.status_code} {r.text[:200]}")
    check(len(_logs(a_id, "app_control_change_undone")) == 1, "history: logged app_control_change_undone")

    # stale base
    r = c.put(AC_URL, headers=a_h, json={**body, "base_change_id": cid})
    check(r.status_code == 409 and _code(r) == "changed_since"
          and r.json()["detail"]["message"].startswith("Someone saved App control since you opened it ("),
          "history: PUT /app-control with an older base_change_id -> 409 changed_since", f"{r.status_code} {r.text[:200]}")

    # testers: masked for a moderator, who gets no Undo
    tester = f"{PREFIX}tester-{uuid.uuid4().hex[:8]}@example.com"
    body = json.loads(json.dumps(c.get(AC_URL, headers=a_h).json()["settings"]))
    old_testers = body["maintenance"]["testers"]
    body["maintenance"]["testers"] = old_testers + [tester]
    head = c.get(AC_URL, headers=a_h).json()["head_change_id"]
    r = c.put(AC_URL, headers=a_h, json={**body, "base_change_id": head})
    tid = r.json().get("change_id") if r.status_code == 200 else None
    check(r.status_code == 200 and _change(tid).get("items") == [
        {"key": "maintenance.testers", "before": old_testers, "after": old_testers + [tester]}],
          "history: a testers change is one row maintenance.testers (base = head passes)", f"{r.status_code} {r.text[:200]}")
    m_item = _listed(c, AC_CH_URL, mod_h, tid)
    a_item = _listed(c, AC_CH_URL, a_h, tid)
    m_after = (m_item or {}).get("items", [{}])[0].get("after") or []
    check(m_item is not None and tester not in m_after and any("\u2022" in e for e in m_after)
          and m_item.get("can_undo") is False,
          "history: for a moderator the testers' emails are masked and can_undo is false", str(m_item)[:300])
    check(a_item is not None and tester in a_item["items"][0]["after"] and a_item.get("can_undo") is True,
          "history: an admin sees them in full with can_undo true", str(a_item)[:300])
    r = _undo(c, AC_CH_URL, mod_h, tid)
    check(r.status_code == 403, "history: a moderator can't undo (403)", r.status_code)
    r = _undo(c, AC_CH_URL, a_h, tid)
    check(r.status_code == 200 and tester not in c.get(AC_URL, headers=a_h).json()["settings"]["maintenance"]["testers"],
          "history: undo takes the tester off again", f"{r.status_code} {r.text[:200]}")
    ctx["ac_head"] = c.get(AC_URL, headers=a_h).json()["head_change_id"]


def _ann_body(text, start_h=-1, end_h=5, plans=("plus",)):
    now = datetime.now(UTC).replace(microsecond=0)
    return {"text_en": text, "text_my": "wfl-my", "style": "info", "plans": list(plans),
            "starts_at": (now + timedelta(hours=start_h)).isoformat(), "ends_at": (now + timedelta(hours=end_h)).isoformat()}


def _ann_db(aid):
    rows = db.sql("SELECT * FROM announcements WHERE id = %s", aid)
    return rows[0] if rows else None


def _hist_announcements(c, a_h, a_id, ctx):
    """Create / edit / delete each write one row "announcement:<id>"; undoing the delete brings it back with its id and
    fields; undoing the create after the edit is refused; undoing the edit puts the fields back."""
    text = f"{PREFIX}ann-{uuid.uuid4().hex[:8]}"
    r = c.post(ANN_URL, headers=a_h, json=_ann_body(text))
    made = r.json() if r.status_code == 200 else {}
    aid, create_id = made.get("id"), made.get("change_id")
    key = f"announcement:{aid}"
    row = _change(create_id)
    after = (row.get("items") or [{}])[0].get("after") or {}
    check(r.status_code == 200 and row.get("area") == "announcements" and row.get("kind") == "edit"
          and row["items"][0]["key"] == key and row["items"][0]["before"] is None and after.get("id") == aid
          and after.get("text_en") == text and after.get("plans") == ["plus"] and after.get("created_by") == ctx["a_email"],
          "history: creating an announcement is the row announcement:<id> null -> {...}", f"{r.status_code} {str(row)[:300]}")
    edited = text + "-edited"
    edit_body = _ann_body(edited, plans=("plus", "pro"))
    r = c.put(f"{ANN_URL}/{aid}", headers=a_h, json=edit_body)
    edit_id = r.json().get("change_id") if r.status_code == 200 else None
    row = _change(edit_id)
    it = (row.get("items") or [{}])[0]
    check(r.status_code == 200 and it.get("key") == key and (it.get("before") or {}).get("text_en") == text
          and (it.get("after") or {}).get("text_en") == edited and it["after"]["plans"] == ["plus", "pro"],
          "history: an edit is the row with the announcement before and after", f"{r.status_code} {str(row)[:300]}")
    n_logs, n_rows = len(_logs(a_id, "announcement_update")), len(_changes_of(a_id))
    r = c.put(f"{ANN_URL}/{aid}", headers=a_h, json=edit_body)
    check(r.status_code == 200 and "change_id" in r.json() and r.json()["change_id"] is None
          and r.json().get("text_en") == edited and len(_logs(a_id, "announcement_update")) == n_logs
          and len(_changes_of(a_id)) == n_rows,
          "history: an announcement update that changes nothing -> change_id null, no row, no log",
          f"{r.status_code} {r.text[:200]}")
    stored = _ann_db(aid)
    r = c.delete(f"{ANN_URL}/{aid}", headers=a_h)
    del_id = r.json().get("change_id") if r.status_code == 200 else None
    row = _change(del_id)
    it = (row.get("items") or [{}])[0]
    check(r.status_code == 200 and it.get("key") == key and (it.get("before") or {}).get("text_en") == edited
          and it.get("after", "x") is None and _ann_db(aid) is None,
          "history: a delete is the row {...} -> null", f"{r.status_code} {str(row)[:300]}")
    r = _undo(c, AC_CH_URL, a_h, del_id)
    back = _ann_db(aid)
    same = back is not None and all(back[k] == stored[k] for k in ("text_en", "text_my", "style", "link_url", "plans",
                                                                    "starts_at", "ends_at", "created_by"))
    check(r.status_code == 200 and same, "history: undoing the delete brings it back with the same id and fields",
          f"{r.status_code} {r.text[:200]} {back}")
    check(len(_logs(a_id, "announcement_change_undone")) == 1, "history: logged announcement_change_undone")
    r = _undo(c, AC_CH_URL, a_h, create_id)
    check(r.status_code == 409 and _code(r) == "changed_since" and r.json()["detail"]["fields"][0]["key"] == key
          and _ann_db(aid) is not None, "history: undoing the create after it was edited -> 409 changed_since",
          f"{r.status_code} {r.text[:200]}")
    r = _undo(c, AC_CH_URL, a_h, edit_id)
    back = _ann_db(aid)
    check(r.status_code == 200 and back is not None and back["text_en"] == text and back["plans"] == ["plus"],
          "history: undoing the edit puts the fields back", f"{r.status_code} {r.text[:200]}")
    check(c.get(AC_URL, headers=a_h).json().get("head_change_id") == ctx["ac_head"],
          "history: announcement changes don't move App control's head_change_id (ruling 29)")
    ctx.update(ann_id=aid, ann_change=edit_id)


def _hist_lists(c, a_h, mod_h, ctx):
    r = c.get(PLANS_CH_URL, headers=mod_h, params={"limit": 5})
    j = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and {"items", "total", "head_change_id", "history_start"} <= set(j)
          and j["head_change_id"] == c.get(PLANS_URL, headers=mod_h).json()["head_change_id"]
          and j["history_start"] and len(j["items"]) <= 5 and j["total"] >= len(j["items"])
          and all(x["area"] == "plans" for x in j["items"]),
          "history: GET /plans/changes as a moderator -> items, total, head_change_id, history_start",
          f"{r.status_code} {r.text[:300]}")
    if j.get("items"):
        x = j["items"][0]
        check(set(x) == {"id", "area", "kind", "items", "summary", "admin_name", "admin_email", "created_at",
                         "undoes_id", "undone_by", "can_undo"} and x["can_undo"] is False,
              "history: a list item has the spec's keys; a moderator's can_undo is false", str(sorted(x)))
    r = c.get(AC_CH_URL, headers=a_h, params={"limit": 100})
    items = r.json().get("items", []) if r.status_code == 200 else []
    areas = {x["area"] for x in items}
    stamps = [_parse(x["created_at"]) for x in items]
    check(r.status_code == 200 and {"app_control", "announcements"} <= areas and "plans" not in areas
          and stamps == sorted(stamps, reverse=True) and r.json()["head_change_id"] == ctx["ac_head"],
          "history: GET /app-control/changes lists App control and announcements, newest first",
          f"{r.status_code} {areas}")
    r = _undo(c, PLANS_CH_URL, a_h, ctx["ann_change"])
    check(r.status_code == 404, "history: an announcement change through the Plans undo -> 404", r.status_code)
    r = _undo(c, AC_CH_URL, a_h, ctx["edit_id"])
    check(r.status_code == 404, "history: a Plans change through the App control undo -> 404", r.status_code)
    for url in (PLANS_CH_URL, AC_CH_URL):
        r = c.get(url)
        check(r.status_code == 401, f"history: GET {url} unauthenticated -> 401", r.status_code)
        r = c.get(url, headers=a_h)
        check(r.status_code == 200, f"history: GET {url} as admin -> 200", r.status_code)


def section_history():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    plans_snap = ac_snap = None
    try:
        sh, _sid, _ = _admin(c, made_admins, "super_admin")
        a_h, a_id, a_email = _admin(c, made_admins, "admin")
        b_h, b_id, _ = _admin(c, made_admins, "admin")
        mod_h, _mid, _ = _admin(c, made_admins, "moderator")
        plans_snap = c.get(PLANS_URL, headers=sh).json()
        ac_snap = c.get(AC_URL, headers=sh).json().get("settings")
        ctx = {"a_email": a_email}
        for step in (lambda: _hist_plans_edit(c, a_h, a_id, a_email, ctx),
                     lambda: _hist_plans_base(c, a_h, a_id, ctx),
                     lambda: _hist_plans_race(a_h, b_h, a_id, b_id),
                     lambda: _hist_plans_undo(c, a_h, b_h, a_id, b_id, mod_h, ctx),
                     lambda: _hist_rollback(a_id, a_email),
                     lambda: _hist_head_race(a_id, a_email),
                     lambda: _hist_price_undo(c, sh, a_h, a_id),
                     lambda: _hist_app_control(c, a_h, a_id, mod_h, sh, ctx),
                     lambda: _hist_announcements(c, a_h, a_id, ctx),
                     lambda: _hist_lists(c, a_h, mod_h, ctx),
                     lambda: _hist_masking(c, made_admins, a_h, a_id, mod_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "history: a step runs", repr(e)[:300])
    finally:
        # Plans and App control back as they were (through the API, so the server's cache has them too; never
        # maintenance on), then the suite's announcements and change rows.
        if plans_snap is not None and "plans" in plans_snap:
            r = c.put(PLANS_URL, headers=sh, json=_plans_body(plans_snap))
            check(r.status_code == 200, "history: Plans are put back", f"{r.status_code} {r.text[:200]}")
        if ac_snap is not None:
            r = c.put(AC_URL, headers=sh, json=ac_snap)
            check(r.status_code == 200, "history: App control is put back", f"{r.status_code} {r.text[:200]}")
        db.sql("DELETE FROM announcements WHERE text_en LIKE %s", PREFIX + "%")
        _cleanup(made_users, made_admins)


# ----------------------------------------------------------------------------------------------------------- schedules
SCHED_URL = PLANS_URL + "/schedules"
SCHED_RUN_URL = "/api/admin/jobs/plan_schedules/run"
SCHED_KEYS = {"id", "name", "items", "before", "starts_at", "ends_at", "last_day", "has_price", "status", "error",
              "created_by_email", "created_by_name", "created_at", "cancelled_at", "cancelled_by_email", "started_at",
              "finished_at", "start_change_id", "end_change_id"}


def _sched(sid):
    rows = db.sql("SELECT * FROM plan_schedules WHERE id = %s", sid) if sid else []
    return rows[0] if rows else {}


def _sched_name(label):
    return f"{PREFIX}sch-{label}-{uuid.uuid4().hex[:6]}"


def _sched_post(c, h, mutate, name, starts_at, last_day=None, **extra):
    """POST /plans/schedules with the whole form as GET shows it now, changed by `mutate(body)`."""
    body = _plans_body(c.get(PLANS_URL, headers=h).json())
    mutate(body)
    body.update(name=name, starts_at=starts_at.isoformat() if isinstance(starts_at, datetime) else starts_at,
                last_day=last_day.isoformat() if last_day is not None else None, **extra)
    return c.post(SCHED_URL, headers=h, json=body)


def _sched_changes(sid):
    return db.sql("SELECT * FROM settings_changes WHERE schedule_id = %s ORDER BY created_at, id", sid)


def _db_now():
    return db.sql("SELECT now() AS t")[0]["t"]


def _run_schedules(c, sh, s_id, seconds=40):
    """Ruling 39: Run now on the stub (tried again while a run is on), then wait for that manual run to finish -> its
    job_runs row, or None."""
    t0 = _db_now()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r = c.post(SCHED_RUN_URL, headers=sh)
        if r.status_code == 202:
            break
        if r.status_code != 409:
            check(False, "schedules: Run now is accepted", f"{r.status_code} {r.text[:200]}")
            return None
        time.sleep(0.5)
    while time.monotonic() < end:
        rows = db.sql("SELECT * FROM job_runs WHERE job_id = 'plan_schedules' AND trigger = 'manual' "
                      "AND triggered_by = %s AND started_at >= %s AND finished_at IS NOT NULL "
                      "ORDER BY started_at DESC", s_id, t0)
        if rows:
            return rows[0]
        time.sleep(0.5)
    return None


def _sched_wait(c, sh, s_id, sched_id, statuses, seconds=30):
    """Run now, then poll the row until its status is one of `statuses` (<= `seconds`) -> the row."""
    _run_schedules(c, sh, s_id)
    end = time.monotonic() + seconds
    row = _sched(sched_id)
    while row.get("status") not in statuses and time.monotonic() < end:
        time.sleep(0.5)
        row = _sched(sched_id)
    return row


def _back_date(sched_id, start=True, end=False):
    """Move a schedule's start (and its end) into the past by SQL, keeping the end after the start."""
    if start and end:
        db.sql("UPDATE plan_schedules SET starts_at = now() - interval '2 hours', ends_at = now() - interval '1 hour' "
               "WHERE id = %s", sched_id)
    elif start:
        db.sql("UPDATE plan_schedules SET starts_at = now() - interval '1 minute' WHERE id = %s", sched_id)
    else:
        db.sql("UPDATE plan_schedules SET starts_at = least(starts_at, now() - interval '2 hours'), "
               "ends_at = now() - interval '1 minute' WHERE id = %s", sched_id)


def _set_prices(c, h, **plans):
    """Prices through PUT /plans: plans={"pro": (monthly, yearly)}; the rest as it is now."""
    def mutate(b):
        for plan, (m, y) in plans.items():
            b["plans"][plan].update(price_monthly_mmk=m, price_yearly_mmk=y)
    r = _put_plans(c, h, mutate)
    if r.status_code != 200:
        raise RuntimeError(f"_set_prices: {r.status_code} {r.text[:200]}")


def _sch_create(c, sh, a_h, mod_h, s_id, a_id, ctx):
    """Creation: the diff only, the dates, the refusals, the overlap, the price guard."""
    now = datetime.now(UTC).replace(microsecond=0)
    start = (now + timedelta(minutes=10)).astimezone(YANGON)  # the stub's own minute job can't start it during setup
    day0 = start.date()
    name = _sched_name("thingyan")
    r = _sched_post(c, sh, lambda b: b["plans"]["pro"].update(price_monthly_mmk=7500), name, start,
                    day0 + timedelta(days=2))
    j = r.json() if r.status_code == 201 else {}
    p1 = j.get("id")
    ends = datetime(day0.year, day0.month, day0.day, tzinfo=YANGON) + timedelta(days=3)
    check(r.status_code == 201 and j.get("items") == [{"key": "pro.price_monthly_mmk", "value": 7500}]
          and j.get("has_price") is True and j.get("status") == "scheduled" and j.get("name") == name
          and _parse(j.get("ends_at")) == ends and _parse(j.get("starts_at")) == start
          and j.get("last_day") == (day0 + timedelta(days=2)).isoformat() and set(j) == SCHED_KEYS,
          "schedules: a super admin schedules Pro monthly 9,000 -> 7,500 (only that field; ends 00:00 Yangon after "
          "the last day)", f"{r.status_code} {r.text[:400]}")
    check(len(_logs(s_id, "plan_schedule_created")) == 1 and name in _logs(s_id, "plan_schedule_created")[0]["details"],
          "schedules: logged plan_schedule_created with the name")
    ctx.update(p1=p1, p1_name=name)

    far = now + timedelta(days=1)
    r = _sched_post(c, sh, lambda b: b["upgrade_contact"].update(en=b["upgrade_contact"]["en"] + " wfl"),
                    _sched_name("contact"), far)
    check(r.status_code == 422 and _code(r) == "not_schedulable",
          "schedules: a changed upgrade contact -> 422 not_schedulable", f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, sh, lambda b: None, _sched_name("same"), far)
    check(r.status_code == 422 and _code(r) == "no_changes", "schedules: no difference -> 422 no_changes",
          f"{r.status_code} {r.text[:200]}")
    chat = lambda q: (lambda b: b["plans"]["free"]["limits"].update(chat=_other_quota(  # noqa: E731
        b["plans"]["free"]["limits"]["chat"], avoid=(q,))))
    for label, at, last in (("30 s ahead", now + timedelta(seconds=30), None),
                            ("367 days ahead", now + timedelta(days=367), None),
                            ("a last day before the start's day", far, far.astimezone(YANGON).date() - timedelta(days=1)),
                            ("a start without an offset", far.replace(tzinfo=None).isoformat(), None),
                            ("a last day 367 days after the start", far,
                             far.astimezone(YANGON).date() + timedelta(days=367)),
                            ("the last possible date as the last day", far, datetime(9999, 12, 31).date())):
        r = _sched_post(c, sh, chat(0), _sched_name("dates"), at, last)
        long_end = label.startswith(("a last day 367", "the last possible"))
        check(r.status_code == 422 and (not long_end or "at most 366 days after the start" in r.text),
              f"schedules: {label} -> 422" + (" with a readable message" if long_end else ""),
              f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, sh, lambda b: b["plans"]["plus"].update(price_monthly_mmk=None, price_yearly_mmk=50000),
                    _sched_name("rules"), far)
    check(r.status_code == 422 and "yearly price needs a monthly price" in r.text,
          "schedules: a result the price rules refuse -> 422 with the store's message", f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, sh, lambda b: b["plans"]["pro"].update(price_monthly_mmk=7000), _sched_name("overlap"), far)
    check(r.status_code == 409 and _code(r) == "schedule_overlap" and r.json()["detail"].get("with") == name,
          "schedules: a second schedule on the same field, overlapping -> 409 schedule_overlap with the first's name",
          f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, sh, lambda b: b["plans"]["pro"]["limits"].update(chat=_other_quota(
        b["plans"]["pro"]["limits"]["chat"])), _sched_name("other"), far, far.astimezone(YANGON).date())
    other = r.json().get("id") if r.status_code == 201 else None
    check(r.status_code == 201 and r.json().get("has_price") is False,
          "schedules: the same window on another field -> 201", f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, a_h, lambda b: b["plans"]["plus"].update(price_monthly_mmk=6000), _sched_name("admin-price"), far)
    check(r.status_code == 403 and _code(r) == "price_needs_super_admin"
          and r.json()["detail"]["message"] == "Only a super admin can schedule a price change.",
          "schedules: an admin scheduling a price -> 403 price_needs_super_admin", f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, a_h, chat(0), _sched_name("admin-limit"), far)
    mine = r.json().get("id") if r.status_code == 201 else None
    check(r.status_code == 201 and _sched(mine).get("created_by_id") == a_id,
          "schedules: an admin scheduling only a limit -> 201", f"{r.status_code} {r.text[:200]}")
    r = _sched_post(c, mod_h, chat(0), _sched_name("mod"), far)
    check(r.status_code == 403, "schedules: a moderator can't schedule (403)", r.status_code)
    r = c.post(SCHED_URL, json={})
    check(r.status_code == 401, "schedules: POST unauthenticated -> 401", r.status_code)

    # cancel: the price one needs a super admin; a scheduled one is cancelled once
    r = c.post(f"{SCHED_URL}/{p1}/cancel", headers=a_h)
    check(r.status_code == 403 and _code(r) == "price_needs_super_admin" and _sched(p1).get("status") == "scheduled",
          "schedules: an admin cancelling the price schedule -> 403", f"{r.status_code} {r.text[:200]}")
    r = c.post(f"{SCHED_URL}/{mine}/cancel", headers=mod_h)
    check(r.status_code == 403, "schedules: a moderator can't cancel (403)", r.status_code)
    r = c.post(f"{SCHED_URL}/{mine}/cancel", headers=a_h)
    row = _sched(mine)
    check(r.status_code == 200 and r.json().get("status") == "cancelled" and row.get("status") == "cancelled"
          and row.get("cancelled_at") is not None and row.get("cancelled_by_email") == ctx["a_email"],
          "schedules: an admin cancels a scheduled limit change -> cancelled", f"{r.status_code} {r.text[:200]}")
    r = c.post(f"{SCHED_URL}/{mine}/cancel", headers=a_h)
    check(r.status_code == 409 and _code(r) == "not_scheduled", "schedules: cancelling again -> 409 not_scheduled",
          f"{r.status_code} {r.text[:200]}")
    check(len(_logs(a_id, "plan_schedule_cancelled")) == 1, "schedules: logged plan_schedule_cancelled once")
    r = c.post(f"{SCHED_URL}/{other}/cancel", headers=sh)
    check(r.status_code == 200 and _sched(other).get("status") == "cancelled",
          "schedules: a super admin cancels the other one", f"{r.status_code} {r.text[:200]}")
    r = c.post(f"{SCHED_URL}/nope/cancel", headers=sh)
    check(r.status_code == 404, "schedules: cancelling an unknown schedule -> 404", r.status_code)
    r = c.post(f"{SCHED_URL}/{p1}/cancel")
    check(r.status_code == 401, "schedules: cancel unauthenticated -> 401", r.status_code)
    ctx["ids"] += [p1, other, mine]


def _sch_start(c, sh, a_h, s_id, s_email, ctx):
    """The start through the stub: before captured then (after a hand edit), the value applied once, its change row by
    the creator, undo of it refused while it runs."""
    p1 = ctx["p1"]
    _set_prices(c, sh, pro=(8800, None))  # a hand edit before the start
    _back_date(p1)
    row = _sched_wait(c, sh, s_id, p1, ("running",))
    check(row.get("status") == "running" and row.get("before") == {"pro.price_monthly_mmk": 8800}
          and row.get("started_at") is not None,
          "schedules: Run now starts it: running, before {pro monthly: 8,800} (the value just before the start)",
          str({k: row.get(k) for k in ("status", "before", "error")}))
    check(_plan_value(c, sh, "pro", "price_monthly_mmk") == 7500, "schedules: GET /plans shows Pro monthly 7,500")
    rows = _sched_changes(p1)
    check(len(rows) == 1 and rows[0]["kind"] == "schedule_start" and rows[0]["admin_email"] == s_email
          and rows[0]["admin_id"] == s_id and "(by schedule)" in rows[0]["summary"]
          and rows[0]["items"] == [{"key": "pro.price_monthly_mmk", "before": 8800, "after": 7500}]
          and row.get("start_change_id") == rows[0]["id"],
          "schedules: one schedule_start change row by the creator, '(by schedule)'", str(rows)[:400])
    check(len(_logs(s_id, "plan_schedule_started")) == 1, "schedules: logged plan_schedule_started once")
    run = _run_schedules(c, sh, s_id)
    check(run is not None and len(_sched_changes(p1)) == 1 and len(_logs(s_id, "plan_schedule_started")) == 1
          and _sched(p1).get("status") == "running",
          "schedules: a second Run now changes nothing (claimed once)", str(run and run.get("summary")))
    if rows:
        r = _undo(c, PLANS_CH_URL, sh, rows[0]["id"])
        check(r.status_code == 409 and _code(r) == "use_end_now"
              and r.json()["detail"]["message"] == "This change is running as a schedule. Use End now on it."
              and _plan_value(c, sh, "pro", "price_monthly_mmk") == 7500,
              "schedules: undo of its start change while it runs -> 409 use_end_now", f"{r.status_code} {r.text[:200]}")
        item = _listed(c, PLANS_CH_URL, sh, rows[0]["id"])
        check(item is not None and item["can_undo"] is False, "schedules: the start change lists can_undo false")
    r = c.post(f"{SCHED_URL}/{p1}/end-now", headers=a_h)
    check(r.status_code == 403 and _code(r) == "price_needs_super_admin" and _sched(p1).get("status") == "running",
          "schedules: an admin ending the price schedule now -> 403", f"{r.status_code} {r.text[:200]}")
    r = c.post(f"{SCHED_URL}/{p1}/cancel", headers=sh)
    check(r.status_code == 409 and _code(r) == "not_scheduled", "schedules: cancelling a running one -> 409",
          f"{r.status_code} {r.text[:200]}")


def _sch_end(c, sh, s_id, ctx):
    """The end through the stub: Pro monthly back to the before value, the hand-edited Pro yearly stays; the Plus
    schedule whose partial revert breaks the price rules fails with nothing put back."""
    p1 = ctx["p1"]
    _set_prices(c, sh, pro=(7500, 80000))  # a hand edit of Pro yearly during the window (not in the schedule)
    start = (datetime.now(UTC) + timedelta(minutes=2)).astimezone(YANGON)
    r = _sched_post(c, sh, lambda b: b["plans"]["plus"].update(price_monthly_mmk=5000, price_yearly_mmk=50000),
                    _sched_name("plus"), start, start.date() + timedelta(days=1))
    p2 = r.json().get("id") if r.status_code == 201 else None
    check(r.status_code == 201, "schedules: a super admin schedules Plus monthly and yearly", f"{r.status_code} {r.text[:200]}")
    ctx["ids"].append(p2)
    _back_date(p2)
    row = _sched_wait(c, sh, s_id, p2, ("running",))
    check(row.get("status") == "running"
          and row.get("before") == {"plus.price_monthly_mmk": None, "plus.price_yearly_mmk": None},
          "schedules: the Plus schedule runs (no price before)", str({k: row.get(k) for k in ("status", "before")}))
    _set_prices(c, sh, plus=(5000, 55000))  # a hand edit of Plus yearly during the window
    fails0 = len(_logs(s_id, "plan_schedule_failed"))
    t0 = _db_now()
    db.sql("UPDATE plan_schedules SET starts_at = least(starts_at, now() - interval '2 hours'), "
           "ends_at = now() - interval '1 minute' WHERE id = ANY(%s)", [p1, p2])
    _run_schedules(c, sh, s_id)
    end = time.monotonic() + 30
    while (_sched(p1).get("status") != "ended" or not _sched(p2).get("error")) and time.monotonic() < end:
        time.sleep(0.5)
    r1, r2 = _sched(p1), _sched(p2)
    pro = c.get(PLANS_URL, headers=sh).json()["plans"]["pro"]
    ends = [x for x in _sched_changes(p1) if x["kind"] == "schedule_end"]
    check(r1.get("status") == "ended" and pro["price_monthly_mmk"] == 8800 and pro["price_yearly_mmk"] == 80000
          and r1.get("finished_at") is not None,
          "schedules: at the end Pro monthly goes back to 8,800; the hand-edited Pro yearly stays 80,000",
          f"{r1.get('status')} {r1.get('error')} {pro['price_monthly_mmk']} {pro['price_yearly_mmk']}")
    check(len(ends) == 1 and ends[0]["items"] == [{"key": "pro.price_monthly_mmk", "before": 7500, "after": 8800}]
          and ends[0]["admin_id"] == s_id and "(by schedule)" in ends[0]["summary"]
          and r1.get("end_change_id") == ends[0]["id"],
          "schedules: one schedule_end change row by the creator", str(ends)[:400])
    check(len(_logs(s_id, "plan_schedule_ended")) == 1, "schedules: logged plan_schedule_ended once")
    plus = c.get(PLANS_URL, headers=sh).json()["plans"]["plus"]
    check(r2.get("status") == "running" and (r2.get("error") or "").startswith("Didn't end by itself: ")
          and (r2.get("error") or "").endswith("Change the prices by hand.")
          and plus["price_monthly_mmk"] == 5000 and plus["price_yearly_mmk"] == 55000
          and not [x for x in _sched_changes(p2) if x["kind"] == "schedule_end"] and r2.get("end_change_id") is None,
          "schedules: a partial revert that breaks the price rules -> stays running with the reason, nothing put "
          "back (R-a)", f"{r2.get('status')} {r2.get('error')} {plus['price_monthly_mmk']} {plus['price_yearly_mmk']}")
    check(len(_logs(s_id, "plan_schedule_failed")) == fails0 + 1, "schedules: logged plan_schedule_failed once")
    runs = db.sql("SELECT summary, problems FROM job_runs WHERE job_id = 'plan_schedules' AND started_at >= %s "
                  "AND finished_at IS NOT NULL", t0)
    check(any("failed 1" in (x["summary"] or "") and x["problems"] >= 1 for x in runs),
          "schedules: the job's result counts the failed end as a problem", str(runs)[:300])
    # it is tried again on every run (a problem run each time), logged once while the reason is the same
    run = _run_schedules(c, sh, s_id)
    check(run is not None and "failed 1" in (run.get("summary") or "") and run.get("problems", 0) >= 1
          and _sched(p2).get("status") == "running" and len(_logs(s_id, "plan_schedule_failed")) == fails0 + 1,
          "schedules: the next run tries the end again: still a problem, still running, not logged again",
          str(run and run.get("summary")))
    waiting = _sch_waits(c, sh, s_id, p2, ctx)
    # End now answers 422 with the reason and leaves it running
    r = c.post(f"{SCHED_URL}/{p2}/end-now", headers=sh)
    check(r.status_code == 422 and "Didn't end by itself: " in r.text and _sched(p2).get("status") == "running"
          and c.get(PLANS_URL, headers=sh).json()["plans"]["plus"]["price_yearly_mmk"] == 55000,
          "schedules: End now on it -> 422 with the reason, still running, nothing put back",
          f"{r.status_code} {r.text[:300]}")
    # the hand value put back to the scheduled one: the next run ends it and clears the error
    _set_prices(c, sh, plus=(5000, 50000))
    row = _sched_wait(c, sh, s_id, p2, ("ended",))
    waited = _sched_wait(c, sh, s_id, waiting, ("running",)) if waiting else {}
    plus = c.get(PLANS_URL, headers=sh).json()["plans"]["plus"]
    check(row.get("status") == "ended" and row.get("error") is None and plus["price_monthly_mmk"] == 5500
          and plus["price_yearly_mmk"] is None and len([x for x in _sched_changes(p2) if x["kind"] == "schedule_end"]) == 1,
          "schedules: once both fields hold the scheduled values again, the next run ends it (error cleared); the "
          "schedule that waited starts in the same run",
          f"{row.get('status')} {row.get('error')} {plus['price_monthly_mmk']} {plus['price_yearly_mmk']}")
    check(waited.get("status") == "running" and waited.get("error") is None,
          "schedules: once unblocked the waiting start runs and its waiting text is cleared (error null)",
          f"{waited.get('status')} {waited.get('error')}")
    if waiting:
        c.post(f"{SCHED_URL}/{waiting}/end-now", headers=sh)  # puts Plus's prices back to none
    ctx["p2"] = p2


def _sch_waits(c, sh, s_id, p2, ctx):
    """While p2 (past its end, couldn't end) holds Plus's prices: a due start on one of them waits, shows why in its
    error (logged once, row still `scheduled`), and one that then passes its own end is `missed` with that reason.
    Returns the id of the waiting schedule that is left to start once p2 ends."""
    blocker = _sched(p2).get("name")
    want = f"Waiting for '{blocker}' to finish putting its old values back"
    start = (datetime.now(UTC) + timedelta(minutes=10)).astimezone(YANGON)
    r = _sched_post(c, sh, lambda b: b["plans"]["plus"].update(price_monthly_mmk=5500), _sched_name("waits"), start,
                    start.date() + timedelta(days=1))
    w = r.json().get("id") if r.status_code == 201 else None
    ctx["ids"].append(w)
    r2 = _sched_post(c, sh, lambda b: b["plans"]["plus"].update(price_yearly_mmk=60000), _sched_name("waits-missed"),
                     start, start.date() + timedelta(days=1))
    m = r2.json().get("id") if r2.status_code == 201 else None
    ctx["ids"].append(m)
    check(r.status_code == 201 and r2.status_code == 201, "schedules: two starts on the blocked prices are scheduled",
          f"{r.status_code} {r.text[:150]} {r2.status_code} {r2.text[:150]}")
    if not (w and m):
        return w
    db.sql("UPDATE plan_schedules SET starts_at = now() - interval '1 minute' WHERE id = ANY(%s)", [w, m])
    _run_schedules(c, sh, s_id)
    rw, rm = _sched(w), _sched(m)
    check(rw.get("status") == "scheduled" and rw.get("error") == want and rm.get("error") == want,
          "schedules: a start that waits shows why in its error and stays scheduled", f"{rw.get('status')} {rw.get('error')}")
    fails = len(_logs(s_id, "plan_schedule_failed"))
    _run_schedules(c, sh, s_id)
    check(_sched(w).get("error") == want and len(_logs(s_id, "plan_schedule_failed")) == fails,
          "schedules: the same waiting reason on the next run changes nothing", str(_sched(w).get("error")))
    db.sql("UPDATE plan_schedules SET starts_at = now() - interval '2 hours', ends_at = now() - interval '1 minute' "
           "WHERE id = %s", m)
    row = _sched_wait(c, sh, s_id, m, ("missed",))
    check(row.get("status") == "missed" and row.get("error") == want, "schedules: a waited-then-missed schedule keeps "
          "the waiting reason, not the server-down one", f"{row.get('status')} {row.get('error')}")
    logs = _logs(s_id, "plan_schedule_missed")
    check(bool(logs) and want in (logs[-1]["details"] or ""), "schedules: and the missed log line says it",
          str(logs[-1:])[:200])
    return w


def _sch_back_to_back(c, sh, s_id, ctx):
    """Two schedules on Pro monthly, the second starting exactly when the first ends, both due in one run: the first
    ends before the second starts, so the second's before is the value from before the first, and after both Pro
    monthly is back where it was (nothing is mistaken for a hand edit)."""
    orig = _plan_value(c, sh, "pro", "price_monthly_mmk")
    start = (datetime.now(UTC) + timedelta(minutes=10)).astimezone(YANGON)
    r = _sched_post(c, sh, lambda b: b["plans"]["pro"].update(price_monthly_mmk=7500), _sched_name("b2b-a"), start,
                    start.date())
    a = r.json() if r.status_code == 201 else {}
    a_end = _parse(a.get("ends_at")) if a else None
    r2 = _sched_post(c, sh, lambda b: b["plans"]["pro"].update(price_monthly_mmk=8000), _sched_name("b2b-b"),
                     a_end.astimezone(YANGON) if a_end else start, a_end.astimezone(YANGON).date() if a_end else None)
    b = r2.json() if r2.status_code == 201 else {}
    ctx["ids"] += [a.get("id"), b.get("id")]
    check(r.status_code == 201 and r2.status_code == 201,
          "schedules: back to back on one field (the second starts at the first's end) is not an overlap",
          f"{r.status_code} {r2.status_code} {r2.text[:200]}")
    if not (a and b):
        return
    _back_date(a["id"])
    row = _sched_wait(c, sh, s_id, a["id"], ("running",))
    check(row.get("status") == "running" and _plan_value(c, sh, "pro", "price_monthly_mmk") == 7500,
          "schedules: the first one runs (Pro monthly 7,500)", str(row.get("status")))
    # the first's end and the second's start fall due together (as after a quiet night or downtime)
    db.sql("UPDATE plan_schedules SET starts_at = CASE WHEN id = %s THEN now() - interval '2 hours' "
           "ELSE now() - interval '1 minute' END, ends_at = CASE WHEN id = %s THEN now() - interval '1 minute' "
           "ELSE ends_at END WHERE id = ANY(%s)", a["id"], a["id"], [a["id"], b["id"]])
    _run_schedules(c, sh, s_id)
    end = time.monotonic() + 30
    while (_sched(a["id"]).get("status") != "ended" or _sched(b["id"]).get("status") != "running") \
            and time.monotonic() < end:
        time.sleep(0.5)
    ra, rb = _sched(a["id"]), _sched(b["id"])
    a_ends = [x for x in _sched_changes(a["id"]) if x["kind"] == "schedule_end"]
    check(ra.get("status") == "ended" and len(a_ends) == 1
          and a_ends[0]["items"] == [{"key": "pro.price_monthly_mmk", "before": 7500, "after": orig}]
          and "changed by hand" not in a_ends[0]["summary"],
          "schedules: the first ends first: Pro monthly back to its value, not called a hand edit",
          f"{ra.get('status')} {str(a_ends)[:300]}")
    check(rb.get("status") == "running" and rb.get("before") == {"pro.price_monthly_mmk": orig}
          and _plan_value(c, sh, "pro", "price_monthly_mmk") == 8000,
          "schedules: then the second starts with before = the value from before the first",
          str({k: rb.get(k) for k in ("status", "before")}))
    db.sql("UPDATE plan_schedules SET ends_at = now() - interval '30 seconds' WHERE id = %s", b["id"])
    row = _sched_wait(c, sh, s_id, b["id"], ("ended",))
    check(row.get("status") == "ended" and _plan_value(c, sh, "pro", "price_monthly_mmk") == orig,
          "schedules: after both end, Pro monthly is back to the original value (no offer price left for good)",
          f"{row.get('status')} {_plan_value(c, sh, 'pro', 'price_monthly_mmk')}")


def _sch_stale_base(c, sh, a_h, ctx):
    """A schedule posted from a page opened before someone's save is refused like a stale PUT /plans."""
    old_head = c.get(PLANS_URL, headers=sh).json()["head_change_id"]
    cap = _plan_value(c, a_h, "plus", "cost_cap_usd")
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=round(cap + 0.1, 2)))
    check(r.status_code == 200 and r.json().get("change_id"), "schedules: admin B saves Plans",
          f"{r.status_code} {r.text[:200]}")
    far = datetime.now(UTC) + timedelta(days=2)
    mutate = lambda b: b["plans"]["pro"]["limits"].update(chat=_other_quota(  # noqa: E731
        b["plans"]["pro"]["limits"]["chat"]))
    n0 = db.sql("SELECT count(*) AS n FROM plan_schedules WHERE name LIKE %s", PREFIX + "%")[0]["n"]
    r = _sched_post(c, sh, mutate, _sched_name("stale"), far, base_change_id=old_head)
    detail = r.json().get("detail") if r.status_code == 409 else {}
    check(r.status_code == 409 and _code(r) == "changed_since"
          and detail.get("message", "").startswith("Someone saved Plans since you opened it (")
          and detail["message"].endswith("Reload to see it, then make your change again."),
          "schedules: a schedule posted with an older base_change_id -> 409 changed_since",
          f"{r.status_code} {r.text[:300]}")
    r2 = _sched_post(c, sh, mutate, _sched_name("stale-null"), far, base_change_id=None)
    check(r2.status_code == 409 and _code(r2) == "changed_since",
          "schedules: base_change_id sent as null while a change exists -> 409", f"{r2.status_code} {r2.text[:200]}")
    n1 = db.sql("SELECT count(*) AS n FROM plan_schedules WHERE name LIKE %s", PREFIX + "%")[0]["n"]
    check(n1 == n0, "schedules: a refused stale schedule writes nothing", f"{n0} -> {n1}")
    head = c.get(PLANS_URL, headers=sh).json()["head_change_id"]
    r = _sched_post(c, sh, mutate, _sched_name("fresh"), far, base_change_id=head)
    fresh = r.json().get("id") if r.status_code == 201 else None
    ctx["ids"].append(fresh)
    check(r.status_code == 201, "schedules: with the head as base_change_id -> 201", f"{r.status_code} {r.text[:200]}")
    if fresh:
        c.post(f"{SCHED_URL}/{fresh}/cancel", headers=sh)


def _sch_start_fails(c, sh, s_id, ctx):
    """A start the price rules refuse against the values then: failed with "Didn't start: …", nothing changed."""
    _set_prices(c, sh, plus=(5000, None))
    start = (datetime.now(UTC) + timedelta(minutes=10)).astimezone(YANGON)
    r = _sched_post(c, sh, lambda b: b["plans"]["plus"].update(price_yearly_mmk=60000), _sched_name("nostart"), start,
                    start.date() + timedelta(days=1))
    f = r.json().get("id") if r.status_code == 201 else None
    ctx["ids"].append(f)
    check(r.status_code == 201, "schedules: Plus yearly 60,000 is scheduled while Plus has a monthly price",
          f"{r.status_code} {r.text[:200]}")
    _set_prices(c, sh, plus=(None, None))  # the monthly price goes before the start
    fails0 = len(_logs(s_id, "plan_schedule_failed"))
    _back_date(f)
    row = _sched_wait(c, sh, s_id, f, ("failed",))
    plus = c.get(PLANS_URL, headers=sh).json()["plans"]["plus"]
    check(row.get("status") == "failed" and (row.get("error") or "").startswith("Didn't start: ")
          and "yearly price needs a monthly price" in (row.get("error") or "")
          and plus["price_monthly_mmk"] is None and plus["price_yearly_mmk"] is None and not _sched_changes(f)
          and row.get("before") is None,
          "schedules: a start the price rules refuse -> failed 'Didn't start: …', nothing changed",
          f"{row.get('status')} {row.get('error')}")
    check(len(_logs(s_id, "plan_schedule_failed")) == fails0 + 1, "schedules: the failed start is logged once")


def _sch_missed_endnow_done(c, sh, a_h, mod_h, s_id, a_id, ctx):
    """Missed (end passed before the start), End now with a hand edit kept and named, no last day -> done."""
    far = datetime.now(UTC) + timedelta(days=1)
    missed0 = len(_logs(s_id, "plan_schedule_missed"))  # the waited-then-missed one of _sch_waits is already there
    before = _plan_value(c, sh, "free", "limits", "insight_custom")
    r = _sched_post(c, sh, lambda b: b["plans"]["free"].update(cost_cap_usd=round(b["plans"]["free"]["cost_cap_usd"]
                                                                                   + 0.5, 2)),
                    _sched_name("missed"), far, far.astimezone(YANGON).date())
    m = r.json().get("id") if r.status_code == 201 else None
    ctx["ids"].append(m)
    cap = _plan_value(c, sh, "free", "cost_cap_usd")
    _back_date(m, start=True, end=True)
    row = _sched_wait(c, sh, s_id, m, ("missed",))
    check(row.get("status") == "missed" and row.get("before") is None and row.get("finished_at") is not None
          and _plan_value(c, sh, "free", "cost_cap_usd") == cap and not _sched_changes(m),
          "schedules: past its end before it started -> missed, nothing changed", str(row.get("status")))
    check(len(_logs(s_id, "plan_schedule_missed")) == missed0 + 1, "schedules: logged plan_schedule_missed")

    # End now, as an admin, on a running limits-only schedule; one of its fields was changed by hand meanwhile
    start = (datetime.now(UTC) + timedelta(minutes=2)).astimezone(YANGON)
    plus = c.get(PLANS_URL, headers=a_h).json()["plans"]["plus"]
    chat0, cap0 = plus["limits"]["chat"], plus["cost_cap_usd"]
    chat1, cap1 = _other_quota(chat0), round(cap0 + 1.25, 2)
    r = _sched_post(c, a_h, lambda b: (b["plans"]["plus"]["limits"].update(chat=chat1),
                                       b["plans"]["plus"].update(cost_cap_usd=cap1)),
                    _sched_name("endnow"), start, start.date() + timedelta(days=2))
    e = r.json().get("id") if r.status_code == 201 else None
    ctx["ids"].append(e)
    _back_date(e)
    row = _sched_wait(c, sh, s_id, e, ("running",))
    check(row.get("status") == "running" and _plan_value(c, a_h, "plus", "cost_cap_usd") == cap1,
          "schedules: the admin's limits schedule runs", str(row.get("status")))
    r = c.post(f"{SCHED_URL}/{e}/end-now", headers=mod_h)
    check(r.status_code == 403, "schedules: a moderator can't end one now (403)", r.status_code)
    r = c.post(f"{SCHED_URL}/{e}/end-now")
    check(r.status_code == 401, "schedules: end now unauthenticated -> 401", r.status_code)
    hand = round(cap1 + 0.75, 2)
    r = _put_plans(c, a_h, lambda b: b["plans"]["plus"].update(cost_cap_usd=hand))
    check(r.status_code == 200, "schedules: a hand edit during the window is allowed", f"{r.status_code} {r.text[:200]}")
    # two End nows at once: the row is claimed once
    import threading
    import httpx
    gate, answers = threading.Barrier(2), {}

    def go(i):
        with httpx.Client(base_url=BASE, timeout=60) as cc:
            gate.wait()
            answers[i] = cc.post(f"{SCHED_URL}/{e}/end-now", headers=a_h)

    threads = [threading.Thread(target=go, args=(i,)) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    got = sorted((answers[i].status_code for i in answers), key=int)
    check(got == [200, 409], "schedules: two End nows at once -> one 200, one 409 (claimed once)", str(got))
    r = next((answers[i] for i in answers if answers[i].status_code == 200), answers.get(0))
    row = _sched(e)
    plus = c.get(PLANS_URL, headers=a_h).json()["plans"]["plus"]
    ends = [x for x in _sched_changes(e) if x["kind"] == "schedule_end"]
    check(r is not None and r.status_code == 200 and r.json().get("status") == "ended" and row.get("status") == "ended"
          and plus["limits"]["chat"] == chat0 and plus["cost_cap_usd"] == hand,
          "schedules: End now ends it at once: chat back, the hand-edited cost cap kept",
          f"{r and r.status_code} {r and r.text[:300]} {plus['limits']['chat']} {plus['cost_cap_usd']}")
    check(len(ends) == 1 and [it["key"] for it in ends[0]["items"]] == ["plus.limits.chat"]
          and f"Plus AI cost cap was changed by hand during the offer, so it was left at {hand:g} USD"
          in ends[0]["summary"] and ends[0]["admin_id"] == a_id and row.get("end_change_id") == ends[0]["id"],
          "schedules: the end row puts back only chat, names the kept field, by the admin who pressed End now",
          str(ends)[:400])
    check(len(_logs(a_id, "plan_schedule_ended")) == 1, "schedules: End now logged plan_schedule_ended once")
    r = c.post(f"{SCHED_URL}/{e}/end-now", headers=a_h)
    check(r.status_code == 409 and _code(r) == "not_running", "schedules: End now again -> 409 not_running",
          f"{r.status_code} {r.text[:200]}")

    # no last day: done after its start, the value stays
    start = (datetime.now(UTC) + timedelta(minutes=2)).astimezone(YANGON)
    new = {"mode": "included", "quota": None, "period": None} if before["mode"] != "included" else \
        {"mode": "locked", "quota": None, "period": None}
    r = _sched_post(c, sh, lambda b: b["plans"]["free"]["limits"].update(insight_custom=new), _sched_name("done"),
                    start)
    d = r.json().get("id") if r.status_code == 201 else None
    ctx["ids"].append(d)
    check(r.status_code == 201 and r.json().get("ends_at") is None and r.json().get("last_day") is None,
          "schedules: a schedule with no last day has no end", f"{r.status_code} {r.text[:200]}")
    _back_date(d)
    row = _sched_wait(c, sh, s_id, d, ("done",))
    check(row.get("status") == "done" and row.get("finished_at") is not None
          and _plan_value(c, sh, "free", "limits", "insight_custom") == new,
          "schedules: with no last day it is done after its start and the value stays", str(row.get("status")))
    r = c.post(f"{SCHED_URL}/{d}/end-now", headers=sh)
    check(r.status_code == 409 and _code(r) == "not_running", "schedules: End now on a done one -> 409",
          f"{r.status_code} {r.text[:200]}")


def _sch_list(c, sh, a_h, mod_h, s_email, ctx):
    ids = [i for i in ctx["ids"] if i]
    r = c.get(SCHED_URL, headers=mod_h)
    items = {x["id"]: x for x in r.json().get("items", [])} if r.status_code == 200 else {}
    check(r.status_code == 200 and set(ids) <= set(items) and all(set(x) == SCHED_KEYS for x in items.values()),
          "schedules: a moderator lists the suite's schedules with the spec's keys", f"{r.status_code} {r.text[:300]}")
    p1 = items.get(ctx["p1"]) or {}
    check(p1.get("status") == "ended" and p1.get("created_by_email") != s_email
          and "\u2022" in (p1.get("created_by_email") or "") and p1.get("before") == {"pro.price_monthly_mmk": 8800},
          "schedules: a moderator sees the creator's email masked", str(p1)[:300])
    r = c.get(SCHED_URL, headers=a_h)
    a_p1 = next((x for x in r.json().get("items", []) if x["id"] == ctx["p1"]), {}) if r.status_code == 200 else {}
    check(r.status_code == 200 and a_p1.get("created_by_email") == s_email, "schedules: an admin sees it in full",
          f"{r.status_code}")
    r = c.get(SCHED_URL)
    check(r.status_code == 401, "schedules: GET unauthenticated -> 401", r.status_code)


def _sch_catalogue():
    async def go():
        import job_catalog
        return (job_catalog.describe_for("plan_schedules", {"started": 1, "ended": 0, "missed": 1, "failed": 0}),
                job_catalog.describe_for("plan_schedules", {"started": 0, "ended": 0, "missed": 0, "failed": 0}),
                next(((j.name, j.schedule, j.run_now, j.alert_after) for j in job_catalog.JOBS
                      if j.id == "plan_schedules"), None))
    one, zero, entry = _backend_async(go)
    check(one == ("Started 1, ended 0, missed 1, failed 0", 1),
          "schedules: describe_for one started, one missed -> 'Started 1, ended 0, missed 1, failed 0', 1", str(one))
    check(zero == ("Nothing due", 0), "schedules: describe_for all zeros -> 'Nothing due'", str(zero))
    check(entry == ("Start and end scheduled plan changes", "Every minute", True, 3),
          "schedules: the catalogue entry", str(entry))


def section_schedules():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    plans_snap = None
    sh = None
    try:
        sh, s_id, s_email = _admin(c, made_admins, "super_admin")
        a_h, a_id, a_email = _admin(c, made_admins, "admin")
        mod_h, _mid, _ = _admin(c, made_admins, "moderator")
        plans_snap = c.get(PLANS_URL, headers=sh).json()
        _set_prices(c, sh, pro=(9000, None), plus=(None, None))
        ctx = {"a_email": a_email, "ids": []}
        for step in (lambda: _sch_create(c, sh, a_h, mod_h, s_id, a_id, ctx),
                     lambda: _sch_start(c, sh, a_h, s_id, s_email, ctx),
                     lambda: _sch_end(c, sh, s_id, ctx),
                     lambda: _sch_back_to_back(c, sh, s_id, ctx),
                     lambda: _sch_stale_base(c, sh, a_h, ctx),
                     lambda: _sch_start_fails(c, sh, s_id, ctx),
                     lambda: _sch_missed_endnow_done(c, sh, a_h, mod_h, s_id, a_id, ctx),
                     lambda: _sch_list(c, sh, a_h, mod_h, s_email, ctx),
                     _sch_catalogue):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "schedules: a step runs", repr(e)[:300])
    finally:
        # Nothing of the suite's may start or end after this: switch its schedules off first, then put Plans back
        # through the API (so the server's cache has them too), then delete the rows.
        db.sql("UPDATE plan_schedules SET status = 'cancelled', cancelled_at = now() WHERE name LIKE %s "
               "AND status IN ('scheduled', 'running')", PREFIX + "%")
        if sh is not None and plans_snap is not None and "plans" in plans_snap:
            r = c.put(PLANS_URL, headers=sh, json=_plans_body(plans_snap))
            check(r.status_code == 200, "schedules: Plans are put back", f"{r.status_code} {r.text[:200]}")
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
            "groups": section_groups, "broadcast": section_broadcast, "history": section_history,
            "schedules": section_schedules, "clean": section_clean}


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
