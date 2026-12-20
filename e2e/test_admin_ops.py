"""Admin redesign Step 2, Round C: running the app (docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md).

Sections (named on the command line, all by default):
  records -- every scheduled job run is recorded (job_runs) by the scheduler's listener: the migration's tables and
    checks; submitted / executed / error / manual / max instances / missed events; a failing record write never
    raises; the catalogue's describers and that it matches the scheduler's jobs; the local tick's failures
    (TickResult); runs cut by a restart; the tidy job; and the stub's own every-minute job recorded end to end.
  jobs -- the Background jobs routes (super admin only): the job list with each job's last run, next run and 24 h
    counts, the server facts and the people's local jobs; a job's runs; Run now (202, recorded manual with the admin,
    logged, the schedule resumes; refused 409 for the purge and the insight tick, while running or already asked; 404
    for an unknown job; 503 with no scheduler). Run now is exercised live only on tidy_records and due_broadcasts.
  clean -- no throwaway users, admins, test job records or alert rows are left; keep this section last.

Nothing here races the stub's own scheduler: the listener and the tick are driven in-process with test-only job ids
(e2e-...) the stub's catalogue never schedules; checks assert on their own rows, never on global counts.
"""
import asyncio
import json
import os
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
PREFIX = "ops-"
PW = "secret123"
YANGON = timezone(timedelta(hours=6, minutes=30))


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
    import admin_utils
    email, pw = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com", "ops-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"ops {role}", "email": email,
                          "password": admin_utils.get_password_hash(pw), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    r = c.post("/api/admin/login", json={"email": email, "password": pw})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}, aid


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


def _cleanup(made_users, made_admins):
    if made_users:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
        db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", made_admins)


def _code(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return None
    return d.get("code") if isinstance(d, dict) else None


def _detail(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def _outbox_len():
    """How many lines the stub's outbox holds now (read the new ones later with _outbox_lines)."""
    if not os.path.exists(OUTBOX):
        return 0
    with open(OUTBOX, encoding="utf-8") as f:
        return sum(1 for _ in f)


def _outbox_lines(kind, since_line=0):
    """The outbox records of `kind` written after the first `since_line` lines."""
    out = []
    if not os.path.exists(OUTBOX):
        return out
    with open(OUTBOX, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i < since_line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("kind") == kind:
                out.append(rec)
    return out


def _refused(query, *params):
    """The error class name when the database refuses the statement, else None (it was accepted)."""
    try:
        db.sql(query, *params)
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
    return None


def _test_job_id():
    return f"e2e-{uuid.uuid4().hex[:12]}"


def _runs_of(job_id):
    return db.sql("SELECT * FROM job_runs WHERE job_id = %s ORDER BY started_at", job_id)


# --------------------------------------------------------------------------------------------------------- records
def _records_schema():
    tables = {r["t"] for r in db.sql(
        "SELECT table_name AS t FROM information_schema.tables WHERE table_name IN "
        "('job_runs', 'alert_events', 'server_starts')")}
    check(tables == {"job_runs", "alert_events", "server_starts"},
          "records: the migration made job_runs, alert_events and server_starts", str(sorted(tables)))
    cols = {r["column_name"]: r for r in db.sql(
        "SELECT column_name, is_nullable, column_default FROM information_schema.columns "
        "WHERE table_name = 'admins' AND column_name IN ('alert_email', 'summary_email')")}
    check(set(cols) == {"alert_email", "summary_email"}
          and all(c["is_nullable"] == "NO" and "false" in (c["column_default"] or "") for c in cols.values()),
          "records: admins has alert_email and summary_email, not null, default false", str(cols))
    if tables != {"job_runs", "alert_events", "server_starts"}:
        return
    jid = _test_job_id()
    ok_id = uuid.uuid4().hex
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status) VALUES (%s, %s, now(), 'running')",
                   ok_id, jid) is None,
          "records: a running job_runs row is accepted (trigger defaults to schedule)")
    row = db.sql("SELECT trigger, problems FROM job_runs WHERE id = %s", ok_id)
    check(row and row[0]["trigger"] == "schedule" and row[0]["problems"] == 0,
          "records: trigger defaults to 'schedule' and problems to 0", str(row))
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status) VALUES (%s, %s, now(), 'bad')",
                   uuid.uuid4().hex, jid) == "CheckViolation",
          "records: job_runs refuses the status 'bad'")
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status, trigger) VALUES (%s, %s, now(), 'ok', 'x')",
                   uuid.uuid4().hex, jid) == "CheckViolation",
          "records: job_runs refuses the trigger 'x'")
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status, summary) VALUES (%s, %s, now(), 'ok', %s)",
                   uuid.uuid4().hex, jid, "s" * 201) == "CheckViolation",
          "records: job_runs refuses a 201-character summary")
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status, summary) VALUES (%s, %s, now(), 'ok', %s)",
                   uuid.uuid4().hex, jid, "s" * 200) is None,
          "records: job_runs accepts a 200-character summary")
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status, error) VALUES (%s, %s, now(), 'failed', %s)",
                   uuid.uuid4().hex, jid, "e" * 501) == "CheckViolation",
          "records: job_runs refuses a 501-character error")
    check(_refused("INSERT INTO job_runs (id, job_id, started_at, status, problems) VALUES (%s, %s, now(), 'ok', -1)",
                   uuid.uuid4().hex, jid) == "CheckViolation",
          "records: job_runs refuses negative problems")
    db.sql("DELETE FROM job_runs WHERE job_id = %s", jid)

    key = _test_job_id()
    ins = ("INSERT INTO alert_events (id, rule, key, label, once, opened_at, resolved_at) "
           "VALUES (%s, 'job_failed', %s, 'E2E', %s, now(), %s)")
    first = uuid.uuid4().hex
    check(_refused(ins, first, key, False, None) is None, "records: an open alert row is accepted")
    check(_refused(ins, uuid.uuid4().hex, key, False, None) == "UniqueViolation",
          "records: a second open (not once) alert row for the same rule and key is refused")
    check(_refused(ins, uuid.uuid4().hex, key, True, datetime.now(UTC)) is None
          and _refused(ins, uuid.uuid4().hex, key, True, datetime.now(UTC)) == "UniqueViolation",
          "records: one 'once' row per rule and key; a second is refused")
    db.sql("UPDATE alert_events SET resolved_at = now() WHERE id = %s", first)
    check(_refused(ins, uuid.uuid4().hex, key, False, None) is None,
          "records: once the first is resolved a new open row for the same rule and key is accepted")
    row = db.sql("SELECT once, sent_count, last_sent_at, value FROM alert_events WHERE id = %s", first)
    check(row and row[0]["once"] is False and row[0]["sent_count"] == 0 and row[0]["last_sent_at"] is None
          and row[0]["value"] is None, "records: alert_events defaults once false, sent_count 0", str(row))
    db.sql("DELETE FROM alert_events WHERE key = %s", key)


def _records_listener():
    ids = {k: _test_job_id() for k in ("ok", "err", "manual", "skip", "missed", "dbfail", "nostart")}

    async def go():
        import logging
        import job_events
        from apscheduler.events import (EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MAX_INSTANCES,
                                        EVENT_JOB_MISSED, EVENT_JOB_SUBMITTED, JobExecutionEvent,
                                        JobSubmissionEvent)
        from sql import job_runs as jr
        now = datetime.now(UTC)
        out = {}

        def sub(jid, code=EVENT_JOB_SUBMITTED):
            job_events.on_event(JobSubmissionEvent(code, jid, "default", [now]))

        def done(jid, code, **kw):
            job_events.on_event(JobExecutionEvent(code, jid, "default", now, **kw))

        sub(ids["ok"])
        out["running_during"] = job_events.running(ids["ok"])
        done(ids["ok"], EVENT_JOB_EXECUTED, retval=3)
        out["running_after"] = job_events.running(ids["ok"])

        sub(ids["err"])
        done(ids["err"], EVENT_JOB_ERROR, exception=ValueError("bad for x@example.com and sk-abcdefghijklmnop"))

        job_events.request_manual(ids["manual"], "e2e-admin-1")
        sub(ids["manual"])
        done(ids["manual"], EVENT_JOB_EXECUTED, retval=0)

        sub(ids["skip"], EVENT_JOB_MAX_INSTANCES)

        sub(ids["missed"])
        done(ids["missed"], EVENT_JOB_MISSED)

        done(ids["nostart"], EVENT_JOB_EXECUTED, retval=1)
        await job_events.drain()

        # A record write that fails: logged, never raised out of the listener or drain.
        logs = []

        class Keep(logging.Handler):
            def emit(self, record):
                logs.append(record.getMessage())
        log, keep = logging.getLogger("job_events"), Keep()
        log.addHandler(keep)
        log.propagate = False
        orig = jr.start

        async def boom(*a, **k):
            raise RuntimeError("database down")
        jr.start = boom
        try:
            sub(ids["dbfail"])
            done(ids["dbfail"], EVENT_JOB_EXECUTED, retval=1)
            await job_events.drain()
            out["dbfail"] = "no exception"
        except Exception as e:  # noqa: BLE001
            out["dbfail"] = repr(e)
        finally:
            jr.start = orig
            log.removeHandler(keep)
            log.propagate = True
        out["dbfail_logs"] = len(logs)
        out["clean"] = job_events.clean_error(ValueError("mail me at someone.else@example.org " + "z" * 400))
        return out

    try:
        out = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "records: the listener runs in-process", repr(e)[:300])
        return
    r = _runs_of(ids["ok"])
    check(len(r) == 1 and r[0]["status"] == "ok" and r[0]["finished_at"] is not None
          and r[0]["trigger"] == "schedule" and r[0]["triggered_by"] is None and r[0]["problems"] == 0
          and r[0]["summary"] == "Done",
          "records: submitted then executed -> one row, ok, finished, trigger schedule, problems 0", str(r))
    check(r and isinstance(r[0]["detail"], dict) and isinstance(r[0]["detail"].get("duration_ms"), int)
          and r[0]["detail"]["duration_ms"] >= 0,
          "records: the run keeps its duration (detail.duration_ms, from a monotonic clock)", str(r and r[0]["detail"]))
    check(out["running_during"] is True and out["running_after"] is False,
          "records: running() is true between submission and finish, false after", str(out))
    r = _runs_of(ids["err"])
    err = (r[0]["error"] or "") if r else ""
    check(len(r) == 1 and r[0]["status"] == "failed" and err.startswith("ValueError:")
          and "x@example.com" not in err and "example.com" not in err and "sk-abcdefghijklmnop" not in err
          and r[0]["finished_at"] is not None,
          "records: an error event -> failed, error 'ValueError: ...' with the email masked and the key redacted",
          str(r))
    r = _runs_of(ids["manual"])
    check(len(r) == 1 and r[0]["trigger"] == "manual" and r[0]["triggered_by"] == "e2e-admin-1"
          and r[0]["status"] == "ok",
          "records: request_manual then a submission -> trigger manual, triggered_by the admin", str(r))
    r = _runs_of(ids["skip"])
    check(len(r) == 1 and r[0]["status"] == "skipped" and r[0]["summary"] == "Still running from before"
          and r[0]["finished_at"] is not None,
          "records: a max-instances event -> one skipped row, 'Still running from before'", str(r))
    r = _runs_of(ids["missed"])
    check(len(r) == 1 and r[0]["status"] == "missed" and r[0]["finished_at"] is not None,
          "records: a missed event after a submission -> that row becomes missed", str(r))
    r = _runs_of(ids["nostart"])
    check(len(r) == 1 and r[0]["status"] == "ok",
          "records: an executed event with no submission seen is still recorded", str(r))
    check(out["dbfail"] == "no exception" and out["dbfail_logs"] >= 1 and not _runs_of(ids["dbfail"]),
          "records: a failing record write is logged and never raised out of on_event or drain", str(out))
    c = out["clean"]
    check(c.startswith("ValueError: ") and "someone.else" not in c and "example.org" not in c
          and "•••@•••" in c and len(c) <= 200,
          "records: clean_error masks emails and keeps at most 200 characters", c)


def _records_catalogue():
    async def go():
        import job_catalog
        import scheduler
        import tidy
        from local_jobs import TickResult
        out = {
            "bc": job_catalog.describe_for("due_broadcasts", {"missed": 1, "stuck": 0, "sent": 2, "failed": 0}),
            "bc0": job_catalog.describe_for("due_broadcasts", {"missed": 0, "stuck": 0, "sent": 0, "failed": 0}),
            "exp0": job_catalog.describe_for("expire_paid_plans", 0),
            "exp2": job_catalog.describe_for("expire_paid_plans", 2),
            "sent": job_catalog.describe_for("send_trial_reminders", 9),
            "removed": job_catalog.describe_for("stale_devices", 27),
            "stuck": job_catalog.describe_for("custom_insight_sweeper", 1),
            "tick": job_catalog.describe_for("local_jobs_tick", TickResult({"a": 2}, failed={"a": 1})),
            "tick_plain": job_catalog.describe_for("local_jobs_tick", {"a": 2}),
            "unknown": job_catalog.describe_for("nope", 5),
            "odd": job_catalog.describe_for("expire_paid_plans", None),
            "catalogue": {j.id: (j.name, j.schedule, j.run_now, j.alert_after) for j in job_catalog.JOBS},
            "by_id": job_catalog.by_id("tidy_records") is not None and job_catalog.by_id("nope") is None,
        }
        s = scheduler.start_scheduler()
        try:
            jobs = {j.id: j for j in s.get_jobs()}
            out["current"] = scheduler.current() is s
            t = jobs.get("tidy_records")
            yangon = s.timezone
            at = datetime(2026, 12, 20, 3, 0, tzinfo=yangon)
            out["jobs"] = sorted(jobs)
            out["tidy"] = t and (t.func is tidy.tidy_records, t.name, t.misfire_grace_time, bool(t.coalesce),
                                 t.max_instances, t.trigger.get_next_fire_time(None, at) == at.replace(minute=25),
                                 str(yangon))
            out["listener"] = len(getattr(s, "_listeners", []))
        finally:
            s.shutdown(wait=False)
        return out

    try:
        out = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "records: the catalogue and the scheduler load in-process", repr(e)[:300])
        return
    check(out["bc"] == ("Sent 2, missed 1, failed 0", 1),
          "records: due_broadcasts with one missed -> 'Sent 2, missed 1, failed 0', problems 1", str(out["bc"]))
    check(out["bc0"] == ("Nothing due", 0), "records: due_broadcasts with nothing to do -> 'Nothing due'",
          str(out["bc0"]))
    check(out["exp0"] == ("Nothing due", 0), "records: describe_for('expire_paid_plans', 0) == ('Nothing due', 0)",
          str(out["exp0"]))
    check(out["exp2"] == ("2 moved to Free", 0) and out["sent"] == ("9 sent", 0)
          and out["removed"] == ("27 removed", 0) and out["stuck"] == ("1 stuck", 0),
          "records: counts read '2 moved to Free', '9 sent', '27 removed', '1 stuck'",
          str((out["exp2"], out["sent"], out["removed"], out["stuck"])))
    check(out["tick"] == ("2 runs, 1 failed", 1) and out["tick_plain"] == ("2 runs, 0 failed", 0),
          "records: a local tick counts its failed subjects as problems (0 when the result has no .failed)",
          str((out["tick"], out["tick_plain"])))
    check(out["unknown"] == ("Done", 0) and out["odd"] == ("Done", 0),
          "records: an unknown job or an odd result -> ('Done', 0)", str((out["unknown"], out["odd"])))
    expected = {"local_jobs_tick", "local_insights_tick", "expire_paid_plans", "send_trial_reminders",
                "send_plan_renewal_reminders", "sign_in_reminders", "stale_devices", "custom_insight_sweeper",
                "due_broadcasts", "purge_held_accounts", "tidy_records"}
    cat = out["catalogue"]
    check(set(cat) == expected and set(out["jobs"]) == expected,
          "records: every scheduled job has a catalogue entry and every catalogue entry is scheduled",
          f"catalogue {sorted(cat)} scheduler {out['jobs']}")
    check(all(cat[j][2] is False for j in ("purge_held_accounts", "local_insights_tick"))
          and all(cat[j][2] is True for j in expected - {"purge_held_accounts", "local_insights_tick"}),
          "records: Run now is offered for every job but the purge and the insight tick", str(cat))
    check(cat.get("due_broadcasts", (0, 0, 0, 0))[3] == 3 and cat.get("custom_insight_sweeper", (0, 0, 0, 0))[3] == 3
          and all(cat[j][3] == 1 for j in expected - {"due_broadcasts", "custom_insight_sweeper"} if j in cat),
          "records: alert_after is 3 for the every-minute and every-5-minute jobs, 1 for the others", str(cat))
    check(cat.get("due_broadcasts", ("",))[0] == "Send scheduled broadcasts"
          and cat.get("due_broadcasts", ("", ""))[1] == "Every minute"
          and cat.get("expire_paid_plans", ("", ""))[1] == "Hourly at :05"
          and cat.get("stale_devices", ("", ""))[1] == "Daily at 3:15 AM"
          and cat.get("tidy_records", ("",))[0] == "Tidy old job records and alerts",
          "records: the catalogue carries the design's plain names and schedules", str(cat))
    check(out["by_id"] is True, "records: by_id finds a job and answers None for an unknown id")
    check(out["tidy"] and out["tidy"][:6] == (True, "Tidy old job records and alerts", 6 * 3600, True, 1, True)
          and "Yangon" in out["tidy"][6],
          "records: tidy_records is scheduled daily at 03:25 Yangon, 6 h grace, coalesced, one at a time",
          str(out["tidy"]))
    check(out["current"] is True and out["listener"] >= 1,
          "records: scheduler.current() is the started scheduler and the listener is registered",
          str((out["current"], out["listener"])))


def _records_tick(c, made):
    a, b = _person(c, made, "tick-a"), _person(c, made, "tick-b")
    fake_id = _test_job_id()

    async def go():
        import local_jobs
        from datetime import time as dtime
        from sql import local_job_runs as runs_db
        stubenv.patch_loaded_modules()
        orig_p = runs_db.person_subjects
        calls = []

        async def handler(subject_id, today, tz):
            calls.append(subject_id)
            if subject_id == a["id"]:
                raise RuntimeError("e2e handler fails for this person")

        async def only_ours():
            return [s for s in await orig_p() if s[0] in (a["id"], b["id"])]
        fake = local_jobs.LocalJob(fake_id, dtime(0, 0), "person", handler)
        runs_db.person_subjects = only_ours
        try:
            res = await local_jobs.run_due_local_jobs(datetime.now(UTC), jobs=[fake])
            return {"res": res, "plain": dict(res), "failed": getattr(res, "failed", None),
                    "type": type(res).__name__, "eq": res == {fake_id: 1}, "calls": sorted(calls)}
        finally:
            runs_db.person_subjects = orig_p
            db.sql("DELETE FROM local_job_runs WHERE job = %s", fake_id)

    try:
        out = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "records: the local tick runs in-process", repr(e)[:300])
        return
    check(out["eq"] and out["plain"] == {fake_id: 1} and isinstance(out["res"], dict),
          "records: the tick still answers a dict equal to the plain per-job counts", str(out))
    check(out["failed"] == {fake_id: 1} and out["type"] == "TickResult",
          "records: the tick's result carries .failed with the one subject that failed", str(out))
    check(out["calls"] == sorted([a["id"], b["id"]]), "records: both test people were run", str(out["calls"]))
    check(not db.sql("SELECT 1 FROM local_job_runs WHERE job = %s", fake_id),
          "records: the fake job's claims were deleted")


def _records_interrupted_and_tidy():
    jid = _test_job_id()
    now = datetime.now(UTC)
    old_run, new_run = uuid.uuid4().hex, uuid.uuid4().hex
    db.sql("INSERT INTO job_runs (id, job_id, started_at, status) VALUES (%s, %s, %s, 'running')",
           old_run, jid, now - timedelta(hours=2))
    db.sql("INSERT INTO job_runs (id, job_id, started_at, status) VALUES (%s, %s, %s, 'running')",
           new_run, jid, now - timedelta(minutes=30))
    stale, fresh = uuid.uuid4().hex, uuid.uuid4().hex
    db.sql("INSERT INTO job_runs (id, job_id, started_at, finished_at, status) VALUES (%s, %s, %s, %s, 'ok')",
           stale, jid, now - timedelta(days=15), now - timedelta(days=15))
    db.sql("INSERT INTO job_runs (id, job_id, started_at, finished_at, status) VALUES (%s, %s, %s, %s, 'ok')",
           fresh, jid, now - timedelta(days=13), now - timedelta(days=13))
    akey = _test_job_id()
    old_alert, young_alert, open_alert = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    ins = ("INSERT INTO alert_events (id, rule, key, label, once, opened_at, resolved_at) "
           "VALUES (%s, %s, %s, 'E2E', true, %s, %s)")
    db.sql(ins, old_alert, "job_failed", akey, now - timedelta(days=100), now - timedelta(days=91))
    db.sql(ins, young_alert, "disk_low", akey, now - timedelta(days=100), now - timedelta(days=89))
    db.sql("INSERT INTO alert_events (id, rule, key, label, opened_at) VALUES (%s, 'email_failing', %s, 'E2E', %s)",
           open_alert, akey, now - timedelta(days=200))

    async def go():
        import tidy
        from sql import job_runs as jr
        n = await jr.mark_interrupted(now - timedelta(hours=1))
        deleted = await tidy.tidy_records(now)
        return n, deleted

    try:
        n, deleted = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "records: mark_interrupted and tidy_records run in-process", repr(e)[:300])
        return
    rows = {r["id"]: r for r in _runs_of(jid)}
    o = rows.get(old_run, {})
    check(o.get("status") == "interrupted" and o.get("finished_at") is not None
          and o.get("summary") == "The server restarted during this run" and n >= 1,
          "records: mark_interrupted turns a running row started before the restart into interrupted", str(o))
    check(rows.get(new_run, {}).get("status") == "running",
          "records: mark_interrupted leaves a run started after that moment running", str(rows.get(new_run)))
    check(stale not in rows and fresh in rows and isinstance(deleted, int) and deleted >= 2,
          "records: tidy_records deletes a 15-day-old run and keeps a 13-day-old one", f"{sorted(rows)} {deleted}")
    alerts = {r["id"] for r in db.sql("SELECT id FROM alert_events WHERE key = %s", akey)}
    check(alerts == {young_alert, open_alert},
          "records: tidy_records deletes alerts resolved over 90 days ago, keeps younger and open ones", str(alerts))
    starts = db.sql("SELECT count(*) AS n FROM server_starts")[0]["n"]
    check(starts <= 50, "records: tidy_records keeps at most the newest 50 server starts", str(starts))


def _records_server_start():
    import subprocess
    head = None
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        head = ScriptDirectory.from_config(Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).get_current_head()
    except Exception as e:  # noqa: BLE001
        check(False, "records: the Alembic head is readable", repr(e)[:200])
    rows = db.sql("SELECT * FROM server_starts ORDER BY started_at DESC LIMIT 1")
    try:
        git_head = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=stubenv.BACKEND, capture_output=True,
                                  text=True, timeout=20).stdout.strip()
    except Exception:  # noqa: BLE001
        git_head = None
    check(bool(rows) and rows[0]["migration"] == head and rows[0]["commit"]
          and (git_head is None or rows[0]["commit"] == git_head),
          "records: the stub's start is recorded with the database migration and the checkout's commit",
          f"{rows} head {head} git {git_head}")

    async def go():
        import server_info
        return server_info.commit()
    try:
        commit = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        commit = repr(e)
    check(isinstance(commit, str) and (git_head is None or commit == git_head),
          "records: server_info.commit() reads the short hash from the .git files", f"{commit} vs {git_head}")


def _records_live():
    """The stub's own every-minute broadcast job, recorded through the listener within 70 s."""
    began = datetime.now(UTC)
    deadline = time.monotonic() + 75
    rows = []
    while time.monotonic() < deadline:
        rows = db.sql("SELECT * FROM job_runs WHERE job_id = 'due_broadcasts' AND started_at > %s "
                      "AND status = 'ok' ORDER BY started_at DESC", began)
        if rows:
            break
        time.sleep(2)
    r = rows[0] if rows else {}
    check(bool(rows) and r.get("trigger") == "schedule" and r.get("finished_at") is not None
          and isinstance(r.get("summary"), str) and r.get("problems") == 0,
          "records: the stub's due_broadcasts run is recorded ok within 70 s (trigger schedule, a summary)",
          str(r)[:300])


def section_records():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users = []
    try:
        _records_schema()
        _records_listener()
        _records_catalogue()
        _records_tick(c, made_users)
        _records_interrupted_and_tidy()
        _records_server_start()
        _records_live()
    finally:
        try:
            db.sql("DELETE FROM job_runs WHERE job_id LIKE %s", "e2e-%")
            db.sql("DELETE FROM alert_events WHERE key LIKE %s", "e2e-%")
            db.sql("DELETE FROM local_job_runs WHERE job LIKE %s", "e2e-%")
        except Exception as e:  # noqa: BLE001 - before the migration the tables are missing
            print(f"(cleanup of test records skipped: {type(e).__name__})")
        _cleanup(made_users, [])


# ------------------------------------------------------------------------------------------------------------ jobs
JOBS_URL = "/api/admin/jobs"
NOT_RUNNABLE = ("purge_held_accounts", "local_insights_tick")


def _iso(value):
    """An answer's ISO time as an aware datetime (None when missing or unreadable)."""
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def _jobs_roles(c, mod_h, adm_h):
    for role, h in (("moderator", mod_h), ("admin", adm_h)):
        r1 = c.get(JOBS_URL, headers=h)
        r2 = c.get(f"{JOBS_URL}/tidy_records/runs", headers=h)
        r3 = c.post(f"{JOBS_URL}/tidy_records/run", headers=h)
        check(r1.status_code == 403 and r2.status_code == 403 and r3.status_code == 403,
              f"jobs: a {role} is refused 403 on the list, the runs and Run now",
              str((r1.status_code, r2.status_code, r3.status_code)))
    r1 = c.get(JOBS_URL)
    r2 = c.get(f"{JOBS_URL}/tidy_records/runs")
    r3 = c.post(f"{JOBS_URL}/tidy_records/run")
    check(all(r.status_code in (401, 403) for r in (r1, r2, r3)),
          "jobs: no token is refused on the list, the runs and Run now",
          str((r1.status_code, r2.status_code, r3.status_code)))


def _jobs_list(c, sh):
    import job_catalog
    deadline = time.monotonic() + 75
    while True:  # right after a fresh stub start the every-minute job may not have run yet
        r = c.get(JOBS_URL, headers=sh)
        body = r.json() if r.status_code == 200 else {}
        jobs = {j.get("id"): j for j in body.get("jobs") or []}
        if r.status_code != 200 or (jobs.get("due_broadcasts") or {}).get("last_run") or time.monotonic() > deadline:
            break
        time.sleep(3)
    check(r.status_code == 200, "jobs: a super admin reads the job list", f"{r.status_code} {r.text[:200]}")
    if r.status_code != 200:
        return
    listed = [j.get("id") for j in body.get("jobs") or []]
    cat = {j.id: j for j in job_catalog.JOBS}
    check(sorted(listed) == sorted(cat) and len(listed) == len(set(listed)),
          "jobs: every catalogue job is listed once", str(listed))
    check(all(jobs[i].get("name") == cat[i].name and jobs[i].get("schedule") == cat[i].schedule
              for i in cat if i in jobs),
          "jobs: each job carries the catalogue's name and schedule")
    keys = {"id", "name", "schedule", "run_now", "running", "next_run_at", "last_run", "runs_24h", "failed_24h"}
    check(all(keys <= set(j) for j in jobs.values()), "jobs: each job has the spec's fields",
          str([sorted(j) for j in jobs.values()][:1]))
    check(all(isinstance(j.get("runs_24h"), int) and isinstance(j.get("failed_24h"), int)
              and isinstance(j.get("running"), bool) for j in jobs.values()),
          "jobs: runs_24h and failed_24h are counts, running a yes/no")
    now = datetime.now(UTC)
    bc = jobs.get("due_broadcasts") or {}
    last = bc.get("last_run") or {}
    check(last.get("status") in ("ok", "running"),
          "jobs: due_broadcasts' last run is ok or running", str(last)[:300])
    lkeys = {"id", "started_at", "finished_at", "status", "trigger", "summary", "problems", "duration_ms", "error"}
    check(lkeys <= set(last), "jobs: last_run has the spec's fields", str(sorted(last)))
    nxt = _iso(bc.get("next_run_at"))
    check(nxt is not None and -5 <= (nxt - now).total_seconds() <= 70,
          "jobs: due_broadcasts' next run is within 70 s", str(bc.get("next_run_at")))
    nxt = _iso((jobs.get("local_jobs_tick") or {}).get("next_run_at"))
    check(nxt is not None and -5 <= (nxt - now).total_seconds() <= 15 * 60 + 5,
          "jobs: local_jobs_tick's next run is within 15 minutes",
          str((jobs.get("local_jobs_tick") or {}).get("next_run_at")))
    check(all((jobs.get(i) or {}).get("run_now") is False for i in NOT_RUNNABLE)
          and (jobs.get("tidy_records") or {}).get("run_now") is True
          and all((jobs.get(i) or {}).get("run_now") is True for i in cat if i not in NOT_RUNNABLE),
          "jobs: Run now is offered for every job but the purge and the insight tick",
          str({i: (jobs.get(i) or {}).get("run_now") for i in cat}))

    server = body.get("server") or {}
    check(isinstance(server.get("commit"), str) and server.get("commit")
          and server.get("scheduler_running") is True and _iso(server.get("started_at")) is not None,
          "jobs: server has the commit, a start time and the scheduler running", str(server))

    local = body.get("local_jobs") or []
    by_id = {row.get("id"): row for row in local}
    t = c.get("/api/admin/tunables", headers=sh).json().get("settings") or []
    setting = {s["key"]: s["value"] for s in t}
    reminders = setting.get("reminders_time")
    check(len(local) == 9 and len(by_id) == 9, "jobs: local_jobs has 9 rows", str([row.get("id") for row in local]))
    check(all(by_id.get(i, {}).get("time") == reminders for i in
              ("goal_deadline_reminders", "budget_ending_reminders", "payment_reminders", "budget_now_active"))
          and isinstance(reminders, str) and len(reminders) == 5,
          "jobs: the reminder rows show the reminders_time setting as HH:MM",
          f"{reminders} {[by_id.get(i, {}).get('time') for i in ('goal_deadline_reminders', 'budget_now_active')]}")
    check(by_id.get("unusual_spending", {}).get("time") == setting.get("unusual_spending_time")
          and by_id.get("budget_rollovers", {}).get("time") == "00:30"
          and by_id.get("recurring_transactions", {}).get("time") == "06:00",
          "jobs: unusual spending follows its setting; rollovers 00:30 and repeats 06:00 are fixed",
          str({i: by_id.get(i, {}).get("time") for i in ("unusual_spending", "budget_rollovers",
                                                           "recurring_transactions")}))
    check(by_id.get("weekly_insights", {}).get("day") == "Monday"
          and by_id.get("monthly_insights", {}).get("day") == "1st"
          and by_id.get("payment_reminders", {}).get("day") is None
          and by_id.get("weekly_insights", {}).get("time") == setting.get("weekly_report_time"),
          "jobs: the weekly insight reads Monday, the monthly the 1st, daily jobs no day",
          str({i: (by_id.get(i, {}).get("day"), by_id.get(i, {}).get("time"))
               for i in ("weekly_insights", "monthly_insights", "payment_reminders")}))
    check(all(isinstance(row.get("name"), str) and row.get("name") and isinstance(row.get("done_24h"), int)
              and isinstance(row.get("failed_24h"), int) for row in local),
          "jobs: each local job has a name and done / failed counts for 24 h", str(local[:2]))


def _jobs_local_counts(c, sh):
    """done_24h counts local_job_runs rows done in the last 24 h; failed_24h sums the ticks' detail.failed."""
    def counts():
        rows = (c.get(JOBS_URL, headers=sh).json().get("local_jobs") or [])
        return {row["id"]: (row["done_24h"], row["failed_24h"]) for row in rows}
    before = counts()
    subject = f"e2e-{uuid.uuid4().hex[:8]}"
    today = datetime.now(UTC).date()
    db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, claimed_at, done_at) "
           "VALUES ('payment_reminders', %s, %s, now(), now()), ('payment_reminders', %s, %s, now(), NULL), "
           "('payment_reminders', %s, %s, now() - interval '2 days', now() - interval '2 days')",
           subject, today, subject + "b", today, subject + "c", today - timedelta(days=2))
    run_id = uuid.uuid4().hex
    db.sql("INSERT INTO job_runs (id, job_id, started_at, finished_at, status, detail) "
           "VALUES (%s, 'local_jobs_tick', now(), now(), 'problem', %s::jsonb)",
           run_id, json.dumps({"ran": {"payment_reminders": 0}, "failed": {"payment_reminders": 2}}))
    try:
        after = counts()
        b, a = before.get("payment_reminders", (0, 0)), after.get("payment_reminders", (0, 0))
        # The two reads are a moment apart; only ours (one done today, 2 failures) changes the figures.
        check(a[0] - b[0] == 1 and a[1] - b[1] >= 2,
              "jobs: done_24h counts a run done today (not an unfinished or 2-day-old one); failed_24h adds the "
              "ticks' failures", f"before {b} after {a}")
    finally:
        db.sql("DELETE FROM local_job_runs WHERE subject_id LIKE %s", subject + "%")
        db.sql("DELETE FROM job_runs WHERE id = %s", run_id)


def _jobs_runs(c, sh):
    r = c.get(f"{JOBS_URL}/tidy_records/runs?limit=5", headers=sh)
    items = r.json().get("items") if r.status_code == 200 else None
    check(r.status_code == 200 and isinstance(items, list) and len(items) <= 5,
          "jobs: GET /tidy_records/runs?limit=5 answers a list of at most 5", f"{r.status_code} {r.text[:200]}")
    r = c.get(f"{JOBS_URL}/due_broadcasts/runs?limit=3", headers=sh)
    items = r.json().get("items") if r.status_code == 200 else []
    starts = [_iso(i.get("started_at")) for i in items]
    check(r.status_code == 200 and 1 <= len(items) <= 3 and all(starts)
          and starts == sorted(starts, reverse=True) and all(i.get("job_id") == "due_broadcasts" for i in items),
          "jobs: a job's runs come newest first", str(items)[:300])
    r = c.get(f"{JOBS_URL}/nope/runs", headers=sh)
    check(r.status_code == 404 and _code(r) == "job_not_found", "jobs: runs of an unknown job -> 404 job_not_found",
          f"{r.status_code} {r.text[:200]}")
    r0 = c.get(f"{JOBS_URL}/tidy_records/runs?limit=0", headers=sh)
    r1 = c.get(f"{JOBS_URL}/tidy_records/runs?limit=101", headers=sh)
    check(r0.status_code == 422 and r1.status_code == 422, "jobs: limit 0 and 101 -> 422",
          str((r0.status_code, r1.status_code)))


def _jobs_refused(c, sh, sid):
    for job_id in NOT_RUNNABLE:
        r = c.post(f"{JOBS_URL}/{job_id}/run", headers=sh)
        check(r.status_code == 409 and _code(r) == "job_not_runnable",
              f"jobs: Run now of {job_id} -> 409 job_not_runnable", f"{r.status_code} {r.text[:200]}")
    r = c.post(f"{JOBS_URL}/nope/run", headers=sh)
    check(r.status_code == 404 and _code(r) == "job_not_found", "jobs: Run now of an unknown job -> 404",
          f"{r.status_code} {r.text[:200]}")
    manual = db.sql("SELECT 1 FROM job_runs WHERE job_id = ANY(%s) AND trigger = 'manual'", list(NOT_RUNNABLE))
    logs = db.sql("SELECT 1 FROM admin_action_logs WHERE admin_id = %s AND action = 'job_run_now'", sid)
    check(not manual and not logs, "jobs: a refused Run now runs nothing and logs nothing", str((manual, logs)))


def _wait_manual(job_id, sid, began, seconds=30):
    deadline = time.monotonic() + seconds
    rows = []
    while time.monotonic() < deadline:
        rows = db.sql("SELECT * FROM job_runs WHERE job_id = %s AND trigger = 'manual' AND started_at >= %s "
                      "AND status <> 'running' ORDER BY started_at DESC", job_id, began)
        if rows:
            break
        time.sleep(1)
    return rows


def _jobs_run_now(c, sh, sid):
    began = datetime.now(UTC) - timedelta(seconds=1)
    r = c.post(f"{JOBS_URL}/tidy_records/run", headers=sh)
    check(r.status_code == 202 and r.json() == {"started": True}, "jobs: Run now of tidy_records -> 202 started",
          f"{r.status_code} {r.text[:200]}")
    rows = _wait_manual("tidy_records", sid, began)
    run = rows[0] if rows else {}
    check(len(rows) == 1 and run.get("triggered_by") == sid and run.get("status") in ("ok", "problem")
          and run.get("finished_at") is not None,
          "jobs: the run is recorded within 30 s: trigger manual, by the super admin, finished",
          str(rows)[:300])
    logs = db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s AND action = 'job_run_now'", sid)
    check(len(logs) == 1 and logs[0]["details"] == "Tidy old job records and alerts",
          "jobs: one job_run_now log row naming the job", str(logs))
    body = c.get(JOBS_URL, headers=sh).json()
    tidy = next((j for j in body.get("jobs") or [] if j.get("id") == "tidy_records"), {})
    nxt = _iso(tidy.get("next_run_at"))
    now_y = datetime.now(YANGON)
    expect = now_y.replace(hour=3, minute=25, second=0, microsecond=0)
    if expect <= now_y:
        expect += timedelta(days=1)
    check(nxt is not None and nxt == expect,
          "jobs: after Run now tidy_records' next run is back at the next 03:25 Yangon",
          f"{tidy.get('next_run_at')} vs {expect.isoformat()}")
    lr = tidy.get("last_run") or {}
    check(lr.get("trigger") == "manual" and lr.get("id") == run.get("id"),
          "jobs: the list's last run of tidy_records is the manual one", str(lr)[:300])

    began = datetime.now(UTC) - timedelta(seconds=1)
    for _ in range(5):  # the every-minute job may be mid-run at this moment: then 409 job_running, try again
        r = c.post(f"{JOBS_URL}/due_broadcasts/run", headers=sh)
        if not (r.status_code == 409 and _code(r) == "job_running"):
            break
        time.sleep(1)
    check(r.status_code == 202, "jobs: Run now of due_broadcasts -> 202", f"{r.status_code} {r.text[:200]}")
    rows = _wait_manual("due_broadcasts", sid, began)
    check(len(rows) >= 1 and rows[0].get("triggered_by") == sid,
          "jobs: a manual run of due_broadcasts is recorded", str(rows)[:300])
    body = c.get(JOBS_URL, headers=sh).json()
    bc = next((j for j in body.get("jobs") or [] if j.get("id") == "due_broadcasts"), {})
    nxt = _iso(bc.get("next_run_at"))
    now = datetime.now(UTC)
    check(nxt is not None and 0 <= (nxt - now).total_seconds() <= 61 and nxt.second == 0,
          "jobs: due_broadcasts is back on its every-minute schedule afterwards", str(bc.get("next_run_at")))


def _jobs_in_process():
    from apscheduler.schedulers.base import STATE_PAUSED, STATE_RUNNING
    from fastapi import HTTPException
    import job_events
    import jobs_routes

    class FakeJob:
        def __init__(self, job_id):
            self.id = job_id

    class Fake:
        def __init__(self, state=STATE_RUNNING, jobs=("tidy_records", "due_broadcasts", "purge_held_accounts"),
                     fail=None):
            self.state, self.jobs, self.fail, self.calls = state, set(jobs), fail, []

        @property
        def running(self):
            return self.state != 0

        def get_job(self, job_id):
            return FakeJob(job_id) if job_id in self.jobs else None

        def modify_job(self, job_id, **kw):
            if self.fail:
                raise self.fail
            self.calls.append((job_id, kw))

    admin = {"_id": "e2e-admin-run-now", "email": "e2e@example.com", "role": "super_admin"}

    def refusal(job_id, sched):
        try:
            jobs_routes.run_now(job_id, admin, sched)
        except HTTPException as e:
            d = e.detail if isinstance(e.detail, dict) else {}
            return e.status_code, d.get("code")
        return None

    orig_running = job_events.running
    try:
        fake = Fake()
        job_events.running = lambda j: j == "tidy_records"
        check(refusal("tidy_records", fake) == (409, "job_running") and not fake.calls,
              "jobs: run_now while the listener has the job running -> 409 job_running, nothing moved",
              str((refusal("tidy_records", fake), fake.calls)))
    finally:
        job_events.running = orig_running
    check(refusal("tidy_records", None) == (503, "scheduler_off"), "jobs: run_now with no scheduler -> 503 scheduler_off",
          str(refusal("tidy_records", None)))
    paused = Fake(state=STATE_PAUSED)
    check(refusal("tidy_records", paused) == (503, "scheduler_off") and not paused.calls,
          "jobs: run_now with the scheduler paused -> 503 scheduler_off", str(refusal("tidy_records", paused)))
    missing = Fake(jobs=())
    check(refusal("tidy_records", missing) == (503, "scheduler_off") and not missing.calls,
          "jobs: run_now of a catalogue job the scheduler doesn't have -> 503 scheduler_off")
    fake = Fake()
    check(refusal("purge_held_accounts", fake) == (409, "job_not_runnable")
          and refusal("local_insights_tick", fake) == (409, "job_not_runnable")
          and refusal("nope", fake) == (404, "job_not_found") and not fake.calls,
          "jobs: run_now refuses the purge and the insight tick (409) and an unknown id (404), nothing moved",
          str(fake.calls))
    try:
        fake = Fake()
        first = refusal("due_broadcasts", fake)
        call = fake.calls[0] if fake.calls else (None, {})
        when = call[1].get("next_run_time")
        check(first is None and len(fake.calls) == 1 and call[0] == "due_broadcasts" and set(call[1]) == {"next_run_time"}
              and when is not None and when.tzinfo is not None
              and abs((when - datetime.now(UTC)).total_seconds()) < 5,
              "jobs: run_now of a runnable job moves its next run to now, once", str(fake.calls))
        check(job_events.manual_pending("due_broadcasts"),
              "jobs: run_now asks the listener to tag the next submission manual")
        second = refusal("due_broadcasts", fake)
        check(second == (409, "job_running") and len(fake.calls) == 1,
              "jobs: a second Run now before the first run starts -> 409 job_running, not moved again",
              str((second, fake.calls)))
    finally:
        job_events.cancel_manual("due_broadcasts")
    check(not job_events.manual_pending("due_broadcasts"), "jobs: cancel_manual drops the request")
    try:
        job_events.request_manual("due_broadcasts", "e2e-admin-old")
        job_events._manual_at["due_broadcasts"] -= job_events.MANUAL_WAIT + 1
        check(not job_events.manual_pending("due_broadcasts"),
              "jobs: a Run now request never picked up stops blocking after the wait")
    finally:
        job_events.cancel_manual("due_broadcasts")
    from apscheduler.jobstores.base import JobLookupError
    gone = Fake(fail=JobLookupError("due_broadcasts"))
    check(refusal("due_broadcasts", gone) == (503, "scheduler_off")
          and not job_events.manual_pending("due_broadcasts"),
          "jobs: when moving the run fails -> 503 scheduler_off and the manual request is dropped",
          str(refusal("due_broadcasts", gone)))
    job_events.cancel_manual("due_broadcasts")


def _jobs_max_instances_drops_manual():
    """A Run now the scheduler skips (the job still runs) does not tag the next scheduled run as manual."""
    jid = _test_job_id()

    async def go():
        import job_events
        from apscheduler.events import (EVENT_JOB_EXECUTED, EVENT_JOB_MAX_INSTANCES, EVENT_JOB_SUBMITTED,
                                        JobExecutionEvent, JobSubmissionEvent)
        now = datetime.now(UTC)
        job_events.request_manual(jid, "e2e-admin-skip")
        job_events.on_event(JobSubmissionEvent(EVENT_JOB_MAX_INSTANCES, jid, "default", [now]))
        pending = job_events.manual_pending(jid)
        job_events.on_event(JobSubmissionEvent(EVENT_JOB_SUBMITTED, jid, "default", [now]))
        job_events.on_event(JobExecutionEvent(EVENT_JOB_EXECUTED, jid, "default", now, retval=0))
        await job_events.drain()
        return pending

    try:
        pending = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "jobs: the listener runs in-process", repr(e)[:300])
        return
    rows = _runs_of(jid)  # both rows may carry the same clock reading: find the run by its status
    ran = [r for r in rows if r["status"] == "ok"]
    check(pending is False and sorted(r["status"] for r in rows) == ["ok", "skipped"]
          and ran[0]["trigger"] == "schedule" and ran[0]["triggered_by"] is None,
          "jobs: a skipped Run now drops its request; the next run is recorded as scheduled",
          str((pending, [(r["status"], r["trigger"]) for r in rows])))


def section_jobs():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        _jobs_roles(c, mod_h, adm_h)
        r = c.get(JOBS_URL, headers=sh)
        if r.status_code == 404:
            check(False, "jobs: GET /api/admin/jobs exists", "404")
        _jobs_list(c, sh)
        _jobs_local_counts(c, sh)
        _jobs_runs(c, sh)
        _jobs_refused(c, sh, sid)
        _jobs_run_now(c, sh, sid)
        try:
            _jobs_in_process()
        except Exception as e:  # noqa: BLE001
            check(False, "jobs: run_now and the listener's manual requests load in-process", repr(e)[:300])
        _jobs_max_instances_drops_manual()
    finally:
        db.sql("DELETE FROM job_runs WHERE job_id LIKE %s", "e2e-%")
        db.sql("DELETE FROM local_job_runs WHERE subject_id LIKE %s", "e2e-%")
        _cleanup([], made_admins)


# --------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    try:
        j = db.sql("SELECT count(*) AS n FROM job_runs WHERE job_id LIKE %s", "e2e-%")[0]["n"]
        a = db.sql("SELECT count(*) AS n FROM alert_events WHERE key LIKE %s", "e2e-%")[0]["n"]
    except Exception as e:  # noqa: BLE001
        j = a = repr(e)[:100]
    k = db.sql("SELECT count(*) AS n FROM local_job_runs WHERE job LIKE %s", "e2e-%")[0]["n"]
    check(n == 0 and m == 0 and j == 0 and a == 0 and k == 0,
          "clean: no throwaway users, admins, test job records, alert rows or local job claims are left",
          f"users {n}, admins {m}, job_runs {j}, alert_events {a}, local_job_runs {k}")


SECTIONS = {"records": section_records, "jobs": section_jobs, "clean": section_clean}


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
