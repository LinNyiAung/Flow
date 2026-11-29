"""Admin accounts e2e (docs/superpowers/specs/2026-11-29-admin-accounts-design.md).

Sections (named on the command line, all by default):
  reset -- an admin resets a forgotten password with an e-mailed code (public request and reset routes, the super
    admin's "send reset code", the limits, the lock, and an admin sharing an address with a user).
  clean -- no throwaway users or admins are left; keep this section last.

Most checks run over HTTP against the stub. The limiter clock, the lock fields and the single-use race need the
backend's own objects, so those run in-process (marked "in-process" in their names).
"""
import asyncio
import json
import os
import re
import sys
import uuid
from datetime import UTC, datetime, timedelta

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")
PREFIX = "aa-"
PW = "secret123"
ADMIN_PW = "aa-admin-pass-1"
SUBJECT = "Your admin panel reset code"
GENERIC = "If that email belongs to an admin, a code is on its way."
BAD_CODE = "The code is wrong or has expired."
SECRETS = set()  # every code and password the test handled; none may appear in an answer or a log
SEEN = []  # every answer text of the reset routes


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


def _admin(c, role, email=None):
    """A throwaway admin: (auth header, id, email)."""
    import admin_utils
    email = email or f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"aa {role}", "email": email,
                          "password": admin_utils.get_password_hash(ADMIN_PW), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    r = c.post("/api/admin/login", json={"email": email, "password": ADMIN_PW})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}, aid, email


def _person(c, made, label, email=None):
    """A verified person with a password; its id is added to `made`."""
    email = email or f"{PREFIX}{label}-{uuid.uuid4().hex[:8]}@example.com"
    c.post("/api/auth/register", json={"name": label, "email": email, "password": PW})
    uid = db.users.find_one({"email": email})["_id"]
    made.append(uid)
    db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
    return {"id": uid, "email": email}


def _cleanup(made_users, made_admins):
    if made_users:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
    db.sql("DELETE FROM admin_action_logs WHERE admin_email LIKE %s", PREFIX + "%")


def _smtp_to(email, subject=None):
    """The recorded SMTP messages sent to `email` (one string each), only those with `subject` when given."""
    out = []
    if os.path.exists(OUTBOX):
        for line in open(OUTBOX, encoding="utf-8"):
            rec = json.loads(line)
            body = " ".join(rec.get("args", []))
            if rec.get("kind") == "smtp" and f"To: {email} " in body:
                text = body.replace("\\n", "\n")
                if subject is None or f"Subject: {subject}" in text:
                    out.append(text)
    return out


def _wait_mails(email, n, subject=None, seconds=6):
    import time
    end = time.time() + seconds
    while time.time() < end and len(_smtp_to(email, subject)) < n:
        time.sleep(0.2)
    return len(_smtp_to(email, subject))


def _admin_code(email):
    """The newest admin reset code mailed to `email` (None when there is none)."""
    code = None
    for text in _smtp_to(email, SUBJECT):
        m = re.search(r"\n[ \t]+(\d{6})[ \t]*(?:\n|$)", text)
        if m:
            code = m.group(1)
    if code:
        SECRETS.add(code)
    return code


def _detail(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return None
    return d if isinstance(d, dict) else {"raw": d}


def _row(aid):
    return db.sql("SELECT * FROM admins WHERE id = %s", aid)[0]


def _logs(action, admin_email):
    return db.sql("SELECT admin_email, details FROM admin_action_logs WHERE action = %s AND lower(admin_email) = %s",
                  action, admin_email.lower())


def _request(c, email):
    r = c.post("/api/admin/forgot-password/request", json={"email": email})
    SEEN.append(r.text)
    return r


def _reset(c, email, code, pw="newpass123", confirm=None):
    SECRETS.add(pw)
    r = c.post("/api/admin/forgot-password/reset", json={
        "email": email, "code": code, "new_password": pw, "confirm_password": pw if confirm is None else confirm})
    SEEN.append(r.text)
    return r


def _requested_admin(c, made_admins):
    """A throwaway admin that has asked for a code: (id, email, code)."""
    _, aid, email = _admin(c, "admin")
    made_admins.append(aid)
    r = _request(c, email)
    assert r.status_code == 200, r.text
    _wait_mails(email, 1, SUBJECT)
    return aid, email, _admin_code(email)


# -------------------------------------------------------------------------------------------------------------- reset
def section_reset():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        # ---- the request: generic answer, one mail; unknown address and untidy typing
        old_h, aid, email = _admin(c, "admin")
        made_admins.append(aid)
        r = _request(c, email)
        check(r.status_code == 200 and r.json() == {"message": GENERIC}, "reset: request answers the generic message",
              f"{r.status_code} {r.text[:200]}")
        check(_wait_mails(email, 1, SUBJECT) == 1, "reset: one mail with the subject 'Your admin panel reset code' went to the admin")
        body = (_smtp_to(email, SUBJECT) or [""])[0]
        check("Admin panel password reset" in body and "expires in 10 minutes" in body,
              "reset: the mail has the fixed heading and intro", body[:200])
        code = _admin_code(email)
        check(code is not None and re.fullmatch(r"\d{6}", code) is not None, "reset: the mailed code is 6 digits")
        row = _row(aid)
        check(row["password_reset_otp"] and code not in row["password_reset_otp"]
              and row["password_reset_otp_expiry"] is not None
              and 540 <= (row["password_reset_otp_expiry"] - datetime.now(UTC)).total_seconds() <= 601,
              "reset: the code is stored hashed and expires in 10 minutes")

        ghost = f"{PREFIX}ghost-{uuid.uuid4().hex[:8]}@example.com"
        r = _request(c, ghost)
        check(r.status_code == 200 and r.json() == {"message": GENERIC}, "reset: an unknown address gets the same message",
              f"{r.status_code} {r.text[:200]}")
        import time
        time.sleep(1.5)
        check(len(_smtp_to(ghost)) == 0, "reset: an unknown address gets no mail")

        _, aid_b, email_b = _admin(c, "admin", f"{PREFIX}Boss-{uuid.uuid4().hex[:8]}@Example.com")
        made_admins.append(aid_b)
        r = _request(c, "  " + email_b.upper() + " ")
        check(r.status_code == 200 and r.json() == {"message": GENERIC}, "reset: a spaced upper-case address answers the message")
        check(_wait_mails(email_b, 1, SUBJECT) == 1 and _admin_code(email_b) is not None,
              "reset: a spaced upper-case address is treated as that admin (one mail)")

        # ---- the reset
        r = _reset(c, email, code)
        check(r.status_code == 200 and r.json() == {"message": "Password changed. Sign in with your new password."},
              "reset: the code and a new password reset it", f"{r.status_code} {r.text[:200]}")
        check(c.get("/api/admin/me", headers=old_h).status_code == 401, "reset: the old token is signed out (401)")
        r = c.post("/api/admin/login", json={"email": email, "password": "newpass123"})
        check(r.status_code == 200, "reset: sign-in with the new password works", f"{r.status_code} {r.text[:120]}")
        check(c.post("/api/admin/login", json={"email": email, "password": ADMIN_PW}).status_code == 401,
              "reset: the old password no longer works")
        logs = _logs("admin_password_reset", email)
        check(len(logs) == 1 and logs[0]["details"] == "via emailed code", "reset: logged once as admin_password_reset", str(logs))
        row = _row(aid)
        check(all(row[k] is None for k in ("password_reset_otp", "password_reset_otp_expiry", "password_reset_attempts",
                                           "password_reset_attempts_since", "password_reset_locked_until")),
              "reset: the reset fields are null afterwards", str({k: v for k, v in row.items() if k.startswith("password_reset")}))
        r = _reset(c, email, code, "another123")
        check(r.status_code == 400 and r.json() == {"detail": BAD_CODE}, "reset: the same code does not work twice",
              f"{r.status_code} {r.text[:200]}")

        # ---- a wrong code, five wrong codes lock
        aid_w, email_w, code_w = _requested_admin(c, made_admins)
        wrong = "000000" if code_w != "000000" else "111111"
        r = _reset(c, email_w, wrong)
        check(r.status_code == 400 and r.json() == {"detail": BAD_CODE}, "reset: a wrong code is 400 with the generic text",
              f"{r.status_code} {r.text[:200]}")
        for _ in range(4):
            _reset(c, email_w, wrong)
        r = _reset(c, email_w, code_w)
        check(r.status_code == 400 and r.json() == {"detail": BAD_CODE}, "reset: after 5 wrong codes the right one is 400 too",
              f"{r.status_code} {r.text[:200]}")
        until = _row(aid_w)["password_reset_locked_until"]
        ahead = (until - datetime.now(UTC)).total_seconds() if until else None
        check(ahead is not None and 29 * 60 <= ahead <= 30 * 60 + 5, "reset: the lock runs about 30 minutes ahead", str(ahead))
        check(c.post("/api/admin/login", json={"email": email_w, "password": ADMIN_PW}).status_code == 200,
              "reset: the failed codes did not change the password")

        # ---- an old code
        aid_x, email_x, code_x = _requested_admin(c, made_admins)
        db.sql("UPDATE admins SET password_reset_otp_expiry = now() - interval '1 minute' WHERE id = %s", aid_x)
        r = _reset(c, email_x, code_x)
        check(r.status_code == 400 and r.json() == {"detail": BAD_CODE}, "reset: a code past its 10 minutes is 400",
              f"{r.status_code} {r.text[:200]}")

        # ---- the password rules come first and do not use up the code
        aid_p, email_p, code_p = _requested_admin(c, made_admins)
        r = _reset(c, email_p, code_p, "short")
        check(r.status_code == 400 and r.json() == {"detail": "New password must be at least 8 characters"},
              "reset: a short password is 400 with the admin message", f"{r.status_code} {r.text[:200]}")
        r = _reset(c, email_p, code_p, "newpass123", confirm="newpass124")
        check(r.status_code == 400 and r.json() == {"detail": "New passwords do not match"},
              "reset: mismatched passwords are 400 with the admin message", f"{r.status_code} {r.text[:200]}")
        row = _row(aid_p)
        check(row["password_reset_otp"] is not None and not row["password_reset_attempts"],
              "reset: the password checks left the code and its attempt count alone")
        r = _reset(c, email_p, code_p)
        check(r.status_code == 200, "reset: the same code then works with good passwords", f"{r.status_code} {r.text[:200]}")

        # ---- an admin and a person sharing one address
        shared = f"{PREFIX}shared-{uuid.uuid4().hex[:8]}@example.com"
        _, aid_s, _ = _admin(c, "admin", shared)
        made_admins.append(aid_s)
        person = _person(c, made_users, "shared", shared)
        r = _request(c, shared)
        _wait_mails(shared, 1, SUBJECT)
        code_s = _admin_code(shared)
        admin_before = {k: v for k, v in _row(aid_s).items() if k.startswith("password_reset")}
        r = c.post("/api/auth/forgot-password/request-otp", json={"email": shared})
        time.sleep(1.5)
        admin_after = {k: v for k, v in _row(aid_s).items() if k.startswith("password_reset")}
        urow = db.sql("SELECT password, password_reset_otp FROM users WHERE id = %s", person["id"])[0]
        check(r.status_code == 200 and urow["password_reset_otp"] is not None,
              "reset: the person's own request sets the person's code", f"{r.status_code}")
        check(admin_before == admin_after and admin_after["password_reset_otp"] is not None,
              "reset: the person's request leaves the admin's reset fields unchanged")
        r = _reset(c, shared, code_s, "sharedpass1")
        check(r.status_code == 200, "reset: the admin's code resets the admin", f"{r.status_code} {r.text[:200]}")
        urow2 = db.sql("SELECT password, password_reset_otp, password_version FROM users WHERE id = %s", person["id"])[0]
        check(urow2["password"] == urow["password"] and urow2["password_reset_otp"] == urow["password_reset_otp"],
              "reset: the admin's reset leaves the person's password and code unchanged")
        check(c.post("/api/auth/login", json={"email": shared, "password": PW}).status_code == 200,
              "reset: the person still signs in with the old password")
        check(c.post("/api/admin/login", json={"email": shared, "password": "sharedpass1"}).status_code == 200,
              "reset: the admin signs in with the new password")

        # ---- the super admin sends a code
        sh, super_id, super_email = _admin(c, "super_admin")
        ah, admin_id, admin_email = _admin(c, "admin")
        mh, mod_id, _ = _admin(c, "moderator")
        _, target_id, target_email = _admin(c, "admin")
        made_admins += [super_id, admin_id, mod_id, target_id]
        url = f"/api/admin/admins/{target_id}/reset-code"
        check(c.post(url, headers=ah).status_code == 403, "reset: an admin gets 403 on reset-code")
        check(c.post(url, headers=mh).status_code == 403, "reset: a moderator gets 403 on reset-code")
        check(c.post(url).status_code in (401, 403), "reset: no token is refused on reset-code")
        check(c.post(f"/api/admin/admins/{uuid.uuid4()}/reset-code", headers=sh).status_code == 404,
              "reset: reset-code for an unknown id is 404")
        r = c.post(f"/api/admin/admins/{super_id}/reset-code", headers=sh)
        d = _detail(r) or {}
        check(r.status_code == 400 and d == {"code": "own_account", "message": "Change your own password in Settings."},
              "reset: reset-code for one's own id is 400 own_account", f"{r.status_code} {r.text[:200]}")
        r = c.post(url, headers=sh)
        check(r.status_code == 200 and r.json() == {"sent": True}, "reset: the super admin's reset-code is 200 {sent: true}",
              f"{r.status_code} {r.text[:200]}")
        SEEN.append(r.text)
        check(_wait_mails(target_email, 1, SUBJECT) == 1, "reset: one mail went to the target admin")
        logs = _logs("admin_reset_code_sent", super_email)
        check(len(logs) == 1 and logs[0]["details"] == target_email, "reset: logged once as admin_reset_code_sent by the super admin",
              str(logs))
        r = c.post(url, headers=sh)
        d = _detail(r) or {}
        ahead = (datetime.fromisoformat(d["retry_at"]) - datetime.now(UTC)).total_seconds() if d.get("retry_at") else None
        check(r.status_code == 409 and d.get("code") == "reset_code_not_sent" and d.get("reason") == "recent"
              and d.get("message") == "A code was sent less than a minute ago." and ahead is not None and 40 <= ahead <= 61,
              "reset: asking again at once is 409 recent with retry_at", f"{r.status_code} {r.text[:300]}")
        check(len(_logs("admin_reset_code_sent", super_email)) == 1, "reset: a refused send is not logged")
        code_t = _admin_code(target_email)
        r = _reset(c, target_email, code_t, "targetpass1")
        check(r.status_code == 200, "reset: the code the super admin sent completes a reset", f"{r.status_code} {r.text[:200]}")

        # ---- in-process: the limiter clock, the lock, the hourly rule, newest code only, single use
        _, aid_i, email_i = _admin(c, "admin")
        made_admins.append(aid_i)

        async def inproc():
            import collections
            import time as _t
            from fastapi import BackgroundTasks
            import admin_reset
            from sql import admins as admins_db
            out = {}
            admin = await admins_db.get_admin_by_id(aid_i)
            t1 = BackgroundTasks()
            r1 = await admin_reset.issue_admin_reset_code(admin, t1)
            r1b = await admin_reset.issue_admin_reset_code(await admins_db.get_admin_by_id(aid_i), BackgroundTasks())
            out["first"], out["again"] = (r1.sent, r1.reason), (r1b.sent, r1b.reason)
            key = email_i.lower()
            admin_reset._request_limiter._hits[key] = collections.deque(
                [t - 61 for t in admin_reset._request_limiter._hits[key]])  # a minute and a bit later
            t2 = BackgroundTasks()
            r2 = await admin_reset.issue_admin_reset_code(await admins_db.get_admin_by_id(aid_i), t2)
            out["second"] = (r2.sent, r2.reason)
            code1, code2 = t1.tasks[0].args[1], t2.tasks[0].args[1]
            SECRETS.update((code1, code2))
            out["mailed_to"] = (t1.tasks[0].args[0], t2.tasks[0].args[0])
            out["old"] = await admin_reset.reset_admin_password(email_i, code1, "inproc-pass1")
            # the newest code: used by two requests at once, only one wins (single use)
            res = await asyncio.gather(*[admin_reset.reset_admin_password(email_i, code2, "inproc-pass2")
                                         for _ in range(2)])
            out["race"] = sum(1 for x in res if x is not None)
            # hourly rule and the lock
            now = _t.monotonic()
            admin_reset._request_limiter._hits[key] = collections.deque([now - 3000, now - 2000, now - 1000, now - 500, now - 100])
            rh = await admin_reset.issue_admin_reset_code(await admins_db.get_admin_by_id(aid_i), BackgroundTasks())
            out["hourly"] = (rh.sent, rh.reason, rh.retry_at)
            admin_reset._request_limiter._hits[key] = collections.deque()
            return out
        out = _backend_async(inproc)
        check(out["first"] == (True, "sent") and out["again"] == (False, "recent"),
              "reset: in-process, a second code within the minute is refused as recent", str(out))
        check(out["second"] == (True, "sent") and out["mailed_to"] == (email_i, email_i),
              "reset: in-process, a minute later the second code is sent to the admin", str(out["second"]))
        check(out["old"] is None, "reset: in-process, with two requests only the newest code works (the older one fails)")
        check(out["race"] == 1, "reset: in-process, a correct code used twice at once works exactly once", str(out["race"]))
        wait = (out["hourly"][2] - datetime.now(UTC)).total_seconds() if out["hourly"][2] else None
        check(out["hourly"][:2] == (False, "hourly_limit") and wait is not None and 590 <= wait <= 601,
              "reset: in-process, five sends within the hour give hourly_limit with its retry time", str(out["hourly"]))
        until = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=20)
        db.sql("UPDATE admins SET password_reset_locked_until = %s WHERE id = %s", until, aid_i)

        async def locked():
            from fastapi import BackgroundTasks
            import admin_reset
            from sql import admins as admins_db
            r = await admin_reset.issue_admin_reset_code(await admins_db.get_admin_by_id(aid_i), BackgroundTasks())
            return r.sent, r.reason, r.retry_at
        got = _backend_async(locked)
        check(got[:2] == (False, "locked") and got[2] is not None and abs((got[2] - until).total_seconds()) < 1,
              "reset: in-process, a locked admin gets no code (locked, with the lock time)", str(got))
        r = c.post(f"/api/admin/admins/{aid_i}/reset-code", headers=sh)
        d = _detail(r) or {}
        check(r.status_code == 409 and d.get("reason") == "locked" and d.get("retry_at"),
              "reset: reset-code for a locked admin is 409 locked", f"{r.status_code} {r.text[:200]}")

        # ---- no code or password anywhere
        logs_text = json.dumps(db.sql("SELECT admin_email, action, details, target_user_email FROM admin_action_logs "
                                      "WHERE admin_email LIKE %s", PREFIX + "%"), default=str)
        leaked = [s for s in SECRETS if any(s in t for t in SEEN) or s in logs_text]
        check(not leaked, "reset: no answer or log row contains a code or a password", f"{len(leaked)} leaked")
        check(len(SECRETS) >= 8 and len(SEEN) >= 10, "reset: the secret check looked at something",
              f"{len(SECRETS)} {len(SEEN)}")
    finally:
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0, "clean: no throwaway users or admins are left", f"users {n}, admins {m}")


SECTIONS = {"reset": section_reset, "clean": section_clean}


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
