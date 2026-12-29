"""User management e2e (docs/superpowers/specs/2026-11-27-user-management-design.md).

Sections (named on the command line, all by default):
  guard -- a suspended account: sign-in, old and new tokens, forgot-password and resend-verification, suspend and
    unsuspend as conditional writes; and a completed password reset verifies an unverified e-mail.
  actions -- the admin API on one person: roles, suspend / unsuspend, sign out, name and currency, a message, and
    the suspension in the detail and the list.
  recovery -- an admin sends a reset code (and its limits), and a super admin corrects a sign-in email.
  effects -- a suspended person gets no notices, broadcasts or AI work; data jobs and family books go on.
  grant -- granting an upgrade request in one call.
  list -- the users list: sorting, status, language, AI cost this month, and a fixed number of queries.
  clean -- no throwaway users or admins are left; keep this section last.
"""
import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import in_days, plan_fields, set_plan_sql  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")
PREFIX = "ua-"
EN_MSG = "This account is suspended. Please contact us."
MY_MSG = "ဤအကောင့်ကို ရပ်ဆိုင်းထားပါသည်။ ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပေးပါ။"
PW = "secret123"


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
    email, pw = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com", "ua-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"ua {role}", "email": email,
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


def _mails_to(email):
    """How many mails the stubbed SMTP has sent to `email`."""
    if not os.path.exists(OUTBOX):
        return 0
    n = 0
    for line in open(OUTBOX, encoding="utf-8"):
        rec = json.loads(line)
        if rec.get("kind") == "smtp" and f"To: {email} " in " ".join(rec.get("args", [])):
            n += 1
    return n


def _latest_otp(email):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import re
    code = None
    for line in open(OUTBOX, encoding="utf-8"):
        rec = json.loads(line)
        if rec.get("kind") != "smtp":
            continue
        body = " ".join(rec.get("args", []))
        if f"To: {email} " in body and "Subject: Verify your" not in body:  # that one is the sign-up code
            m = re.search(r"\n[ \t]+(\d{6})[ \t]*(?:\n|$)", body.replace("\\n", "\n"))
            if m:
                code = m.group(1)
    return code


def _detail(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return None
    return d if isinstance(d, dict) else {"raw": d}


# -------------------------------------------------------------------------------------------------------------- guard
def section_guard():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        _, admin_id = _admin(c, "admin")
        made_admins.append(admin_id)
        p = _person(c, made_users, "susp")
        old_h = p["h"]
        check(c.get("/api/auth/me", headers=old_h).status_code == 200, "guard: before the suspension the token works")

        async def suspend():
            from sql import users as users_db
            ok1 = await users_db.suspend(p["id"], "e2e reason", admin_id, datetime.now(UTC))
            ok2 = await users_db.suspend(p["id"], "again", admin_id, datetime.now(UTC))
            return ok1, ok2
        first, second = _backend_async(suspend)
        check(first is True and second is False, "guard: suspend is True once, False when already suspended",
              f"{first} {second}")
        row = db.sql("SELECT suspended_at, suspended_reason, suspended_by FROM users WHERE id = %s", p["id"])[0]
        check(row["suspended_at"] is not None and row["suspended_reason"] == "e2e reason"
              and row["suspended_by"] == admin_id, "guard: the suspension record keeps the first reason and admin",
              str(row))

        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        d = _detail(r) or {}
        check(r.status_code == 423 and d.get("code") == "account_suspended" and d.get("message") == EN_MSG,
              "guard: sign-in of a suspended person is 423 with the English message", f"{r.status_code} {r.text[:200]}")
        db.sql("UPDATE users SET language = 'my' WHERE id = %s", p["id"])
        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        d = _detail(r) or {}
        check(r.status_code == 423 and d.get("code") == "account_suspended" and d.get("message") == MY_MSG,
              "guard: with language my the message is Myanmar", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/login", json={"email": p["email"], "password": "wrong-password"})
        check(r.status_code == 401 and r.json().get("detail") == "Incorrect email or password",
              "guard: a wrong password on a suspended account is still 401", f"{r.status_code} {r.text[:200]}")

        r1 = c.get("/api/auth/me", headers=old_h)
        r2 = c.post("/api/auth/renew-session", headers=old_h)
        for r, what in ((r1, "/me"), (r2, "renew-session")):
            d = _detail(r) or {}
            check(r.status_code == 423 and d.get("code") == "account_suspended" and d.get("message") == MY_MSG,
                  f"guard: a token issued before the suspension is refused with 423 on {what}",
                  f"{r.status_code} {r.text[:200]}")

        async def issue():
            from auth_routes import _issue_token
            from sql import users as users_db
            return _issue_token(await users_db.get_user(p["id"]))
        new_h = {"Authorization": "Bearer " + _backend_async(issue)}
        r1 = c.get("/api/auth/me", headers=new_h)
        r2 = c.post("/api/auth/renew-session", headers=new_h)
        for r, what in ((r1, "/me"), (r2, "renew-session")):
            d = _detail(r) or {}
            check(r.status_code == 423 and d.get("code") == "account_suspended" and d.get("message") == MY_MSG,
                  f"guard: a token issued after the suspension is refused with 423 on {what}",
                  f"{r.status_code} {r.text[:200]}")

        before = _mails_to(p["email"])
        r = c.post("/api/auth/forgot-password/request-otp", json={"email": p["email"]})
        check(r.status_code == 200 and "If that email is registered" in r.json().get("message", ""),
              "guard: forgot-password for a suspended person gets the generic 200", f"{r.status_code} {r.text[:200]}")
        db.sql("UPDATE users SET is_verified = false WHERE id = %s", p["id"])
        r = c.post("/api/auth/resend-verification", json={"email": p["email"]})
        check(r.status_code == 200 and "If that email is registered" in r.json().get("message", ""),
              "guard: resend-verification for a suspended person gets the generic 200", f"{r.status_code} {r.text[:200]}")
        import time
        time.sleep(1)  # the mails are sent in a background task
        check(_mails_to(p["email"]) == before, "guard: no mail is sent to a suspended person",
              f"{before} -> {_mails_to(p['email'])}")
        otp_rows = db.sql("SELECT otp_hash FROM password_resets WHERE user_id = %s AND otp_hash IS NOT NULL", p["id"])
        check(not otp_rows, "guard: no password_resets row with an otp_hash for the suspended person")
        db.sql("UPDATE users SET is_verified = true WHERE id = %s", p["id"])

        async def lift():
            from sql import users as users_db
            return await users_db.unsuspend(p["id"]), await users_db.unsuspend(p["id"])
        up, again = _backend_async(lift)
        check(up is True and again is False, "guard: unsuspend is True once, False when not suspended",
              f"{up} {again}")
        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        check(r.status_code == 200, "guard: after unsuspend the person signs in", f"{r.status_code} {r.text[:200]}")
        r = c.get("/api/auth/me", headers=old_h)
        check(r.status_code == 200, "guard: after unsuspend the old token works again", f"{r.status_code}")
        row = db.sql("SELECT suspended_at, suspended_reason, suspended_by FROM users WHERE id = %s", p["id"])[0]
        check(row["suspended_at"] is None and row["suspended_reason"] is None and row["suspended_by"] is None,
              "guard: unsuspend clears the record", str(row))

        # a completed reset verifies an unverified e-mail
        u = _person(c, made_users, "unver", verified=False)
        check(c.post("/api/auth/login", json={"email": u["email"], "password": PW}).status_code == 403,
              "guard: an unverified person cannot sign in")
        c.post("/api/auth/forgot-password/request-otp", json={"email": u["email"]})
        time.sleep(1)
        otp = _latest_otp(u["email"])
        check(otp is not None, "guard: the reset code was mailed to the unverified person")
        r = c.post("/api/auth/forgot-password/verify-otp", json={"email": u["email"], "otp": otp})
        token = r.json().get("reset_token") if r.status_code == 200 else None
        check(token is not None, "guard: the code is accepted", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/forgot-password/reset-password",
                   json={"email": u["email"], "reset_token": token, "new_password": "newsecret1",
                         "confirm_password": "newsecret1"})
        check(r.status_code == 200, "guard: the reset completes", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/login", json={"email": u["email"], "password": "newsecret1"})
        row = db.sql("SELECT is_verified, verified_at FROM users WHERE id = %s", u["id"])[0]
        check(r.status_code == 200 and row["is_verified"] is True and row["verified_at"] is not None,
              "guard: after the reset the person is verified and signs in", f"{r.status_code} {row}")
    finally:
        _cleanup(made_users, made_admins)


# ----------------------------------------------------------------------------------------------------------- actions
def _add_device(uid, token):
    db.sql("INSERT INTO user_devices (id, user_id, token, session_expires_at) "
           "VALUES (%s, %s, %s, now() + interval '30 days')", str(uuid.uuid4()), uid, token)


def _pushes_to(token):
    if not os.path.exists(OUTBOX):
        return 0
    n = 0
    for line in open(OUTBOX, encoding="utf-8"):
        if '"fcm_send"' in line and json.loads(line).get("token") == token:
            n += 1
    return n


def _logs(uid, action):
    return db.sql("SELECT admin_email, details FROM admin_action_logs WHERE target_user_id = %s AND action = %s",
                  uid, action)


def section_actions():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        ah, admin_id = _admin(c, "admin")
        mh, mod_id = _admin(c, "moderator")
        made_admins += [admin_id, mod_id]
        p = _person(c, made_users, "act")
        uid = p["id"]
        url = f"/api/admin/users/{uid}"
        ghost = f"/api/admin/users/{uuid.uuid4()}"

        # roles: a moderator reads, never acts
        calls = [("post", "/suspend", {"reason": "x"}), ("post", "/unsuspend", None), ("post", "/sign-out", None),
                 ("put", "/profile", {"name": "Zed Zed"}),
                 ("post", "/message", {"title": "t", "message": "m", "notification_type": "system_broadcast"})]
        for method, path, body in calls:
            r = getattr(c, method)(url + path, headers=mh, **({"json": body} if body is not None else {}))
            check(r.status_code == 403, f"actions: a moderator gets 403 on {method.upper()} {path}", r.status_code)
        r = c.get(url, headers=mh)
        check(r.status_code == 200 and r.json().get("suspension") is None,
              "actions: a moderator sees suspension (null) in the detail", f"{r.status_code} {r.text[:200]}")

        # unknown person
        for method, path, body in [("post", "/suspend", {"reason": "x"}), ("post", "/unsuspend", None),
                                   ("post", "/sign-out", None), ("put", "/profile", {"name": "Zed Zed"}),
                                   ("post", "/message", {"title": "t", "message": "m",
                                                         "notification_type": "system_broadcast"})]:
            r = getattr(c, method)(ghost + path, headers=ah, **({"json": body} if body is not None else {}))
            check(r.status_code == 404, f"actions: unknown id is 404 on {method.upper()} {path}", r.status_code)

        # profile
        r = c.put(url + "/profile", headers=ah, json={"name": "B"})
        check(r.status_code == 400, "actions: a one-character name is 400", f"{r.status_code} {r.text[:200]}")
        r = c.put(url + "/profile", headers=ah, json={})
        check(r.status_code == 422, "actions: an empty profile body is 422", r.status_code)
        r = c.put(url + "/profile", headers=ah, json={"name": "Bo Bo", "email": "x@y.com"})
        check(r.status_code == 422, "actions: extra fields are refused (422)", r.status_code)
        r = c.put(url + "/profile", headers=ah, json={"default_currency": "gbp"})
        check(r.status_code == 422, "actions: an unknown currency is 422", r.status_code)
        # a family the person owns: their member name must follow
        set_plan_sql(uid, "plus", in_days(30))
        r = c.post("/api/family", headers=p["h"], json={"name": "ua family"})
        fid = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
        check(fid is not None, "actions: the person made a family", f"{r.status_code} {r.text[:200]}")
        r = c.put(url + "/profile", headers=ah, json={"name": "  Bo Bo  "})
        check(r.status_code == 200 and r.json().get("name") == "Bo Bo" and r.json().get("id") == uid,
              "actions: a name change is 200 and returns the detail", f"{r.status_code} {r.text[:200]}")
        row = db.sql("SELECT name FROM users WHERE id = %s", uid)[0]
        mem = db.sql("SELECT display_name FROM family_members WHERE user_id = %s", uid)
        check(row["name"] == "Bo Bo" and mem and all(m["display_name"] == "Bo Bo" for m in mem),
              "actions: the name is stored and their family member name follows", f"{row} {mem}")
        logs = _logs(uid, "user_profile_updated")
        check(len(logs) == 1 and logs[0]["details"] == "name: act -> Bo Bo", "actions: the name change is logged",
              str(logs))
        r = c.put(url + "/profile", headers=ah, json={"name": "Bo Bo"})
        check(r.status_code == 200 and len(_logs(uid, "user_profile_updated")) == 1,
              "actions: no change is 200 and not logged", f"{r.status_code} {len(_logs(uid, 'user_profile_updated'))}")
        r = c.put(url + "/profile", headers=ah, json={"default_currency": "thb"})
        check(r.status_code == 200 and r.json().get("default_currency") == "thb",
              "actions: the currency changes", f"{r.status_code} {r.text[:200]}")
        logs = _logs(uid, "user_profile_updated")
        check(len(logs) == 2 and any(l["details"] == "default_currency: mmk -> thb" for l in logs),
              "actions: the currency change is logged", str(logs))

        # message
        tok1 = f"ua-tok-{uuid.uuid4().hex[:8]}"
        _add_device(uid, tok1)
        r = c.post(url + "/message", headers=ah, json={"title": "  Hello  ", "message": "  Hi there ",
                                                       "notification_type": "admin_announcement"})
        check(r.status_code == 200 and r.json() == {"devices": 1}, "actions: a message reports one device pushed",
              f"{r.status_code} {r.text[:200]}")
        nrows = db.sql("SELECT title, message, type FROM notifications WHERE user_id = %s AND title = 'Hello'", uid)
        check(len(nrows) == 1 and nrows[0]["message"] == "Hi there" and nrows[0]["type"] == "admin_announcement",
              "actions: the message is one notification row for the person", str(nrows))
        check(_pushes_to(tok1) == 1, "actions: one push reached the device", _pushes_to(tok1))
        check([l["details"] for l in _logs(uid, "user_message_sent")] == ["Hello"], "actions: the message is logged")
        for bad in ({"title": " ", "message": "m", "notification_type": "system_broadcast"},
                    {"title": "t", "message": "", "notification_type": "system_broadcast"},
                    {"title": "t" * 101, "message": "m", "notification_type": "system_broadcast"},
                    {"title": "t", "message": "m" * 501, "notification_type": "system_broadcast"},
                    {"title": "t", "message": "m", "notification_type": "goal_progress"}):
            r = c.post(url + "/message", headers=ah, json=bad)
            check(r.status_code == 422, "actions: a bad message body is 422", f"{r.status_code} {str(bad)[:60]}")

        # sign out
        _add_device(uid, "ua-tok-2")
        r = c.post(url + "/sign-out", headers=ah)
        check(r.status_code == 200 and r.json() == {"devices_removed": 2},
              "actions: sign-out reports the devices removed", f"{r.status_code} {r.text[:200]}")
        check(c.get("/api/auth/me", headers=p["h"]).status_code == 401, "actions: sign-out ends the old token")
        check(not db.sql("SELECT 1 FROM user_devices WHERE user_id = %s", uid), "actions: the devices are gone")
        check(len(_logs(uid, "user_signed_out")) == 1, "actions: the sign-out is logged")
        r = c.post(url + "/sign-out", headers=ah)
        check(r.status_code == 200 and r.json() == {"devices_removed": 0}, "actions: a second sign-out removes none",
              r.text[:200])

        # suspend (the person signs in again first: the sign-out above ended the old token)
        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        susp_h = {"Authorization": "Bearer " + (r.json().get("access_token", "") if r.status_code == 200 else "")}
        check(c.get("/api/auth/me", headers=susp_h).status_code == 200, "actions: the person signed in again before suspend")
        _add_device(uid, "ua-tok-3")
        for bad in ({"reason": ""}, {"reason": "   "}, {"reason": "r" * 501}, {}):
            r = c.post(url + "/suspend", headers=ah, json=bad)
            check(r.status_code == 422, "actions: a bad suspend reason is 422", f"{r.status_code} {str(bad)[:30]}")
        r = c.post(url + "/suspend", headers=ah, json={"reason": "  spam  "})
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("suspended_reason") == "spam" and j.get("suspended_at"),
              "actions: suspend is 200 with the stripped reason", f"{r.status_code} {r.text[:200]}")
        row = db.sql("SELECT suspended_reason, suspended_by FROM users WHERE id = %s", uid)[0]
        check(row["suspended_reason"] == "spam" and row["suspended_by"] == admin_id,
              "actions: the reason and admin are stored", str(row))
        check(not db.sql("SELECT 1 FROM user_devices WHERE user_id = %s", uid), "actions: suspend removes the devices")
        r = c.get("/api/auth/me", headers=susp_h)
        d = _detail(r) or {}
        check(r.status_code == 423 and d.get("code") == "account_suspended",
              "actions: the token kept through suspend gets 423 account_suspended", f"{r.status_code} {r.text[:200]}")
        logs = _logs(uid, "user_suspended")
        check(len(logs) == 1 and "spam" in (logs[0]["details"] or ""), "actions: the suspension is logged with the reason",
              str(logs))
        r = c.post(url + "/suspend", headers=ah, json={"reason": "again"})
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "already_suspended" and d.get("message"),
              "actions: suspending again is 409 already_suspended", f"{r.status_code} {r.text[:200]}")
        r = c.get(url, headers=mh)
        s = (r.json() if r.status_code == 200 else {}).get("suspension") or {}
        check(s.get("reason") == "spam" and s.get("by_email") and s.get("at"),
              "actions: the detail shows the suspension to a moderator", f"{r.status_code} {r.text[:300]}")
        r = c.post(url + "/message", headers=ah, json={"title": "t", "message": "m",
                                                       "notification_type": "system_broadcast"})
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "user_suspended",
              "actions: a message to a suspended person is 409 user_suspended", f"{r.status_code} {r.text[:200]}")
        db.sql("DELETE FROM admins WHERE id = %s", admin_id)
        r = c.get(url, headers=mh)
        s = (r.json() if r.status_code == 200 else {}).get("suspension") or {}
        check(r.status_code == 200 and s.get("by_email") is None and s.get("reason") == "spam",
              "actions: when the suspending admin is gone by_email is null", f"{r.status_code} {r.text[:300]}")
        ah, admin_id = _admin(c, "admin")
        made_admins.append(admin_id)
        r = c.get("/api/admin/users", headers=ah, params={"search": p["email"]})
        row = next((u for u in (r.json() if r.status_code == 200 else []) if u["id"] == uid), {})
        check(row.get("suspended") is True, "actions: the users list flags the suspended person", str(row)[:200])

        # unsuspend
        r = c.post(url + "/unsuspend", headers=ah)
        check(r.status_code == 200, "actions: unsuspend is 200", f"{r.status_code} {r.text[:200]}")
        check(len(_logs(uid, "user_unsuspended")) == 1, "actions: the unsuspend is logged")
        check(c.get("/api/auth/me", headers=susp_h).status_code == 200,
              "actions: after unsuspend that same token works again")
        r = c.post(url + "/unsuspend", headers=ah)
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "not_suspended",
              "actions: unsuspending again is 409 not_suspended", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        check(r.status_code == 200, "actions: the person signs in again", r.status_code)
    finally:
        _cleanup(made_users, made_admins)


# ----------------------------------------------------------------------------------------------------------- recovery
def _smtp_to(email):
    """The recorded SMTP messages sent to `email` (one string each)."""
    out = []
    if os.path.exists(OUTBOX):
        for line in open(OUTBOX, encoding="utf-8"):
            rec = json.loads(line)
            body = " ".join(rec.get("args", []))
            if rec.get("kind") == "smtp" and f"To: {email} " in body:
                out.append(body.replace("\\n", "\n"))
    return out


def _wait_mails(email, n, seconds=6):
    import time
    end = time.time() + seconds
    while time.time() < end and len(_smtp_to(email)) < n:
        time.sleep(0.2)
    return len(_smtp_to(email))


def section_recovery():
    import time
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        ah, admin_id = _admin(c, "admin")
        sh, super_id = _admin(c, "super_admin")
        mh, mod_id = _admin(c, "moderator")
        made_admins += [admin_id, super_id, mod_id]
        p = _person(c, made_users, "rec", verified=False)
        uid, email = p["id"], p["email"]
        url = f"/api/admin/users/{uid}"

        # reset code: roles and unknown id
        check(c.post(url + "/reset-code", headers=mh).status_code == 403, "recovery: a moderator gets 403 on reset-code")
        check(c.post(f"/api/admin/users/{uuid.uuid4()}/reset-code", headers=ah).status_code == 404,
              "recovery: reset-code for an unknown id is 404")

        # sent
        before = len(_smtp_to(email))
        r = c.post(url + "/reset-code", headers=ah)
        check(r.status_code == 200 and r.json() == {"sent": True}, "recovery: reset-code is 200 {sent: true}",
              f"{r.status_code} {r.text[:200]}")
        check(_wait_mails(email, before + 1) == before + 1, "recovery: one mail went to the person")
        logs = _logs(uid, "user_reset_code_sent")
        check(len(logs) == 1 and logs[0]["details"] is None, "recovery: the send is logged once, without the code", str(logs))
        otp = _latest_otp(email)
        check(otp is not None and otp not in str(logs) and otp not in r.text,
              "recovery: the mailed code exists and is in neither the answer nor the log")

        # at once again: recent
        r = c.post(url + "/reset-code", headers=ah)
        d = _detail(r) or {}
        ahead = None
        if d.get("retry_at"):
            ahead = (datetime.fromisoformat(d["retry_at"]) - datetime.now(UTC)).total_seconds()
        check(r.status_code == 409 and d.get("code") == "reset_code_not_sent" and d.get("reason") == "recent"
              and d.get("message") and ahead is not None and 40 <= ahead <= 61,
              "recovery: asking again at once is 409 recent with retry_at about 60 s ahead", f"{r.status_code} {r.text[:300]}")
        check(len(_logs(uid, "user_reset_code_sent")) == 1, "recovery: a refused send is not logged")

        # the person's own request right after the admin's: generic 200, nothing sent
        n = len(_smtp_to(email))
        r = c.post("/api/auth/forgot-password/request-otp", json={"email": email})
        time.sleep(1.5)
        check(r.status_code == 200 and "If that email is registered" in r.json().get("message", "")
              and len(_smtp_to(email)) == n,
              "recovery: the person's own request right after gets the generic 200 and no mail",
              f"{r.status_code} {n} -> {len(_smtp_to(email))}")

        # the code from the admin send completes a reset (and verifies the account)
        r = c.post("/api/auth/forgot-password/verify-otp", json={"email": email, "otp": otp})
        token = r.json().get("reset_token") if r.status_code == 200 else None
        check(token is not None, "recovery: the mailed code is accepted", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/forgot-password/reset-password",
                   json={"email": email, "reset_token": token, "new_password": "newsecret2",
                         "confirm_password": "newsecret2"})
        check(r.status_code == 200, "recovery: the reset completes", f"{r.status_code} {r.text[:200]}")
        check(c.post("/api/auth/login", json={"email": email, "password": "newsecret2"}).status_code == 200,
              "recovery: the person signs in with the new password (unverified before, verified after)")

        # locked
        until = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=20)
        db.sql("INSERT INTO password_resets (id, user_id, locked_until) VALUES (gen_random_uuid()::text, %s, %s) "
               "ON CONFLICT (user_id) DO UPDATE SET locked_until = EXCLUDED.locked_until", uid, until)
        r = c.post(url + "/reset-code", headers=ah)
        d = _detail(r) or {}
        got = datetime.fromisoformat(d["retry_at"]) if d.get("retry_at") else None
        check(r.status_code == 409 and d.get("reason") == "locked" and got is not None
              and abs((got - until).total_seconds()) < 1,
              "recovery: a locked account is 409 locked with the lock time", f"{r.status_code} {r.text[:300]}")
        db.sql("INSERT INTO password_resets (id, user_id, locked_until) VALUES (gen_random_uuid()::text, %s, NULL) "
               "ON CONFLICT (user_id) DO UPDATE SET locked_until = NULL", uid)

        # suspended: nothing sent, retry_at null
        s_user = _person(c, made_users, "recsusp")
        db.sql("UPDATE users SET suspended_at = now(), suspended_reason = 'x', suspended_by = %s WHERE id = %s",
               admin_id, s_user["id"])
        n = len(_smtp_to(s_user["email"]))
        r = c.post(f"/api/admin/users/{s_user['id']}/reset-code", headers=ah)
        d = _detail(r) or {}
        time.sleep(1)
        check(r.status_code == 409 and d.get("reason") == "suspended" and d.get("retry_at") is None
              and len(_smtp_to(s_user["email"])) == n, "recovery: a suspended person is 409 suspended, nothing sent",
              f"{r.status_code} {r.text[:300]}")

        # hourly limit (the limiter lives in the stub's process, so this runs in-process with a primed limiter)
        async def hourly():
            import collections
            import time as _t
            from fastapi import BackgroundTasks
            import auth_routes
            from sql import users as users_db
            user = await users_db.get_user(uid)
            now = _t.monotonic()
            auth_routes._otp_request_limiter._hits[auth_routes._normalize_email(user["email"])] = collections.deque(
                [now - 3000, now - 2000, now - 1000, now - 500, now - 100])
            tasks = BackgroundTasks()
            res = await auth_routes.issue_reset_code(user, tasks)
            solo = auth_routes._SlidingWindowRateLimiter([(1, 60), (5, 3600)])
            solo._hits["k"] = collections.deque([100.0])
            # both rules full (the fifth send was just now): the reason still follows the hour rule
            auth_routes._otp_request_limiter._hits[auth_routes._normalize_email(user["email"])] = collections.deque(
                [now - 3000, now - 2000, now - 1000, now - 500, now - 1])
            res_both = await auth_routes.issue_reset_code(user, BackgroundTasks())
            return (res, len(tasks.tasks), solo.check("k", now=130.0), solo.check("k", now=161.0),
                    solo.check("k", now=162.0), res_both)
        res, queued, w1, w2, w3, res_both = _backend_async(hourly)
        wait_both = (res_both.retry_at - datetime.now(UTC)).total_seconds() if res_both.retry_at else None
        check(res_both.sent is False and res_both.reason == "hourly_limit" and wait_both is not None
              and 590 <= wait_both <= 601,
              "recovery: hour and minute rules both full give hourly_limit, matching retry_at", str((res_both, wait_both)))
        wait = (res.retry_at - datetime.now(UTC)).total_seconds() if res.retry_at else None
        check(res.sent is False and res.reason == "hourly_limit" and queued == 0 and wait is not None
              and 590 <= wait <= 601,
              "recovery: five sends within the hour give hourly_limit (in-process), nothing queued", str((res, queued, wait)))
        check(w1 is not None and abs(w1 - 30) < 0.01 and w2 is None and w3 is not None,
              "recovery: limiter.check gives the seconds to wait, None (and records a hit) when allowed",
              str((w1, w2, w3)))

        # ---- email correction
        e = _person(c, made_users, "mail")
        other = _person(c, made_users, "other")
        eurl = f"/api/admin/users/{e['id']}/email"
        new_addr = f"{PREFIX}new-{uuid.uuid4().hex[:8]}@example.com"
        for hdrs, what in ((ah, "an admin"), (mh, "a moderator")):
            r = c.put(eurl, headers=hdrs, json={"email": new_addr})
            check(r.status_code == 403, f"recovery: {what} gets 403 on the email correction", r.status_code)
        check(db.sql("SELECT email FROM users WHERE id = %s", e["id"])[0]["email"] == e["email"],
              "recovery: a refused correction changes nothing")
        check(c.put(f"/api/admin/users/{uuid.uuid4()}/email", headers=sh, json={"email": new_addr}).status_code == 404,
              "recovery: the correction for an unknown id is 404")
        for bad in ({"email": "not-an-email"}, {"email": ""}, {}, {"email": new_addr, "name": "x"}):
            r = c.put(eurl, headers=sh, json=bad)
            check(r.status_code == 422, "recovery: a bad email body is 422", f"{r.status_code} {str(bad)[:40]}")
        # taken, in another case: the DB holds lower-case, so put an upper-case twin in to test the index too
        db.sql("UPDATE users SET email = %s WHERE id = %s", other["email"].replace("@example.com", "@Example.COM"),
               other["id"])
        mixed = other["email"]
        r = c.put(eurl, headers=sh, json={"email": mixed})
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "email_taken" and d.get("message"),
              "recovery: another account's address in other case is 409 email_taken", f"{r.status_code} {r.text[:200]}")
        # unchanged
        r = c.put(eurl, headers=sh, json={"email": e["email"].upper()})
        check(r.status_code == 200 and r.json() == {"email": e["email"]} and not _logs(e["id"], "user_email_changed"),
              "recovery: the same address (other case) is 200, no change, no log", f"{r.status_code} {r.text[:200]}")
        check(c.get("/api/auth/me", headers=e["h"]).status_code == 200, "recovery: and the person stays signed in")

        # a legacy mixed-case address re-entered in lower case: a no-op
        lg = _person(c, made_users, "legacy")
        mixed_addr = lg["email"].replace("ua-legacy", "BC-x").replace("@example.com", "@Example.com")
        db.sql("UPDATE users SET email = %s WHERE id = %s", mixed_addr, lg["id"])
        tok = c.post("/api/auth/login", json={"email": mixed_addr, "password": PW}).json().get("access_token")
        lg["h"] = {"Authorization": f"Bearer {tok}"}
        n_mail = _mails_to(mixed_addr)
        r = c.put(f"/api/admin/users/{lg['id']}/email", headers=sh, json={"email": mixed_addr.lower()})
        time.sleep(1.5)
        check(r.status_code == 200 and not _logs(lg["id"], "user_email_changed") and _mails_to(mixed_addr) == n_mail
              and db.sql("SELECT email FROM users WHERE id = %s", lg["id"])[0]["email"] == mixed_addr,
              "recovery: a legacy mixed-case address re-entered in lower case is a no-op", f"{r.status_code} {r.text[:200]}")
        check(c.get("/api/auth/me", headers=lg["h"]).status_code == 200,
              "recovery: and that person is not signed out")

        # a reset code issued before the correction does not work after it
        r = c.post(f"/api/admin/users/{e['id']}/reset-code", headers=ah)
        check(r.status_code == 200, "recovery: an admin sends a reset code to the old address", f"{r.status_code} {r.text[:200]}")
        time.sleep(1.5)
        old_code = _latest_otp(e["email"])
        check(old_code is not None, "recovery: the old address got a code")

        # the change
        n_old = len(_smtp_to(e["email"]))
        r = c.put(eurl, headers=sh, json={"email": "  " + new_addr.replace("example.com", "Example.COM").upper() + " "})
        check(r.status_code == 200 and r.json() == {"email": new_addr},
              "recovery: the correction is 200 with the stored address", f"{r.status_code} {r.text[:200]}")
        check(db.sql("SELECT email FROM users WHERE id = %s", e["id"])[0]["email"] == new_addr,
              "recovery: the address is stored lower-case and trimmed")
        check(c.get("/api/auth/me", headers=e["h"]).status_code == 401, "recovery: the old token is 401")
        check(_wait_mails(e["email"], n_old + 1) == n_old + 1, "recovery: one mail went to the OLD address")
        mail = _smtp_to(e["email"])[-1]
        check("Our support team changed the email you use to sign in to Toe Pwar" in mail and new_addr not in mail
              and "Your Toe Pwar sign-in email was changed" in mail,
              "recovery: the mail has the intro and never names the new address", mail[:300])
        check(len(_smtp_to(new_addr)) == 0, "recovery: nothing went to the new address")
        logs = _logs(e["id"], "user_email_changed")
        check(len(logs) == 1 and logs[0]["details"] == f"{e['email']} -> {new_addr}",
              "recovery: the change is logged old -> new", str(logs))
        r = c.post("/api/auth/forgot-password/verify-otp", json={"email": new_addr, "otp": old_code or "000000"})
        check(r.status_code == 400, "recovery: the code issued before the correction is 400 with the new address",
              f"{r.status_code} {r.text[:200]}")
        # the person recovers through Forgot password with the new address (unverified before, verified after)
        db.sql("UPDATE users SET is_verified = false WHERE id = %s", e["id"])
        c.post("/api/auth/forgot-password/request-otp", json={"email": new_addr})
        _wait_mails(new_addr, 1)
        otp = _latest_otp(new_addr)
        r = c.post("/api/auth/forgot-password/verify-otp", json={"email": new_addr, "otp": otp or "000000"})
        token = r.json().get("reset_token") if r.status_code == 200 else None
        r = c.post("/api/auth/forgot-password/reset-password",
                   json={"email": new_addr, "reset_token": token, "new_password": "newsecret3",
                         "confirm_password": "newsecret3"})
        check(r.status_code == 200, "recovery: Forgot password works with the new address", f"{r.status_code} {r.text[:200]}")
        check(c.post("/api/auth/login", json={"email": new_addr, "password": "newsecret3"}).status_code == 200,
              "recovery: the person signs in with the new address")
        check(c.post("/api/auth/login", json={"email": e["email"], "password": "newsecret3"}).status_code == 401,
              "recovery: the old address no longer signs in")

        # a suspended person's email can be corrected, and the old address is still told
        sa = f"{PREFIX}sus-{uuid.uuid4().hex[:8]}@example.com"
        n_old = len(_smtp_to(s_user["email"]))
        r = c.put(f"/api/admin/users/{s_user['id']}/email", headers=sh, json={"email": sa})
        check(r.status_code == 200 and _wait_mails(s_user["email"], n_old + 1) == n_old + 1,
              "recovery: a suspended person's email is corrected and the old address told",
              f"{r.status_code} {r.text[:200]}")
    finally:
        _cleanup(made_users, made_admins)


# ----------------------------------------------------------------------------------------------------------- effects
def _suspend_in_db(uid, admin_id):
    db.sql("UPDATE users SET suspended_at = now(), suspended_reason = 'e2e', suspended_by = %s WHERE id = %s",
           admin_id, uid)


def _plus(uid):
    set_plan_sql(uid, "plus", in_days(30))


def _notes(uid, ntype):
    return db.sql("SELECT id FROM notifications WHERE user_id = %s AND type = %s", uid, ntype)


def _book_of(uid):
    return db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]


def _roll_budget(book_id, label, ai=False):
    """An auto-create budget of the book whose last day was yesterday; its id."""
    bid = f"ua-roll-{label}-{uuid.uuid4().hex[:6]}"
    today = datetime.now(UTC).date()
    now = datetime.now(UTC)
    db.budgets.insert_one({
        "_id": bid, "book_id": book_id, "name": f"Roll {label}", "period": "custom", "currency": "usd",
        "start_date": today - timedelta(days=7), "end_date": today - timedelta(days=1),
        "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 50, "spent_amount": 0,
                              "percentage_used": 0, "is_exceeded": False}],
        "total_budget": 50, "total_spent": 0, "remaining_budget": 50, "percentage_used": 0,
        "status": "completed", "is_active": False, "auto_create_enabled": True, "auto_create_with_ai": ai,
        "created_at": now, "updated_at": now})
    return bid


def _children(parent_id):
    return db.sql("SELECT id FROM budgets WHERE parent_budget_id = %s", parent_id)


def _ai_rows(user_id=None, book_id=None):
    if book_id:
        return db.sql("SELECT id FROM ai_usage WHERE book_id = %s", book_id)
    return db.sql("SELECT id FROM ai_usage WHERE user_id = %s", user_id)


def section_effects():
    import httpx
    from zoneinfo import ZoneInfo
    import stubenv as se
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    title = f"ua-bc-{uuid.uuid4().hex[:8]}"
    try:
        ah, admin_id = _admin(c, "admin")
        made_admins.append(admin_id)
        utc = ZoneInfo("UTC")
        today = datetime.now(UTC).date()
        se.patch_loaded_modules()  # no real push; notices are still stored

        # ---- goal reminders and the trial notice: the suspended person gets none, the twin gets one
        sus, twin = _person(c, made_users, "esus"), _person(c, made_users, "etwin")
        goal_ids = {}
        for p in (sus, twin):
            r = c.post("/api/goals", headers=p["h"], json={
                "name": "Effects goal", "target_amount": 1000, "goal_type": "savings", "currency": "usd",
                "target_date": (today + timedelta(days=7)).isoformat()})
            goal_ids[p["id"]] = r.json().get("id") if r.status_code == 200 else None
            _plus(p["id"])
            set_plan_sql(p["id"], "plus", in_days(2), trial=True)
        check(all(goal_ids.values()), "effects: both people made a goal", str(goal_ids))
        _suspend_in_db(sus["id"], admin_id)

        async def reminders():
            import notification_service as ns
            import subscription_service as ss
            await ns.goal_deadline_reminders_for_person(sus["id"], today, utc)
            await ns.goal_deadline_reminders_for_person(twin["id"], today, utc)
            await ss.send_trial_reminders(datetime.now(UTC))
        _backend_async(reminders)
        check(len(_notes(twin["id"], "goal_approaching_date")) == 1,
              "effects: the unsuspended twin gets the goal reminder", str(_notes(twin["id"], "goal_approaching_date")))
        check(not _notes(sus["id"], "goal_approaching_date"), "effects: a suspended person gets no goal reminder")
        check(len(_notes(twin["id"], "trial_ending_soon")) == 1, "effects: the twin gets the trial 'ends soon' notice")
        check(not _notes(sus["id"], "trial_ending_soon"), "effects: a suspended person on trial gets no 'ends soon' notice")

        # ---- broadcast and its stats
        def stats():
            return c.get("/api/admin/broadcast-stats", headers=ah).json()
        db.sql("UPDATE users SET suspended_at = NULL, suspended_reason = NULL, suspended_by = NULL WHERE id = %s",
               sus["id"])
        before = stats()
        _suspend_in_db(sus["id"], admin_id)
        after = stats()
        check(after["total_users"] == before["total_users"] - 1 and after["plus_users"] == before["plus_users"] - 1
              and after["paid_users"] == before["paid_users"] - 1,
              "effects: broadcast-stats leaves a suspended person out of every count", f"{before} -> {after}")
        n_active = db.sql("SELECT count(*) AS n FROM users WHERE suspended_at IS NULL")[0]["n"]
        check(after["total_users"] == n_active, "effects: broadcast-stats total is the unsuspended people",
              f"{after['total_users']} vs {n_active}")
        r = c.post("/api/admin/broadcast-notification", headers=ah, json={
            "title": title, "message": "hello", "notification_type": "system_broadcast", "target_users": "all"})
        check(r.status_code == 200, "effects: the broadcast is sent", f"{r.status_code} {r.text[:200]}")
        rows = db.sql("SELECT user_id FROM notifications WHERE title = %s", title)
        got = {x["user_id"] for x in rows}
        check(twin["id"] in got and sus["id"] not in got, "effects: the broadcast reaches the twin, not the suspended person",
              f"{len(got)} rows")
        check(r.json().get("total_users") == n_active if r.status_code == 200 else False,
              "effects: the broadcast total counts only unsuspended people", r.text[:200])

        # ---- a suspended person's personal book: the weekly insight and AI budgets are skipped, data still rolls
        db.sql("UPDATE users SET suspended_at = NULL, suspended_reason = NULL, suspended_by = NULL WHERE id = %s",
               sus["id"])
        s_book, t_book = _book_of(sus["id"]), _book_of(twin["id"])
        for uid, book in ((sus["id"], s_book), (twin["id"], t_book)):
            db.sql("DELETE FROM insights WHERE book_id = %s", book)
        s_parent = _roll_budget(s_book, "sus", ai=True)
        t_parent = _roll_budget(t_book, "twin", ai=True)
        _suspend_in_db(sus["id"], admin_id)
        db.sql("DELETE FROM ai_usage WHERE user_id = ANY(%s)", [sus["id"], twin["id"]])

        async def personal_jobs():
            import budget_service
            import insights_service
            for book in (s_book, t_book):
                await insights_service.weekly_insight_for_book(book, today, utc)
                await budget_service.budget_rollovers_for_book(book, today, utc)
        _backend_async(personal_jobs)

        def weekly(book):
            return db.sql("SELECT id FROM insights WHERE book_id = %s AND insight_type = 'weekly'", book)
        check(len(_children(s_parent)) == 1, "effects: the suspended person's budget still rolls over (data job)")
        check(len(_children(t_parent)) == 1, "effects: the twin's budget rolls over too")
        check(not weekly(s_book), "effects: no weekly insight is made for a suspended person's personal book")
        check(len(weekly(t_book)) >= 1, "effects: the twin's weekly insight is made (the AI ran for them)")
        check(not _ai_rows(user_id=sus["id"]), "effects: no AI usage is recorded for the suspended person",
              str(_ai_rows(user_id=sus["id"])))
        check(len(_ai_rows(user_id=twin["id"])) >= 1, "effects: the twin's AI work is recorded (the control)")
        check(not _notes(sus["id"], "budget_auto_created") and not _notes(sus["id"], "weekly_insights_generated"),
              "effects: the suspended person gets no budget or insight notice")
        check(len(_notes(twin["id"], "budget_auto_created")) == 1, "effects: the twin gets the 'budget created' notice")

        # ---- a family book owned by a suspended person: the work goes on, only the active member is told
        owner, member = _person(c, made_users, "fowner"), _person(c, made_users, "fmember")
        _plus(owner["id"])
        r = c.post("/api/family", headers=owner["h"], json={"name": f"ua fam {uuid.uuid4().hex[:6]}"})
        fid = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
        c.post("/api/family/invites", headers=owner["h"], json={"email": member["email"]})
        inv = next((i for i in c.get("/api/family/invites/mine", headers=member["h"]).json().get("invites", [])), None)
        r = c.post(f"/api/family/invites/{inv['id']}/accept", headers=member["h"]) if inv else r
        f_book = (db.sql("SELECT id FROM books WHERE family_id = %s", fid) or [{}])[0].get("id") if fid else None
        check(f_book is not None and r.status_code == 200, "effects: an owner and a member share a family",
              f"{r.status_code} {r.text[:200]}")
        if f_book:
            f_parent = _roll_budget(f_book, "fam", ai=True)
            now_id = f"ua-now-{uuid.uuid4().hex[:6]}"
            ts = datetime.now(UTC)
            db.budgets.insert_one({
                "_id": now_id, "book_id": f_book, "name": "Starts today", "period": "custom", "currency": "usd",
                "start_date": today, "end_date": today + timedelta(days=6),
                "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 50,
                                      "spent_amount": 0, "percentage_used": 0, "is_exceeded": False}],
                "total_budget": 50, "total_spent": 0, "remaining_budget": 50, "percentage_used": 0,
                "status": "active", "is_active": True, "auto_create_enabled": False, "auto_create_with_ai": False,
                "started_notified": False, "created_at": ts, "updated_at": ts})
            db.sql("DELETE FROM insights WHERE book_id = %s", f_book)
            _suspend_in_db(owner["id"], admin_id)

            async def family_jobs():
                import budget_service
                import insights_service
                import notification_service as ns
                await budget_service.budget_rollovers_for_book(f_book, today, utc)
                await ns.budget_now_active_for_book(f_book, today, utc)
                await insights_service.weekly_insight_for_book(f_book, today, utc)
            _backend_async(family_jobs)
            check(len(_children(f_parent)) == 1, "effects: a family book owned by a suspended person still rolls over")
            check(len(_notes(member["id"], "budget_now_active")) == 1,
                  "effects: the active member gets 'budget now active'", str(_notes(member["id"], "budget_now_active")))
            check(len(_notes(member["id"], "budget_auto_created")) == 1,
                  "effects: the active member gets 'budget created' for the rollover")
            check(not _notes(owner["id"], "budget_now_active") and not _notes(owner["id"], "budget_auto_created"),
                  "effects: the suspended owner gets neither notice")
            check(len(weekly(f_book)) >= 1, "effects: the family's weekly insight is still made (never skipped)")
            check(len(_notes(member["id"], "weekly_insights_generated")) == 1
                  and not _notes(owner["id"], "weekly_insights_generated"),
                  "effects: the family insight notice reaches the member only")
    finally:
        try:
            db.sql("DELETE FROM notifications WHERE title = %s", title)
            db.sql("DELETE FROM families WHERE id IN (SELECT family_id FROM family_members WHERE user_id = ANY(%s))",
                   made_users)
        finally:
            _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- grant
def _request(uid, plan, billing=None):
    rid = str(uuid.uuid4())
    db.sql("INSERT INTO upgrade_requests (id, user_id, plan, billing, status, created_at) "
           "VALUES (%s, %s, %s, %s, 'pending', now())", rid, uid, plan, billing)
    return rid


def _set_plan(uid, plan, days=None, trial=False):
    set_plan_sql(uid, plan, in_days(days) if days is not None else None, trial=trial)


def _parse(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def _row_of(c, h, rid):
    for st in ("pending", "done"):
        for r in c.get(f"/api/admin/upgrade-requests?status={st}&limit=200", headers=h).json():
            if r["id"] == rid:
                return r
    return None


def _end_of(uid):
    row = plan_fields(uid)
    end = row["subscription_expires_at"]
    return row["subscription_type"], (end.astimezone(UTC) if end else None)


def section_grant():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    close = timedelta(minutes=1)
    try:
        ah, admin_id = _admin(c, "admin")
        mh, mod_id = _admin(c, "moderator")
        made_admins += [admin_id, mod_id]
        now = datetime.now(UTC)

        # free person, Plus month request
        p = _person(c, made_users, "gfree")
        rid = _request(p["id"], "plus", "month")
        row = _row_of(c, ah, rid)
        want = now + timedelta(days=30)
        check(row is not None and row.get("grant_until") and abs(_parse(row.get("grant_until") or "1970-01-01T00:00:00+00:00") - want) < close,
              "grant: a free person's Plus month request offers now + 30 days", str(row))
        r = c.post(f"/api/admin/upgrade-requests/{rid}/grant", headers=mh, json={})
        check(r.status_code == 403, "grant: a moderator gets 403", r.status_code)
        r = c.post(f"/api/admin/upgrade-requests/{uuid.uuid4()}/grant", headers=ah, json={})
        check(r.status_code == 404, "grant: a missing request is 404", r.status_code)
        r = c.post(f"/api/admin/upgrade-requests/{rid}/grant", headers=ah, json={})
        plan, end = _end_of(p["id"])
        check(r.status_code == 200 and r.json().get("status") == "done" and "grant_until" not in r.json(),
              "grant: 200 with the request row, status done", f"{r.status_code} {r.text[:200]}")
        check(plan == "plus" and end is not None and abs(end - want) < close,
              "grant: the person is on plus until now + 30 days", f"{plan} {end}")
        check(len(_notes(p["id"], "plan_activated")) == 1, "grant: a plan_activated notice is stored")
        logs = _logs(p["id"], "upgrade_request_granted")
        check(len(logs) == 1 and logs[0]["details"] == f"plus until {end.date().isoformat()}",
              "grant: the log line says 'plus until <date>'", str(logs))
        r = c.post(f"/api/admin/upgrade-requests/{rid}/grant", headers=ah, json={})
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "request_already_handled",
              "grant: the same request again is 409 request_already_handled", f"{r.status_code} {r.text[:200]}")
        plan2, end2 = _end_of(p["id"])
        check(end2 == end, "grant: the end date moved once, not twice", f"{end} {end2}")

        # past end date
        q = _person(c, made_users, "gpast")
        rid2 = _request(q["id"], "plus", "month")
        r = c.post(f"/api/admin/upgrade-requests/{rid2}/grant", headers=ah,
                   json={"expires_at": (now - timedelta(days=1)).isoformat()})
        check(r.status_code == 422, "grant: an end date in the past is 422", r.status_code)
        check(_end_of(q["id"])[0] == "free" and _row_of(c, ah, rid2)["status"] == "pending",
              "grant: the 422 changed nothing")
        custom = now + timedelta(days=90)
        r = c.post(f"/api/admin/upgrade-requests/{rid2}/grant", headers=ah, json={"expires_at": custom.isoformat()})
        plan, end = _end_of(q["id"])
        check(r.status_code == 200 and plan == "plus" and abs(end - custom) < close,
              "grant: a custom end date is used", f"{r.status_code} {plan} {end}")

        # Plus person (10 days left) renewing for a year: from their end
        s = _person(c, made_users, "gplus")
        _set_plan(s["id"], "plus", 10)
        _, old_end = _end_of(s["id"])
        rid3 = _request(s["id"], "plus", "year")
        row = _row_of(c, ah, rid3)
        want = old_end + timedelta(days=365)
        check(row and abs(_parse(row.get("grant_until") or "1970-01-01T00:00:00+00:00") - want) < close,
              "grant: a Plus person's year renewal offers their end + 365 days", str(row))
        r = c.post(f"/api/admin/upgrade-requests/{rid3}/grant", headers=ah, json={})
        plan, end = _end_of(s["id"])
        check(r.status_code == 200 and abs(end - want) < close, "grant: the renewal is added to their end",
              f"{r.status_code} {end}")

        # Plus person asking Pro: from now
        t = _person(c, made_users, "gpro")
        _set_plan(t["id"], "plus", 10)
        rid4 = _request(t["id"], "pro", "month")
        want = now + timedelta(days=30)
        row = _row_of(c, ah, rid4)
        check(row and abs(_parse(row.get("grant_until") or "1970-01-01T00:00:00+00:00") - want) < close,
              "grant: a Plus person asking Pro is counted from now", str(row))
        c.post(f"/api/admin/upgrade-requests/{rid4}/grant", headers=ah, json={})
        plan, end = _end_of(t["id"])
        check(plan == "pro" and abs(end - want) < close, "grant: they are on pro from now", f"{plan} {end}")

        # trial person: from now
        u = _person(c, made_users, "gtrial")
        _set_plan(u["id"], "plus", 5, trial=True)
        rid5 = _request(u["id"], "plus", None)
        want = now + timedelta(days=30)
        row = _row_of(c, ah, rid5)
        check(row and abs(_parse(row.get("grant_until") or "1970-01-01T00:00:00+00:00") - want) < close,
              "grant: a trial person is counted from now (billing none = 30 days)", str(row))
        c.post(f"/api/admin/upgrade-requests/{rid5}/grant", headers=ah, json={})
        plan, end = _end_of(u["id"])
        trial = plan_fields(u["id"])["trial_ends_at"]
        check(plan == "plus" and abs(end - want) < close and trial is None,
              "grant: the trial ends and the plan runs from now", f"{plan} {end} {trial}")

        # never a downgrade, never a shortening
        v = _person(c, made_users, "gdown")
        _set_plan(v["id"], "pro", 10)
        before = _end_of(v["id"])
        rid6 = _request(v["id"], "plus", "month")
        r = c.post(f"/api/admin/upgrade-requests/{rid6}/grant", headers=ah, json={})
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "grant_would_downgrade"
              and d.get("message") == "This person already has a higher plan. Change it on the Users tab if you mean to.",
              "grant: a Pro holder with a Plus request is 409 grant_would_downgrade", f"{r.status_code} {r.text[:200]}")
        check(_end_of(v["id"]) == before and _row_of(c, ah, rid6)["status"] == "pending"
              and not _logs(v["id"], "upgrade_request_granted"),
              "grant: the downgrade refusal leaves the plan and the pending request alone")
        w = _person(c, made_users, "glife")
        _set_plan(w["id"], "plus")
        rid7 = _request(w["id"], "plus", "month")
        r = c.post(f"/api/admin/upgrade-requests/{rid7}/grant", headers=ah, json={})
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("code") == "grant_no_end_date"
              and d.get("message") == "This person's plan has no end date. Change it on the Users tab if you mean to.",
              "grant: a plan with no end date is 409 grant_no_end_date", f"{r.status_code} {r.text[:200]}")
        check(_end_of(w["id"]) == ("plus", None) and _row_of(c, ah, rid7)["status"] == "pending",
              "grant: the no-end-date refusal leaves the plan and the pending request alone")

        # a plan change that fails after the request was closed puts the request back to pending (in-process)
        x = _person(c, made_users, "gfail")
        rid8 = _request(x["id"], "plus", "month")

        async def failing_grant():
            import plans_admin_routes as par

            async def boom(*a, **k):
                raise RuntimeError("plan change failed")
            real = par.apply_plan
            par.apply_plan = boom
            try:
                await par.grant_upgrade_request(request_id=rid8, body=None,
                                                current_admin={"_id": admin_id, "email": "ua-x@example.com"})
            except RuntimeError as exc:
                return str(exc)
            finally:
                par.apply_plan = real
            return None
        err = _backend_async(failing_grant)
        check(err == "plan change failed" and _row_of(c, ah, rid8)["status"] == "pending"
              and _end_of(x["id"])[0] == "free",
              "grant: a failed plan change re-raises and the request is pending again", str((err, _row_of(c, ah, rid8))))
        r = c.post(f"/api/admin/upgrade-requests/{rid8}/grant", headers=ah, json={})
        check(r.status_code == 200 and _end_of(x["id"])[0] == "plus", "grant: and it can be granted afterwards",
              f"{r.status_code} {r.text[:200]}")

        # a handled request has no grant_until
        row = _row_of(c, ah, rid5)
        check(row and row["status"] == "done" and "grant_until" not in row,
              "grant: a done request has no grant_until", str(row))
    finally:
        _cleanup(made_users, made_admins)


# --------------------------------------------------------------------------------------------------------------- list
def _fill(uid, *, txs=(), chat=None, costs=(), devices=0, goals=0):
    """Known activity for a person: entries (hours ago, in the personal book), a chat session (hours ago), AI cost rows
    (cost, days ago), devices, goals."""
    book = _book_of(uid)
    for i, hours in enumerate(txs):
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, date, created_at, account_id) "
               "VALUES (%s, %s, 'outflow', (SELECT id FROM categories WHERE key = 'outflow:food_daily_living/groceries'), 5, now(), now() - %s * interval '1 hour', %s)",
               f"ua-tx-{uuid.uuid4().hex[:10]}", book, hours, db.account_id(book, "usd"))
    if chat is not None:
        db.sql("INSERT INTO chat_sessions (id, user_id, book_id, updated_at) "
               "VALUES (%s, %s, %s, now() - %s * interval '1 hour')", f"ua-cs-{uuid.uuid4().hex[:10]}", uid, book, chat)
    for cost, days_ago in costs:
        # days_ago None: the last day of the previous UTC month (never this month's)
        when = ("date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' - interval '1 hour'"
                if days_ago is None else "now()")
        db.sql("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
               f"VALUES (%s, %s, 'chat', 'gemini', 'm', %s, {when})", f"ua-ai-{uuid.uuid4().hex[:10]}", uid, cost)
    for _ in range(devices):
        _add_device(uid, f"ua-tok-{uuid.uuid4().hex}")
    for _ in range(goals):
        db.sql("INSERT INTO goals (id, book_id, name, goal_type, target_amount) VALUES (%s, %s, 'g', 'savings', 10)",
               f"ua-gl-{uuid.uuid4().hex[:10]}", book)


def section_list():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    tag = uuid.uuid4().hex[:6]
    try:
        ah, admin_id = _admin(c, "admin")
        made_admins.append(admin_id)
        a = _person(c, made_users, f"lst{tag}-a")
        b = _person(c, made_users, f"lst{tag}-b")
        s = _person(c, made_users, f"lst{tag}-c")
        # created: a oldest, then b, then s (newest). last active: b (chat 1h), a (entry 2h), s never.
        # AI cost this month: a 3.0 (2.5 + 0.5; a 9.0 row from last month does not count), b 2.0, s 0.
        for uid, days in ((a["id"], 3), (b["id"], 2), (s["id"], 1)):
            db.sql("UPDATE users SET created_at = now() - %s * interval '1 day' WHERE id = %s", days, uid)
        db.sql("UPDATE users SET language = 'my' WHERE id = %s", b["id"])
        _fill(a["id"], txs=(2, 30), costs=((2.5, 0), (0.5, 0), (9.0, None)), devices=2)
        _fill(b["id"], txs=(240,), chat=1, costs=((2.0, 0),), goals=1)
        _suspend_in_db(s["id"], admin_id)
        search = f"lst{tag}"

        def listing(**params):
            r = c.get("/api/admin/users", headers=ah, params={"search": search, **params})
            return r, ([u["email"] for u in r.json()] if r.status_code == 200 else None)
        order = {"newest": [s, b, a], "oldest": [a, b, s], "last_active": [b, a, s], "ai_cost": [a, b, s]}
        for sort, people in order.items():
            r, emails = listing(sort=sort)
            check(emails == [p["email"] for p in people], f"list: sort={sort} orders them as expected",
                  f"{r.status_code} {emails}")
        r, emails = listing()
        check(emails == [p["email"] for p in order["newest"]], "list: no sort means newest first", str(emails))
        r, emails = listing(sort="last_active", skip=1, limit=1)
        check(emails == [a["email"]], "list: a page of a sorted list is the right slice", str(emails))
        for bad in ({"sort": "bad"}, {"status": "bad"}):
            check(listing(**bad)[0].status_code == 422, f"list: {bad} is a 422")
        r, emails = listing(status="suspended")
        check(emails == [s["email"]], "list: status=suspended returns only the suspended one", str(emails))
        r, emails = listing(status="active")
        check(emails == [b["email"], a["email"]], "list: status=active leaves the suspended one out", str(emails))
        r, emails = listing(status="suspended", sort="ai_cost")
        check(emails == [s["email"]], "list: status and sort go together", str(emails))

        rows = {u["email"]: u for u in listing(sort="newest")[0].json()}
        costs = [rows[p["email"]].get("ai_cost_month") for p in (a, b, s)]
        check(costs == [3.0, 2.0, 0.0] and all(isinstance(x, float) for x in costs),
              "list: the AI cost counts this UTC month only, 0.0 when none", str(costs))
        check(rows[a["email"]]["last_active"] is not None and rows[s["email"]]["last_active"] is None,
              "list: last_active is null for a person with no entry or chat")
        check([rows[p["email"]].get("language") for p in (a, b, s)] == ["en", "my", "en"],
              "list: each row has the language")
        check([rows[p["email"]]["suspended"] for p in (a, b, s)] == [False, False, True], "list: each row says suspended")
        for p in (a, b, s):
            d = c.get(f"/api/admin/users/{p['id']}", headers=ah).json()
            row = rows[p["email"]]
            same = all(row.get(k) == d[k] for k in ("total_transactions", "total_goals", "last_active", "device_count",
                                                 "language", "effective_plan", "default_currency"))
            check(same and row["suspended"] == (d["suspension"] is not None),
                  f"list: {p['email'][:12]} matches the detail route",
                  f"{ {k: (row.get(k), d[k]) for k in ('total_transactions', 'total_goals', 'last_active', 'device_count')} }")
        check((rows[a["email"]]["total_transactions"], rows[a["email"]]["device_count"]) == (2, 2)
              and (rows[b["email"]]["total_goals"], rows[b["email"]]["total_transactions"]) == (1, 1),
              "list: the counts are the known ones")

        # a page of 2 and a page of 6 run the same number of statements
        more = [_person(c, made_users, f"lst{tag}-x{i}") for i in range(3)]
        for p in more:
            _fill(p["id"], txs=(5,), chat=2, costs=((0.1, 0),), devices=1, goals=1)

        async def count_statements():
            from sqlalchemy import event
            import admin_routes
            from sql import db as sqldb
            seen = []
            engine = sqldb.get_engine().sync_engine

            def count(conn, cursor, statement, params, context, executemany):
                seen.append(statement)
            event.listen(engine, "before_cursor_execute", count)
            try:
                out = {}
                for limit in (2, 6):
                    seen.clear()
                    got = await admin_routes.get_all_users(current_admin={}, skip=0, limit=limit, sort="newest",
                                                           f=admin_routes.users_filters(search=search, subscription_type=None,
                                                                                        status_filter=None, tag=None,
                                                                                        group=None))
                    out[limit] = (len(seen), len(got))
                return out
            finally:
                event.remove(engine, "before_cursor_execute", count)
        try:
            counts = _backend_async(count_statements)
        except Exception as e:  # noqa: BLE001
            counts = f"{type(e).__name__}: {e}"
        check(isinstance(counts, dict) and counts[2][1] == 2 and counts[6][1] == 6
              and counts[2][0] == counts[6][0] and counts[6][0] <= 3,
              "list: a page of 2 and a page of 6 run the same few statements", str(counts))
    finally:
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- logs
def _alogs(**where):
    cond, args = [], []
    for k, v in where.items():
        cond.append(f"{k} = %s")
        args.append(v)
    return db.sql("SELECT * FROM admin_action_logs WHERE " + " AND ".join(cond) + " ORDER BY timestamp, id", *args)


def section_logs():
    import httpx
    from urllib.parse import quote
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    fb_ids = []
    try:
        sh, sid = _admin(c, "super_admin")
        ah, aid = _admin(c, "admin")
        mh, mid = _admin(c, "moderator")
        made_admins += [sid, aid, mid]
        s_email = db.sql("SELECT email FROM admins WHERE id = %s", sid)[0]["email"]
        a_email = db.sql("SELECT email FROM admins WHERE id = %s", aid)[0]["email"]

        # sign-in
        rows = _alogs(admin_email=s_email, action="admin_login")
        check(len(rows) == 1 and rows[0]["admin_id"] == sid, "logs: a good admin sign-in is logged", str(rows))
        r = c.post("/api/admin/login", json={"email": a_email, "password": "totally-wrong-pw"})
        rows = _alogs(admin_email=a_email, action="admin_login_failed")
        check(r.status_code == 401 and len(rows) == 1 and rows[0]["admin_id"] == aid
              and "totally-wrong-pw" not in (rows[0]["details"] or ""),
              "logs: a wrong password is logged without the password", str(rows))
        r = c.post("/api/admin/login", json={"email": a_email.upper(), "password": "ua-admin-pass-1"})
        check(r.status_code == 200 and len(_alogs(admin_email=a_email, action="admin_login")) == 2,
              "logs: a sign-in is logged under the lower-cased address", str(r.status_code))

        ghost = f"{PREFIX}ghost-{uuid.uuid4().hex[:8]}@example.com"
        r = c.post("/api/admin/login", json={"email": ghost.upper(), "password": "nope-nope-1"})
        rows = _alogs(admin_email=ghost, action="admin_login_failed")
        check(r.status_code == 401 and len(rows) == 1 and rows[0]["admin_id"] is None
              and "nope-nope-1" not in (rows[0]["details"] or ""),
              "logs: an unknown address is logged with no admin id", f"{r.status_code} {rows}")

        # lockout: the 5th failure starts it (one row), the 6th is refused and adds nothing
        import admin_routes
        n = admin_routes.ADMIN_MAX_FAILED_LOGINS
        lock_email = f"{PREFIX}lock-{uuid.uuid4().hex[:8]}@example.com"
        codes = [c.post("/api/admin/login", json={"email": lock_email, "password": "bad-pass-1"}).status_code
                 for _ in range(n)]
        failed = len(_alogs(admin_email=lock_email, action="admin_login_failed"))
        locked = len(_alogs(admin_email=lock_email, action="admin_locked_out"))
        r6 = c.post("/api/admin/login", json={"email": lock_email, "password": "bad-pass-1"})
        total = db.sql("SELECT count(*) AS n FROM admin_action_logs WHERE admin_email = %s", lock_email)[0]["n"]
        # (Small-leftovers MU-1: only the first failure of an (email, IP) pair per window gets a row, so the n failures
        # write one failed row + the lockout row; before, this asserted failed == n and total == n + 1.)
        check(codes == [401] * n and failed == 1 and locked == 1 and r6.status_code == 429 and total == 2,
              "logs: the lockout is logged once, failures of one pair are capped, a refused attempt adds no row",
              f"{codes} failed {failed} locked {locked} 6th {r6.status_code} total {total}")
        lrow = _alogs(admin_email=lock_email, action="admin_locked_out")[0]
        check(f"{n - 1} more" in (lrow["details"] or "") and "bad-pass-1" not in (lrow["details"] or ""),
              "logs: the lockout row counts the failures that were not written", str(lrow["details"]))
        # the policy itself, per (email, IP): a different IP of the same address still logs; lockout at the same attempt
        k1, k2 = (f"{PREFIX}cap-{uuid.uuid4().hex[:8]}@example.com", "10.1.1.1"), None
        k2 = (k1[0], "10.1.1.2")
        outs = [admin_routes._admin_record_failure(k1) for _ in range(n)]
        other = admin_routes._admin_record_failure(k2)
        check([o.log_row for o in outs] == [True] + [False] * (n - 1) and [o.locked_now for o in outs] == [False] * (n - 1) + [True]
              and outs[-1].lock_unlogged == n - 1,
              "logs: one pair writes one failed row per window and still locks at the same attempt",
              str(outs))
        check(other.log_row and not other.locked_now and admin_routes._admin_is_locked(k1) and not admin_routes._admin_is_locked(k2),
              "logs: a different IP of the same address still logs and is not locked", str(other))
        admin_routes._admin_clear_failures(k1)
        admin_routes._admin_clear_failures(k2)

        # Fix round 1 (I-1): failures no row reported are carried, not lost. A fake clock rolls the window.
        import time as _time
        real, clock = _time.monotonic, [1000.0]
        _time.monotonic = lambda: clock[0]
        try:
            k3 = (f"{PREFIX}roll-{uuid.uuid4().hex[:8]}@example.com", "10.2.2.2")
            seen = []
            for at in (0, 300, 600, 901):  # below the lockout threshold; the 4th is in a new window
                clock[0] = 1000.0 + at
                seen.append(admin_routes._admin_record_failure(k3))
            check([o.log_row for o in seen] == [True, False, False, True] and seen[3].carried == 2
                  and not any(o.locked_now for o in seen),
                  "logs: a window that rolls over without a lockout hands its unwritten failures to the next failed row",
                  str(seen))
            clock[0] = 1000.0 + 905  # the carried count was reported once: the next failures do not repeat it
            nxt = admin_routes._admin_record_failure(k3)
            clock[0] = 1000.0 + 1900  # next window again: only the one suppressed at 905 is carried
            later = admin_routes._admin_record_failure(k3)
            check(not nxt.log_row and later.log_row and later.carried == 1,
                  "logs: a count is reported once, then starts again from zero", f"{nxt} {later}")
            # a lockout that follows reports exactly the failures not yet reported (no earlier ones counted twice)
            k4 = (f"{PREFIX}roll2-{uuid.uuid4().hex[:8]}@example.com", "10.3.3.3")
            outs4 = []
            for at in (0, 100, 200, 300, 901, 950):
                clock[0] = 1000.0 + at
                outs4.append(admin_routes._admin_record_failure(k4))
            lock = [o for o in outs4 if o.locked_now]
            check(len(lock) == 1 and outs4[4].carried == 3 and lock[0].lock_unlogged == 1,
                  "logs: a lockout row counts only the failures nobody reported yet", str(outs4))
            # a good sign-in reports the pending count
            k5 = (f"{PREFIX}roll3-{uuid.uuid4().hex[:8]}@example.com", "10.4.4.4")
            for at in (0, 10, 20):
                clock[0] = 1000.0 + at
                admin_routes._admin_record_failure(k5)
            check(admin_routes._admin_clear_failures(k5) == 2 and admin_routes._admin_clear_failures(k5) == 0,
                  "logs: a good sign-in takes the pending count once")
            for k in (k3, k4):
                admin_routes._admin_clear_failures(k)
        finally:
            _time.monotonic = real
        # and over HTTP: wrong, wrong, wrong, then right -> the sign-in row carries the 2 unwritten failures
        m_email = db.sql("SELECT email FROM admins WHERE id = %s", mid)[0]["email"]
        for _ in range(3):
            c.post("/api/admin/login", json={"email": m_email, "password": "bad-pass-2"})
        r = c.post("/api/admin/login", json={"email": m_email, "password": "ua-admin-pass-1"})
        rows = _alogs(admin_email=m_email, action="admin_login")
        check(r.status_code == 200 and len(_alogs(admin_email=m_email, action="admin_login_failed")) == 1
              and "2 failed sign-ins before this one" in (rows[-1]["details"] or ""),
              "logs: a good sign-in after unwritten failures says how many", str(rows[-1]["details"]))

        # feedback
        p = _person(c, made_users, "fb")
        fid = str(uuid.uuid4())
        fb_ids.append(fid)
        db.sql("INSERT INTO feedback (id, user_id, category, message, status) "
               "VALUES (%s, %s, 'general', 'hello there', 'pending')", fid, p["id"])
        r = c.put(f"/api/admin/feedback/{fid}/status?status_update=resolved", headers=ah)
        rows = _alogs(action="feedback_status_changed", target_user_id=p["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["details"] == "pending -> resolved"
              and rows[0]["admin_email"] == a_email and rows[0]["target_user_email"] == p["email"],
              "logs: a feedback status change is logged with old -> new", str(rows))
        r = c.put(f"/api/admin/feedback/{fid}/status?status_update=resolved", headers=ah)
        check(r.status_code == 200 and len(_alogs(action="feedback_status_changed", target_user_id=p["id"])) == 1,
              "logs: the same status again logs nothing")
        r = c.delete(f"/api/admin/feedback/{fid}", headers=sh)
        rows = _alogs(action="feedback_deleted", target_user_id=p["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["target_user_email"] == p["email"],
              "logs: a feedback delete is logged", str(rows))
        r = c.delete(f"/api/admin/feedback/{fid}", headers=sh)
        check(r.status_code == 404 and len(_alogs(action="feedback_deleted", target_user_id=p["id"])) == 1,
              "logs: deleting a missing feedback logs nothing")

        # filters
        def get(q, h=sh):
            return c.get("/api/admin/logs?" + q, headers=h)

        r = get("limit=100&action=feedback_deleted&user_email=" + quote(p["email"][:12]))
        check(r.status_code == 200 and [x["action"] for x in r.json()] == ["feedback_deleted"],
              "logs: filter by action and a user-email part", r.text[:200])
        r = get("limit=100&admin_email=" + quote(s_email.upper()))
        acts = {x["action"] for x in r.json()} if r.status_code == 200 else None
        check(r.status_code == 200 and acts == {"admin_login", "feedback_deleted"}
              and all(x["admin_email"] == s_email for x in r.json()),
              "logs: filter by admin email, other case", str(acts))
        r = get("limit=100&user_email=" + quote(p["email"].upper()))
        check(r.status_code == 200 and {x["action"] for x in r.json()} == {"feedback_status_changed", "feedback_deleted"},
              "logs: user email is a case-insensitive substring", r.text[:200])
        for odd in ("%", "_", "\\", "'", '"', "%25", "nosuch-" + uuid.uuid4().hex):
            r = get("limit=100&user_email=" + quote(odd))
            hits = ([x for x in r.json() if odd not in (x["target_user_email"] or "").lower()]
                    if r.status_code == 200 else None)
            check(r.status_code == 200 and hits == [], f"logs: user_email {odd!r} matches only a literal text",
                  f"{r.status_code} {str(hits)[:150]}")
        r = get("action=no_such_action")
        check(r.status_code == 200 and r.json() == [], "logs: an unknown action returns nothing")
        for q in ("user_email=" + "a" * 300, "admin_email=" + "a" * 300, "action=" + "a" * 300):
            check(get(q).status_code == 422, "logs: a 300-character filter is a 422 " + q.split("=")[0])

        # paging: the second newest
        everything = get("limit=100&admin_email=" + quote(a_email)).json()
        page = get("skip=1&limit=1&admin_email=" + quote(a_email)).json()
        check(len(everything) >= 2 and len(page) == 1 and page[0]["id"] == everything[1]["id"],
              "logs: skip=1&limit=1 returns the second newest", str(page)[:150])
        ts = [x["timestamp"] for x in everything]
        check(ts == sorted(ts, reverse=True), "logs: newest first")

        # filter choices
        r = c.get("/api/admin/logs/filters", headers=sh)
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and {"admin_login", "admin_login_failed", "admin_locked_out",
                                        "feedback_status_changed", "feedback_deleted"} <= set(j.get("actions", []))
              and s_email in j.get("admin_emails", [])
              and len(set(j["actions"])) == len(j["actions"]) and len(set(j["admin_emails"])) == len(j["admin_emails"]),
              "logs: /logs/filters lists distinct actions and admin emails", r.text[:200])
        check(ghost not in j.get("admin_emails", []) and lock_email not in j.get("admin_emails", []),
              "logs: failed sign-in addresses of no admin stay out of the admin dropdown", r.text[:300])
        listed = get("limit=100&admin_email=" + quote(ghost)).json()
        check(len(listed) == 1 and listed[0]["action"] == "admin_login_failed",
              "logs: the unknown-address failure row is still listed by /logs", str(listed)[:200])

        # roles
        for who, h in (("moderator", mh), ("admin", ah)):
            codes = [c.get(u, headers=h).status_code for u in ("/api/admin/logs", "/api/admin/logs/filters")]
            check(codes == [403, 403], f"logs: a {who} is refused the log pages", str(codes))
    finally:
        if fb_ids:
            db.sql("DELETE FROM feedback WHERE id = ANY(%s)", fb_ids)
        _cleanup(made_users, made_admins)
        db.sql("DELETE FROM admin_action_logs WHERE admin_email LIKE %s", PREFIX + "%")


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0, "clean: no throwaway users or admins are left", f"users {n}, admins {m}")


SECTIONS = {"guard": section_guard, "actions": section_actions, "recovery": section_recovery,
            "effects": section_effects, "grant": section_grant, "list": section_list, "logs": section_logs, "clean": section_clean}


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
