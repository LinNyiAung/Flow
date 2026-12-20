"""Admin redesign Step 2, Round C: running the app (docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md).

Sections (named on the command line, all by default):
  records -- every scheduled job run is recorded (job_runs) by the scheduler's listener: the migration's tables and
    checks; submitted / executed / error / manual / max instances / missed events; a failing record write never
    raises; the catalogue's describers and that it matches the scheduler's jobs; the local tick's failures
    (TickResult); runs cut by a restart; the tidy job; and the stub's own every-minute job recorded end to end.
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


SECTIONS = {"records": section_records, "clean": section_clean}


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
