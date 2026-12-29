"""Admin redesign Step 2, Round C: running the app (docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md).

Sections (named on the command line, all by default):
  records -- every scheduled job run is recorded (job_runs) by the scheduler's listener: the migration's tables and
    checks; submitted / executed / error / manual / max instances / missed events; a failing record write never
    raises; the catalogue's describers and that it matches the scheduler's jobs; the local tick's failures
    (TickResult); runs cut by a restart; the tidy job (old job records, alerts, notifications but the ones a job still
    reads before it sends, failed admin sign-ins); and the stub's own every-minute job recorded end to end.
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
    job), email, telegram (on, chat masked), AI providers and cost cap hits, things that need a look; the tone thresholds;
    failing(); the AI status route's keys unchanged; cap hits counted once per person per day (in-process); a slow or
    failing part cut at its timeout while the rest answer; no password, secret or connection string in any answer.
  channels -- the alert channels (super admin only): the alert settings (rules with their when text, the summary's
    defaults, Money in off), saving them (422 for an unknown rule, a time off the 15-minute step, an unknown include,
    email on for email_failing; logged once with what changed, nothing logged when nothing changed), "Email me alerts"
    (only opted-in super admins receive), Send a test alert (Telegram and email at once, 429 alert_test_too_soon within
    a minute, logged); Telegram from server settings only (off without both, the chat masked, a message cut to 4 000
    characters, the real sender's request shape against a local fake server, a failure kept as class and status with
    the token scrubbed); and no Round C answer, log row, job record or outbox line holds the stub's secrets.
  alerts -- the alert rules (in-process, test-only job ids): two checks at the same moment send one "Problem", a
    second check none, one "Still" 6 hours later, one "Fixed"; alert_after 3; runs that never finished raise nothing;
    the opt-in email and email_failing by Telegram only; one channel failing doesn't stop the other; a failing rule
    doesn't stop the others; once rows; the cost cap count resent only when higher and an hour on; 10 messages a check
    and one "And n more problems"; no address or token in any message; the alert_checks job and catalogue entry;
    quiet closes (closed_quietly, no message) for a day's row, a switched-off rule (at the check and when saved off), a
    retired rule and a job gone from the catalogue, which Open problems and the Overview then stop counting.
  summary -- the daily summary: build() (Money in only when included), gather() counts only, the summary time read
    defensively, the day claim and send_for (once per day, past days only), maybe_send before / after the set time,
    and the summary-preview route (super admin only). Don't run it between 08:25 and 08:40 Yangon time.
  attention -- GET /api/admin/attention (moderator and up): 401 without a login; jobs and alerts null for a moderator and
    an admin, present for a super admin; pending upgrade requests (held accounts hidden, as in the daily summary) with
    oldest_at, pending
    feedback with the bugs, scheduled broadcasts with next_at, failing AI providers; no email or secret in any answer.
  logkinds -- the Activity log's kind filter (changes / sign_ins / downloads): the sign-in set, every action ending in
    _exported, changes = the rest, no kind = all, another value 422, it combines with the other filters, super admin only.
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
    # ai_provider_failing: the stub's own check never closes an unknown provider's row (a job_failed row of a job id
    # with no runs would be closed quietly as a job gone from the catalogue).
    ins = ("INSERT INTO alert_events (id, rule, key, label, once, opened_at, resolved_at) "
           "VALUES (%s, 'ai_provider_failing', %s, 'E2E', %s, now(), %s)")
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
    row = db.sql("SELECT once, sent_count, last_sent_at, value, closed_quietly FROM alert_events WHERE id = %s", first)
    check(row and row[0]["once"] is False and row[0]["sent_count"] == 0 and row[0]["last_sent_at"] is None
          and row[0]["value"] is None and row[0]["closed_quietly"] is False,
          "records: alert_events defaults once false, sent_count 0, closed_quietly false", str(row))
    db.sql("DELETE FROM alert_events WHERE key = %s", key)
    col = db.sql("SELECT is_nullable FROM information_schema.columns WHERE table_name = 'alert_events' "
                 "AND column_name = 'closed_quietly'")
    check(col and col[0]["is_nullable"] == "NO", "records: alert_events.closed_quietly is not null", str(col))
    idx = {r["indexname"] for r in db.sql("SELECT indexname FROM pg_indexes WHERE tablename = 'local_job_runs'")}
    check("ix_local_job_runs_done_at" in idx,
          "records: local_job_runs has an index on done_at (the Done in 24 h count doesn't scan the table)", str(idx))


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
                "due_broadcasts", "purge_held_accounts", "tidy_records", "alert_checks", "plan_schedules"}
    cat = out["catalogue"]
    check(set(cat) == expected and set(out["jobs"]) == expected,
          "records: every scheduled job has a catalogue entry and every catalogue entry is scheduled",
          f"catalogue {sorted(cat)} scheduler {out['jobs']}")
    check(all(cat[j][2] is False for j in ("purge_held_accounts", "local_insights_tick"))
          and all(cat[j][2] is True for j in expected - {"purge_held_accounts", "local_insights_tick"}),
          "records: Run now is offered for every job but the purge and the insight tick", str(cat))
    every_15 = {"due_broadcasts", "custom_insight_sweeper", "alert_checks", "local_jobs_tick", "local_insights_tick",
                "plan_schedules"}
    check(all(cat.get(j, (0, 0, 0, 0))[3] == 3 for j in every_15)
          and all(cat[j][3] == 1 for j in expected - every_15 if j in cat),
          "records: alert_after is 3 for the jobs that run every 15 minutes or more often (the local ticks too: one "
          "failed run that works at the next tick sends no Problem / Fixed pair), 1 for the others", str(cat))
    check(cat.get("due_broadcasts", ("",))[0] == "Send scheduled broadcasts"
          and cat.get("due_broadcasts", ("", ""))[1] == "Every minute"
          and cat.get("expire_paid_plans", ("", ""))[1] == "Hourly at :05"
          and cat.get("stale_devices", ("", ""))[1] == "Daily at 3:15 AM"
          and cat.get("tidy_records", ("",))[0] == "Tidy old job records, alerts, notifications and failed sign-ins",
          "records: the catalogue carries the design's plain names and schedules", str(cat))
    check(out["by_id"] is True, "records: by_id finds a job and answers None for an unknown id")
    check(out["tidy"] and out["tidy"][:6] == (True, "Tidy old job records, alerts, notifications and failed sign-ins", 6 * 3600, True, 1, True)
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


def _records_tidy_people(c, made):
    """tidy_records on people's notifications (183 days) and failed admin sign-ins (365 days). A notice that a job looks
    up with no time limit before it sends stays while its goal or budget exists, and that job stays quiet after the tidy."""
    p = _person(c, made, "tidy")
    book = db.sql("SELECT id FROM books WHERE person_id = %s AND kind = 'personal'", p["id"])[0]["id"]
    now = datetime.now(UTC)
    today = now.date()
    due = today + timedelta(days=5)  # inside the default 7-day goal reminder
    goals = {}
    for key in ("sent", "control"):
        r = c.post("/api/goals", headers=p["h"], json={
            "name": f"Tidy {key}", "target_amount": 1000, "goal_type": "savings", "currency": "usd",
            "target_date": due.isoformat()})
        goals[key] = r.json().get("id")
    budgets = {}
    for key, start, end in (("ending_sent", -5, 2), ("ending_control", -5, 2), ("active_sent", 0, 20),
                            ("started_sent", 0, 20), ("active_control", 0, 20)):
        budgets[key] = f"ops-tidy-{key}-{uuid.uuid4().hex[:8]}"
        db.sql("INSERT INTO budgets (id, book_id, name, period, currency, start_date, end_date, total_budget, "
               "started_notified) VALUES (%s, %s, %s, 'custom', 'usd', %s, %s, 50, %s)", budgets[key], book, key,
               today + timedelta(days=start), today + timedelta(days=end), key.startswith("ending"))

    def notice(kind, days, read=False, **cols):
        nid = str(uuid.uuid4())
        row = {"id": nid, "user_id": p["id"], "type": kind, "title": "t", "message": "m", "is_read": read,
               "created_at": now - timedelta(days=days), **cols}
        db.sql(f"INSERT INTO notifications ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})", *row.values())
        return nid

    goal_key = {"goal_id": goals["sent"], "reminder_threshold": 7, "reminder_target_date": due, "book_id": book}
    old, young, kept = {}, {}, {}
    for read in (False, True):
        old[f"broadcast read={read}"] = notice("system_broadcast", 184, read)
        young[f"broadcast read={read}"] = notice("system_broadcast", 182, read)
    # A subject that still exists saves nothing by itself: these types are never looked up before a send, or only over
    # days (unusual spending, payment reminder) or minutes (large transaction, insights).
    for kind, cols in (("goal_achieved", {"goal_id": goals["sent"]}), ("goal_progress", {"goal_id": goals["sent"]}),
                       ("budget_threshold", {"budget_id": budgets["ending_sent"]}),
                       ("budget_exceeded", {"budget_id": budgets["ending_sent"]}),
                       ("budget_auto_created", {"budget_id": budgets["ending_sent"]}),
                       ("unusual_spending", {"book_id": book}), ("payment_reminder", {"label": "rent", "book_id": book}),
                       ("large_transaction", {"book_id": book}), ("weekly_insights_generated", {"book_id": book})):
        old[kind] = notice(kind, 184, **cols)
        young[kind] = notice(kind, 182, **cols)
    for days in (184, 1500):
        kept[f"goal {days}"] = notice("goal_approaching_date", days, True, **goal_key)
        kept[f"ending {days}"] = notice("budget_ending_soon", days, True, budget_id=budgets["ending_sent"])
        kept[f"active {days}"] = notice("budget_now_active", days, True, budget_id=budgets["active_sent"])
        kept[f"started {days}"] = notice("budget_started", days, True, budget_id=budgets["started_sent"])
    for kind in ("goal_approaching_date", "budget_ending_soon", "budget_now_active", "budget_started"):
        old[f"{kind}, subject deleted"] = notice(kind, 184)  # the link is SET NULL when the goal or budget goes
        young[f"{kind}, subject deleted"] = notice(kind, 182)

    from sql import admins as admins_db
    mail = f"{PREFIX}tidy-{uuid.uuid4().hex[:8]}@example.com"

    def log(action, days, admin_id=None):
        lid = str(uuid.uuid4())
        db.sql("INSERT INTO admin_action_logs (id, admin_id, admin_email, action, timestamp) VALUES (%s, %s, %s, %s, %s)",
               lid, admin_id, mail, action, now - timedelta(days=days))
        return lid
    old_logs = {log("admin_login_failed", 366), log("admin_login_failed", 366, "ops-tidy-admin")}
    kept_logs = {log("admin_login_failed", 364), log("admin_login_failed", 364, "ops-tidy-admin")}
    others = [a for a in admins_db.SIGN_IN_ACTIONS if a != "admin_login_failed"] + [
        "deleted_user", "user_held", "users_exported", "user_message_sent", "job_run_now", "settings_changed"]
    for action in others:
        kept_logs |= {log(action, 366), log(action, 3000)}

    async def tidy_now():
        import tidy
        return await tidy.tidy_records(now)

    async def send_again():
        """What each protected notice is there to stop: the local jobs that send them, run after the tidy."""
        import notification_service as ns
        stubenv.patch_loaded_modules()
        await ns.goal_deadline_reminders_for_person(p["id"], today, UTC)
        await ns.budget_ending_reminders_for_person(p["id"], today, UTC)
        await ns.budget_now_active_for_book(book, today, UTC)

    async def drift():
        import notification_service as ns
        from sql import notifications as ndb
        return ndb.KEPT_WHILE_SUBJECT_EXISTS, {t: ns.NOTIFICATION_LINKS[t] for t in ndb.KEPT_WHILE_SUBJECT_EXISTS}

    def left():
        return {r["id"] for r in db.sql("SELECT id FROM notifications WHERE user_id = %s", p["id"])}

    def names(group, ids):
        return sorted(k for k, v in group.items() if v in ids)

    def count(column, value, *kinds):
        return db.sql(f"SELECT count(*) AS n FROM notifications WHERE user_id = %s AND {column} = %s AND type = ANY(%s)",
                      p["id"], value, list(kinds))[0]["n"]
    try:
        first = _backend_async(tidy_now)
        ids = left()
        logs = {r["id"] for r in db.sql("SELECT id FROM admin_action_logs WHERE admin_email = %s", mail)}
        second = _backend_async(tidy_now)
        check(not names(old, ids),
              "records: tidy_records deletes notifications 184 days old, read or not", str(names(old, ids)))
        check(names(young, ids) == sorted(young), "records: tidy_records keeps notifications 182 days old",
              str(sorted(set(young) - set(names(young, ids)))))
        check(names(kept, ids) == sorted(kept),
              "records: tidy_records keeps, at any age, the notice of a goal or budget that still exists when a job looks "
              "for it with no time limit", str(sorted(set(kept) - set(names(kept, ids)))))
        check(not old_logs & logs, "records: tidy_records deletes failed admin sign-ins 366 days old",
              f"{len(old_logs & logs)} left")
        check(kept_logs <= logs, "records: tidy_records keeps failed sign-ins 364 days old and every other logged action "
              "at any age", f"{len(kept_logs - logs)} deleted")
        check(isinstance(first, int) and first >= len(old) + len(old_logs) and second == 0,
              "records: tidy_records counts what it deleted; a second run deletes 0", f"{first} then {second}")
        _backend_async(send_again)
        got = (count("goal_id", goals["sent"], "goal_approaching_date"),
               count("budget_id", budgets["ending_sent"], "budget_ending_soon"),
               count("budget_id", budgets["active_sent"], "budget_now_active", "budget_started"),
               count("budget_id", budgets["started_sent"], "budget_now_active", "budget_started"))
        check(got == (2, 2, 2, 2), "records: after the tidy the goal, ending-soon and now-active jobs do not send again",
              str(got))
        got = (count("goal_id", goals["control"], "goal_approaching_date"),
               count("budget_id", budgets["ending_control"], "budget_ending_soon"),
               count("budget_id", budgets["active_control"], "budget_now_active", "budget_started"))
        check(got == (1, 1, 1), "records: (control) the same jobs do send for a goal and budgets never told about",
              str(got))
        protected, links = _backend_async(drift)
        check(dict(protected) == links, "records: the protected notices name the subject link their type uses",
              str((protected, links)))
    except Exception as e:  # noqa: BLE001
        check(False, "records: tidy_records over notifications and sign-ins runs in-process", repr(e)[:300])
    finally:
        db.sql("DELETE FROM admin_action_logs WHERE admin_email = %s", mail)


def _records_server_start():
    import subprocess
    head = None
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        head = ScriptDirectory.from_config(Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).get_current_head()
    except Exception as e:  # noqa: BLE001
        check(False, "records: the Alembic head is readable", repr(e)[:200])
    if not db.sql("SELECT 1 AS x FROM server_starts LIMIT 1"):
        # In the full run, earlier suites take the database down past this table's migration and back up, which
        # empties it after the stub recorded its start. Record it again with the same code the stub's startup runs.
        async def again():
            import server_info
            await server_info.record_start()
        _backend_async(again)
        print("[INFO] records: server_starts was emptied by an earlier suite's migration test; start recorded again",
              flush=True)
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
        _records_tidy_people(c, made_users)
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
    keys = {"id", "name", "schedule", "run_now", "running", "next_run_at", "last_run", "runs_24h", "failed_24h",
            "failing"}
    check(all(keys <= set(j) for j in jobs.values()), "jobs: each job has the spec's fields",
          str([sorted(j) for j in jobs.values()][:1]))
    check(all(isinstance(j.get("runs_24h"), int) and isinstance(j.get("failed_24h"), int)
              and isinstance(j.get("running"), bool) and isinstance(j.get("failing"), bool) for j in jobs.values()),
          "jobs: runs_24h and failed_24h are counts, running and failing yes/no")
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
    check(len(local) == 10 and len(by_id) == 10, "jobs: local_jobs has 10 rows", str([row.get("id") for row in local]))
    check(by_id.get("daily_reminder", {"time": 0}).get("time") is None and "daily_reminder" in by_id,
          "jobs: the daily reminder has no time of its own (each person's own)", str(by_id.get("daily_reminder")))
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
    check(len(logs) == 1 and logs[0]["details"] == "Tidy old job records, alerts, notifications and failed sign-ins",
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
            es.send_verification_email(to4, "123456")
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
                    es.send_verification_email(f"{PREFIX}count@example.com", "123456")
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
    tg = b["telegram"] or {}
    check(tg.get("configured") is True and tg.get("chat") == "\u2022" * (len(TG_CHAT) - 3) + TG_CHAT[-3:]
          and TG_CHAT not in r.text and "last_error" in tg,
          "health: telegram is on (the stub's settings) with the chat masked but its last 3 characters",
          str(b["telegram"]))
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
    check(job_catalog.failing_from({"local_jobs_tick": [bad, ok, ok]}) == []
          and [j.id for j, _ in job_catalog.failing_from({"local_jobs_tick": [bad, bad, bad]})] == ["local_jobs_tick"],
          "health: one failed local tick isn't failing (no Problem then Fixed 15 minutes later); three in a row are")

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
        # The bounded readers (one LIMIT per job): the limit holds per job, and the newest run of each job is found.
        many = _test_job_id()
        for i in range(4):
            await job_runs.insert_finished(many, now - timedelta(minutes=10 - i), "ok" if i % 2 else "failed", "x")
        two = await job_runs.recent_finished([job, many], 2)
        latest = await job_runs.latest_per_job([job, many, "e2e-none"])
        bounded = {"two": {k: [r["status"] for r in v] for k, v in two.items()},
                   "latest": {k: (v["status"], v["started_at"]) for k, v in latest.items()},
                   "many_newest": now - timedelta(minutes=7), "job_newest": now - timedelta(seconds=30)}
        return [r["status"] for r in got.get(job, [])], list(got), listed, bounded, job, many
    statuses, keys, listed, bounded, job, many = _backend_async(go)
    check(statuses == ["failed", "ok"] and len(keys) == 1,
          "health: recent_finished() gives the newest finished runs, skipping running and skipped ones", str((statuses, keys)))
    check(bounded["two"] == {job: ["failed", "ok"], many: ["ok", "failed"]},
          "health: recent_finished() keeps the limit per job when it reads several jobs", str(bounded["two"]))
    lat = bounded["latest"]
    check(set(lat) == {job, many} and lat[job] == ("skipped", bounded["job_newest"])
          and lat[many] == ("ok", bounded["many_newest"]),
          "health: latest_per_job(ids) gives each listed job's newest run (any status) and leaves out a job with none",
          str(lat))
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


# ---------------------------------------------------------------------------------------------------------- channels
ALERTS_URL = "/api/admin/alerts"
TG_TOKEN_MARK = "SECRET"  # the stub's TELEGRAM_BOT_TOKEN holds it (e2e-telegram-SECRET-token)
TG_CHAT = "e2e-chat-4242"  # the stub's TELEGRAM_CHAT_ID
ALERT_TEST_TEXT = "Test: alerts from Toe Pwar reach you here."
RULE_IDS = ["job_failed", "ai_provider_failing", "email_failing", "disk_low", "backup_late", "broadcast_failed",
            "ai_cost_high", "cost_cap_reached"]
DEFAULT_INCLUDE = {"new_people", "requests_waiting", "failed_jobs", "ai_cost", "new_feedback", "plans_ending"}


class _TelegramEnv:
    """Sets (a value) or clears (None) TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID for the block, then puts both back."""

    def __init__(self, token=None, chat=None):
        self.values = {"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": chat}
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


def _telegram_lines(since_line, text=None):
    return [x for x in _outbox_lines("telegram", since_line) if text is None or x.get("text") == text]


def _logs_of(admin_id, action):
    return db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s AND action = %s ORDER BY timestamp",
                  admin_id, action)


def _channels_roles(c, mod_h, adm_h):
    for role, h in (("moderator", mod_h), ("admin", adm_h)):
        codes = (c.get(ALERTS_URL, headers=h).status_code,
                 c.put(ALERTS_URL, headers=h, json={"rules": [], "summary": {}}).status_code,
                 c.put(f"{ALERTS_URL}/me", headers=h, json={"alert_email": True}).status_code,
                 c.post(f"{ALERTS_URL}/test", headers=h).status_code)
        check(codes == (403, 403, 403, 403), f"channels: a {role} is refused 403 on every alerts route", str(codes))
    codes = (c.get(ALERTS_URL).status_code, c.post(f"{ALERTS_URL}/test").status_code)
    check(all(x in (401, 403) for x in codes), "channels: no token is refused", str(codes))


def _channels_get(c, sh):
    r = c.get(ALERTS_URL, headers=sh)
    if r.status_code != 200:
        check(False, "channels: a super admin reads the alert settings", f"{r.status_code} {r.text[:200]}")
        return None
    b = r.json()
    rules = b.get("rules") or []
    check([x.get("id") for x in rules] == RULE_IDS
          and all({"id", "title", "when", "on", "telegram", "email", "email_allowed"} <= set(x) for x in rules)
          and all(x["title"] and x["when"] for x in rules),
          "channels: every rule is listed with its title, when, on, telegram, email and email_allowed",
          str([x.get("id") for x in rules]))
    by = {x["id"]: x for x in rules}
    check([x["id"] for x in rules if not x["email_allowed"]] == ["email_failing"],
          "channels: only email_failing can't go by email", str([(x["id"], x["email_allowed"]) for x in rules]))
    check(all(x["on"] and x["telegram"] for x in rules) and by.get("email_failing", {}).get("email") is False
          and all(x["email"] for x in rules if x["id"] != "email_failing"),
          "channels: the defaults: every rule on and by Telegram, by email too except email_failing")
    s = b.get("summary") or {}
    check(s.get("on") is True and s.get("time") == "08:30" and s.get("telegram") is True
          and set(s.get("include") or []) == DEFAULT_INCLUDE and "money_in" not in (s.get("include") or []),
          "channels: the summary defaults: on, 08:30, Telegram, Money in not included", str(s))
    opts = {o["id"]: o for o in b.get("include_options") or []}
    check(set(opts) == DEFAULT_INCLUDE | {"money_in"} and opts["money_in"]["default"] is False
          and all(o["default"] for k, o in opts.items() if k != "money_in") and all(o.get("label") for o in opts.values()),
          "channels: the include options, Money in off by default", str(list(opts)))
    tg = ((b.get("channels") or {}).get("telegram")) or {}
    check(tg.get("configured") is True and tg.get("chat") == "\u2022" * (len(TG_CHAT) - 3) + "242"
          and TG_CHAT not in r.text,
          "channels: Telegram is on with the chat masked but its last 3 characters", str(tg))
    em = ((b.get("channels") or {}).get("email")) or {}
    check(em.get("configured") is True and isinstance(em.get("alert_recipients"), list)
          and isinstance(em.get("summary_recipients"), list), "channels: the email channel and its recipients", str(em))
    check(b.get("me") == {"alert_email": False, "summary_email": False}, "channels: me: both email choices off",
          str(b.get("me")))
    return b


def _channels_put(c, sh, sid, got):
    def put(body):
        return c.put(ALERTS_URL, headers=sh, json=body)
    for body, what in (({"summary": {"time": "08:20"}}, "a time off the 15-minute step"),
                       ({"summary": {"time": "8:30"}}, "a time not HH:MM"),
                       ({"rules": [{"id": "e2e-nope", "on": True}]}, "an unknown rule"),
                       ({"rules": [{"id": "email_failing", "email": True}]}, "email on for email_failing"),
                       ({"summary": {"include": ["e2e-nope"]}}, "an unknown include"),
                       ({"rules": [{"id": "disk_low", "on": "yes"}]}, "a switch that isn't true or false")):
        r = put(body)
        check(r.status_code == 422, f"channels: saving {what} is 422", f"{r.status_code} {r.text[:200]}")
    check(_logs_of(sid, "alert_settings_changed") == [], "channels: a refused save logs nothing")
    rules = [{**x, "on": False} if x["id"] == "ai_cost_high" else x for x in got["rules"]]
    summary = {**got["summary"], "include": list(got["summary"]["include"]) + ["money_in"]}
    r = put({"rules": rules, "summary": summary})
    b = r.json() if r.status_code == 200 else {}
    by = {x["id"]: x for x in b.get("rules") or []}
    check(r.status_code == 200 and by.get("ai_cost_high", {}).get("on") is False
          and "money_in" in (b.get("summary") or {}).get("include", []),
          "channels: Money in added and Unusual AI cost off are saved", f"{r.status_code} {r.text[:200]}")
    g = c.get(ALERTS_URL, headers=sh).json()
    check({x["id"]: x["on"] for x in g["rules"]}.get("ai_cost_high") is False and "money_in" in g["summary"]["include"]
          and g["summary"]["time"] == "08:30", "channels: the saved settings are read back")
    logs = _logs_of(sid, "alert_settings_changed")
    check(len(logs) == 1 and "money_in" in (logs[0]["details"] or "") and "ai_cost_high" in (logs[0]["details"] or ""),
          "channels: one alert_settings_changed log naming both changes", str(logs))
    r = put({"rules": rules, "summary": summary})
    check(r.status_code == 200 and len(_logs_of(sid, "alert_settings_changed")) == 1,
          "channels: saving the same settings again logs nothing", str(r.status_code))
    r = put({"rules": {"disk_low": {"telegram": False}}, "summary": {"time": "09:45"}})
    g = c.get(ALERTS_URL, headers=sh).json()
    d = {x["id"]: x for x in g["rules"]}
    check(r.status_code == 200 and d["disk_low"]["telegram"] is False and d["disk_low"]["on"] is True
          and d["ai_cost_high"]["on"] is False and g["summary"]["time"] == "09:45" and "money_in" in g["summary"]["include"],
          "channels: a partial save (rules keyed by id) changes only what it names", str((r.status_code, d["disk_low"])))
    db.sql("UPDATE app_settings SET value = %s WHERE key = 'alerts'",
           json.dumps({"rules": {"email_failing": {"email": True}, "e2e-gone": {"on": False}, "disk_low": "x"},
                       "summary": {"time": "nope", "include": ["e2e-gone", "money_in"], "extra": 1}, "junk": 1}))
    g = c.get(ALERTS_URL, headers=sh).json()
    d = {x["id"]: x for x in g["rules"]}
    check(d["email_failing"]["email"] is False and [x["id"] for x in g["rules"]] == RULE_IDS and d["disk_low"]["on"] is True
          and g["summary"]["time"] == "08:30" and g["summary"]["include"] == ["money_in"] and "extra" not in g["summary"],
          "channels: stored settings are read over the defaults: unknown and broken values dropped, email_failing "
          "never by email", str((d["email_failing"], g["summary"])))


def _channels_me(c, sh, sid, semail, made_admins):
    r = c.put(f"{ALERTS_URL}/me", headers=sh, json={"alert_email": "yes"})
    check(r.status_code == 422, "channels: an email choice that isn't true or false is 422", str(r.status_code))
    r = c.put(f"{ALERTS_URL}/me", headers=sh, json={"alert_email": True})
    check(r.status_code == 200 and r.json() == {"alert_email": True, "summary_email": False},
          "channels: Email me alerts is switched on (me)", f"{r.status_code} {r.text[:200]}")
    # an admin (not super) with the flag set by SQL is never a recipient
    adm_email = f"{PREFIX}alertadm-{uuid.uuid4().hex[:8]}@example.com"
    aid = str(uuid.uuid4())
    made_admins.append(aid)
    db.sql("INSERT INTO admins (id, name, email, password, role, alert_email, summary_email) "
           "VALUES (%s, 'ops alert admin', %s, 'x', 'admin', true, true)", aid, adm_email)
    g = c.get(ALERTS_URL, headers=sh).json()
    em = g["channels"]["email"]
    check(g["me"] == {"alert_email": True, "summary_email": False}
          and {"name": "ops super_admin", "email": semail} in em["alert_recipients"]
          and all(x["email"] != semail for x in em["summary_recipients"]),
          "channels: the caller is listed under alert_recipients only", str(em)[:300])
    check(all(x["email"] != adm_email for x in em["alert_recipients"] + em["summary_recipients"]),
          "channels: an admin who isn't a super admin is never a recipient, whatever their flags")
    logs = _logs_of(sid, "alert_email_choice_changed")
    check([x["details"] for x in logs] == ["alert emails on"], "channels: the choice is logged alert_email_choice_changed",
          str(logs))
    r = c.put(f"{ALERTS_URL}/me", headers=sh, json={"alert_email": True})
    check(r.status_code == 200 and len(_logs_of(sid, "alert_email_choice_changed")) == 1,
          "channels: the same choice again logs nothing")
    r = c.put(f"{ALERTS_URL}/me", headers=sh, json={"summary_email": True})
    r2 = c.put(f"{ALERTS_URL}/me", headers=sh, json={"summary_email": False})
    check(r.json() == {"alert_email": True, "summary_email": True} and r2.json() == {"alert_email": True, "summary_email": False}
          and [x["details"] for x in _logs_of(sid, "alert_email_choice_changed")][1:] == ["summary emails on",
                                                                                         "summary emails off"],
          "channels: the summary choice is switched on and off on its own, each logged", str((r.text, r2.text)))


def _channels_test_alert(c, sh, sid, semail):
    start = _outbox_len()
    r = c.post(f"{ALERTS_URL}/test", headers=sh)
    if r.status_code == 429:  # a test alert from an earlier run less than a minute ago
        time.sleep(61)
        start = _outbox_len()
        r = c.post(f"{ALERTS_URL}/test", headers=sh)
    b = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and b.get("telegram") == "sent" and b.get("telegram_error") is None
          and b.get("email") == {"sent": 1, "failed": 0},
          "channels: Send a test alert answers Telegram sent and one email sent", f"{r.status_code} {r.text[:300]}")
    tg = _telegram_lines(start, ALERT_TEST_TEXT)
    check(len(tg) == 1 and tg[0].get("chat_id") == TG_CHAT and set(tg[0]) == {"kind", "chat_id", "text"},
          "channels: one Telegram message with the test text went to the configured chat (no token recorded)", str(tg))
    mails = _wait_smtp_to(semail, start, seconds=5)
    body = " ".join((mails[0].get("args") or [""])) if mails else ""
    check(len(mails) == 1 and "Subject: Toe Pwar alert: Test" in body and ALERT_TEST_TEXT in body,
          "channels: one test alert email to the opted-in caller", body[:300])
    logs = _logs_of(sid, "alert_test_sent")
    check(len(logs) == 1 and "telegram sent" in logs[0]["details"] and "email 1 sent, 0 failed" in logs[0]["details"],
          "channels: the test is logged alert_test_sent with each channel's result", str(logs))
    r = c.post(f"{ALERTS_URL}/test", headers=sh)
    check(r.status_code == 429 and _code(r) == "alert_test_too_soon",
          "channels: another test within a minute is 429 alert_test_too_soon", f"{r.status_code} {r.text[:200]}")
    check(len(_telegram_lines(start, ALERT_TEST_TEXT)) == 1, "channels: the refused test sent nothing")


class _FakeTelegram:
    """A local HTTP server standing in for api.telegram.org: records each request, answers `status`."""

    def __init__(self, status=200):
        import http.server
        import threading
        seen, answer = [], status

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                seen.append({"path": self.path, "type": self.headers.get("Content-Type"),
                             "body": json.loads(self.rfile.read(n) or b"{}")})
                payload = json.dumps({"ok": answer == 200, "description": "e2e"}).encode()
                self.send_response(answer)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass
        self.seen = seen
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()
        return False


def _channels_in_process():
    import contextlib
    import io
    import logging
    import telegram_alerts as tg
    marker = f"e2e channels {uuid.uuid4().hex[:8]}"
    out, handler = io.StringIO(), logging.StreamHandler(io.StringIO())
    logging.getLogger().addHandler(handler)
    saved_level = logging.getLogger().level
    logging.getLogger().setLevel(logging.DEBUG)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            start = _outbox_len()
            with _TelegramEnv():
                off = (tg.settings(), tg.configured(), tg.masked_chat(), asyncio.run(tg.send(marker + " off")))
            with _TelegramEnv(token="e2e-telegram-SECRET-token"):
                half = (tg.configured(), asyncio.run(tg.send(marker + " half")))
            with _TelegramEnv(token="   ", chat="  "):
                blank = tg.configured()
            on = (tg.configured(), tg.masked_chat())
            stubenv.set_telegram_failure(True)
            try:
                failed = asyncio.run(tg.send(marker + " fail"))
                err = tg.last_error()
            finally:
                stubenv.clear_telegram_failure()
            long = asyncio.run(tg.send(marker + " " + "x" * 5000))
            ok_after = asyncio.run(tg.send(marker + " ok"))
            # the real sender (stubenv keeps it as REAL_TELEGRAM_POST) against local fake servers, never Telegram
            real_base, fake_post = tg.API_BASE, tg._post
            tg._post = stubenv.REAL_TELEGRAM_POST
            try:
                with _FakeTelegram(200) as fake:
                    tg.API_BASE = fake.base
                    sent_real = asyncio.run(tg.send(marker + " real"))
                with _FakeTelegram(401) as fake401:
                    tg.API_BASE = fake401.base
                    refused = asyncio.run(tg.send(marker + " real 401"))
                    err401 = tg.last_error()
                tg.API_BASE = "http://127.0.0.1:9"  # a dead local port: the connection is refused
                dead = asyncio.run(tg.send(marker + " dead"))
                err_dead = tg.last_error()
                with _TelegramEnv(token="e2e bad SECRET token", chat=TG_CHAT):  # a space: the URL itself is refused
                    bad_url = asyncio.run(tg.send(marker + " bad url"))
                    err_bad = tg.last_error()
            finally:
                tg._post, tg.API_BASE = fake_post, real_base
    finally:
        logging.getLogger().removeHandler(handler)
        logging.getLogger().setLevel(saved_level)
    printed = out.getvalue() + handler.stream.getvalue()
    mine = [x for x in _outbox_lines("telegram", start) if str(x.get("text", "")).startswith(marker)]
    texts = [x["text"] for x in mine]
    check(off == (None, False, None, "off") and half == (False, "off") and blank is False,
          "channels: Telegram is off unless both settings are set (blank counts as unset); send() answers off",
          str((off, half, blank)))
    check(on == (True, "\u2022" * (len(TG_CHAT) - 3) + "242"), "channels: masked_chat() hides all but the last 3",
          str(on))
    check(failed == "failed" and isinstance(err, dict) and "401" in err.get("error", "") and "SECRET" not in json.dumps(err)
          and err.get("at"), "channels: a failed send answers failed, keeping the class and status without the token",
          str(err))
    check(long == "sent" and ok_after == "sent" and any(t.startswith(marker + " x") and len(t) == 4000 for t in texts)
          and not any(t in (marker + " off", marker + " half", marker + " fail") for t in texts),
          "channels: a long message is cut to 4 000 characters; nothing was recorded while off or failing",
          str([len(t) for t in texts]))
    req = fake.seen[0] if fake.seen else {}
    check(sent_real == "sent" and len(fake.seen) == 1
          and req.get("path") == "/bote2e-telegram-SECRET-token/sendMessage"
          and (req.get("type") or "").startswith("application/json")
          and req.get("body") == {"chat_id": TG_CHAT, "text": marker + " real", "disable_web_page_preview": True},
          "channels: the real sender posts JSON {chat_id, text, disable_web_page_preview} to /bot<token>/sendMessage",
          str((sent_real, fake.seen))[:300])
    check(refused == "failed" and (err401 or {}).get("error") == "HTTPError (401)",
          "channels: a refusal by Telegram is failed, kept as HTTPError (401)", str((refused, err401)))
    check(dead == "failed" and bad_url == "failed" and "SECRET" not in json.dumps([err_dead, err_bad])
          and "bot" not in json.dumps([err_dead, err_bad]),
          "channels: a refused connection and a bad URL are failed, kept without the URL or the token",
          str((err_dead, err_bad)))
    check("SECRET" not in printed and "/bot" not in printed,
          "channels: nothing printed or logged holds the token or the URL", printed[:300])
    check(not any("SECRET" in json.dumps(x) for x in mine), "channels: no outbox Telegram line holds the token")


def _channels_no_secret(c, sh, start_line, began):
    texts = []
    for url in ("/api/admin/jobs", HEALTH_URL, MAIL_URL, ALERTS_URL):
        r = c.get(url, headers=sh)
        texts.append((url, r.status_code, r.text))
    check(all(code == 200 for _, code, _ in texts) and not any(TG_TOKEN_MARK in t for _, _, t in texts),
          "channels: no Round C answer (jobs, health, mail, alerts) holds the token",
          str([(u, code, TG_TOKEN_MARK in t) for u, code, t in texts]))
    logs = db.sql("SELECT action, details FROM admin_action_logs WHERE timestamp >= %s", began)
    check(not any(TG_TOKEN_MARK in json.dumps(x, default=str) for x in logs),
          "channels: no admin_action_logs row written in the section holds the token", str(len(logs)))
    errors = db.sql("SELECT error FROM job_runs WHERE error LIKE %s", f"%{TG_TOKEN_MARK}%")
    check(errors == [], "channels: no job record holds the token", str(errors)[:200])
    lines = []
    if os.path.exists(OUTBOX):
        with open(OUTBOX, encoding="utf-8") as f:
            lines = [line for i, line in enumerate(f) if i >= start_line]
    check(not any(TG_TOKEN_MARK in line for line in lines),
          "channels: no outbox line written in the section holds the token", str(len(lines)))


def section_channels():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    start_line, began = _outbox_len(), datetime.now(UTC) - timedelta(seconds=2)
    stored = db.sql("SELECT value FROM app_settings WHERE key = 'alerts'")
    db.sql("DELETE FROM app_settings WHERE key = 'alerts'")  # start from the code's defaults
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        semail = db.admins.find_one({"_id": sid})["email"]
        r = c.get(ALERTS_URL, headers=sh)
        if r.status_code == 404:
            check(False, "channels: GET /api/admin/alerts exists", "404")
        _channels_roles(c, mod_h, adm_h)
        got = _channels_get(c, sh)
        if got is not None:
            _channels_put(c, sh, sid, got)
            _channels_me(c, sh, sid, semail, made_admins)
            _channels_test_alert(c, sh, sid, semail)
        try:
            _channels_in_process()
        except Exception as e:  # noqa: BLE001
            check(False, "channels: the Telegram sender runs in-process", repr(e)[:300])
        _channels_no_secret(c, sh, start_line, began)
    finally:
        try:
            stubenv.clear_telegram_failure()
        except Exception:  # noqa: BLE001 - not there before the alert channels
            pass
        db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
        if stored:
            db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts', %s)", stored[0]["value"])
        _cleanup([], made_admins)


# -------------------------------------------------------------------------------------------------------------- alerts
def _clear_of_alert_check():
    """Wait until the stub's own alert_checks (every 5 minutes, UTC) is well past its run and not about to start, so a
    short block of in-process checks on rows it also reads (date keys, the summary day) can't interleave with it."""
    while True:
        now = datetime.now(UTC)
        into = (now.minute % 5) * 60 + now.second
        if 30 <= into <= 270:
            return
        time.sleep(1)


def _alert_job(alert_after=1):
    """A test catalogue job the stub never schedules: a unique id and name."""
    import job_catalog
    jid = _test_job_id()
    return job_catalog.CatalogJob(jid, f"E2E test job {jid[4:]}", "Every hour", True, alert_after,
                                  lambda retval: ("Done", 0))


def _run_row(job_id, status, minutes_ago, error=None):
    at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    db.sql("INSERT INTO job_runs (id, job_id, started_at, finished_at, status, error) VALUES (%s, %s, %s, %s, %s, %s)",
           uuid.uuid4().hex, job_id, at, None if status == "running" else at, status, error)


def _alert_check(**kw):
    import alert_rules
    return _backend_async(lambda: alert_rules.check(**kw))


def _tg_with(since_line, word):
    return [x for x in _outbox_lines("telegram", since_line) if word in str(x.get("text", ""))]


def _events_of(rule, key):
    return db.sql("SELECT * FROM alert_events WHERE rule = %s AND key = %s ORDER BY opened_at", rule, key)


def _two_checks_at_once(**kw):
    """alert_rules.check(**kw) in two threads at the same moment, each with its own event loop and database engine."""
    import threading
    import alert_rules  # noqa: F401 - imported once before the threads
    from sql import db as sqldb
    from sqlalchemy.ext.asyncio import create_async_engine
    barrier = threading.Barrier(2)
    local = threading.local()
    saved = sqldb.get_engine

    def per_thread():
        engine = getattr(local, "engine", None)
        if engine is None:
            engine = local.engine = create_async_engine(sqldb._async_url(os.environ["DATABASE_URL"]), pool_size=3)
        return engine
    results, errors = [], []

    def run():
        async def go():
            import alert_rules as ar
            try:
                barrier.wait(15)
                return await ar.check(**kw)
            finally:
                engine = getattr(local, "engine", None)
                if engine is not None:
                    await engine.dispose()
        try:
            results.append(asyncio.run(go()))
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e)[:300])
    sqldb.get_engine = per_thread
    try:
        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
    finally:
        sqldb.get_engine = saved
    return results, errors


def _alerts_once_each(c, sh):
    job = _alert_job(1)
    _run_row(job.id, "failed", 5, "RuntimeError: could not reach ops-someone@example.com")
    start = _outbox_len()
    results, errors = _two_checks_at_once(jobs=[job], rules={"job_failed"})
    rows = _events_of("job_failed", job.id)
    lines = _tg_with(start, job.name)
    check(not errors and len(results) == 2 and sum(r.get("opened", 0) for r in results) == 1,
          "alerts: two checks at the same moment open the problem once", str((results, errors)))
    check(len(rows) == 1 and rows[0]["resolved_at"] is None and rows[0]["sent_count"] == 1
          and rows[0]["last_sent_at"] is not None and rows[0]["once"] is False,
          "alerts: exactly one open alert_events row, sent once", str(rows)[:300])
    check(len(lines) == 1 and lines[0]["text"].startswith("Problem: A background job failed\n")
          and job.name in lines[0]["text"] and lines[0].get("chat_id") == TG_CHAT,
          "alerts: exactly one Telegram 'Problem:' message naming the job", str(lines)[:400])
    text = lines[0]["text"] if lines else ""
    check("RuntimeError" in text and "@" not in text and "could not reach" not in text,
          "alerts: the message names the error's class only, never its message (R17)", text[:300])
    r = c.get(ALERTS_URL, headers=sh)
    b = r.json() if r.status_code == 200 else {}
    check(any(x.get("key") == job.id and x.get("title") == "A background job failed" for x in b.get("recent") or [])
          and any(x.get("key") == job.id for x in b.get("open_alerts") or []),
          "alerts: GET /api/admin/alerts lists the test job's event under recent and open_alerts",
          f"{r.status_code} {str(b.get('recent'))[:200]}")
    again = _alert_check(jobs=[job], rules={"job_failed"})
    check(len(_tg_with(start, job.name)) == 1 and again.get("opened") == 0 and again.get("reminded") == 0,
          "alerts: a second check while the problem lasts sends nothing (6 h quiet)", str(again))
    db.sql("UPDATE alert_events SET last_sent_at = last_sent_at - interval '7 hours' WHERE rule = 'job_failed' "
           "AND key = %s", job.id)
    still = _alert_check(jobs=[job], rules={"job_failed"})
    lines = _tg_with(start, job.name)
    check(len(lines) == 2 and lines[1]["text"].startswith("Still: A background job failed\n")
          and still.get("reminded") == 1 and _events_of("job_failed", job.id)[0]["sent_count"] == 2,
          "alerts: 6 hours after the last message one 'Still:' reminder goes", str((still, [x["text"][:60] for x in lines])))
    _run_row(job.id, "ok", 1)
    fixed = _alert_check(jobs=[job], rules={"job_failed"})
    lines = _tg_with(start, job.name)
    rows = _events_of("job_failed", job.id)
    check(len(lines) == 3 and lines[2]["text"] == f"Fixed: A background job failed\n{job.name}"
          and fixed.get("resolved") == 1 and rows[0]["resolved_at"] is not None and rows[0]["closed_quietly"] is False,
          "alerts: a newer ok run sends one 'Fixed:' and resolves the row (not closed quietly)",
          str((fixed, [x["text"][:60] for x in lines], rows[0]["resolved_at"] if rows else None)))
    last = _alert_check(jobs=[job], rules={"job_failed"})
    check(len(_tg_with(start, job.name)) == 3 and last.get("sent") == 0,
          "alerts: a fourth check sends nothing", str(last))


def _alerts_alert_after():
    job = _alert_job(3)
    start = _outbox_len()
    _run_row(job.id, "failed", 10)
    _run_row(job.id, "problem", 9)
    _alert_check(jobs=[job], rules={"job_failed"})
    check(_tg_with(start, job.name) == [], "alerts: alert_after 3 -- two bad runs in a row send nothing")
    _run_row(job.id, "failed", 8)
    _alert_check(jobs=[job], rules={"job_failed"})
    lines = _tg_with(start, job.name)
    check(len(lines) == 1 and lines[0]["text"].startswith("Problem:"),
          "alerts: alert_after 3 -- the third bad run in a row sends one Problem", str(lines)[:300])
    calm = _alert_job(1)  # runs that never finished their work don't count: a deploy causes no alert
    for i, status in enumerate(("interrupted", "skipped", "missed", "running")):
        _run_row(calm.id, status, 10 - i)
    _alert_check(jobs=[calm], rules={"job_failed"})
    check(_tg_with(start, calm.name) == [] and _events_of("job_failed", calm.id) == [],
          "alerts: interrupted, skipped, missed and running runs never raise an alert")


def _alerts_email(c, made_admins):
    sh, sid = _admin(c, "super_admin")
    made_admins.append(sid)
    semail = db.admins.find_one({"_id": sid})["email"]
    db.sql("UPDATE admins SET alert_email = true WHERE id = %s", sid)
    job = _alert_job(1)
    _run_row(job.id, "failed", 3)
    start = _outbox_len()
    _alert_check(jobs=[job], rules={"job_failed"})
    mails = _smtp_lines_to(semail, start)
    body = " ".join(mails[0].get("args") or []) if mails else ""
    check(len(mails) == 1 and "Subject: Toe Pwar alert: A background job failed" in body and job.name in body
          and "Problem:" in body, "alerts: the Problem also goes as one email to the opted-in super admin",
          body[:300])
    # email_failing never goes by email, whatever the stored settings say
    db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts', %s) ON CONFLICT (key) DO UPDATE SET value = "
           "EXCLUDED.value", json.dumps({"rules": {"email_failing": {"on": True, "telegram": True, "email": True}}}))
    start = _outbox_len()
    marker = f"e2e email failing {uuid.uuid4().hex[:6]}"
    import alert_rules
    res = _backend_async(lambda: alert_rules.deliver("email_failing", f"Problem: Emails are failing\n{marker}"))
    check(res.get("email") is None and res.get("telegram") == "sent" and _smtp_lines_to(semail, start) == []
          and len(_tg_with(start, marker)) == 1,
          "alerts: email_failing goes by Telegram only even when its stored email switch is on", str(res))
    import email_service

    async def evaluate(n, success):
        saved = email_service.mail_stats
        email_service.mail_stats = lambda: {"consecutive_failures": n, "last_success_at": success}
        try:
            return await alert_rules.EVALUATORS["email_failing"](datetime.now(UTC), {})
        finally:
            email_service.mail_stats = saved
    three = _backend_async(lambda: evaluate(3, None))
    two = _backend_async(lambda: evaluate(2, None))
    ok = _backend_async(lambda: evaluate(0, "2026-12-20T00:00:00+00:00"))
    check([f.key for f in three.findings] == ["email"] and two.findings == [] and two.keys is None
          and ok.findings == [] and ok.keys == {"email"},
          "alerts: email_failing finds a problem at 3 failures in a row and is fixed only once an email went",
          str((three, two, ok))[:300])
    db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
    return semail


def _alerts_channel_isolation(semail):
    import alert_settings
    job = _alert_job(1)
    _run_row(job.id, "failed", 2)
    start = _outbox_len()
    stubenv.set_telegram_failure(True)
    try:
        res = _alert_check(jobs=[job], rules={"job_failed"})
    finally:
        stubenv.clear_telegram_failure()
    check(res.get("opened") == 1 and len(_smtp_lines_to(semail, start)) == 1 and _tg_with(start, job.name) == [],
          "alerts: with Telegram failing the email still goes and the check finishes", str(res))
    _alert_check(jobs=[job], rules={"job_failed"})
    check(_tg_with(start, job.name) == [] and len(_smtp_lines_to(semail, start)) == 1,
          "alerts: a message is claimed before it is sent: a failed channel is not retried at the next check")
    job2 = _alert_job(1)
    _run_row(job2.id, "failed", 2)
    saved = alert_settings.email_admins

    async def broken(*a, **k):
        raise RuntimeError("mail is down")
    alert_settings.email_admins = broken
    try:
        start = _outbox_len()
        res = _alert_check(jobs=[job2], rules={"job_failed"})
    finally:
        alert_settings.email_admins = saved
    check(res.get("opened") == 1 and len(_tg_with(start, job2.name)) == 1,
          "alerts: with email failing Telegram still goes and the check finishes", str(res))


def _alerts_rule_failure_isolated():
    import alert_rules
    job = _alert_job(1)
    _run_row(job.id, "failed", 2)
    start = _outbox_len()
    saved = alert_rules.EVALUATORS["disk_low"]

    async def broken(now, ctx):
        raise RuntimeError("disk read failed")
    alert_rules.EVALUATORS["disk_low"] = broken
    try:
        res = _alert_check(jobs=[job], rules={"disk_low", "job_failed"})
        err = None
    except Exception as e:  # noqa: BLE001
        res, err = {}, repr(e)
    finally:
        alert_rules.EVALUATORS["disk_low"] = saved
    check(err is None and res.get("opened") == 1 and len(_tg_with(start, job.name)) == 1,
          "alerts: a rule that fails doesn't stop the other rules or the check", str((res, err)))
    import job_catalog
    check(res.get("rule_errors") == 1 and job_catalog.describe_for("alert_checks", res) == ("1 new, 0 fixed, 1 rule failed", 1),
          "alerts: a failing rule is counted, so the check's run is recorded as a problem",
          str((res, job_catalog.describe_for("alert_checks", res))))


def _alerts_no_channel():
    """A message whose channels are all off is claimed but not counted as sent."""
    job = _alert_job(1)
    _run_row(job.id, "failed", 2)
    db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts', %s) ON CONFLICT (key) DO UPDATE SET value = "
           "EXCLUDED.value", json.dumps({"rules": {"job_failed": {"on": True, "telegram": False, "email": False}}}))
    try:
        start = _outbox_len()
        res = _alert_check(jobs=[job], rules={"job_failed"})
    finally:
        db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
    check(res.get("opened") == 1 and res.get("sent") == 0 and _tg_with(start, job.name) == [],
          "alerts: with both channels off the problem is opened, nothing goes and sent counts 0", str(res))


def _alerts_broadcast_rule():
    _clear_of_alert_check()  # the stub's own check reads every broadcast too
    tag = uuid.uuid4().hex[:8]
    now = datetime.now(UTC)
    ids = {"missed": f"e2e-bc-{tag}-m", "failed": f"e2e-bc-{tag}-f", "old": f"e2e-bc-{tag}-o"}
    ins = ("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_email) "
           "VALUES (%s, %s, 'e2e body', 'admin_announcement', 'all', %s, %s, 'ops-bc@example.com')")
    db.sql(ins, ids["missed"], f"E2E missed {tag}", "missed", now - timedelta(hours=2))
    db.sql(ins, ids["failed"], f"E2E failed {tag}", "failed", now - timedelta(hours=1))
    db.sql(ins, ids["old"], f"E2E old {tag}", "missed", now - timedelta(hours=30))
    try:
        start = _outbox_len()
        _alert_check(rules={"broadcast_failed"})
        again = _alert_check(rules={"broadcast_failed"})
        lines = _tg_with(start, tag)
        texts = sorted(x["text"] for x in lines)
        check(len(lines) == 2 and any(f'The broadcast "E2E missed {tag}" was missed' in t for t in texts)
              and any(f'The broadcast "E2E failed {tag}" failed' in t for t in texts)
              and all(t.startswith("Problem: A scheduled broadcast didn't go out\n") for t in texts)
              and not any("@" in t or "e2e body" in t for t in texts) and again.get("opened") == 0
              and all(len(_events_of("broadcast_failed", ids[k])) == 1 for k in ("missed", "failed")),
              "alerts: broadcast_failed sends once per missed / failed broadcast of the last 24 h, its title only",
              str((again, texts))[:400])
        check(not _tg_with(start, f"E2E old {tag}") and _events_of("broadcast_failed", ids["old"]) == [],
              "alerts: a broadcast missed more than 24 h ago raises nothing")
    finally:
        db.sql("DELETE FROM broadcasts WHERE id = ANY(%s)", list(ids.values()))


def _alerts_cost_rule():
    """ai_cost_high on fixed past days (the stub's own check only ever reads today)."""
    def usage(at, cost):
        db.sql("INSERT INTO ai_usage (id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
               "VALUES (%s, 'chat', 'claude', 'e2e-cost', %s, %s)", uuid.uuid4().hex, cost, at)
    high, low, flat = (datetime(2001, m, 10, 12, 0, tzinfo=YANGON) for m in (3, 4, 5))
    usage(high - timedelta(hours=2), 3.0)
    usage(high - timedelta(days=5), 1.0)  # 7-day average 0.14: today is far above twice it
    usage(low - timedelta(hours=2), 0.9)  # under $1
    usage(flat - timedelta(hours=2), 2.0)
    for d in range(1, 8):
        usage(flat - timedelta(days=d), 2.0)  # average 2.0: 2.0 is not more than twice it
    try:
        start = _outbox_len()
        res = _alert_check(now=high, rules={"ai_cost_high"})
        again = _alert_check(now=high + timedelta(minutes=30), rules={"ai_cost_high"})
        none = [_alert_check(now=t, rules={"ai_cost_high"}) for t in (low, flat)]
        lines = _tg_with(start, "Unusual AI cost")
        rows = _events_of("ai_cost_high", "2001-03-10")
        check(len(lines) == 1 and "$3.00" in lines[0]["text"] and "($0.14)" in lines[0]["text"]
              and res.get("opened") == 1 and again.get("opened") == 0 and rows and rows[0]["once"] is True,
              "alerts: ai_cost_high sends once a day when today is at least $1 and over twice the 7-day average",
              str((res, again, lines))[:400])
        check(all(x.get("opened") == 0 for x in none) and _events_of("ai_cost_high", "2001-04-10") == []
              and _events_of("ai_cost_high", "2001-05-10") == [],
              "alerts: under $1, or not over twice the average, raises nothing", str(none))
    finally:
        db.sql("DELETE FROM ai_usage WHERE model_name = 'e2e-cost'")
        db.sql("DELETE FROM alert_events WHERE rule = 'ai_cost_high' AND key LIKE %s", "2001-%")


def _alerts_disk_rule():
    """disk_low with server_info.disk() replaced in-process: Problem at 90%, still open at 88%, Fixed under 85%."""
    import server_info
    _clear_of_alert_check()  # the key 'disk' is the stub's too
    before = db.sql("SELECT id FROM alert_events WHERE rule = 'disk_low' AND resolved_at IS NULL")
    if before:
        check(False, "alerts: disk_low test needs no open disk row of the stub's own", str(before))
        return
    saved = server_info.disk
    pct = {"v": 95.0}
    server_info.disk = lambda: {"total": 100 * 1024 ** 3, "used": int(pct["v"] * 1024 ** 3),
                                "free": int((100 - pct["v"]) * 1024 ** 3), "pct": pct["v"]}
    began = datetime.now(UTC) - timedelta(seconds=1)
    try:
        start = _outbox_len()
        opened = _alert_check(rules={"disk_low"})
        pct["v"] = 88.0
        middle = _alert_check(rules={"disk_low"})
        lines = _tg_with(start, "disk")
        rows = db.sql("SELECT * FROM alert_events WHERE rule = 'disk_low' AND opened_at >= %s", began)
        check(opened.get("opened") == 1 and len(lines) == 1
              and lines[0]["text"].startswith("Problem: The server's disk is nearly full\n95.0% of the server's disk")
              and middle.get("resolved") == 0 and rows and rows[0]["resolved_at"] is None,
              "alerts: disk_low opens at 90% or more and stays open (silently) at 88%", str((opened, middle, lines))[:300])
        pct["v"] = 80.0
        fixed = _alert_check(rules={"disk_low"})
        lines = _tg_with(start, "disk")
        check(fixed.get("resolved") == 1 and len(lines) == 2 and lines[1]["text"] == "Fixed: The server's disk is nearly "
              "full\nServer disk", "alerts: disk_low is Fixed once usage is under 85%", str((fixed, lines))[:300])
    finally:
        server_info.disk = saved
        db.sql("DELETE FROM alert_events WHERE rule = 'disk_low' AND opened_at >= %s", began)


def _alerts_backup_rule():
    """backup_late reads the stamp deploy/server/backup.sh writes: silent without one (or with a broken one) as long
    as backups were not set up either, a Problem when the last good backup is over 30 hours old, or the set-up when there
    is none, Fixed by the next good one."""
    import tempfile
    import server_info
    _clear_of_alert_check()
    saved = server_info.BACKUP_STAMP, server_info.BACKUP_SET_UP_STAMP
    began = datetime.now(UTC) - timedelta(seconds=1)
    with tempfile.TemporaryDirectory() as folder:
        stamp = os.path.join(folder, "last-ok")
        server_info.BACKUP_STAMP = stamp
        server_info.BACKUP_SET_UP_STAMP = os.path.join(folder, "set-up")

        def write(text, path=stamp):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

        def set_up(hours_ago):
            write(f"{int((datetime.now(UTC) - timedelta(hours=hours_ago)).timestamp())}\n", server_info.BACKUP_SET_UP_STAMP)

        def made(hours_ago):
            write(f"{int((datetime.now(UTC) - timedelta(hours=hours_ago)).timestamp())} 1234 nightly-x.dump.age\n")

        try:
            start = _outbox_len()
            quiet = [_alert_check(rules={"backup_late"})]
            write("half a line")
            quiet.append(_alert_check(rules={"backup_late"}))
            made(29)
            quiet.append(_alert_check(rules={"backup_late"}))
            check([x.get("opened") for x in quiet] == [0, 0, 0] and not _tg_with(start, "backup"),
                  "alerts: backup_late says nothing without backups set up, or with one from last night", str(quiet))
            made(31)
            late = _alert_check(rules={"backup_late"})
            lines = _tg_with(start, "backup")
            check(late.get("opened") == 1 and len(lines) == 1 and lines[0]["text"].startswith(
                "Problem: The nightly backup didn't run\nThe last good backup outside the server is from "),
                "alerts: backup_late opens when the last good backup is over 30 hours old", str((late, lines))[:300])
            made(0)
            fixed = _alert_check(rules={"backup_late"})
            lines = _tg_with(start, "backup")
            check(fixed.get("resolved") == 1 and len(lines) == 2 and lines[1]["text"].startswith("Fixed: "),
                  "alerts: backup_late is Fixed by the next good backup", str((fixed, lines))[:300])
            write("half a line")
            set_up(29)
            early = _alert_check(rules={"backup_late"})
            set_up(31)
            never = _alert_check(rules={"backup_late"})
            lines = _tg_with(start, "backup")
            check(early.get("opened") == 0 and never.get("opened") == 1 and "but no good backup is on record." in
                  lines[-1]["text"], "alerts: backup_late also opens when backups were set up but none ever succeeded",
                  str((early, never, lines[-1:]))[:300])
        finally:
            server_info.BACKUP_STAMP, server_info.BACKUP_SET_UP_STAMP = saved
            db.sql("DELETE FROM alert_events WHERE rule = 'backup_late' AND opened_at >= %s", began)


def _alerts_provider_rule():
    """ai_provider_failing on synthetic provider items with test ids (the stub's own check never looks at them)."""
    from ai_providers import status as ai_status
    tag = uuid.uuid4().hex[:8]
    cool, fail = f"e2e-prov-{tag}-c", f"e2e-prov-{tag}-f"
    items = {cool: {"id": cool, "label": f"E2E cool {tag}", "configured": True, "state": "cooling",
                    "backup_answers_1h": 2},
             fail: {"id": fail, "label": f"E2E fail {tag}", "configured": True, "state": "failing",
                    "backup_answers_1h": 0}}
    saved = ai_status.provider_status

    async def fake(now=None):
        return [dict(x) for x in items.values()]
    ai_status.provider_status = fake
    try:
        now = datetime.now(UTC)
        items[fail]["last_error_at"] = (now - timedelta(minutes=2)).isoformat()
        start = _outbox_len()
        res = _alert_check(now=now, rules={"ai_provider_failing"})
        lines = _tg_with(start, tag)
        texts = sorted(x["text"] for x in lines)
        check(res.get("opened") == 2 and len(lines) == 2
              and any(f"E2E cool {tag} is cooling off after errors; 2 answers came from a backup in the last hour." in t
                      for t in texts) and any(f"E2E fail {tag} failed its last request." in t for t in texts),
              "alerts: ai_provider_failing opens for a cooling provider and one whose last request just failed",
              str((res, texts))[:400])
        # 20 minutes later: still failing, nobody asked it since -> no false Fixed (and the cooling one cooled down
        # into failing, too: still broken)
        later = now + timedelta(minutes=20)
        items[fail]["last_error_at"] = (now - timedelta(minutes=2)).isoformat()
        items[cool].update(state="failing", last_error_at=(now - timedelta(minutes=1)).isoformat())
        quiet = _alert_check(now=later, rules={"ai_provider_failing"})
        open_rows = [r for k in (cool, fail) for r in _events_of("ai_provider_failing", k) if r["resolved_at"] is None]
        check(quiet.get("resolved") == 0 and quiet.get("sent") == 0 and len(_tg_with(start, tag)) == 2
              and len(open_rows) == 2,
              "alerts: a provider whose last error is over 15 minutes old with no success since gets no 'Fixed'",
              str((quiet, len(open_rows))))
        items[fail]["state"] = "working"
        items[cool]["configured"] = False
        fixed = _alert_check(now=later + timedelta(minutes=5), rules={"ai_provider_failing"})
        lines = _tg_with(start, tag)
        check(fixed.get("resolved") == 2 and sorted(x["text"] for x in lines[2:]) == sorted(
              [f"Fixed: An AI provider is failing\nE2E cool {tag}", f"Fixed: An AI provider is failing\nE2E fail {tag}"]),
              "alerts: Fixed when the provider works again or is no longer configured",
              str((fixed, [x["text"] for x in lines]))[:400])
    finally:
        ai_status.provider_status = saved


def _alerts_once_rule():
    from sql import alerts as alerts_db
    key = _test_job_id()
    now = datetime.now(UTC)
    first = _backend_async(lambda: alerts_db.insert_once("broadcast_failed", key, "E2E broadcast", now))
    second = _backend_async(lambda: alerts_db.insert_once("broadcast_failed", key, "E2E broadcast", now))
    rows = _events_of("broadcast_failed", key)
    check(first is True and second is False and len(rows) == 1 and rows[0]["once"] is True
          and rows[0]["resolved_at"] is not None, "alerts: insert_once is true then false; the row is once and closed",
          str((first, second, rows))[:300])
    opened = [_backend_async(lambda: alerts_db.open_once("job_failed", key, "E2E", None, now)) for _ in range(2)]
    check(isinstance(opened[0], str) and opened[1] is None, "alerts: open_once answers the id once, then None",
          str(opened))


def _alerts_cost_cap():
    from plans import quota
    day0 = datetime(2001, 1, 5, 12, 0, tzinfo=YANGON)
    hits = {"n": 2}
    saved = quota.cap_hits_today
    quota.cap_hits_today = lambda now=None: hits["n"]
    _clear_of_alert_check()
    try:
        start = _outbox_len()
        first = _alert_check(now=day0, rules={"cost_cap_reached"})
        lines = _tg_with(start, "AI cost cap")
        rows = _events_of("cost_cap_reached", "2001-01-05")
        check(first.get("opened") == 1 and len(lines) == 1 and lines[0]["text"].startswith("Problem: Someone hit their "
              "AI cost cap\n") and "2 people" in lines[0]["text"] and rows and float(rows[0]["value"]) == 2,
              "alerts: cost_cap_reached opens with the count and sends once", str((first, lines))[:300])
        hits["n"] = 3
        _alert_check(now=day0 + timedelta(minutes=10), rules={"cost_cap_reached"})
        check(len(_tg_with(start, "AI cost cap")) == 1, "alerts: a higher count within the hour sends nothing")
        db.sql("UPDATE alert_events SET last_sent_at = last_sent_at - interval '61 minutes' "
               "WHERE rule = 'cost_cap_reached' AND key = '2001-01-05'")
        again = _alert_check(now=day0 + timedelta(minutes=10), rules={"cost_cap_reached"})
        lines = _tg_with(start, "AI cost cap")
        check(len(lines) == 2 and "3 people" in lines[1]["text"] and again.get("reminded") == 1,
              "alerts: an hour after the last message the higher count is sent once", str((again, lines))[:300])
        same = _alert_check(now=day0 + timedelta(minutes=80), rules={"cost_cap_reached"})
        check(len(_tg_with(start, "AI cost cap")) == 2 and same.get("sent") == 0,
              "alerts: the same count later sends nothing (no 6-hourly reminder of a count)", str(same))
        hits["n"] = 0
        nxt = _alert_check(now=day0 + timedelta(days=1), rules={"cost_cap_reached"})
        rows = _events_of("cost_cap_reached", "2001-01-05")
        check(len(_tg_with(start, "AI cost cap")) == 2 and nxt.get("sent") == 0 and rows
              and rows[0]["resolved_at"] is not None and not _tg_with(start, "Fixed: Someone")
              and rows[0]["closed_quietly"] is True and nxt.get("resolved") == 0,
              "alerts: the next day the row closes silently (no Fixed), marked closed_quietly", str((nxt, rows))[:300])
    finally:
        quota.cap_hits_today = saved
        db.sql("DELETE FROM alert_events WHERE rule = 'cost_cap_reached' AND key IN ('2001-01-05', '2001-01-06')")


def _alerts_quiet_closes(c, sh):
    """Open rows the check no longer looks at close silently (closed_quietly, no message): a switched-off rule's (at
    the check, and at once when the switch is saved off), a rule the code no longer has, and a job_failed row whose job
    is gone from the catalogue with no run for a day. The Alerts page and the Overview stop counting them. (The stub's
    own check may close them first: the outcome is the same.)"""
    tag = uuid.uuid4().hex[:8]
    at = datetime.now(UTC) - timedelta(minutes=1)
    keys = {k: f"e2e-{k}-{tag}" for k in ("prov", "gone", "live", "rule", "put")}
    ins = ("INSERT INTO alert_events (id, rule, key, label, opened_at, last_sent_at, sent_count) "
           "VALUES (%s, %s, %s, %s, %s, %s, 1)")

    def row(rule, k):
        db.sql(ins, uuid.uuid4().hex, rule, keys[k], f"E2E {k} {tag}", at, at)
    row("ai_provider_failing", "prov")
    row("job_failed", "gone")   # a job id in no catalogue, with no run: a job a later round removed
    row("job_failed", "live")   # a job id in no catalogue that ran a moment ago: left alone
    _run_row(keys["live"], "failed", 30)
    row("e2e-retired-rule", "rule")
    db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts', %s) ON CONFLICT (key) DO UPDATE SET value = "
           "EXCLUDED.value", json.dumps({"rules": {"ai_provider_failing": {"on": False}}}))
    try:
        start = _outbox_len()
        res = _alert_check(jobs=[_alert_job(1)], rules={"ai_provider_failing", "job_failed"})
        ev = {k: (_events_of("e2e-retired-rule" if k == "rule" else "job_failed" if k in ("gone", "live")
                             else "ai_provider_failing", keys[k]) or [{}])[0] for k in ("prov", "gone", "live", "rule")}
        closed = {k: (v.get("resolved_at") is not None, v.get("closed_quietly")) for k, v in ev.items()}
        check(closed == {"prov": (True, True), "gone": (True, True), "live": (False, False), "rule": (True, True)},
              "alerts: a switched-off rule's open row, a retired rule's and a gone job's close quietly; a job that "
              "still runs stays open", str(closed))
        check(_tg_with(start, tag) == [] and res.get("resolved") == 0 and res.get("sent") == 0,
              "alerts: closing them quietly sends no message and counts no 'fixed'", str(res))
        g = c.get(ALERTS_URL, headers=sh).json()
        open_keys = {x.get("key") for x in g.get("open_alerts") or []}
        recent = {x.get("key"): x for x in g.get("recent") or []}
        check(keys["live"] in open_keys and not open_keys & {keys["prov"], keys["gone"], keys["rule"]}
              and recent.get(keys["prov"], {}).get("closed_quietly") is True,
              "alerts: Open problems no longer lists them; Recent alerts marks them closed_quietly (the page shows "
              "'Ended')", str((sorted(open_keys)[:10], recent.get(keys["prov"]))))
        # The stub's own scheduler may open or close an alert between two reads: the Overview's count must equal the
        # page's list read just before or just after it.
        page1 = len(c.get(ALERTS_URL, headers=sh).json().get("open_alerts") or [])
        att = (_attention(c, sh).json().get("alerts") or {}).get("open")
        page2 = len(c.get(ALERTS_URL, headers=sh).json().get("open_alerts") or [])
        check(att in (page1, page2),
              "alerts: the Overview's open alerts count is the Alerts page's Open problems", str((page1, att, page2)))
    finally:
        db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
    # Saving the switch off closes its open rows at once, before any check.
    row("ai_provider_failing", "put")
    try:
        r = c.put(ALERTS_URL, headers=sh, json={"rules": [{"id": "ai_provider_failing", "on": False}]})
        got = (_events_of("ai_provider_failing", keys["put"]) or [{}])[0]
        open_keys = {x.get("key") for x in (r.json() if r.status_code == 200 else {}).get("open_alerts") or []}
        check(r.status_code == 200 and got.get("resolved_at") is not None and got.get("closed_quietly") is True
              and keys["put"] not in open_keys,
              "alerts: saving a rule off closes its open problems quietly at once", str((r.status_code, got)))
    finally:
        db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
        db.sql("DELETE FROM alert_events WHERE rule = 'e2e-retired-rule'")


def _alerts_put_survives_close_failure(sid):
    """Saving alert settings answers normally when the quiet close afterwards fails: the settings are stored and the
    change is logged; the next check closes the rows."""
    import alert_rules
    import alerts_routes
    row = db.admins.find_one({"_id": sid})
    admin = {"_id": sid, "email": row["email"], "role": "super_admin"}
    saved = alert_rules.close_switched_off

    calls = []

    async def broken(cfg):
        calls.append(1)
        raise RuntimeError("e2e close failed")
    alert_rules.close_switched_off = broken
    db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
    logs_before = len(_logs_of(sid, "alert_settings_changed"))  # an earlier check's save by this admin may be there
    try:
        try:
            res = _backend_async(lambda: alerts_routes.put_alerts(
                {"rules": [{"id": "ai_provider_failing", "on": False}]}, current_admin=admin))
            err = None
        except Exception as e:  # noqa: BLE001
            res, err = {}, repr(e)
        finally:
            alert_rules.close_switched_off = saved
        stored = db.sql("SELECT value FROM app_settings WHERE key = 'alerts'")
        val = stored[0]["value"] if stored else {}
        if isinstance(val, str):
            val = json.loads(val)
        on = ((val or {}).get("rules") or {}).get("ai_provider_failing", {}).get("on")
        new_logs = len(_logs_of(sid, "alert_settings_changed")) - logs_before
        check(len(calls) == 1, "alerts: the save did try the quiet close (the failing close ran once)", str(calls))
        check(err is None and isinstance(res, dict) and "rules" in res and on is False and new_logs == 1,
              "alerts: saving settings survives a failed quiet close (saved, logged, answered)",
              str((err, sorted(res) if isinstance(res, dict) else res, on, new_logs)))
    finally:
        alert_rules.close_switched_off = saved
        db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
        db.sql("DELETE FROM admin_action_logs WHERE admin_id = %s AND action = 'alert_settings_changed'", sid)


def _alerts_many():
    jobs = [_alert_job(1) for _ in range(11)]
    for job in jobs:
        _run_row(job.id, "failed", 4)
    start = _outbox_len()
    res = _alert_check(jobs=jobs, rules={"job_failed"})
    mine = [x for x in _outbox_lines("telegram", start) if any(j.name in str(x.get("text")) for j in jobs)]
    problems = [x for x in mine if x["text"].startswith("Problem:")]
    more = [x for x in mine if x["text"].startswith("And 1 more problem:\n")]
    check(res.get("opened") == 11 and len(problems) == 10 and len(more) == 1 and len(mine) == 11
          and res.get("sent") == 11,
          "alerts: 11 new problems -> 10 messages and one 'And 1 more problem' message",
          str((res, len(problems), len(more), len(mine))))


def _alerts_privacy(start_line):
    tg = _outbox_lines("telegram", start_line)
    smtp = _outbox_lines("smtp", start_line)
    tg_bad = [x["text"][:80] for x in tg if "@example.com" in json.dumps(x) or TG_TOKEN_MARK in json.dumps(x)]
    smtp_bad = []
    for rec in smtp:
        body = re.sub(r"To: \S+@example\.com", "To: <opted-in admin>", " ".join(rec.get("args") or []))
        if "@example.com" in body or TG_TOKEN_MARK in json.dumps(rec):
            smtp_bad.append(body[:120])
    check(tg_bad == [] and smtp_bad == [],
          "alerts: no Telegram or email line of the section holds an @example.com address (but the To:) or the token",
          str((tg_bad, smtp_bad))[:300])


def _alerts_schedule():
    async def go():
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        import alert_rules
        import job_catalog
        import scheduler as sched_mod
        real_start = AsyncIOScheduler.start
        AsyncIOScheduler.start = lambda self, *a, **k: None
        try:
            sc = sched_mod.start_scheduler()
        finally:
            AsyncIOScheduler.start = real_start
        job = {j.id: j for j in sc.get_jobs()}.get("alert_checks")
        entry = job_catalog.by_id("alert_checks")
        return {
            "job": job and (job.func is alert_rules.run_checks, job.name, job.max_instances, bool(job.coalesce),
                            job.misfire_grace_time, type(job.trigger).__name__, "minute='*/5'" in str(job.trigger),
                            str(job.trigger.timezone)),
            "entry": entry and (entry.name, entry.schedule, entry.run_now, entry.alert_after),
            "describe": job_catalog.describe_for("alert_checks", {"opened": 2, "reminded": 0, "resolved": 1,
                                                                  "sent": 3, "summary": 0}),
        }
    out = _backend_async(go)
    check(out["job"] == (True, "Check for problems and send alerts", 1, True, 300, "CronTrigger", True, "UTC"),
          "alerts: alert_checks is scheduled every 5 minutes (cron, UTC), one at a time, coalesced, 300 s grace",
          str(out["job"]))
    check(out["entry"] == ("Check for problems and send alerts", "Every 5 minutes", True, 3)
          and out["describe"] == ("2 new, 1 fixed", 0),
          "alerts: the catalogue has alert_checks (Run now, alert after 3) and reads '2 new, 1 fixed'", str(out))


def section_alerts():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    start_line = _outbox_len()
    stored = db.sql("SELECT value FROM app_settings WHERE key = 'alerts'")
    db.sql("DELETE FROM app_settings WHERE key = 'alerts'")  # the code's defaults: every rule on, Telegram + email
    try:
        sh, sid = _admin(c, "super_admin")
        made_admins.append(sid)
        steps = [lambda: _alerts_once_each(c, sh), _alerts_alert_after, _alerts_once_rule, _alerts_rule_failure_isolated,
                 _alerts_no_channel, _alerts_cost_cap, _alerts_many, _alerts_broadcast_rule, _alerts_cost_rule,
                 _alerts_disk_rule, _alerts_backup_rule, _alerts_provider_rule, _alerts_schedule, lambda: _alerts_quiet_closes(c, sh),
                 lambda: _alerts_put_survives_close_failure(sid)]
        for step in steps:
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, f"alerts: {getattr(step, '__name__', 'step')} runs", repr(e)[:300])
        try:
            semail = _alerts_email(c, made_admins)
            _alerts_channel_isolation(semail)
        except Exception as e:  # noqa: BLE001
            check(False, "alerts: the email channel checks run", repr(e)[:300])
        _alerts_privacy(start_line)
    finally:
        try:
            stubenv.clear_telegram_failure()
        except Exception:  # noqa: BLE001
            pass
        db.sql("DELETE FROM app_settings WHERE key = 'alerts'")
        if stored:
            db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts', %s)", stored[0]["value"])
        db.sql("DELETE FROM job_runs WHERE job_id LIKE %s", "e2e-%")
        db.sql("DELETE FROM alert_events WHERE key LIKE %s", "e2e-%")
        _cleanup([], made_admins)


# ------------------------------------------------------------------------------------------------------------- summary
SUMMARY_DATA = {"day": "2026-12-18", "requests_waiting": 4, "oldest_request_days": 2,
                "failed_jobs": [{"name": "Send scheduled broadcasts", "failed": 3}], "plans_ending": 23, "new_bugs": 2,
                "new_people_yesterday": 14, "new_people_7d": 92, "ai_cost_yesterday": 9.8, "new_feedback": 5,
                "money_in": 54000}


def _summary_build():
    import daily_summary
    no_money = sorted(DEFAULT_INCLUDE)
    subject, text, html = daily_summary.build(SUMMARY_DATA, no_money)
    check("Daily summary" in text and "4 upgrade requests waiting, the oldest for 2 days" in text
          and "Send scheduled broadcasts failed 3 times" in text and "23 paid plans" in text
          and "2 new bug reports" in text and "New people: 14" in text and "$9.80" in text
          and "Money in" not in text and "54,000" not in text and "Money in" not in html,
          "summary: build() without money_in has the needs and figures and no Money in", text[:500])
    check(subject.startswith("Toe Pwar daily summary") and "18 December" in subject and "<html" in html.lower()
          and "4 upgrade requests" in html, "summary: build() gives a subject and the email layout", subject)
    _, text2, html2 = daily_summary.build(SUMMARY_DATA, no_money + ["money_in"])
    check("Money in: 54,000 Ks" in text2 and "54,000 Ks" in html2, "summary: with money_in it shows Money in in Ks",
          text2[-300:])
    _, text3, _ = daily_summary.build({**SUMMARY_DATA, "requests_waiting": 0, "failed_jobs": [], "plans_ending": 0,
                                       "new_bugs": 0}, ["new_people"])
    check("Nothing needs you today" in text3 and "AI cost" not in text3 and "New people: 14" in text3,
          "summary: only the included items; nothing to do says so", text3[:300])
    data = _backend_async(lambda: daily_summary.gather(datetime.now(YANGON).date()))
    keys = set(SUMMARY_DATA)
    check(set(data) == keys and "@" not in json.dumps(data, default=str)
          and all(isinstance(data[k], int) for k in ("requests_waiting", "plans_ending", "new_bugs", "new_people_yesterday",
                                                     "new_people_7d", "new_feedback", "money_in")),
          "summary: gather() answers counts only (no address, no names but job names)", str(data)[:300])


def _summary_time_parsing():
    import alert_settings
    import daily_summary
    from datetime import time as dtime
    check(alert_settings.valid_time("08:30") and not alert_settings.valid_time("08:30\n")
          and not alert_settings.valid_time("08:30 "), "summary: a time with a trailing line break is not valid")
    import logging
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())
    h = Grab()
    logging.getLogger("daily_summary").addHandler(h)
    try:
        parsed = (daily_summary.send_time({"time": "08:30\n"}), daily_summary.send_time({"time": "99:99"}),
                  daily_summary.send_time({}), daily_summary.send_time({"time": "09:45"}))
    finally:
        logging.getLogger("daily_summary").removeHandler(h)
    check(parsed == (dtime(8, 30), dtime(8, 30), dtime(8, 30), dtime(9, 45)) and len(seen) >= 2,
          "summary: a bad stored time falls back to 08:30 with a warning", str((parsed, seen)))
    saved = alert_settings.load

    async def broken_load():
        cfg = alert_settings.defaults()
        cfg["summary"]["time"] = "08:30\n"
        return cfg
    alert_settings.load = broken_load
    try:
        out = _backend_async(lambda: daily_summary.maybe_send(datetime(2001, 1, 3, 8, 0, tzinfo=YANGON)))
        err = None
    except Exception as e:  # noqa: BLE001
        out, err = None, repr(e)
    finally:
        alert_settings.load = saved
    check(err is None and out is False, "summary: maybe_send with a bad stored time doesn't raise", str((out, err)))


def _summary_claims():
    import daily_summary
    from datetime import date
    from sql import alerts as alerts_db
    _clear_of_alert_check()
    db.sql("DELETE FROM app_settings WHERE key = 'alerts_summary_day'")  # "never sent"; put back by the section
    start = _outbox_len()
    first = _backend_async(lambda: alerts_db.claim_summary_day("2001-01-01"))
    second = _backend_async(lambda: alerts_db.claim_summary_day("2001-01-01"))
    check(first is True and second is False, "summary: claim_summary_day is true once, then false", str((first, second)))
    a = _backend_async(lambda: daily_summary.send_for(date(2001, 1, 2)))
    b = _backend_async(lambda: daily_summary.send_for(date(2001, 1, 2)))
    lines = [x for x in _outbox_lines("telegram", start) if "Daily summary" in x.get("text", "")
             and "2 January" in x.get("text", "")]
    check(a.get("sent") is True and b.get("sent") is False and len(lines) == 1,
          "summary: send_for the same day twice sends one Telegram summary", str((a, b, len(lines))))
    early = _backend_async(lambda: daily_summary.maybe_send(datetime(2001, 1, 3, 8, 29, tzinfo=YANGON)))
    stored = db.sql("SELECT value FROM app_settings WHERE key = 'alerts_summary_day'")
    check(early is False and stored and stored[0]["value"] == "2001-01-02",
          "summary: before the set time (08:29 < 08:30) nothing is sent and the day is unchanged", str((early, stored)))
    on_time = _backend_async(lambda: daily_summary.maybe_send(datetime(2001, 1, 3, 8, 31, tzinfo=YANGON)))
    again = _backend_async(lambda: daily_summary.maybe_send(datetime(2001, 1, 3, 9, 0, tzinfo=YANGON)))
    lines = [x for x in _outbox_lines("telegram", start) if "Daily summary" in x.get("text", "")
             and "3 January" in x.get("text", "")]
    check(on_time is True and again is False and len(lines) == 1,
          "summary: after the set time it is sent once that day", str((on_time, again, len(lines))))


def _summary_routes(c, sh, mod_h, adm_h):
    r = c.get(f"{ALERTS_URL}/summary-preview", headers=sh)
    b = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and b.get("subject", "").startswith("Toe Pwar daily summary")
          and "Daily summary" in b.get("text", "") and "<html" in b.get("html", "").lower()
          and b.get("day") == datetime.now(YANGON).date().isoformat() and "Money in" not in b.get("text", ""),
          "summary: GET summary-preview (super) answers day, subject, text and html, Money in off by default",
          f"{r.status_code} {r.text[:200]}")
    codes = [c.get(f"{ALERTS_URL}/summary-preview", headers=h).status_code for h in (mod_h, adm_h)]
    check(codes == [403, 403], "summary: summary-preview is 403 for a moderator and an admin", str(codes))


def section_summary():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    settings = db.sql("SELECT value FROM app_settings WHERE key = 'alerts'")
    day = db.sql("SELECT value FROM app_settings WHERE key = 'alerts_summary_day'")
    db.sql("DELETE FROM app_settings WHERE key = 'alerts'")  # the defaults: on, 08:30, Money in off
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        for step in (_summary_build, _summary_time_parsing, _summary_claims, lambda: _summary_routes(c, sh, mod_h, adm_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, f"summary: {getattr(step, '__name__', 'step')} runs", repr(e)[:300])
    finally:
        db.sql("DELETE FROM app_settings WHERE key IN ('alerts', 'alerts_summary_day')")
        if settings:
            db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts', %s)", settings[0]["value"])
        if day:
            db.sql("INSERT INTO app_settings (key, value) VALUES ('alerts_summary_day', %s)", day[0]["value"])
        _cleanup([], made_admins)


# ----------------------------------------------------------------------------------------------------------- attention
ATTENTION_URL = "/api/admin/attention"


def _parse_ts(s):
    return datetime.fromisoformat(s) if s else None


def _attention(c, h):
    return c.get(ATTENTION_URL, headers=h)


def _attention_roles(c, sh, mod_h, adm_h):
    r = c.get(ATTENTION_URL)
    check(r.status_code == 401, "attention: unauthenticated is 401", str(r.status_code))
    r = _attention(c, mod_h)
    b = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and b.get("jobs") is None and b.get("alerts") is None and "@" not in r.text
          and {"upgrade_requests", "feedback", "ai", "broadcasts"} <= set(b),
          "attention: a moderator gets 200 with jobs and alerts null and no email anywhere", f"{r.status_code} {r.text[:200]}")
    r = _attention(c, adm_h)
    b = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and b.get("jobs") is None and b.get("alerts") is None,
          "attention: an admin gets jobs and alerts null too", f"{r.status_code} {r.text[:200]}")
    r = _attention(c, sh)
    b = r.json() if r.status_code == 200 else {}
    jobs, alerts = b.get("jobs"), b.get("alerts")
    check(r.status_code == 200 and isinstance(jobs, dict) and isinstance(jobs.get("failed_24h"), int)
          and isinstance(jobs.get("failing"), list)
          and all(set(j) == {"id", "name"} for j in jobs["failing"])
          and isinstance(alerts, dict) and isinstance(alerts.get("open"), int),
          "attention: a super admin gets jobs {failed_24h, failing [{id, name}]} and alerts {open}", f"{r.status_code} {r.text[:300]}")
    check(r.status_code == 200 and "@" not in r.text and "SECRET" not in r.text,
          "attention: no email and no secret in the super admin's answer")


def _attention_upgrade_requests(c, sh, made):
    person = _person(c, made, "attn-up", verified=False)
    before = _attention(c, sh).json()["upgrade_requests"]
    created = datetime.now(UTC)
    rid = str(uuid.uuid4())
    db.sql("INSERT INTO upgrade_requests (id, user_id, plan, status, created_at) VALUES (%s, %s, 'plus', 'pending', %s)",
           rid, person["id"], created)
    try:
        now = _attention(c, sh).json()["upgrade_requests"]
        oldest = _parse_ts(now.get("oldest_at"))
        check(now["pending"] == before["pending"] + 1 and oldest is not None and oldest <= created + timedelta(seconds=1),
              "attention: a pending upgrade request adds one and oldest_at is not after its created_at", str((before, now)))
        import daily_summary
        live = _backend_async(lambda: daily_summary.gather(datetime.now(YANGON).date()))["requests_waiting"]
        db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", person["id"])
        held = _attention(c, sh).json()["upgrade_requests"]
        check(held["pending"] == before["pending"], "attention: held by SQL -> one lower again (a held account is hidden)",
              str((before, held)))
        summary = _backend_async(lambda: daily_summary.gather(datetime.now(YANGON).date()))["requests_waiting"]
        check(live == now["pending"] and summary == held["pending"],
              "attention: the daily summary's requests waiting match the Overview tile, a held account's left out",
              str((live, now["pending"], summary, held["pending"])))
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", person["id"])
    finally:
        db.sql("DELETE FROM upgrade_requests WHERE id = %s", rid)
    gone = _attention(c, sh).json()["upgrade_requests"]
    check(gone["pending"] == before["pending"], "attention: with the request gone the count is back", str((before, gone)))


def _attention_feedback(c, sh, made):
    person = _person(c, made, "attn-fb", verified=False)
    before = _attention(c, sh).json()["feedback"]
    fid, fid2 = str(uuid.uuid4()), str(uuid.uuid4())
    db.sql("INSERT INTO feedback (id, user_id, category, message, status) VALUES (%s, %s, 'bug', %s, 'pending')",
           fid, person["id"], PREFIX + "bug")
    db.sql("INSERT INTO feedback (id, user_id, category, message, status) VALUES (%s, %s, 'general', %s, 'pending')",
           fid2, person["id"], PREFIX + "gen")
    try:
        now = _attention(c, sh).json()["feedback"]
        check(now["pending"] == before["pending"] + 2 and now["bugs"] == before["bugs"] + 1,
              "attention: pending feedback adds to pending, a bug also to bugs", str((before, now)))
        db.sql("UPDATE feedback SET status = 'reviewed' WHERE id = %s", fid)
        after = _attention(c, sh).json()["feedback"]
        check(after["pending"] == before["pending"] + 1 and after["bugs"] == before["bugs"],
              "attention: a reviewed bug no longer counts", str((before, after)))
    finally:
        db.sql("DELETE FROM feedback WHERE id = ANY(%s)", [fid, fid2])


def _attention_broadcasts(c, sh):
    before = _attention(c, sh).json()["broadcasts"]
    bid = str(uuid.uuid4())
    send_at = datetime.now(UTC) + timedelta(hours=2)
    db.sql("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, created_by_email) "
           "VALUES (%s, %s, 'x', 'system_broadcast', 'all', 'scheduled', %s, %s)", bid, PREFIX + "bc", send_at,
           PREFIX + "x@example.com")
    try:
        now = _attention(c, sh).json()["broadcasts"]
        nxt = _parse_ts(now.get("next_at"))
        check(now["scheduled"] == before["scheduled"] + 1 and nxt is not None and nxt <= send_at + timedelta(seconds=1),
              "attention: a scheduled broadcast adds one and next_at is no later than its time", str((before, now)))
    finally:
        db.sql("DELETE FROM broadcasts WHERE id = %s", bid)


def _attention_ai(c, sh, mod_h):
    old = db.sql("SELECT * FROM ai_provider_status WHERE provider = 'claude'")
    now = datetime.now(UTC)
    try:
        db.sql("DELETE FROM ai_provider_status WHERE provider = 'claude'")
        db.sql("INSERT INTO ai_provider_status (provider, last_error, last_error_at, last_success_at) "
               "VALUES ('claude', 'e2e boom', %s, %s)", now, now - timedelta(hours=1))
        for who, h in (("super admin", sh), ("moderator", mod_h)):
            b = _attention(c, h).json()
            failing = b["ai"]["failing"]
            item = next((x for x in failing if x["id"] == "claude"), None)
            check(item is not None and set(item) == {"id", "label", "backup_answers_1h"}
                  and isinstance(item["backup_answers_1h"], int),
                  f"attention: a failing claude is listed with id, label and backup_answers_1h ({who})", str(failing))
    finally:
        db.sql("DELETE FROM ai_provider_status WHERE provider = 'claude'")
        for row in old:
            db.sql("INSERT INTO ai_provider_status (provider, last_error, last_error_at, last_success_at) "
                   "VALUES (%s, %s, %s, %s)", row["provider"], row["last_error"], row["last_error_at"], row["last_success_at"])
    if not old:
        b = _attention(c, sh).json()
        check(all(x["id"] != "claude" for x in b["ai"]["failing"]),
              "attention: claude is not listed once the test row is removed", str(b["ai"]))


def section_attention():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins = [], []
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        for step in (lambda: _attention_roles(c, sh, mod_h, adm_h), lambda: _attention_upgrade_requests(c, sh, made),
                     lambda: _attention_feedback(c, sh, made), lambda: _attention_broadcasts(c, sh),
                     lambda: _attention_ai(c, sh, mod_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "attention: a step runs", repr(e)[:300])
    finally:
        _cleanup(made, made_admins)


# ---------------------------------------------------------------------------------------------------------- logkinds
def section_logkinds():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    email = f"{PREFIX}logkind-{uuid.uuid4().hex[:8]}@example.com"
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        base = datetime.now(UTC)
        actions = ["admin_login", "users_exported", "ops_test_exported", "plans_update"]
        for i, action in enumerate(actions):
            db.sql("INSERT INTO admin_action_logs (id, admin_id, admin_email, action, timestamp) VALUES (%s, NULL, %s, %s, %s)",
                   str(uuid.uuid4()), email, action, base + timedelta(seconds=i))

        def got(kind=None):
            q = {"admin_email": email, "limit": 100}
            if kind:
                q["kind"] = kind
            r = c.get("/api/admin/logs", headers=sh, params=q)
            return r.status_code, sorted(x["action"] for x in r.json()) if r.status_code == 200 else r.text[:150]

        check(got("sign_ins") == (200, ["admin_login"]), "logkinds: kind=sign_ins keeps only admin_login", str(got("sign_ins")))
        check(got("downloads") == (200, ["ops_test_exported", "users_exported"]),
              "logkinds: kind=downloads keeps both actions ending in _exported", str(got("downloads")))
        check(got("changes") == (200, ["plans_update"]), "logkinds: kind=changes keeps only plans_update", str(got("changes")))
        check(got() == (200, sorted(actions)), "logkinds: no kind keeps all four", str(got()))
        r = c.get("/api/admin/logs", headers=sh, params={"kind": "bogus"})
        check(r.status_code == 422, "logkinds: kind=bogus is 422", str(r.status_code))
        r = c.get("/api/admin/logs", headers=sh, params={"kind": "downloads", "action": "users_exported", "admin_email": email})
        check(r.status_code == 200 and [x["action"] for x in r.json()] == ["users_exported"],
              "logkinds: kind combines with the action filter", r.text[:150])
        codes = [c.get("/api/admin/logs", headers=h, params={"kind": "changes"}).status_code for h in (mod_h, adm_h)]
        check(codes == [403, 403], "logkinds: a moderator and an admin are still 403", str(codes))
    finally:
        db.sql("DELETE FROM admin_action_logs WHERE admin_email = %s", email)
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
            "channels": section_channels, "alerts": section_alerts, "summary": section_summary, "attention": section_attention,
            "logkinds": section_logkinds, "clean": section_clean}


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
