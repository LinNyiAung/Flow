"""Broadcast history and scheduling e2e (docs/superpowers/specs/2026-12-03-broadcast-history-design.md).

Sections (named on the command line, all by default):
  send_now -- send-now writes a `sent` broadcasts row whose counts equal the response; a suspended person gets nothing.
  checks -- the title and message length and blank checks, and a bad target, all 422.
  empty -- nobody in the audience: 400 and no row (in-process, the count patched to 0).
  roles -- a moderator cannot send, schedule or cancel but can read; an admin can schedule.
  schedule -- schedule, log, cancel, cancel again (409), unknown id (404).
  history -- scheduled soonest first, items newest first, total, skip and limit.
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


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s", PREFIX + "%")[0]["n"]
    b = db.sql("SELECT count(*) AS n FROM broadcasts WHERE title LIKE %s", PREFIX + "%")[0]["n"]
    t = db.sql("SELECT count(*) AS n FROM notifications WHERE title LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0 and b == 0 and t == 0, "clean: no throwaway users, admins, broadcasts or notices are left",
          f"users {n}, admins {m}, broadcasts {b}, notices {t}")


SECTIONS = {"send_now": section_send_now, "checks": section_checks, "empty": section_empty, "roles": section_roles,
            "schedule": section_schedule, "history": section_history, "clean": section_clean}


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
