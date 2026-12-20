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
  mail -- mail sending from server settings (spec section 6): with nothing new set a reset code goes exactly as before
    (smtp.gmail.com:587, STARTTLS, EMAIL_SENDER); all or nothing: without SMTP_HOST the other new settings are
    ignored, with it the login and From come only from the new settings and a missing one is warned about and sends
    nothing; the port follows SMTP_SECURITY; the certificate check (SMTP_TLS_VERIFY); EMAIL_FROM on all four emails,
    SSL on 465, the counters, and the password never in a view, a print or the outbox (in-process, the environment
    changed and put back); the super-admin settings route and Send a test email (403 for other roles, logged, 429
    test_email_too_soon within a minute, 502 when the server refuses -- in-process).
  health -- the Server health route (super admin only): server (commit, start, uptime, restarts newest first), database
    (ping, size, connections, migration matches the code), disk, memory, load, scheduler (heartbeat of the every-minute
    job), email, telegram placeholder, AI providers and cost cap hits, things that need a look; the tone thresholds;
    failing(); the AI status route's keys unchanged; cap hits counted once per person per day (in-process); a slow or
    failing part cut at its timeout while the rest answer; no password, secret or connection string in any answer.
  clean -- no throwaway users, admins, test job records or alert rows are left; keep this section last.

Nothing here races the stub's own scheduler: the listener and the tick are driven in-process with test-only job ids
(e2e-...) the stub's catalogue never schedules; checks assert on their own rows, never on global counts.
"""
import asyncio
import json
import os
import re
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


def _records_cut_and_retry():
    """A run cut by the scheduler's shutdown is `interrupted` (never `failed`); a finish write that fails once is
    tried again; a start write whose answer was lost doesn't block the finish."""
    ids = {k: _test_job_id() for k in ("cancel", "live", "fin", "lost")}

    async def go():
        import logging
        import job_events
        from apscheduler.events import (EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_SUBMITTED, JobExecutionEvent,
                                        JobSubmissionEvent)
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from sql import job_runs as jr
        now = datetime.now(UTC)
        out = {}

        def sub(jid):
            job_events.on_event(JobSubmissionEvent(EVENT_JOB_SUBMITTED, jid, "default", [now]))

        # The error event a cancelled run gives.
        sub(ids["cancel"])
        job_events.on_event(JobExecutionEvent(EVENT_JOB_ERROR, ids["cancel"], "default", now,
                                              exception=asyncio.CancelledError()))
        await job_events.drain()
        out["cancel"] = await jr.runs(ids["cancel"], 5)

        # A real scheduler shut down while its job runs, then settle() as main.py's shutdown does.
        began = asyncio.Event()

        async def slow():
            began.set()
            await asyncio.sleep(60)
        s = AsyncIOScheduler(timezone=UTC)
        s.add_listener(job_events.on_event, job_events.MASK)
        s.add_job(slow, id=ids["live"], next_run_time=datetime.now(UTC))
        s.start()
        try:
            await asyncio.wait_for(began.wait(), 10)
            out["live_running"] = job_events.running(ids["live"])
        finally:
            s.shutdown(wait=False)
        await asyncio.wait_for(job_events.settle(), 5)
        out["live"] = await jr.runs(ids["live"], 5)
        out["live_running_after"] = job_events.running(ids["live"])

        # Write failures: a finish that fails once; a start written whose answer was lost.
        logs = []

        class Keep(logging.Handler):
            def emit(self, record):
                logs.append(record.getMessage())
        log, keep = logging.getLogger("job_events"), Keep()
        log.addHandler(keep)
        log.propagate = False
        orig_finish, orig_start, pauses = jr.finish, jr.start, job_events.FINISH_RETRY_PAUSES
        finish_calls = []

        async def flaky_finish(*a, **k):
            finish_calls.append(1)
            if len(finish_calls) == 1:
                raise RuntimeError("database blip")
            return await orig_finish(*a, **k)

        async def lost_start(run_id, job_id, *a, **k):
            await orig_start(run_id, job_id, *a, **k)
            if job_id == ids["lost"]:
                raise RuntimeError("the answer was lost")
        jr.finish, jr.start, job_events.FINISH_RETRY_PAUSES = flaky_finish, lost_start, (0.01, 0.01)
        try:
            for key in ("fin", "lost"):
                sub(ids[key])
                job_events.on_event(JobExecutionEvent(EVENT_JOB_EXECUTED, ids[key], "default", now, retval=1))
                await job_events.drain()
        finally:
            jr.finish, jr.start, job_events.FINISH_RETRY_PAUSES = orig_finish, orig_start, pauses
            log.removeHandler(keep)
            log.propagate = True
        out["finish_calls"] = len(finish_calls)
        out["fin"] = await jr.runs(ids["fin"], 5)
        out["lost"] = await jr.runs(ids["lost"], 5)
        return out

    try:
        out = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "records: cut runs and write retries run in-process", repr(e)[:300])
        return
    r = out["cancel"]
    check(len(r) == 1 and r[0]["status"] == "interrupted" and r[0]["summary"] == "The server restarted during this run"
          and r[0]["error"] is None and r[0]["duration_ms"] is None and r[0]["finished_at"] is not None,
          "records: an error event carrying CancelledError (a shutdown cut the run) is interrupted, not failed", str(r))
    r = out["live"]
    check(out["live_running"] is True and len(r) == 1 and r[0]["status"] == "interrupted"
          and out["live_running_after"] is False,
          "records: a real scheduler shut down mid-run records the run interrupted once settle() returns",
          f"{out['live_running']} {out['live_running_after']} {r}")
    r = out["fin"]
    check(len(r) == 1 and r[0]["status"] == "ok" and out["finish_calls"] >= 2,
          "records: a finish write that fails once is tried again and lands (no orphaned running row)",
          f"{out['finish_calls']} {r}")
    r = out["lost"]
    check(len(r) == 1 and r[0]["status"] == "ok",
          "records: a start written but answered with an error is not written twice and the finish still lands", str(r))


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
    # mark_interrupted works over the whole table: its moment is 38 days back, older than any live run of the stub,
    # so only these test rows can match (a real start passes its own start time).
    old_run, new_run = uuid.uuid4().hex, uuid.uuid4().hex
    db.sql("INSERT INTO job_runs (id, job_id, started_at, status) VALUES (%s, %s, %s, 'running')",
           old_run, jid, now - timedelta(days=40))
    db.sql("INSERT INTO job_runs (id, job_id, started_at, status) VALUES (%s, %s, %s, 'running')",
           new_run, jid, now - timedelta(days=35))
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

    async def mark():
        from sql import job_runs as jr
        n = await jr.mark_interrupted(now - timedelta(days=38))
        return n, {r["id"]: r for r in await jr.runs(jid, 10)}

    # tidy_records also works over the whole table, as the stub's own 03:25 run does: it deletes what any daily run
    # would (runs older than 14 days, alerts resolved over 90 days ago, starts beyond the newest 50).
    async def tidy_now():
        import tidy
        return await tidy.tidy_records(now)

    try:
        n, read = _backend_async(mark)
        rows = {r["id"]: r for r in _runs_of(jid)}
        deleted = _backend_async(tidy_now)
    except Exception as e:  # noqa: BLE001
        check(False, "records: mark_interrupted and tidy_records run in-process", repr(e)[:300])
        return
    o = rows.get(old_run, {})
    check(o.get("status") == "interrupted" and o.get("finished_at") is not None
          and o.get("summary") == "The server restarted during this run" and n >= 1,
          "records: mark_interrupted turns a running row started before the restart into interrupted",
          f"{n} {o}")
    check(rows.get(new_run, {}).get("status") == "running",
          "records: mark_interrupted leaves a run started after that moment running", str(rows.get(new_run)))
    check(read.get(old_run, {}).get("duration_ms") is None and read.get(new_run, {}).get("duration_ms") is None
          and read.get(stale, {}).get("duration_ms") == 0,
          "records: an interrupted or running run has no duration; a finished one has its time",
          str({k: v.get("duration_ms") for k, v in read.items()}))
    rows = {r["id"]: r for r in _runs_of(jid)}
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
    # The stub read its commit when it started; HEAD may have moved since (a commit without a restart), so the
    # recorded one need only be a real commit of this repository.
    recorded = rows[0]["commit"] if rows else None
    try:
        real = bool(recorded) and subprocess.run(["git", "cat-file", "-e", f"{recorded}^{{commit}}"],
                                                 cwd=stubenv.BACKEND, capture_output=True, timeout=20).returncode == 0
    except Exception:  # noqa: BLE001 - no git here: the shape check below still runs
        real = True
    check(bool(rows) and rows[0]["migration"] == head and isinstance(recorded, str)
          and re.fullmatch(r"[0-9a-f]{7}", recorded) is not None and real,
          "records: the stub's start is recorded with the database migration and a real commit of this checkout",
          f"{rows} head {head}")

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
        _records_cut_and_retry()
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
    # The same three claims under a test-only job id, for an exact count the stub's own ticks can't change.
    test_job = _test_job_id()
    db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, claimed_at, done_at) "
           "VALUES (%s, %s, %s, now(), now()), (%s, %s, %s, now(), NULL), "
           "(%s, %s, %s, now() - interval '2 days', now() - interval '2 days')",
           test_job, subject, today, test_job, subject + "b", today, test_job, subject + "c", today - timedelta(days=2))
    run_id = uuid.uuid4().hex
    # Recorded `ok` (local_failures_since reads detail.failed whatever the status): a `problem` run under the real
    # tick id could open a real alert if the stub's alert check ran in between.
    db.sql("INSERT INTO job_runs (id, job_id, started_at, finished_at, status, detail) "
           "VALUES (%s, 'local_jobs_tick', now(), now(), 'ok', %s::jsonb)",
           run_id, json.dumps({"ran": {"payment_reminders": 0}, "failed": {"payment_reminders": 2}}))
    try:
        after = counts()
        b, a = before.get("payment_reminders", (0, 0)), after.get("payment_reminders", (0, 0))
        # The two reads are a moment apart: the stub's own tick may add a run, never remove ours.
        check(a[0] - b[0] >= 1 and a[1] - b[1] >= 2,
              "jobs: done_24h counts a run done today; failed_24h adds the ticks' failures", f"before {b} after {a}")

        async def done():
            from sql import local_job_runs
            return await local_job_runs.done_since(datetime.now(UTC) - timedelta(hours=24))
        exact = _backend_async(done).get(test_job)
        check(exact == 1, "jobs: done_since counts the run done today, not an unfinished or a 2-day-old one",
              str(exact))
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
    # -5 s: a read in the moment between the minute's fire and the scheduler storing the next time sees the old one.
    check(nxt is not None and -5 <= (nxt - now).total_seconds() <= 61 and nxt.second == 0,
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


# ------------------------------------------------------------------------------------------------------------ mail
MAIL_URL = "/api/admin/mail"
MAIL_ENV = ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_FROM",
            "SMTP_TLS_VERIFY")
MAIL_SECRET = "e2e-smtp-SECRET-pw"
NEW_FROM = "Toe Pwar <no-reply@example.com>"
# A complete new mail server (all or nothing: with SMTP_HOST set, these three must be set too).
HOSTED = {"SMTP_HOST": "mail.example.test", "SMTP_USERNAME": "box@example.test", "SMTP_PASSWORD": MAIL_SECRET,
          "EMAIL_FROM": NEW_FROM}
SMTP_META = ("host", "port", "ssl", "starttls", "login_user", "password_set", "tls_verify")
TEST_SUBJECT = "Test email from Toe Pwar"


class _MailEnv:
    """Sets (a value) or clears (None) environment variables for the block and puts every one back after it. The mail
    settings not named are cleared too, so each block starts from today's defaults."""

    def __init__(self, **values):
        self.values = {name: None for name in MAIL_ENV}
        self.values.update(values)
        self.saved = {}

    def __enter__(self):
        for name, value in self.values.items():
            self.saved[name] = os.environ.get(name)
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        return self

    def __exit__(self, *a):
        for name, value in self.saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        return False


def _smtp_lines_to(email, since_line=0, subject=None):
    """The outbox smtp records after `since_line` whose message goes to `email` (and has `subject` when given)."""
    out = []
    for rec in _outbox_lines("smtp", since_line):
        body = " ".join(rec.get("args") or [])
        if f"To: {email} " in body and (subject is None or f"Subject: {subject}" in body):
            out.append(rec)
    return out


def _wait_smtp_to(email, since_line, subject=None, seconds=15):
    end = time.monotonic() + seconds
    while True:
        lines = _smtp_lines_to(email, since_line, subject)
        if lines or time.monotonic() > end:
            return lines
        time.sleep(0.3)


def _mail_reset_end_to_end(c, made):
    p = _person(c, made, "mail")
    start = _outbox_len()
    r = c.post("/api/auth/forgot-password/request-otp", json={"email": p["email"]})
    lines = _wait_smtp_to(p["email"], start)
    rec = lines[-1] if lines else {}
    meta = {k: rec.get(k) for k in SMTP_META}
    check(r.status_code == 200 and meta == {"host": "smtp.gmail.com", "port": 587, "ssl": False, "starttls": True,
                                           "login_user": "e2e@localhost", "password_set": True, "tls_verify": True},
          "mail: with no new settings a reset code goes to smtp.gmail.com:587 by STARTTLS (certificate checked), "
          "logged in as EMAIL_SENDER",
          str((r.status_code, meta)))
    rest = json.dumps({k: v for k, v in rec.items() if k != "args"})
    check(bool(rec) and '"stub"' not in rest and "password" not in {k for k in rec if k != "password_set"},
          "mail: the outbox line records whether a password was given, never the password", rest[:300])
    check(rec.get("timeout") == 20, "mail: the mail server connection has a 20 s timeout", str(rec.get("timeout")))


def _mail_settings_in_process():
    import email_service as es
    with _MailEnv():
        s = es.mail_settings()
        fb = s.get("fallback") or {}
        check(s.get("host") == "smtp.gmail.com" and s.get("port") == 587 and s.get("security") == "starttls"
              and s.get("username") == "e2e@localhost" and s.get("password") == "stub"
              and s.get("from_addr") == "e2e@localhost" and s.get("warnings") == [],
              "mail: nothing set -> today's Gmail values (smtp.gmail.com, 587, STARTTLS, EMAIL_SENDER / EMAIL_PASSWORD)",
              str({k: v for k, v in s.items() if k != "password"}))
        check(set(fb) == {"host", "port", "security", "username", "password", "from"} and all(v is True for v in fb.values()),
              "mail: nothing set -> every fallback flag is true", str(fb))
        v = es.public_mail_view()
        check(v.get("configured") is True and v.get("password_set") is True and v.get("using_fallback") == fb
              and v.get("from") == "e2e@localhost" and "password" not in v,
              "mail: the public view says configured, password set, every value a fallback, and has no password",
              str(v))
    with _MailEnv(SMTP_PORT="465", SMTP_SECURITY="ssl", SMTP_USERNAME="box@example.test", SMTP_PASSWORD=MAIL_SECRET,
                  EMAIL_FROM=NEW_FROM):
        s = es.mail_settings()
        w = " ".join(s["warnings"])
        check(s["host"] == "smtp.gmail.com" and s["port"] == 587 and s["security"] == "starttls"
              and s["username"] == "e2e@localhost" and s["password"] == "stub" and s["from_addr"] == "e2e@localhost"
              and all(s["fallback"].values()) and len(s["warnings"]) == 1 and "SMTP_HOST" in w
              and all(name in w for name in ("SMTP_PORT", "SMTP_SECURITY", "SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_FROM"))
              and "SECRET" not in w and "example" not in w,
              "mail: without SMTP_HOST every other new setting is ignored (named in one warning, no value) and today's "
              "Gmail values are used", str((s["host"], s["port"], s["username"], s["warnings"])))
    with _MailEnv(**HOSTED):
        s = es.mail_settings()
        v = es.public_mail_view()
        check(s["host"] == "mail.example.test" and s["port"] == 587 and s["security"] == "starttls"
              and s["username"] == "box@example.test" and s["password"] == MAIL_SECRET and s["from_addr"] == NEW_FROM
              and s["missing"] == [] and s["warnings"] == []
              and s["fallback"] == {"host": False, "port": True, "security": True, "username": False,
                                    "password": False, "from": False}
              and v["configured"] is True and v["password_set"] is True and v["tls_verify"] is True,
              "mail: a complete new server (host, username, password, From) is used as set",
              str((s["host"], s["username"], s["from_addr"], s["missing"], s["warnings"], s["fallback"])))
    with _MailEnv(**HOSTED, SMTP_PORT="465"):
        s = es.mail_settings()
        check(s["port"] == 465 and s["security"] == "ssl" and s["fallback"]["port"] is False and s["warnings"] == [],
              "mail: SMTP_PORT=465 -> SSL", str((s["port"], s["security"], s["fallback"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_SECURITY="ssl"):
        s = es.mail_settings()
        check(s["port"] == 465 and s["security"] == "ssl" and s["fallback"]["port"] is True and s["warnings"] == [],
              "mail: SMTP_SECURITY=ssl with no port -> port 465", str((s["port"], s["security"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_SECURITY="starttls"):
        s = es.mail_settings()
        check(s["port"] == 587 and s["security"] == "starttls" and s["warnings"] == [],
              "mail: SMTP_SECURITY=starttls with no port -> port 587", str((s["port"], s["security"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_PORT="abc"):
        s = es.mail_settings()
        check(s["port"] == 587 and s["security"] == "starttls" and len(s["warnings"]) == 1
              and "SMTP_PORT" in s["warnings"][0] and "abc" not in s["warnings"][0],
              "mail: SMTP_PORT=abc -> 587 and one warning naming SMTP_PORT (not its value)", str(s["warnings"]))
    with _MailEnv(**HOSTED, SMTP_PORT="abc", SMTP_SECURITY="ssl"):
        s = es.mail_settings()
        check(s["port"] == 465 and s["security"] == "ssl" and len(s["warnings"]) == 1 and "465" in s["warnings"][0],
              "mail: an unusable SMTP_PORT with SMTP_SECURITY=ssl -> 465 and a warning", str((s["port"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_PORT="70000"):
        s = es.mail_settings()
        check(s["port"] == 587 and len(s["warnings"]) == 1 and "SMTP_PORT" in s["warnings"][0],
              "mail: SMTP_PORT outside 1..65535 -> 587 and a warning", str((s["port"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_SECURITY="none"):
        s = es.mail_settings()
        check(s["security"] == "starttls" and len(s["warnings"]) == 1 and "SMTP_SECURITY" in s["warnings"][0],
              "mail: SMTP_SECURITY=none -> the port's default (STARTTLS) and a warning", str((s["security"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_SECURITY="plain", SMTP_PORT="465"):
        s = es.mail_settings()
        check(s["security"] == "ssl" and len(s["warnings"]) == 1,
              "mail: an unknown SMTP_SECURITY on port 465 -> SSL and a warning", str((s["security"], s["warnings"])))
    with _MailEnv(**HOSTED, SMTP_SECURITY="SSL", SMTP_PORT="2465"):
        s = es.mail_settings()
        check(s["security"] == "ssl" and s["port"] == 2465 and s["fallback"]["security"] is False and s["warnings"] == [],
              "mail: SMTP_SECURITY is read without regard to case and wins over the port", str((s["security"], s["port"])))
    with _MailEnv(**{**HOSTED, "SMTP_PASSWORD": None}):
        s = es.mail_settings()
        v = es.public_mail_view()
        check(s["password"] is None and s["missing"] == ["SMTP_PASSWORD"] and len(s["warnings"]) == 1
              and "SMTP_PASSWORD" in s["warnings"][0] and "SMTP_HOST" in s["warnings"][0]
              and v["password_set"] is False and v["configured"] is False and v["using_fallback"]["password"] is False,
              "mail: SMTP_HOST set without SMTP_PASSWORD -> a warning, not configured, the Gmail password not used",
              str((s["missing"], s["warnings"], v["password_set"], v["configured"])))
    with _MailEnv(**{**HOSTED, "EMAIL_FROM": None}):
        s = es.mail_settings()
        f = es.build_reset_email("a@example.com", "123456", "en")["From"]
        check(s["from_addr"] is None and s["missing"] == ["EMAIL_FROM"] and "EMAIL_FROM" in " ".join(s["warnings"])
              and f is None and es.public_mail_view()["configured"] is False,
              "mail: SMTP_HOST set without EMAIL_FROM -> a warning, no From (not the Gmail address)",
              str((s["from_addr"], s["missing"], s["warnings"], f)))
    with _MailEnv(**{**HOSTED, "SMTP_USERNAME": None, "SMTP_PASSWORD": None}):
        s = es.mail_settings()
        check(s["username"] is None and s["password"] is None and s["missing"] == ["SMTP_USERNAME", "SMTP_PASSWORD"]
              and "SMTP_USERNAME and SMTP_PASSWORD" in " ".join(s["warnings"]),
              "mail: SMTP_HOST set without a login -> both named, the Gmail login not used",
              str((s["username"], s["missing"], s["warnings"])))
    with _MailEnv(**HOSTED):
        froms = [es.build_reset_email("a@example.com", "123456", "en")["From"],
                 es.build_verification_email("a@example.com", "tok")["From"],
                 es.build_email_changed_email("a@example.com", "en")["From"],
                 es.build_admin_reset_email("a@example.com", "123456")["From"]]
        check(all(f == NEW_FROM for f in froms), "mail: EMAIL_FROM is the From of all four emails", str(froms))
        s = es.mail_settings()
        v = es.public_mail_view()
        check("SECRET" not in json.dumps(v) and "SECRET" not in json.dumps(s["fallback"])
              and "SECRET" not in json.dumps(s["warnings"]) and v["password_set"] is True,
              "mail: SMTP_PASSWORD is used but never shown: the view, warnings and fallback flags hold no SECRET",
              str(v.get("password_set")))
    with _MailEnv():
        f = es.build_reset_email("a@example.com", "123456", "en")["From"]
        check(f == "e2e@localhost", "mail: without SMTP_HOST the From stays EMAIL_SENDER", str(f))
    for value, on in (("false", False), ("No", False), ("0", False), ("TRUE", True), ("yes", True), (None, True)):
        with _MailEnv(SMTP_TLS_VERIFY=value):
            s = es.mail_settings()
            v = es.public_mail_view()
            warned = any("SMTP_TLS_VERIFY" in w for w in s["warnings"])
            check(s["tls_verify"] is on and v["tls_verify"] is on and warned is (not on),
                  f"mail: SMTP_TLS_VERIFY={value!r} -> certificate check {'on' if on else 'off (with a warning)'}",
                  str((s["tls_verify"], s["warnings"])))
    saved = {name: os.environ.get(name) for name in ("EMAIL_SENDER", "EMAIL_PASSWORD")}
    try:
        os.environ.pop("EMAIL_SENDER", None)
        os.environ.pop("EMAIL_PASSWORD", None)
        with _MailEnv():
            v = es.public_mail_view()
            check(v["configured"] is False and v["password_set"] is False and v["username"] is None
                  and any("EMAIL_SENDER" in w and "without a login" in w for w in v["warnings"]),
                  "mail: with no username at all the view warns that mail goes without a login", str(v))
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _plain(to, subject="ops mail check"):
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, "e2e@localhost", to
    msg.set_content("hello")
    return msg


def _mail_deliver_in_process():
    import email_service as es
    to = f"{PREFIX}deliver-{uuid.uuid4().hex[:8]}@example.com"
    with _MailEnv(**HOSTED, SMTP_PORT="465"):
        start = _outbox_len()
        es._deliver(_plain(to), "test")
        lines = _smtp_lines_to(to, start)
        rec = lines[-1] if lines else {}
        check({k: rec.get(k) for k in SMTP_META} == {"host": "mail.example.test", "port": 465, "ssl": True,
                                                    "starttls": False, "login_user": "box@example.test",
                                                    "password_set": True, "tls_verify": True},
              "mail: _deliver on port 465 uses SSL (certificate checked) without STARTTLS and logs in as SMTP_USERNAME",
              str({k: rec.get(k) for k in SMTP_META}))
        check(bool(rec) and "SECRET" not in json.dumps(rec), "mail: the password never reaches the outbox")
    for port, ssl_on in (("465", True), ("587", False)):
        to3 = f"{PREFIX}noverify-{uuid.uuid4().hex[:8]}@example.com"
        with _MailEnv(**HOSTED, SMTP_PORT=port, SMTP_TLS_VERIFY="false"):
            start = _outbox_len()
            es._deliver(_plain(to3), "test")
            lines = _smtp_lines_to(to3, start)
            rec = lines[-1] if lines else {}
            check(bool(rec) and rec.get("ssl") is ssl_on and rec.get("starttls") is (not ssl_on)
                  and rec.get("tls_verify") is False,
                  f"mail: SMTP_TLS_VERIFY=false on {port} passes no certificate-checking context",
                  str({k: rec.get(k) for k in SMTP_META}))
    to2 = f"{PREFIX}plain-{uuid.uuid4().hex[:8]}@example.com"
    with _MailEnv(**HOSTED):
        start = _outbox_len()
        es.send_plain_email(to2, "ops plain subject", "plain text body", "<p>html body</p>", kind="test")
        lines = _smtp_lines_to(to2, start, "ops plain subject")
        rec = lines[-1] if lines else {}
        check(bool(rec) and rec.get("starttls") is True and rec.get("tls_verify") is True
              and "plain text body" in " ".join(rec.get("args") or []),
              "mail: send_plain_email sends through _deliver (STARTTLS with the certificate checked)", str(rec)[:300])
    to4 = f"{PREFIX}partial-{uuid.uuid4().hex[:8]}@example.com"
    es._reset_stats_for_tests()
    with _MailEnv(**{**HOSTED, "SMTP_PASSWORD": None}):
        start = _outbox_len()
        raised = None
        try:
            es._deliver(_plain(to4), "test")
        except Exception as e:  # noqa: BLE001
            raised = type(e).__name__
        st = es.mail_stats()
        check(raised == "MailSettingsIncomplete" and not _smtp_lines_to(to4, start) and st["failed"] == 1
              and (st["last_error"] or {}).get("error") == "MailSettingsIncomplete",
              "mail: SMTP_HOST without SMTP_PASSWORD -> nothing is sent (no connection, no Gmail login), counted failed",
              str((raised, st)))
        verify_raised = False
        try:
            es.send_verification_email(to4, "tok")
        except Exception:  # noqa: BLE001
            verify_raised = True
        reset_raised = None
        try:
            es.send_otp_email(to4, "123456", "en")
        except Exception as e:  # noqa: BLE001
            reset_raised = type(e).__name__
        check(not verify_raised and reset_raised == "MailSettingsIncomplete" and not _smtp_lines_to(to4, start)
              and es.mail_stats()["failed"] == 3,
              "mail: with an incomplete server the senders fail as they do today (verification quiet, reset raises)",
              str((verify_raised, reset_raised, es.mail_stats()["failed"])))
    es._reset_stats_for_tests()


class _FailingSMTP:
    """An SMTP class whose login is refused (535), its message holding the password as a careless server might."""

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, *a, **k):
        return (220, b"ok")

    def login(self, *a, **k):
        import smtplib
        raise smtplib.SMTPAuthenticationError(535, f"bad credentials {MAIL_SECRET}".encode())

    def send_message(self, *a, **k):
        return {}


def _mail_counters_in_process():
    import contextlib
    import io
    import smtplib
    import email_service as es
    es._reset_stats_for_tests()
    st = es.mail_stats()
    check(st.get("sent") == 0 and st.get("failed") == 0 and st.get("by_kind") == {} and st.get("last_error") is None
          and st.get("consecutive_failures") == 0 and st.get("last_success_at") is None and isinstance(st.get("since"), str),
          "mail: the counters start at zero", str(st))
    with _MailEnv(**HOSTED):  # the failing server below echoes this password in its answer
        es._deliver(_plain(f"{PREFIX}count@example.com"), "test")
        st = es.mail_stats()
        check(st["sent"] == 1 and st["by_kind"].get("test") == {"sent": 1, "failed": 0}
              and isinstance(st["last_success_at"], str),
              "mail: one send -> sent 1, by kind test", str(st))
        real = smtplib.SMTP
        smtplib.SMTP = _FailingSMTP
        out = io.StringIO()
        try:
            raised = None
            try:
                es._deliver(_plain(f"{PREFIX}count@example.com"), "test")
            except Exception as e:  # noqa: BLE001
                raised = type(e).__name__
            st = es.mail_stats()
            err = st.get("last_error") or {}
            check(raised == "SMTPAuthenticationError" and st["failed"] == 1 and st["consecutive_failures"] == 1
                  and err.get("error") == "SMTPAuthenticationError (535)" and err.get("kind") == "test"
                  and isinstance(err.get("at"), str),
                  "mail: a refused login is re-raised and counted: failed 1, in a row 1, last error class and code only",
                  str((raised, st)))
            reset_raised = verify_raised = False
            with contextlib.redirect_stdout(out):
                try:
                    es.send_otp_email(f"{PREFIX}count@example.com", "123456", "en")
                except smtplib.SMTPAuthenticationError:
                    reset_raised = True
                try:
                    es.send_verification_email(f"{PREFIX}count@example.com", "tok")
                except Exception:  # noqa: BLE001
                    verify_raised = True
                try:
                    es.send_email_changed_email(f"{PREFIX}count@example.com", "en")
                except Exception:  # noqa: BLE001
                    verify_raised = True
            st = es.mail_stats()
            check(reset_raised and not verify_raised and st["consecutive_failures"] == 4
                  and st["by_kind"].get("reset") == {"sent": 0, "failed": 1}
                  and st["by_kind"].get("verify") == {"sent": 0, "failed": 1}
                  and st["by_kind"].get("email_changed") == {"sent": 0, "failed": 1},
                  "mail: the senders keep their raise / no-raise and count by kind", str((reset_raised, verify_raised, st)))
            check("SECRET" not in out.getvalue() and "SECRET" not in json.dumps(st) and "Failed" in out.getvalue(),
                  "mail: a failure's print and the counters never hold the password", out.getvalue()[:300])
        finally:
            smtplib.SMTP = real
        es._deliver(_plain(f"{PREFIX}count@example.com"), "test")
        st = es.mail_stats()
        check(st["consecutive_failures"] == 0 and st["sent"] == 2 and st["failed"] == 4
              and (st.get("last_error") or {}).get("kind") == "email_changed",
              "mail: a success clears the run of failures and keeps the last error", str(st))
    es._reset_stats_for_tests()


def _mail_routes(c, sh, sid, semail, mod_h, adm_h, sh2):
    for role, h in (("moderator", mod_h), ("admin", adm_h)):
        r1 = c.get(MAIL_URL, headers=h)
        r2 = c.post(f"{MAIL_URL}/test", headers=h)
        check(r1.status_code == 403 and r2.status_code == 403, f"mail: a {role} is refused 403 on the settings and the test",
              str((r1.status_code, r2.status_code)))
    r1, r2 = c.get(MAIL_URL), c.post(f"{MAIL_URL}/test")
    check(r1.status_code in (401, 403) and r2.status_code in (401, 403), "mail: no token is refused",
          str((r1.status_code, r2.status_code)))
    r = c.get(MAIL_URL, headers=sh)
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and body.get("host") == "smtp.gmail.com" and body.get("port") == 587
          and body.get("security") == "starttls" and body.get("password_set") is True and "password" not in body
          and body.get("username") == "e2e@localhost" and body.get("from") == "e2e@localhost"
          and body.get("configured") is True and body.get("warnings") == [] and body.get("tls_verify") is True
          and all(v is True for v in (body.get("using_fallback") or {"x": False}).values()),
          "mail: a super admin reads the settings (Gmail fallback, password only as password_set)", str(body)[:400])
    stats = body.get("stats") or {}
    check({"since", "sent", "failed", "by_kind", "consecutive_failures", "last_success_at", "last_error"} <= set(stats),
          "mail: the settings carry the counters", str(stats)[:300])
    check('"stub"' not in r.text, "mail: the answer holds no password value")
    start = _outbox_len()
    r = c.post(f"{MAIL_URL}/test", headers=sh)
    check(r.status_code == 200 and r.json() == {"sent": True, "to": semail}, "mail: Send a test email answers sent, to me",
          f"{r.status_code} {r.text[:200]}")
    lines = _wait_smtp_to(semail, start, TEST_SUBJECT, seconds=5)
    check(len(lines) == 1, "mail: one test email went to the caller's own address", str(len(lines)))
    logs = db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s AND action = 'mail_test_sent'", sid)
    check([x["details"] for x in logs] == ["sent"], "mail: the test is logged mail_test_sent (sent)", str(logs))
    r = c.post(f"{MAIL_URL}/test", headers=sh)
    check(r.status_code == 429 and _code(r) == "test_email_too_soon",
          "mail: a second test within a minute is 429 test_email_too_soon",
          f"{r.status_code} {r.text[:200]}")
    check(len(_smtp_lines_to(semail, start, TEST_SUBJECT)) == 1, "mail: the refused test sent nothing")
    r = c.post(f"{MAIL_URL}/test", headers=sh2)
    check(r.status_code == 200, "mail: the minute is per admin: another super admin can send a test", str(r.status_code))
    r = c.get(MAIL_URL, headers=sh)
    test_counts = ((r.json().get("stats") or {}).get("by_kind") or {}).get("test") or {}
    check(test_counts.get("sent", 0) >= 2, "mail: the server's counters count the test emails", str(test_counts))


def _mail_route_failure_in_process(sid, semail):
    import smtplib
    from fastapi import HTTPException
    import mail_routes
    admin = {"_id": sid, "email": semail, "role": "super_admin"}
    mail_routes._last_test.pop(sid, None)
    real = smtplib.SMTP
    smtplib.SMTP = _FailingSMTP
    try:
        async def go():
            try:
                await mail_routes.send_test_email(current_admin=admin)
            except HTTPException as e:
                return e
            return None
        with _MailEnv(**HOSTED):
            e = _backend_async(go)
    finally:
        smtplib.SMTP = real
        mail_routes._last_test.pop(sid, None)
    detail = getattr(e, "detail", None) or {}
    check(e is not None and e.status_code == 502 and detail == {"code": "mail_failed", "error": "SMTPAuthenticationError (535)"}
          if isinstance(detail, dict) else False,
          "mail: a failed test email is 502 mail_failed with the class and code only", str((getattr(e, "status_code", None), detail)))
    logs = db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s AND action = 'mail_test_sent' "
                  "ORDER BY timestamp", sid)
    check(bool(logs) and logs[-1]["details"] == "failed: SMTPAuthenticationError" and "SECRET" not in json.dumps(logs),
          "mail: a failed test is logged 'failed: <class>' without the password", str(logs))


def section_mail():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins = [], []
    try:
        _mail_reset_end_to_end(c, made)
        for fn in (_mail_settings_in_process, _mail_deliver_in_process, _mail_counters_in_process):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                check(False, f"mail: {fn.__name__} runs", repr(e)[:300])
        sh, sid = _admin(c, "super_admin")
        sh2, sid2 = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, sid2, mid, aid]
        semail = db.admins.find_one({"_id": sid})["email"]
        _mail_routes(c, sh, sid, semail, mod_h, adm_h, sh2)
        try:
            _mail_route_failure_in_process(sid, semail)
        except Exception as e:  # noqa: BLE001
            check(False, "mail: the test route's failure runs in-process", repr(e)[:300])
    finally:
        _cleanup(made, made_admins)


# ------------------------------------------------------------------------------------------------------------ health
HEALTH_URL = "/api/admin/health"
AI_STATUS_KEYS = {"id", "label", "configured", "state", "cooling_until", "cooling_models", "last_error",
                  "last_error_at", "last_success_at", "backup_answers_24h"}


def _walk_keys(value):
    """Every dict key anywhere in a JSON value."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk_keys(v)


def _alembic_head():
    """The newest revision in backend/alembic, read from Alembic's own script directory."""
    from alembic.script import ScriptDirectory
    return ScriptDirectory(os.path.join(stubenv.BACKEND, "alembic")).get_heads()[0]


def _health_route(c, sh, mod_h, adm_h):
    for role, h in (("moderator", mod_h), ("admin", adm_h)):
        r = c.get(HEALTH_URL, headers=h)
        check(r.status_code == 403, f"health: a {role} is refused 403", str(r.status_code))
    r = c.get(HEALTH_URL)
    check(r.status_code in (401, 403), "health: no token is refused", str(r.status_code))
    r = c.get(HEALTH_URL, headers=sh)
    if r.status_code != 200:
        check(False, "health: a super admin reads the health", f"{r.status_code} {r.text[:200]}")
        return
    b = r.json()
    check({"server", "database", "disk", "memory", "load", "scheduler", "email", "telegram", "ai", "things",
           "checked_at"} <= set(b), "health: the answer has every part", str(sorted(b)))
    s = b["server"]
    check(isinstance(s.get("commit"), str) and s["commit"] and s.get("started_at") and s.get("uptime_s", -1) >= 0,
          "health: server has a commit, a start time and an uptime", str(s)[:300])
    starts = s.get("restarts") or []
    times = [x["started_at"] for x in starts]
    check(bool(starts) and times == sorted(times, reverse=True) and len(starts) <= 10
          and {"started_at", "commit", "migration"} <= set(starts[0]),
          "health: restarts are listed newest first (at most 10)", str(starts)[:300])
    d = b["database"]
    for _ in range(30):  # the size is read in the background when it is slow (the local Windows database: seconds)
        if isinstance(d, dict) and d.get("size_bytes"):
            break
        time.sleep(2)
        d = c.get(HEALTH_URL, headers=sh).json()["database"]
    check(d.get("ping_ms", -1) >= 0 and d.get("size_bytes", 0) > 0 and d.get("connections", 0) >= 1
          and d.get("migration_ok") is True and d.get("migration_db") == d.get("migration_code") == _alembic_head(),
          "health: the database answers, is sized and its migration matches the code", str(d))
    k = b["disk"]
    check(isinstance(k, dict) and k["total"] > k["used"] > 0 and 0 <= k["pct"] <= 100
          and k["tone"] in ("fine", "watch", "problem"), "health: the disk reading", str(k))
    m = b["memory"]
    check(m is None or (m["total"] > 0 and m["tone"] in ("fine", "watch", "problem", None)),
          "health: memory is null or a reading", str(m))
    ld = b["load"]
    check(ld is None or {"one", "five", "cpus"} <= set(ld), "health: load is null or a reading", str(ld))
    sc = b["scheduler"]
    check(sc.get("running") is True and isinstance(sc.get("jobs_failing"), int),
          "health: the scheduler is running", str(sc))
    beat = None
    for _ in range(40):  # the every-minute job's first run after the restart can take a minute
        beat = c.get(HEALTH_URL, headers=sh).json()["scheduler"].get("minute_job_last_at")
        if beat:
            break
        time.sleep(2)
    age = (datetime.now(UTC) - datetime.fromisoformat(beat)).total_seconds() if beat else None
    check(age is not None and 0 <= age < 180, "health: the every-minute job's last finished run is within 3 minutes",
          str(beat))
    e = b["email"]
    check(e.get("password_set") is True and "stats" in e and e.get("host"),
          "health: email carries the settings view and the counters", str(e)[:300])
    check(b["telegram"] == {"configured": False, "chat": None, "last_error": None},
          "health: telegram is the not-configured placeholder until the alert channels", str(b["telegram"]))
    check({p["id"] for p in b["ai"]["providers"]} == {"openai", "gemini", "claude"}
          and isinstance(b["ai"]["cost_cap_hits_today"], int), "health: ai has the three providers and the cap hits",
          str(b["ai"])[:300])
    t = b["things"]
    check(all(isinstance(t.get(x), int) for x in ("broadcasts_missed_24h", "broadcasts_failed_24h", "reports_stuck",
                                                     "jobs_failed_24h")), "health: things are counts", str(t))
    def holds_password(value):  # a key "password" holding anything but a yes/no flag (using_fallback.password)
        if isinstance(value, dict):
            return any((k == "password" and not isinstance(v, bool)) or holds_password(v) for k, v in value.items())
        return isinstance(value, list) and any(holds_password(v) for v in value)
    check(not holds_password(b) and "SECRET" not in r.text and "postgres" not in r.text.lower()
          and "DATABASE_URL" not in r.text, "health: no password, secret or connection string anywhere", "")


def _health_things(c, sh):
    """A missed broadcast an hour ago and one a week ago: only the first is counted."""
    ids = [uuid.uuid4().hex, uuid.uuid4().hex]
    before = c.get(HEALTH_URL, headers=sh).json()["things"]["broadcasts_missed_24h"]
    try:
        for bid, ago in ((ids[0], timedelta(hours=1)), (ids[1], timedelta(days=7))):
            db.sql("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, "
                   "created_by_email) VALUES (%s, 'ops', 'ops', 'system_broadcast', 'all', 'missed', %s, %s)",
                   bid, datetime.now(UTC) - ago, "ops-health@example.com")
        after = c.get(HEALTH_URL, headers=sh).json()["things"]["broadcasts_missed_24h"]
        check(after == before + 1, "health: a broadcast missed an hour ago is counted, one from a week ago is not",
              str((before, after)))
        failed0 = c.get(HEALTH_URL, headers=sh).json()["things"]["jobs_failed_24h"]
        db.sql("INSERT INTO job_runs (id, job_id, started_at, finished_at, status) VALUES (%s, %s, now(), now(), 'failed')",
               uuid.uuid4().hex, _test_job_id())
        failed1 = c.get(HEALTH_URL, headers=sh).json()["things"]["jobs_failed_24h"]
        check(failed1 == failed0, "health: jobs_failed_24h counts catalogue jobs only", str((failed0, failed1)))
    finally:
        db.sql("DELETE FROM broadcasts WHERE id = ANY(%s)", ids)


def _health_in_process():
    import server_info
    from ai_providers import status as ai_status
    check([server_info.tone("disk", v) for v in (79, 80, 90)] == ["fine", "watch", "problem"],
          "health: disk tone is fine under 80, watch from 80, problem from 90")
    check([server_info.tone("memory", v) for v in (0.2, 0.1, 0.04)] == ["fine", "watch", "problem"],
          "health: memory tone is fine from 15% available, watch under 15%, problem under 5%")
    now = datetime.now(UTC)
    ago = lambda minutes: (now - timedelta(minutes=minutes)).isoformat()  # noqa: E731
    items = [
        {"id": "a", "configured": True, "state": "failing", "last_error_at": ago(5)},
        {"id": "b", "configured": True, "state": "failing", "last_error_at": ago(20)},
        {"id": "c", "configured": True, "state": "cooling", "last_error_at": None},
        {"id": "d", "configured": False, "state": "cooling", "last_error_at": None},
        {"id": "e", "configured": False, "state": "failing", "last_error_at": ago(1)},
        {"id": "f", "configured": True, "state": "working", "last_error_at": ago(1)},
    ]
    check([i["id"] for i in ai_status.failing(items, now)] == ["a", "c"],
          "health: failing() keeps a configured provider failing in the last 15 minutes or cooling, nothing else",
          str([i["id"] for i in ai_status.failing(items, now)]))
    first = ai_status.failing([{"id": "g", "configured": True, "state": "failing",
                                "last_error_at": now - timedelta(minutes=14)}], now)
    check(len(first) == 1, "health: failing() reads a datetime last_error_at too")

    async def go():
        got = await ai_status.provider_status()
        return got
    got = _backend_async(go)
    check(len(got) == 3 and all(AI_STATUS_KEYS | {"backup_answers_1h"} == set(i) for i in got),
          "health: provider_status() gives the AI status items plus backup_answers_1h",
          str([sorted(i) for i in got][:1]))


def _health_ai_route(c, sh):
    r = c.get("/api/admin/ai/status", headers=sh)
    items = (r.json() or {}).get("providers") if r.status_code == 200 else None
    check(bool(items) and len(items) == 3 and all(set(i) == AI_STATUS_KEYS for i in items),
          "health: GET /api/admin/ai/status answers the same keys as before", str(items)[:300])


def _health_cap_hits():
    from plans import quota, store

    async def go():
        saved = store.cost_cap
        store.cost_cap = lambda plan: 0  # a cap of nothing: everybody is over it
        try:
            user = {"_id": "e2e-cap-" + uuid.uuid4().hex[:8]}
            now = datetime.now(UTC)
            n0 = quota.cap_hits_today(now)
            # the read-only checks (the admin's views, scheduled AI gates) never count
            viewed = await quota.over_cost_cap(user, now)
            viewed_family = await quota.family_over_cost_cap(user, "e2e-no-book", now)
            n_view = quota.cap_hits_today(now)
            # a refused request counts, once per person per day
            from plans.access import PlanError
            refused = []
            for _ in range(2):
                try:
                    await quota.require_under_cost_cap(user, "chat", now=now)
                except PlanError as e:
                    refused.append(e)
            n1 = quota.cap_hits_today(now)
            try:
                async with quota.use(user, "chat"):
                    pass
            except PlanError as e:
                refused.append(e)
            n2 = quota.cap_hits_today(now)
            hit = viewed and viewed_family and n_view == n0 and len(refused) == 3
            again = True
            old = {"2000-01-01": {"x"}}
            quota._cap_hits.update(old)
            try:
                await quota.require_under_cost_cap({"_id": "e2e-cap-other"}, "chat", now=now)
            except PlanError:
                pass
            kept = set(quota._cap_hits)
            return hit, again, n0, n1, n2, kept
        finally:
            store.cost_cap = saved
    try:
        hit, again, n0, n1, n2, kept = _backend_async(go)
    except Exception as e:  # noqa: BLE001
        check(False, "health: the cost cap hits run in-process", repr(e)[:300])
        return
    check(hit is True, "health: viewing a person over the cost cap changes no count; refusing three requests did",
          str((hit, n0, n1, n2)))
    check(n1 == n0 + 1 and n2 == n1,
          "health: a person refused by the cost cap counts once a day, however often they are stopped",
          str((n0, n1, n2)))
    check("2000-01-01" not in kept and len(kept) <= 2, "health: only today's and yesterday's cap hits are kept",
          str(kept))


def _health_cap_view_http(c, sh, made):
    """An admin opening the plan detail of a person over their cost cap doesn't count as 'stopped by the cap'."""
    p = _person(c, made, "capview")
    db.sql("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, estimated_cost_usd) "
           "VALUES (%s, %s, 'chat', 'claude', 'e2e', 100000)", uuid.uuid4().hex, p["id"])
    try:
        before = c.get(HEALTH_URL, headers=sh).json()["ai"]["cost_cap_hits_today"]
        r = c.get(f"/api/admin/users/{p['id']}/usage", headers=sh)
        capped = r.status_code == 200 and (r.json().get("month_spend_usd") or 0) >= (r.json().get("cost_cap_usd") or 1e9)
        after = c.get(HEALTH_URL, headers=sh).json()["ai"]["cost_cap_hits_today"]
        check(capped and after == before, "health: viewing a capped person's usage in the admin panel changes no count",
              str((r.status_code, capped, before, after)))
    finally:
        db.sql("DELETE FROM ai_usage WHERE user_id = %s", p["id"])


def _health_jobs_rule():
    """One rule for a failing job (job_catalog.failing_from / failing_jobs), shared with the alert check."""
    import job_catalog
    jobs = {j.id: j for j in job_catalog.JOBS}
    bad, ok = {"status": "failed"}, {"status": "ok"}
    check(job_catalog.failing_from({"stale_devices": [bad]}) == [(jobs["stale_devices"], bad)],
          "health: a job with alert_after 1 is failing on one bad finished run")
    check(job_catalog.failing_from({"due_broadcasts": [bad, bad]}) == [],
          "health: a job with alert_after 3 is not failing on two bad runs")
    check([j.id for j, _ in job_catalog.failing_from({"due_broadcasts": [bad, {"status": "problem"}, bad]})]
          == ["due_broadcasts"], "health: three bad runs in a row make an alert_after 3 job failing")
    check(job_catalog.failing_from({"due_broadcasts": [bad, ok, bad]}) == [],
          "health: a good run in between ends the streak")
    check(job_catalog.failing_from({"e2e-not-a-job": [bad], "gone": [bad]}) == [],
          "health: a job that isn't in the catalogue is never failing")

    async def go():
        from sql import job_runs
        now = datetime.now(UTC)
        job = _test_job_id()
        await job_runs.insert_finished(job, now - timedelta(minutes=3), "ok", "x")
        await job_runs.insert_finished(job, now - timedelta(minutes=2), "failed", "x")
        rid = uuid.uuid4().hex  # a newer run still in progress
        await job_runs.start(rid, job, now - timedelta(minutes=1), "schedule", None)
        await job_runs.insert_finished(job, now - timedelta(seconds=30), "skipped", "x")
        got = await job_runs.recent_finished([job, "e2e-none"], 3)
        listed = [j.id for j, _ in await job_catalog.failing_jobs()]
        return [r["status"] for r in got.get(job, [])], list(got), listed
    statuses, keys, listed = _backend_async(go)
    check(statuses == ["failed", "ok"] and len(keys) == 1,
          "health: recent_finished() gives the newest finished runs, skipping running and skipped ones", str((statuses, keys)))
    check(not any(j.startswith("e2e-") for j in listed),
          "health: failing_jobs() only looks at catalogue jobs (a failed test job id is ignored)", str(listed))


def _health_memory_and_size_in_process():
    import io
    import server_info
    import health_routes
    real_open = open
    fake = "MemTotal: 1000 kB\nMemFree: 10 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n"  # no MemAvailable

    def fake_open(path, *a, **k):
        return io.StringIO(fake) if path == "/proc/meminfo" else real_open(path, *a, **k)
    server_info.open = fake_open
    try:
        reading = server_info.memory()
        shown = health_routes._memory()
    finally:
        del server_info.open
    check(reading is not None and reading["available"] is None and shown["tone"] is None,
          "health: with no MemAvailable the memory is unknown, never a false problem", str((reading, shown)))

    async def go():
        real_read = server_info._read_size

        async def broken():
            raise RuntimeError("postgresql://u:SECRET@h/db")
        server_info._read_size = broken
        server_info._size.update(value=None, at=0.0, task=None)
        try:
            return await server_info.database()
        finally:
            server_info._read_size = real_read
            server_info._size.update(value=None, at=0.0, task=None)
    got = _backend_async(go)
    check(got.get("size_bytes") is None and got.get("ping_ms", -1) >= 0 and got.get("migration_ok") is True
          and "SECRET" not in json.dumps(got),
          "health: a failing size query only nulls size_bytes; the rest of the database part answers", str(got))


def _health_parts_in_process(sid):
    import health_routes

    async def go():
        async def slow():
            await asyncio.sleep(2)
            return {"x": 1}

        async def boom():
            raise RuntimeError("postgresql://user:SECRET@host/db")

        async def fine():
            return {"x": 1}
        began = time.monotonic()
        slow_out = await health_routes._part("slow", slow, 0.2)
        took = time.monotonic() - began
        boom_out = await health_routes._part("boom", boom, 1)
        fine_out = await health_routes._part("fine", fine, 1)
        # the whole route with one database part stuck: the rest still answer, and it doesn't wait for the stuck one
        async def very_slow():
            await asyncio.sleep(30)
        real, real_timeout = health_routes.server_info.database, health_routes.DB_TIMEOUT
        health_routes.server_info.database = very_slow
        health_routes.DB_TIMEOUT = 2.5
        try:
            began = time.monotonic()
            body = await health_routes.get_health(current_admin={"_id": sid, "role": "super_admin"})
            route_took = time.monotonic() - began
        finally:
            health_routes.server_info.database = real
            health_routes.DB_TIMEOUT = real_timeout
        # the size reading: a slow one answers the last reading (None at first) and finishes for the next request
        import server_info
        real_read, real_wait = server_info._read_size, server_info.SIZE_WAIT

        async def slow_read():
            await asyncio.sleep(0.5)
            server_info._size["value"], server_info._size["at"] = 4242, time.monotonic()
            return 4242
        server_info._read_size, server_info.SIZE_WAIT = slow_read, 0.1
        server_info._size.update(value=None, at=0.0, task=None)
        try:
            first = await server_info.database_size()
            await asyncio.sleep(0.8)
            second = await server_info.database_size()
        finally:
            server_info._read_size, server_info.SIZE_WAIT = real_read, real_wait
            server_info._size.update(value=None, at=0.0, task=None)
        return slow_out, took, boom_out, fine_out, body, route_took, (first, second)
    slow_out, took, boom_out, fine_out, body, route_took, sizes = _backend_async(go)
    check(sizes == (None, 4242), "health: a slow size reading answers none at first, then the reading", str(sizes))
    check(slow_out == {"error": "unavailable"} and took < 1.5, "health: a slow part is cut at its timeout",
          str((slow_out, took)))
    check(boom_out == {"error": "unavailable"} and "SECRET" not in json.dumps(boom_out),
          "health: a failing part answers unavailable without its error text", str(boom_out))
    check(fine_out == {"x": 1}, "health: a working part answers its value")
    check(body["database"] == {"error": "unavailable"} and body["server"].get("commit")
          and body["scheduler"].get("running") is not None and route_took < 5,
          "health: with the database part stuck the other parts still answer, and quickly",
          str((body["database"], route_took)))


def section_health():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        r = c.get(HEALTH_URL, headers=sh)
        if r.status_code == 404:
            check(False, "health: GET /api/admin/health exists", "404")
            return
        _health_route(c, sh, mod_h, adm_h)
        _health_things(c, sh)
        _health_ai_route(c, sh)
        made = []
        try:
            _health_cap_view_http(c, sh, made)
        finally:
            _cleanup(made, [])
        for fn, args in ((_health_in_process, ()), (_health_cap_hits, ()), (_health_jobs_rule, ()),
                         (_health_memory_and_size_in_process, ()), (_health_parts_in_process, (sid,))):
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001
                check(False, f"health: {fn.__name__} runs", repr(e)[:300])
    finally:
        db.sql("DELETE FROM broadcasts WHERE created_by_email = %s", "ops-health@example.com")
        db.sql("DELETE FROM job_runs WHERE job_id LIKE %s", "e2e-%")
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


SECTIONS = {"records": section_records, "jobs": section_jobs, "mail": section_mail, "health": section_health,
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
