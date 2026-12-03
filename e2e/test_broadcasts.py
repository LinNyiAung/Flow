"""Broadcast history and scheduling e2e (docs/superpowers/specs/2026-12-03-broadcast-history-design.md).

Sections (named on the command line, all by default):
  send_now -- send-now writes a `sent` broadcasts row whose counts equal the response; a suspended person gets nothing.
  checks -- the title and message length and blank checks, and a bad target, all 422.
  empty -- nobody in the audience: 400 and no row (in-process, the count patched to 0).
  roles -- a moderator cannot send.
  clean -- no throwaway users, admins, notices or broadcasts are left; keep this section last.
"""
import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime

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
    finally:
        _cleanup([], made_admins)


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s", PREFIX + "%")[0]["n"]
    b = db.sql("SELECT count(*) AS n FROM broadcasts WHERE title LIKE %s", PREFIX + "%")[0]["n"]
    t = db.sql("SELECT count(*) AS n FROM notifications WHERE title LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0 and b == 0 and t == 0, "clean: no throwaway users, admins, broadcasts or notices are left",
          f"users {n}, admins {m}, broadcasts {b}, notices {t}")


SECTIONS = {"send_now": section_send_now, "checks": section_checks, "empty": section_empty, "roles": section_roles,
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
