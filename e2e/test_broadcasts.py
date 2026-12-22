"""Broadcast history and scheduling e2e (docs/superpowers/specs/2026-12-03-broadcast-history-design.md).

Sections (named on the command line, all by default):
  send_now -- send-now writes a `sent` broadcasts row whose counts equal the response; a suspended person gets nothing.
  checks -- the title and message length and blank checks, and a bad target, all 422.
  empty -- nobody in the audience: 400 and no row (in-process, the count patched to 0).
  raises -- send-now with mark_sent raising (still 200, row not failed) and with delivery raising (500, row failed).
  roles -- a moderator cannot send, schedule or cancel but can read; an admin can schedule.
  schedule -- schedule, log, cancel, cancel again (409), unknown id (404).
  history -- scheduled soonest first, items newest first, total, skip and limit.
  job -- run_due_broadcasts (in-process): sends a due row once (also two runs at once), missed, stuck, empty audience,
         a raising delivery, not yet due, cancelled, a deleted creator, and the every-minute registration.
  clean -- no throwaway users, admins, notices or broadcasts are left; keep this section last.
"""
import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
PREFIX = "bc-"
PW = "secret123"
ADMIN_PW = "bc-admin-pass-1"
SEND = "/api/admin/broadcast-notification"
BC = "/api/admin/broadcasts"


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
    """A throwaway admin: (auth header, id, email)."""
    import admin_utils
    email = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"bc {role}", "email": email,
                          "password": admin_utils.get_password_hash(ADMIN_PW), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    r = c.post("/api/admin/login", json={"email": email, "password": ADMIN_PW})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}, aid, email


def _person(c, made, label):
    """A verified person on the free plan; its id is added to `made`."""
    email = f"{PREFIX}{label}-{uuid.uuid4().hex[:8]}@example.com"
    c.post("/api/auth/register", json={"name": label, "email": email, "password": PW})
    uid = db.users.find_one({"email": email})["_id"]
    made.append(uid)
    db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
    return {"id": uid, "email": email}


def _cleanup(made_users, made_admins):
    db.sql("DELETE FROM notifications WHERE title LIKE %s", PREFIX + "%")
    db.sql("DELETE FROM broadcasts WHERE title LIKE %s", PREFIX + "%")
    if made_users:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
    db.sql("DELETE FROM admin_action_logs WHERE admin_email LIKE %s", PREFIX + "%")


def _sched(c, h, title, when, **extra):
    return c.post(BC, headers=h, json={"title": title, "message": "m", "target_users": "all",
                                       "send_at": when.isoformat(), **extra})


def _cancel(c, h, row_id):
    return c.post(f"{BC}/{row_id}/cancel", headers=h)


def _title():
    return PREFIX + uuid.uuid4().hex[:8]


# ------------------------------------------------------------------------------------------------------------ send_now
def section_send_now():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        h, aid, admin_email = _admin(c, "admin")
        made_admins.append(aid)
        person = _person(c, made_users, "recipient")
        away = _person(c, made_users, "suspended")
        db.sql("UPDATE users SET suspended_at = now(), suspended_reason = 'e2e', suspended_by = %s WHERE id = %s",
               aid, away["id"])

        title = _title()
        r = c.post(SEND, headers=h, json={"title": title, "message": "hello", "target_users": "all"})
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("broadcast_id"), "send_now: the response has a broadcast_id",
              f"{r.status_code} {r.text[:200]}")
        rows = db.sql("SELECT * FROM broadcasts WHERE id = %s", j.get("broadcast_id") or "none")
        row = rows[0] if rows else {}
        check(row.get("status") == "sent" and row.get("target") == "all" and row.get("created_by_email") == admin_email
              and row.get("created_by_id") == aid and row.get("sent_at") is not None
              and row.get("started_at") is not None and row.get("notification_type") == "system_broadcast",
              "send_now: the row is sent, for all, by this admin, with its times", str(row))
        check(all(row.get(k) == j.get(k) for k in ("total_users", "notifications_sent", "fcm_sent", "fcm_failed")),
              "send_now: the row's four counts equal the response's", f"{row} vs {j}")
        n = db.sql("SELECT count(*) AS n FROM notifications WHERE title = %s", title)[0]["n"]
        check(n == j.get("notifications_sent") and n >= 1, "send_now: notices stored equal notifications_sent",
              f"{n} vs {j.get('notifications_sent')}")
        got = db.sql("SELECT user_id FROM notifications WHERE title = %s", title)
        ids = {g["user_id"] for g in got}
        check(person["id"] in ids and away["id"] not in ids,
              "send_now: the person gets the notice, the suspended person does not")

        # preferences respected: someone who turned system_broadcast off gets no notice
        quiet = _person(c, made_users, "quiet")
        db.sql("DELETE FROM notification_preferences WHERE user_id = %s", quiet["id"])
        db.sql("INSERT INTO notification_preferences (user_id, preferences, created_at, updated_at) "
               "VALUES (%s, %s::jsonb, now(), now())", quiet["id"], '{"system_broadcast": false}')
        title = _title()
        r = c.post(SEND, headers=h, json={"title": title, "message": "hello", "target_users": "all",
                                          "notification_type": "system_broadcast"})
        got = {g["user_id"] for g in db.sql("SELECT user_id FROM notifications WHERE title = %s", title)}
        check(r.status_code == 200 and quiet["id"] not in got and person["id"] in got,
              "send_now: a person with system_broadcast turned off gets no notice, another person does",
              f"{r.status_code} {r.text[:150]}")

        # (Small-leftovers MU-5: the preferences are read in one query now; these pin the per-person answers.)
        other = _person(c, made_users, "othertype")   # a different type off: still wanted
        empty = _person(c, made_users, "emptymap")    # an empty map: the defaults, wanted
        on = _person(c, made_users, "explicit")       # explicitly true: wanted
        for who, prefs in ((other, '{"goal_progress": false}'), (empty, '{}'), (on, '{"system_broadcast": true}')):
            db.sql("DELETE FROM notification_preferences WHERE user_id = %s", who["id"])
            db.sql("INSERT INTO notification_preferences (user_id, preferences, created_at, updated_at) "
                   "VALUES (%s, %s::jsonb, now(), now())", who["id"], prefs)
        title = _title()
        r = c.post(SEND, headers=h, json={"title": title, "message": "hello", "target_users": "all",
                                          "notification_type": "system_broadcast"})
        j = r.json() if r.status_code == 200 else {}
        got = [g["user_id"] for g in db.sql("SELECT user_id FROM notifications WHERE title = %s", title)]
        check(r.status_code == 200 and {other["id"], empty["id"], on["id"], person["id"]} <= set(got)
              and quiet["id"] not in got and away["id"] not in got and len(got) == len(set(got)),
              "send_now: another type off, an empty map, an explicit true and no row all get it, once each",
              f"{r.status_code} {len(got)}")
        # sent to everyone wanting it; total_users counts the audience including the person who opted out
        wanting = db.sql("SELECT count(*) AS n FROM users u LEFT JOIN notification_preferences p ON p.user_id = u.id "
                         "WHERE u.suspended_at IS NULL AND u.deleted_at IS NULL "
                         "AND coalesce(p.preferences -> 'system_broadcast', 'true'::jsonb) <> 'false'::jsonb")[0]["n"]
        audience = db.sql("SELECT count(*) AS n FROM users WHERE suspended_at IS NULL AND deleted_at IS NULL")[0]["n"]
        check(j.get("notifications_sent") == wanting == len(got) and j.get("total_users") == audience,
              "send_now: notices sent = the audience that wants it, total_users = the whole audience",
              f"{j} wanting {wanting} audience {audience}")
    finally:
        db.sql("DELETE FROM notification_preferences WHERE user_id = ANY(%s)", made_users or ["none"])
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------- raises
def section_raises():
    import httpx
    import broadcast_service as bs
    from sql import broadcasts as bsql
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []

    def send_in_process(title, admin_id, admin_email, patch_obj, attr, fake):
        """Call the send-now route in-process with `patch_obj.attr` replaced by `fake` (restored after)."""
        async def go():
            from fastapi import HTTPException
            import admin_routes
            from admin_models import BroadcastNotificationRequest
            real = getattr(patch_obj, attr)
            setattr(patch_obj, attr, fake)
            try:
                resp = await admin_routes.broadcast_notification(
                    BroadcastNotificationRequest(title=title, message="m"),
                    current_admin={"_id": admin_id, "email": admin_email})
                return 200, resp
            except HTTPException as e:
                return e.status_code, e.detail
            finally:
                setattr(patch_obj, attr, real)
        return _backend_async(go)

    async def boom(*a, **k):
        raise RuntimeError("boom")

    try:
        h, aid, admin_email = _admin(c, "admin")
        made_admins.append(aid)
        _person(c, made_users, "reader")

        # a. mark_sent raises after a good delivery: still 200 with the counts, the row is not failed
        title = _title()
        code, resp = send_in_process(title, aid, admin_email, bsql, "mark_sent", boom)
        row = (db.sql("SELECT * FROM broadcasts WHERE title = %s", title) or [{}])[0]
        check(code == 200 and getattr(resp, "total_users", 0) >= 1 and getattr(resp, "broadcast_id", None) == row.get("id")
              and getattr(resp, "notifications_sent", 0) == _notices(title) and row.get("status") == "sending",
              "raises: a send-now whose mark_sent raises still gives 200 with the counts and leaves the row sending",
              f"{code} {resp} {row}")
        db.sql("DELETE FROM broadcasts WHERE title = %s", title)

        # b. delivery raises: 500, the row is failed with the new error text
        title = _title()
        code, resp = send_in_process(title, aid, admin_email, bs, "deliver", boom)
        row = (db.sql("SELECT * FROM broadcasts WHERE title = %s", title) or [{}])[0]
        check(code == 500 and row.get("status") == "failed"
              and str(row.get("error") or "").startswith("Sending broke (RuntimeError)"),
              "raises: a send-now whose delivery raises gives 500 and fails the row with 'Sending broke (...'",
              f"{code} {resp} {row}")
    finally:
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------- checks
def section_checks():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        h, aid, _ = _admin(c, "admin")
        made_admins.append(aid)
        _person(c, made_users, "reader")  # somebody to send to, so the exact-100 title is not refused as an empty audience
        cases = [("a blank title", {"title": "  ", "message": "m"}),
                 ("a 101-character title", {"title": PREFIX + "x" * 98, "message": "m"}),
                 ("a 501-character message", {"title": _title(), "message": "m" * 501}),
                 ("target 'everyone'", {"title": _title(), "message": "m", "target_users": "everyone"})]
        for label, body in cases:
            r = c.post(SEND, headers=h, json=body)
            check(r.status_code == 422, f"checks: {label} gives 422", f"{r.status_code} {r.text[:150]}")
        padded = "  " + PREFIX + "y" * 97 + "  "
        r = c.post(SEND, headers=h, json={"title": padded, "message": "m", "target_users": "all"})
        check(r.status_code == 200 and len(padded.strip()) == 100,
              "checks: a title of exactly 100 characters with spaces around it gives 200", f"{r.status_code} {r.text[:150]}")
        now = datetime.now(UTC)
        too_soon, too_far = "Pick a time at least a minute from now", "Pick a time up to 90 days ahead"
        for label, when, detail in [("30 seconds ahead", (now + timedelta(seconds=30)).isoformat(), too_soon),
                                    ("in the past", (now - timedelta(hours=1)).isoformat(), too_soon),
                                    ("91 days ahead", (now + timedelta(days=91)).isoformat(), too_far),
                                    ("without an offset", "2026-12-31T09:00:00", "send_at needs a time zone offset")]:
            r = c.post(BC, headers=h, json={"title": _title(), "message": "m", "send_at": when})
            check(r.status_code == 422 and detail in r.text, f"checks: send_at {label} gives 422 with its detail",
                  f"{r.status_code} {r.text[:200]}")
        r = _sched(c, h, _title(), now + timedelta(days=89))
        check(r.status_code == 201, "checks: send_at 89 days ahead gives 201", f"{r.status_code} {r.text[:150]}")
        if r.status_code == 201:
            _cancel(c, h, r.json()["id"])
    finally:
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- empty
def section_empty():
    title = _title()

    async def go():
        from fastapi import HTTPException
        import admin_routes
        from admin_models import BroadcastNotificationRequest
        from sql import users as users_sql

        async def none(*a, **k):
            return 0
        real = users_sql.count_users
        users_sql.count_users = none
        try:
            await admin_routes.broadcast_notification(
                BroadcastNotificationRequest(title=title, message="m"),
                current_admin={"_id": "bc-none", "email": PREFIX + "none@example.com"})
        except HTTPException as e:
            return e.status_code, e.detail
        finally:
            users_sql.count_users = real
        return None, None

    try:
        code, detail = _backend_async(go)
        n = db.sql("SELECT count(*) AS n FROM broadcasts WHERE title = %s", title)[0]["n"]
        check(code == 400 and detail == "No users found matching the criteria" and n == 0,
              "empty: in-process, nobody in the audience gives 400 and writes no broadcasts row", f"{code} {detail} {n}")
    finally:
        _cleanup([], [])


# --------------------------------------------------------------------------------------------------------------- roles
def section_roles():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    try:
        h, aid, _ = _admin(c, "moderator")
        made_admins.append(aid)
        title = _title()
        r = c.post(SEND, headers=h, json={"title": title, "message": "m"})
        n = db.sql("SELECT count(*) AS n FROM broadcasts WHERE title = %s", title)[0]["n"]
        check(r.status_code == 403 and n == 0, "roles: a moderator's send-now gives 403 and writes nothing",
              f"{r.status_code} {n}")
        ahead = datetime.now(UTC) + timedelta(days=2)
        r = c.get(BC, headers=h)
        check(r.status_code == 200, "roles: a moderator can read the history", f"{r.status_code} {r.text[:150]}")
        r = _sched(c, h, _title(), ahead)
        check(r.status_code == 403, "roles: a moderator's schedule gives 403", f"{r.status_code}")
        r = _cancel(c, h, str(uuid.uuid4()))
        check(r.status_code == 403, "roles: a moderator's cancel gives 403", f"{r.status_code}")
        ha, aid2, _ = _admin(c, "admin")
        made_admins.append(aid2)
        r = _sched(c, ha, _title(), ahead)
        check(r.status_code == 201, "roles: an admin's schedule gives 201", f"{r.status_code} {r.text[:150]}")
        if r.status_code == 201:
            _cancel(c, ha, r.json()["id"])
    finally:
        _cleanup([], made_admins)


# ----------------------------------------------------------------------------------------------------------- schedule
def section_schedule():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        h, aid, email = _admin(c, "admin")
        made_admins.append(aid)
        _person(c, made_users, "reader")  # an audience, so the send-now below works
        ahead = datetime.now(UTC) + timedelta(days=2)
        title = _title()
        r = _sched(c, h, title, ahead)
        j = r.json() if r.status_code == 201 else {}
        got = datetime.fromisoformat(j["send_at"]) if j.get("send_at") else None
        check(r.status_code == 201 and j.get("status") == "scheduled" and got is not None
              and abs((got - ahead).total_seconds()) < 1 and j.get("sent_at") is None
              and all(j.get(k) is None for k in ("total_users", "notifications_sent", "fcm_sent", "fcm_failed")),
              "schedule: 201, scheduled, send_at kept, counts null", f"{r.status_code} {r.text[:300]}")
        n = db.sql("SELECT count(*) AS n FROM notifications WHERE title = %s", title)[0]["n"]
        check(n == 0, "schedule: no notice exists yet", str(n))
        logs = db.sql("SELECT details FROM admin_action_logs WHERE action = 'broadcast_scheduled' AND admin_email = %s",
                      email)
        check(any(title in x["details"] and " Yangon" in x["details"] for x in logs),
              "schedule: the log has broadcast_scheduled naming the title", str(logs))
        r = _cancel(c, h, j.get("id", "none"))
        k = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and k.get("status") == "cancelled" and k.get("cancelled_by_email") == email,
              "schedule: cancel gives 200, cancelled, by this admin", f"{r.status_code} {r.text[:200]}")
        logs = db.sql("SELECT details FROM admin_action_logs WHERE action = 'broadcast_cancelled' AND admin_email = %s",
                      email)
        check(any(title in x["details"] for x in logs), "schedule: the log has broadcast_cancelled", str(logs))
        r = _cancel(c, h, j.get("id", "none"))
        gone = "This broadcast has already gone out or been cancelled"
        check(r.status_code == 409 and r.json().get("detail") == gone, "schedule: cancelling again gives 409",
              f"{r.status_code} {r.text[:150]}")
        sent = c.post(SEND, headers=h, json={"title": _title(), "message": "m"})
        r = _cancel(c, h, sent.json().get("broadcast_id", "none")) if sent.status_code == 200 else sent
        check(r.status_code == 409 and r.json().get("detail") == gone, "schedule: cancelling a sent row gives 409",
              f"{sent.status_code} {r.status_code} {r.text[:150]}")
        r = _cancel(c, h, str(uuid.uuid4()))
        check(r.status_code == 404 and r.json().get("detail") == "Broadcast not found",
              "schedule: an unknown id gives 404", f"{r.status_code} {r.text[:150]}")
    finally:
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------ history
def section_history():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    ids = []
    try:
        h, aid, _ = _admin(c, "admin")
        made_admins.append(aid)
        _person(c, made_users, "reader")
        for _ in range(3):  # three sent rows, so paging has something to page
            c.post(SEND, headers=h, json={"title": _title(), "message": "m"})
        now = datetime.now(UTC)
        late = _sched(c, h, _title(), now + timedelta(days=3))
        soon = _sched(c, h, _title(), now + timedelta(days=2))
        ids = [x.json()["id"] for x in (late, soon) if x.status_code == 201]
        r = c.get(BC, headers=h)
        j = r.json() if r.status_code == 200 else {}
        order = [x["id"] for x in j.get("scheduled", []) if x["id"] in ids]
        check(len(ids) == 2 and order == [soon.json()["id"], late.json()["id"]],
              "history: scheduled lists the +2 days row before the +3 days row", f"{r.status_code} {order}")
        items = j.get("items", [])
        keys = [datetime.fromisoformat(x["send_at"]) for x in items]
        check(len(items) >= 3 and keys == sorted(keys, reverse=True) and all(x["status"] != "scheduled" for x in items),
              "history: items are not scheduled, newest send_at first", f"{r.status_code} {len(items)}")
        want = db.sql("SELECT count(*) AS n FROM broadcasts WHERE status <> 'scheduled'")[0]["n"]
        check(j.get("total") == want, "history: total counts every non-scheduled row", f"{j.get('total')} vs {want}")
        p2 = c.get(f"{BC}?skip=0&limit=2", headers=h).json().get("items", [])
        p1 = c.get(f"{BC}?skip=1&limit=1", headers=h).json().get("items", [])
        check(len(p2) == 2 and p1 == p2[1:2], "history: skip=1&limit=1 is the second item of skip=0&limit=2")
        for lim in (0, 201):
            r = c.get(f"{BC}?limit={lim}", headers=h)
            check(r.status_code == 422, f"history: limit={lim} gives 422", str(r.status_code))
    finally:
        for i in ids:
            _cancel(c, h, i)
        _cleanup(made_users, made_admins)


# ---------------------------------------------------------------------------------------------------------------- job
def _notices(title):
    return db.sql("SELECT count(*) AS n FROM notifications WHERE title = %s", title)[0]["n"]


def _row(row_id):
    rows = db.sql("SELECT * FROM broadcasts WHERE id = %s", row_id)
    return rows[0] if rows else {}


def _run_at(now):
    """One in-process run of the job at `now`."""
    async def go():
        import broadcast_service as bs
        return await bs.run_due_broadcasts(now=now)
    return _backend_async(go)


def _with_deliver(fake, now):
    """One in-process run with `bs.deliver` replaced by `fake` (restored after)."""
    async def go():
        import broadcast_service as bs
        real = bs.deliver
        bs.deliver = fake
        try:
            return await bs.run_due_broadcasts(now=now)
        finally:
            bs.deliver = real
    return _backend_async(go)


def section_job():
    import httpx
    import broadcast_service as bs
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        h, aid, admin_email = _admin(c, "admin")
        made_admins.append(aid)
        _person(c, made_users, "reader")  # an audience
        ahead = datetime.now(UTC) + timedelta(days=2)
        minute = timedelta(minutes=1)

        def sched(when):
            title = _title()
            r = _sched(c, h, title, when)
            return title, (r.json().get("id") if r.status_code == 201 else None)

        # 1. due
        title, rid = sched(ahead)
        res = _run_at(ahead + minute)
        row = _row(rid)
        check(res.get("sent", 0) >= 1 and row.get("status") == "sent" and row.get("total_users", 0) >= 1
              and row.get("notifications_sent") is not None and row.get("sent_at") is not None,
              "job: a due row is sent with its counts", f"{res} {row}")
        n1 = _notices(title)
        check(n1 == row.get("notifications_sent") and n1 >= 1, "job: notices stored equal notifications_sent",
              f"{n1} vs {row.get('notifications_sent')}")
        _run_at(ahead + minute)
        check(_notices(title) == n1 and _row(rid).get("status") == "sent",
              "job: a second run at the same time sends nothing more", f"{_notices(title)} vs {n1}")

        # 2. two runs at once
        title, rid = sched(ahead)

        async def both():
            import broadcast_service as b
            t = ahead + minute
            return await asyncio.gather(b.run_due_broadcasts(now=t), b.run_due_broadcasts(now=t))
        r1, r2 = _backend_async(both)
        row = _row(rid)
        n = _notices(title)
        check(row.get("status") == "sent" and n == row.get("notifications_sent") and n >= 1
              and r1["sent"] + r2["sent"] == 1,
              "job: two runs at once send the row exactly once", f"{r1} {r2} {n} {row}")

        # 3. missed
        title, rid = sched(ahead)
        _run_at(ahead + timedelta(hours=7))
        row = _row(rid)
        check(row.get("status") == "missed" and row.get("error") == bs.MISSED_ERROR and _notices(title) == 0,
              "job: a row over 6 hours late is missed, not sent", f"{row}")

        # 4. stuck
        now = datetime.now(UTC)
        old, fresh = str(uuid.uuid4()), str(uuid.uuid4())
        for rid4, mins in ((old, 20), (fresh, 5)):
            db.sql("INSERT INTO broadcasts (id, title, message, notification_type, target, status, send_at, "
                   "created_by_email, started_at) VALUES (%s, %s, 'm', 'system_broadcast', 'all', 'sending', %s, %s, %s)",
                   rid4, _title(), now - timedelta(minutes=mins), PREFIX + "stuck@example.com", now - timedelta(minutes=mins))
        _run_at(now)
        row_old, row_fresh = _row(old), _row(fresh)
        check(row_old.get("status") == "failed" and row_old.get("error") == bs.STUCK_ERROR,
              "job: a row stuck in sending for 20 minutes is failed", f"{row_old}")
        check(row_fresh.get("status") == "sending", "job: a row sending for 5 minutes is left alone", f"{row_fresh}")
        db.sql("UPDATE broadcasts SET status = 'failed', error = 'e2e' WHERE id = %s", fresh)

        # 5. empty audience
        title, rid = sched(ahead)

        async def nobody(*a, **k):
            return {"total_users": 0, "notifications_sent": 0, "fcm_sent": 0, "fcm_failed": 0}
        _with_deliver(nobody, ahead + minute)
        row = _row(rid)
        check(row.get("status") == "failed" and row.get("error") == bs.EMPTY_AUDIENCE_ERROR,
              "job: an empty audience fails the row with its error", f"{row}")

        # 6. delivery raises for one row; the next row in the same run is still sent
        bad_title, bad_id = sched(ahead)
        good_title, good_id = sched(ahead + timedelta(seconds=30))
        real_deliver = bs.deliver

        async def picky(title, *a, **k):
            if title == bad_title:
                raise RuntimeError("boom")
            return await real_deliver(title, *a, **k)
        res = _with_deliver(picky, ahead + 2 * minute)
        bad, good = _row(bad_id), _row(good_id)
        check(bad.get("status") == "failed" and bad.get("error") == "Sending broke (RuntimeError); some people may have got it"
              and good.get("status") == "sent"
              and res.get("failed", 0) >= 1, "job: a raising delivery fails its row and the next row still goes",
              f"{res} {bad} {good}")

        # 6b. delivery succeeds but mark_sent raises: the row is not failed (a re-send must not be invited)
        from sql import broadcasts as bsql
        title, rid = sched(ahead)

        async def boom_mark(*a, **k):
            raise RuntimeError("boom")

        async def run_mark_raising():
            import broadcast_service as b
            real = bsql.mark_sent
            bsql.mark_sent = boom_mark
            try:
                return await b.run_due_broadcasts(now=ahead + 3 * minute)
            finally:
                bsql.mark_sent = real
        res = _backend_async(run_mark_raising)
        row = _row(rid)
        check(row.get("status") != "failed" and _notices(title) >= 1 and res.get("sent", 0) >= 1,
              "job: a row whose mark_sent raises is not failed and still counts as sent", f"{res} {row}")
        db.sql("DELETE FROM broadcasts WHERE id = %s", rid)

        # 7. not yet due
        title, rid = sched(ahead)
        _run_at(ahead - minute)
        check(_row(rid).get("status") == "scheduled" and _notices(title) == 0, "job: a row not yet due stays scheduled",
              str(_row(rid)))
        _cancel(c, h, rid)

        # 8. cancelled
        title, rid = sched(ahead)
        _cancel(c, h, rid)
        _run_at(ahead + minute)
        check(_row(rid).get("status") == "cancelled" and _notices(title) == 0,
              "job: a cancelled row is never sent", str(_row(rid)))

        # 9. deleted creator
        h2, aid2, email2 = _admin(c, "admin")
        title = _title()
        r = _sched(c, h2, title, ahead)
        rid = r.json().get("id") if r.status_code == 201 else None
        db.sql("DELETE FROM admins WHERE id = %s", aid2)
        res = _run_at(ahead + minute)
        row = _row(rid)
        logs = db.sql("SELECT details FROM admin_action_logs WHERE action = 'broadcast_notification' "
                      "AND admin_email = %s", email2)
        check(row.get("status") == "sent", "job: a row whose admin was deleted is still sent", f"{res} {row}")
        check(any(x["details"].startswith("Sent scheduled '") and title in x["details"] for x in logs),
              "job: its log line names the deleted admin's email", str(logs))

        # 10. registered
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        import scheduler as sched_mod
        real_start = AsyncIOScheduler.start
        AsyncIOScheduler.start = lambda self, *a, **k: None
        try:
            sc = sched_mod.start_scheduler()
        finally:
            AsyncIOScheduler.start = real_start
        jobs = {j.id: j for j in sc.get_jobs()}
        job = jobs.get("due_broadcasts")
        check(job is not None and "minute='*'" in str(job.trigger),
              "job: due_broadcasts is registered to run every minute", f"{list(jobs)} {job and job.trigger}")
        check(job is not None and job.max_instances == 1 and bool(job.coalesce) and job.misfire_grace_time == 60,
              "job: due_broadcasts has max_instances 1, coalesce on and a 60 second misfire grace",
              f"{job and (job.max_instances, job.coalesce, job.misfire_grace_time)}")
    finally:
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s", PREFIX + "%")[0]["n"]
    b = db.sql("SELECT count(*) AS n FROM broadcasts WHERE title LIKE %s", PREFIX + "%")[0]["n"]
    t = db.sql("SELECT count(*) AS n FROM notifications WHERE title LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0 and b == 0 and t == 0, "clean: no throwaway users, admins, broadcasts or notices are left",
          f"users {n}, admins {m}, broadcasts {b}, notices {t}")


SECTIONS = {"send_now": section_send_now, "checks": section_checks, "empty": section_empty, "raises": section_raises,
            "roles": section_roles,
            "schedule": section_schedule, "history": section_history, "job": section_job, "clean": section_clean}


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
