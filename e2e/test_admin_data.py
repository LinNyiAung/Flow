"""Admin redesign Step 2, Round B: deleting and data (docs/superpowers/specs/2026-12-19-admin-step2-round-b-design.md).

Sections (named on the command line, all by default):
  hold -- a held (deleted) account is hidden everywhere: app sign-in, token, reset code, register, the admin lists,
    counts, CSV, bulk, stats, upgrade requests, broadcast reach and the jobs; its family stays; nothing of it is gone.
    Also verify-otp, reset-password, resend-verification and verify-email-code answer as for an unknown email (with
    positive controls).
  restore -- a super admin's delete holds the account (reason, sessions ended, devices forgotten); Recently deleted;
    Restore (two at once: one wins); Remove for good now (typed email); a held owner's family passes to its admin at
    removal. Then the Task 1 review's gaps: a held member inherits a family only when nobody else can, is never
    handed one and is not invited twice; a held person's request and notes can't be handled by id; a plan or trial
    change racing a hold writes nothing.
  purge -- the hourly removal for good of accounts held 30 days (purge_due, logged as "system"): who is removed, a
    missing id or one failure skipped, families at removal, the re-check under the lock, purge racing a restore.
  currency -- the currencies editor: list, add, edit, switch on and off, order; who may; the word rules and the
    sign-up currency; two admins at once.
  families -- Family books for every role, read-only: list, stats, detail, search by names only, masked e-mails for
    a moderator, deleted items as counts and never their text or amount, the family on a person's page.
  clean -- no throwaway users, admins, test currencies or families are left; keep this section last.
"""
import asyncio
import json
import os
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta, timezone

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import in_days, set_plan_sql  # noqa: E402

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")
PREFIX = "ad-"
PW = "secret123"
TEST_CODES = ("xta", "xtb")


def _yangon_day(when):
    """The Yangon calendar day (UTC+6:30, no daylight saving) of an instant, as the panel and the log name it."""
    return when.astimezone(timezone(timedelta(hours=6, minutes=30))).date().isoformat()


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
    email, pw = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com", "ad-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"ad {role}", "email": email,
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


def _add_device(uid, token):
    db.sql("INSERT INTO user_devices (id, user_id, token, session_expires_at) "
           "VALUES (%s, %s, %s, now() + interval '30 days')", str(uuid.uuid4()), uid, token)


def _hold_sql(uid, days_ago=0, admin_id=None, reason=None):
    """Hold the account by SQL (deleted `days_ago` days ago), as an admin's delete does."""
    db.sql("UPDATE users SET deleted_at = now() - %s * interval '1 day', deleted_by = %s, deleted_reason = %s "
           "WHERE id = %s", days_ago, admin_id, reason, uid)


def _unhold_sql(uid):
    db.sql("UPDATE users SET deleted_at = NULL, deleted_by = NULL, deleted_reason = NULL WHERE id = %s", uid)


_BOOK_TABLES = ("transactions", "budgets", "goals", "accounts", "repeats")
_USER_TABLES = ("plan_periods", "admin_user_notes", "user_tags", "family_members")


def _counts(uid):
    """The person's rows that a hold must keep: their personal book's data and their own rows."""
    out = {}
    for t in _BOOK_TABLES:
        out[t] = db.sql(f"SELECT count(*) AS n FROM {t} WHERE book_id IN (SELECT id FROM books WHERE person_id = %s)",
                        uid)[0]["n"]
    for t in _USER_TABLES:
        out[t] = db.sql(f"SELECT count(*) AS n FROM {t} WHERE user_id = %s", uid)[0]["n"]
    out["books"] = db.sql("SELECT count(*) AS n FROM books WHERE person_id = %s", uid)[0]["n"]
    out["users"] = db.sql("SELECT count(*) AS n FROM users WHERE id = %s", uid)[0]["n"]
    return out


def _reset_mails(email):
    """How many password-reset-code mails the stub's SMTP outbox holds for `email`."""
    n = 0
    if os.path.exists(OUTBOX):
        for line in open(OUTBOX, encoding="utf-8"):
            rec = json.loads(line)
            if (rec.get("kind") == "smtp" and f"To: {email} " in " ".join(rec.get("args", []))
                    and "Password Reset Code" in " ".join(rec.get("args", []))):
                n += 1
    return n


def _mails_to(email):
    """How many mails of any kind the stub's SMTP outbox holds for `email`."""
    n = 0
    if os.path.exists(OUTBOX):
        for line in open(OUTBOX, encoding="utf-8"):
            rec = json.loads(line)
            if rec.get("kind") == "smtp" and f"To: {email} " in " ".join(rec.get("args", [])):
                n += 1
    return n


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


def _logs(admin_id, action):
    return db.sql("SELECT details, target_user_id FROM admin_action_logs WHERE admin_id = %s AND action = %s",
                  admin_id, action)


# ----------------------------------------------------------------------------------------------------------- hold
def section_hold():
    import csv
    import io
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins, families = [], [], []
    try:
        ah, a_id = _admin(c, "admin")
        sh, s_id = _admin(c, "super_admin")
        mh, m_id = _admin(c, "moderator")
        made_admins += [a_id, s_id, m_id]
        p = _person(c, made_users, "held")
        q = _person(c, made_users, "kin")
        uid = p["id"]
        hexpart = p["email"].rsplit("-", 1)[1].split("@")[0]
        book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]

        # ---- the person: a device, an entry, a pending upgrade request, Plus ending in 2 days, a note, a tag
        _add_device(uid, f"ad-tok-{uuid.uuid4().hex[:12]}")
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'outflow', %s, 12.5, 'usd', now(), %s)", str(uuid.uuid4()), book,
               db.category_id("outflow", "Food & Daily Living", "Groceries"), db.account_id(book, "usd"))
        r = c.post("/api/plan/upgrade-request", headers=p["h"], json={"plan": "pro"})
        check(r.status_code == 200, "hold: the person asks for an upgrade", f"{r.status_code} {r.text[:200]}")
        set_plan_sql(uid, "plus", in_days(2))
        r = c.post(f"/api/admin/users/{uid}/notes", headers=ah, json={"body": "held person note"})
        check(r.status_code == 201, "hold: an admin adds a note", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": ["vip"]})
        check(r.status_code == 200, "hold: an admin tags the person", f"{r.status_code} {r.text[:200]}")

        # ---- their family (they own it, Plus) with a second account member
        r = c.post("/api/family", headers=p["h"], json={"name": f"Held fam {hexpart}"})
        fam_id = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
        if fam_id:
            families.append(fam_id)
        c.post("/api/family/invites", headers=p["h"], json={"email": q["email"]})
        inv = next(iter(c.get("/api/family/invites/mine", headers=q["h"]).json().get("invites", [])), None)
        if inv:
            c.post(f"/api/family/invites/{inv['id']}/accept", headers=q["h"])
        fam_book = (db.sql("SELECT id FROM books WHERE family_id = %s", fam_id) or [{}])[0].get("id") if fam_id else None

        def members():
            return db.sql("SELECT id, user_id, role, status, kind FROM family_members WHERE family_id = %s ORDER BY id",
                          fam_id) if fam_id else []
        fam_before = members()
        check(fam_book is not None and len([m for m in fam_before if m["status"] == "active" and m["user_id"]]) == 2,
              "hold: the person owns a family with a second account member", str(fam_before))
        counts_before = _counts(uid)
        check(all(counts_before[k] >= 1 for k in ("transactions", "accounts", "plan_periods", "admin_user_notes",
                                                  "user_tags", "family_members", "books")),
              "hold: the person has rows in every place counted", str(counts_before))

        async def jobs():
            from sql import local_job_runs as runs, plan_periods as pp
            now = datetime.now(UTC)
            return {"persons": [s for s, _ in await runs.person_subjects()],
                    "books": [s for s, _ in await runs.book_subjects()],
                    "soon": [r["_id"] for r in await pp.ending_soon(now, now + timedelta(days=3), trial=False)],
                    "due": [r["_id"] for r in await pp.due_to_expire(now + timedelta(days=3))]}

        def places():
            """Where the person shows: True / False per place, and the totals that count them."""
            out = {}
            r = c.get("/api/admin/users", headers=ah, params={"search": hexpart})
            out["admin search"] = r.status_code == 200 and uid in [u["id"] for u in r.json()]
            r = c.get("/api/admin/users", headers=mh, params={"search": p["email"]})
            out["moderator whole-email search"] = r.status_code == 200 and uid in [u["id"] for u in r.json()]
            r = c.get("/api/admin/users/count", headers=ah, params={"search": hexpart})
            out["count"] = r.json().get("count") if r.status_code == 200 else None
            r = c.get("/api/admin/users/export.csv", headers=ah, params={"search": hexpart})
            rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"), newline=""))) if r.status_code == 200 else []
            out["csv"] = any(p["email"] in row for row in rows[1:])
            for role, h in (("moderator", mh), ("admin", ah), ("super_admin", sh)):
                out[f"detail {role}"] = c.get(f"/api/admin/users/{uid}", headers=h).status_code
            out["notes"] = c.get(f"/api/admin/users/{uid}/notes", headers=ah).status_code
            r = c.get("/api/admin/stats/users", headers=ah)
            out["stats total"] = r.json().get("total_users") if r.status_code == 200 else None
            r = c.get("/api/admin/upgrade-requests", headers=ah, params={"limit": 200})
            out["upgrade requests"] = r.status_code == 200 and uid in [x["user_id"] for x in r.json()]
            r = c.get("/api/admin/stats/system", headers=ah)
            out["pending count"] = r.json().get("pending_upgrade_requests") if r.status_code == 200 else None
            r = c.get("/api/admin/broadcast-stats", headers=ah)
            out["broadcast reach"] = r.json().get("total_users") if r.status_code == 200 else None
            out["token"] = c.get("/api/auth/me", headers=p["h"]).status_code
            r = c.get("/api/admin/tags", headers=ah)
            out["vip count"] = next((t["count"] for t in r.json().get("items", []) if t["id"] == "vip"), None) \
                if r.status_code == 200 else None
            j = _backend_async(jobs)
            out["person subject"] = uid in j["persons"]
            out["personal book subject"] = book in j["books"]
            out["family book subject"] = fam_book in j["books"]
            out["plan ending soon"] = uid in j["soon"]
            out["plan due to expire"] = uid in j["due"]
            return out

        before = places()
        shown = {"admin search": True, "moderator whole-email search": True, "csv": True, "detail moderator": 200,
                 "detail admin": 200, "detail super_admin": 200, "notes": 200, "upgrade requests": True, "token": 200,
                 "person subject": True, "personal book subject": True, "family book subject": True,
                 "plan ending soon": True, "plan due to expire": True}
        wrong = {k: before[k] for k, v in shown.items() if before[k] != v}
        check(not wrong and before["count"] == 1, "hold: before the hold the person shows everywhere",
              f"{wrong} count {before['count']}")

        # ---- held
        _hold_sql(uid, admin_id=s_id, reason="test hold")
        after = places()
        hidden = {"admin search": False, "moderator whole-email search": False, "csv": False, "detail moderator": 404,
                  "detail admin": 404, "detail super_admin": 404, "notes": 404, "upgrade requests": False,
                  "token": 401, "person subject": False, "personal book subject": False, "plan ending soon": False,
                  "plan due to expire": False}
        for k, v in hidden.items():
            check(after[k] == v, f"hold: held, {k} -> {v}", f"got {after[k]}")
        for k in ("count", "stats total", "pending count", "broadcast reach", "vip count"):
            ok = before[k] is not None and after[k] is not None and before[k] - after[k] == 1
            check(ok, f"hold: held, {k} is one less", f"{before[k]} -> {after[k]}")
        check(after["family book subject"] is True, "hold: held, their family's book still runs its jobs")
        check(members() == fam_before, "hold: held, the family's members are unchanged", f"{fam_before} -> {members()}")

        # the app
        ghost = f"{PREFIX}nobody-{uuid.uuid4().hex[:8]}@example.com"
        r_held = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        r_none = c.post("/api/auth/login", json={"email": ghost, "password": PW})
        check(r_held.status_code == r_none.status_code == 401 and r_held.json() == r_none.json(),
              "hold: held, sign-in with the right password answers as for an unknown email",
              f"{r_held.status_code} {r_held.text[:100]} / {r_none.status_code} {r_none.text[:100]}")
        r = c.post("/api/auth/register", json={"name": "again", "email": p["email"], "password": PW})
        check(r.status_code == 400 and r.json().get("detail") == "Email already registered"
              and db.sql("SELECT count(*) AS n FROM users WHERE lower(email) = %s", p["email"])[0]["n"] == 1,
              "hold: held, registering the email is 400 Email already registered", f"{r.status_code} {r.text[:200]}")
        mails = _reset_mails(p["email"])
        r_held = c.post("/api/auth/forgot-password/request-otp", json={"email": p["email"]})
        r_none = c.post("/api/auth/forgot-password/request-otp", json={"email": ghost})
        time.sleep(2)
        check(r_held.status_code == r_none.status_code == 200 and r_held.json() == r_none.json(),
              "hold: held, a reset-code request answers as for an unknown email",
              f"{r_held.status_code} {r_held.text[:100]} / {r_none.status_code} {r_none.text[:100]}")
        check(_reset_mails(p["email"]) == mails, "hold: held, no reset-code mail is sent to them",
              f"{mails} -> {_reset_mails(p['email'])}")
        # positive control: the same outbox check sees a code mail to a person who is not held
        kin_mails = _reset_mails(q["email"])
        c.post("/api/auth/forgot-password/request-otp", json={"email": q["email"]})
        time.sleep(2)
        check(_reset_mails(q["email"]) == kin_mails + 1, "hold: (control) a person not held gets the reset-code mail",
              f"{kin_mails} -> {_reset_mails(q['email'])}")

        # a reset code and a reset token stored for the held person are useless while held
        tok = uuid.uuid4().hex

        async def store_codes():
            import hashlib
            from sql import auth_codes
            now_ = datetime.now(UTC)
            await auth_codes.store_reset_token(uid, hashlib.sha256(tok.encode()).hexdigest(),
                                               now_ + timedelta(minutes=10))
            await auth_codes.store_code("user", uid, "0" * 64, now_ + timedelta(minutes=10), now_)
        _backend_async(store_codes)

        def reset_row():
            return (db.sql("SELECT attempts, token_hash IS NOT NULL AS has_token FROM password_resets "
                           "WHERE user_id = %s", uid) or [{}])[0]
        r_held = c.post("/api/auth/forgot-password/verify-otp", json={"email": p["email"], "otp": "123456"})
        r_none = c.post("/api/auth/forgot-password/verify-otp", json={"email": ghost, "otp": "123456"})
        check(r_held.status_code == r_none.status_code == 400 and r_held.json() == r_none.json()
              and reset_row().get("attempts") == 0,
              "hold: held, verify-otp answers as for an unknown email and counts no attempt",
              f"{r_held.status_code} {r_held.text[:100]} / {r_none.status_code} {r_none.text[:100]} {reset_row()}")
        pw_before = db.sql("SELECT password FROM users WHERE id = %s", uid)[0]["password"]
        body_ = {"reset_token": tok, "new_password": PW, "confirm_password": PW}
        r_held = c.post("/api/auth/forgot-password/reset-password", json={"email": p["email"], **body_})
        r_none = c.post("/api/auth/forgot-password/reset-password", json={"email": ghost, **body_})
        check(r_held.status_code == r_none.status_code == 400 and r_held.json() == r_none.json()
              and db.sql("SELECT password FROM users WHERE id = %s", uid)[0]["password"] == pw_before
              and reset_row().get("has_token") is True,
              "hold: held, reset-password with a stored token answers as for an unknown email and changes nothing",
              f"{r_held.status_code} {r_held.text[:100]} / {r_none.status_code} {r_none.text[:100]}")

        # resend-verification: an unverified held person gets nothing; an unverified person not held does
        u = _person(c, made_users, "unv", verified=False)
        v = _person(c, made_users, "unv2", verified=False)
        time.sleep(2)
        u_mails, v_mails = _mails_to(u["email"]), _mails_to(v["email"])
        _hold_sql(u["id"])
        r_held = c.post("/api/auth/resend-verification", json={"email": u["email"]})
        r_none = c.post("/api/auth/resend-verification", json={"email": ghost})
        r_v = c.post("/api/auth/resend-verification", json={"email": v["email"]})
        time.sleep(2)
        check(r_held.status_code == r_none.status_code == 200 and r_held.json() == r_none.json()
              and _mails_to(u["email"]) == u_mails,
              "hold: held, resend-verification answers as for an unknown email and sends nothing",
              f"{r_held.status_code} {r_held.text[:100]} / {r_none.text[:100]} mails {u_mails} -> {_mails_to(u['email'])}")
        check(r_v.status_code == 200 and _mails_to(v["email"]) == v_mails + 1,
              "hold: (control) an unverified person not held gets the verification mail",
              f"{v_mails} -> {_mails_to(v['email'])}")
        import test_api as tapi
        code = tapi.current_verify_code(v["email"])
        r_held = tapi.verify_with_code(u["email"], PW, (tapi.mailed_codes(u["email"], verify=True) or [""])[-1])
        r_none = tapi.verify_with_code(ghost, PW, "123456")
        attempts = db.sql("SELECT attempts FROM email_verifications WHERE user_id = %s", u["id"])[0]["attempts"]
        check(r_held.status_code == r_none.status_code == 401 and r_held.json() == r_none.json() and attempts == 0,
              "hold: held, the right verification code answers as for an unknown email and counts no attempt",
              f"{r_held.status_code} / {r_none.status_code} attempts {attempts}")
        r_v = tapi.verify_with_code(v["email"], PW, code)
        check(r_v.status_code == 200, "hold: (control) an unverified person not held verifies with their code", r_v.status_code)
        db.sql("DELETE FROM users WHERE id = ANY(%s)", [u["id"], v["id"]])  # the totals below compare with before

        async def opt_in():
            from sql import users as udb
            return await udb.get_user(uid), await udb.get_user(uid, include_deleted=True), \
                await udb.get_user_by_email(p["email"], include_deleted=True)
        hidden_doc, seen_doc, seen_by_email = _backend_async(opt_in)
        check(hidden_doc is None and seen_doc and seen_doc["_id"] == uid and seen_doc.get("deleted_at") is not None
              and seen_by_email and seen_by_email["_id"] == uid,
              "hold: held, get_user hides the row and include_deleted=True returns it (by id and by email)")
        r = c.post("/api/admin/users/bulk", headers=ah, json={
            "user_ids": [uid], "action": "message", "title": "Hi", "message": "x",
            "notification_type": "admin_announcement"})
        failed = {f["id"]: f.get("reason") for f in (r.json().get("failed", []) if r.status_code == 200 else [])}
        check(r.status_code == 200 and r.json().get("done") == [] and failed.get(uid) == "not_found",
              "hold: held, a bulk message reports not_found", f"{r.status_code} {r.text[:200]}")
        async def notify():
            import notification_service
            return await notification_service.create_notification(uid, "admin_announcement", "ad-held-notice", "x")
        got = _backend_async(notify)
        n = db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND title = 'ad-held-notice'", uid)[0]["n"]
        check(got is None and n == 0, "hold: held, a notice to them is dropped (not stored, not pushed)", f"{got} {n}")
        check(_counts(uid) == counts_before, "hold: held, nothing of the person is gone",
              f"{counts_before} -> {_counts(uid)}")

        # ---- the checks of the columns
        for sql, why in (("UPDATE users SET deleted_at = NULL, deleted_reason = NULL, deleted_by = %s WHERE id = %s",
                          "deleted_by without deleted_at"),
                         ("UPDATE users SET deleted_at = NULL, deleted_by = NULL, deleted_reason = %s WHERE id = %s",
                          "a reason without deleted_at")):
            try:
                db.sql(sql, "x", uid)
                refused = False
            except Exception:  # noqa: BLE001
                refused = True
            check(refused, f"hold: ck_users_deleted_fields refuses {why}")
        try:
            db.sql("UPDATE users SET deleted_reason = %s WHERE id = %s", "r" * 201, uid)
            refused = False
        except Exception:  # noqa: BLE001
            refused = True
        check(refused, "hold: ck_users_deleted_reason_len refuses a 201-character reason")
        db.sql("UPDATE users SET deleted_reason = %s WHERE id = %s", "r" * 200, uid)
        check(db.sql("SELECT char_length(deleted_reason) AS n FROM users WHERE id = %s", uid)[0]["n"] == 200,
              "hold: a 200-character reason is kept")

        # ---- cleared: everything shows them again, nothing changed
        _unhold_sql(uid)
        again = places()
        wrong = {k: again[k] for k, v in shown.items() if again[k] != v}
        check(not wrong, "hold: cleared, the person shows everywhere again", str(wrong))
        for k in ("count", "stats total", "pending count", "broadcast reach", "vip count"):
            check(again[k] == before[k], f"hold: cleared, {k} is as before", f"{before[k]} -> {again[k]}")
        check(_counts(uid) == counts_before, "hold: cleared, the counts equal the counts before",
              f"{counts_before} -> {_counts(uid)}")
        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        tok = r.json().get("access_token") if r.status_code == 200 else None
        check(tok is not None and c.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200,
              "hold: cleared, sign-in works and gives a working token", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/admin/users/bulk", headers=ah, json={
            "user_ids": [uid], "action": "message", "title": "Hi", "message": "x",
            "notification_type": "admin_announcement"})
        check(r.status_code == 200 and r.json().get("done") == [uid], "hold: cleared, a bulk message reaches them",
              f"{r.status_code} {r.text[:200]}")
        # positive controls: the stored code and token were kept and now reach the account
        r = c.post("/api/auth/forgot-password/verify-otp", json={"email": p["email"], "otp": "123456"})
        check(r.status_code == 400 and reset_row().get("attempts") == 1,
              "hold: (control) cleared, a wrong code now counts one attempt", f"{r.status_code} {reset_row()}")
        r = c.post("/api/auth/forgot-password/reset-password", json={"email": p["email"], **body_})
        check(r.status_code == 200, "hold: (control) cleared, the stored reset token now works",
              f"{r.status_code} {r.text[:200]}")
    finally:
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM upgrade_requests WHERE user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------- restore
def _target_logs(action, uid):
    return db.sql("SELECT admin_id, admin_email, target_user_email, details FROM admin_action_logs "
                  "WHERE action = %s AND target_user_id = %s", action, uid)


def _held_row(uid):
    return (db.sql("SELECT deleted_at, deleted_by, deleted_reason, password_version FROM users WHERE id = %s", uid)
            or [None])[0]


def _family(c, owner, name, joiners):
    """`owner` (on Plus) makes a family; each joiner is invited and accepts, in order. -> (family id, {person id:
    member id})."""
    r = c.post("/api/family", headers=owner["h"], json={"name": name})
    j = r.json() if r.status_code == 200 else {}
    fid = (j.get("family") or {}).get("id")
    mids = {owner["id"]: (j.get("me") or {}).get("member_id")}
    for p in joiners:
        c.post("/api/family/invites", headers=owner["h"], json={"email": p["email"]})
        inv = next(iter(c.get("/api/family/invites/mine", headers=p["h"]).json().get("invites", [])), None)
        if inv:
            c.post(f"/api/family/invites/{inv['id']}/accept", headers=p["h"])
        mids[p["id"]] = (c.get("/api/family", headers=p["h"]).json().get("me") or {}).get("member_id")
    return fid, mids


def _owners(fid):
    return [m["id"] for m in db.sql("SELECT id FROM family_members WHERE family_id = %s AND role = 'owner' "
                                    "AND status = 'active'", fid)]


def _notices(uid, kind):
    return db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND type = %s", uid, kind)[0]["n"]


def section_restore():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins, families = [], [], []
    try:
        ah, a_id = _admin(c, "admin")
        sh, s_id = _admin(c, "super_admin")
        mh, m_id = _admin(c, "moderator")
        made_admins += [a_id, s_id, m_id]

        def delete(h, uid, body=None):
            return c.request("DELETE", f"/api/admin/users/{uid}", headers=h, **({"json": body} if body is not None else {}))

        def deleted_list(h=sh):
            r = c.get("/api/admin/deleted-users", headers=h)
            return r, ({i["id"]: i for i in r.json().get("items", [])} if r.status_code == 200 else {})

        # ---- the delete holds the account
        p = _person(c, made_users, "del")
        uid = p["id"]
        hexpart = p["email"].rsplit("-", 1)[1].split("@")[0]
        book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
        set_plan_sql(uid, "plus", in_days(40))
        _add_device(uid, f"ad-tok-{uuid.uuid4().hex[:12]}")
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'outflow', %s, 7, 'usd', now(), %s)", str(uuid.uuid4()), book,
               db.category_id("outflow", "Food & Daily Living", "Groceries"), db.account_id(book, "usd"))
        c.post(f"/api/admin/users/{uid}/notes", headers=ah, json={"body": "restore note"})
        counts_before = _counts(uid)
        pv = _held_row(uid)["password_version"]
        for role, h in (("moderator", mh), ("admin", ah)):
            r = delete(h, uid, {"reason": "x"})
            check(r.status_code == 403, f"restore: a {role} can't delete a person", f"{r.status_code} {r.text[:150]}")
        check(_held_row(uid)["deleted_at"] is None, "restore: the refused deletes held nothing")
        t0 = datetime.now(UTC)
        r = delete(sh, uid, {"reason": "  Spam sign-ups  "})
        j = r.json() if r.status_code == 200 else {}
        try:
            removed_on = datetime.fromisoformat(j.get("removed_on"))
        except Exception:  # noqa: BLE001
            removed_on = None
        check(r.status_code == 200 and j.get("deleted") is True and removed_on is not None
              and abs((removed_on - (t0 + timedelta(days=30))).total_seconds()) <= 60,
              "restore: a super admin's delete answers deleted and removed_on in 30 days", f"{r.status_code} {r.text[:200]}")
        row = _held_row(uid)
        check(row is not None and row["deleted_at"] is not None and row["deleted_by"] == s_id
              and row["deleted_reason"] == "Spam sign-ups" and row["password_version"] == pv + 1,
              "restore: the row stays, held by the super admin with the trimmed reason, every session ended", str(row))
        check(not db.sql("SELECT 1 FROM user_devices WHERE user_id = %s", uid), "restore: their devices are forgotten")
        check(c.get("/api/auth/me", headers=p["h"]).status_code == 401, "restore: their token stops working")
        check(_counts(uid) == counts_before, "restore: nothing of the person is gone", f"{counts_before} -> {_counts(uid)}")
        logs = _target_logs("user_held", uid)
        check(len(logs) == 1 and logs[0]["admin_id"] == s_id and logs[0]["target_user_email"] == p["email"]
              and f"Hidden for 30 days; removed for good on {_yangon_day(removed_on)} (Yangon)" in (logs[0]["details"] or "")
              and (logs[0]["details"] or "").endswith("; reason: Spam sign-ups"),
              "restore: one user_held log with the email, the removal date and the reason", str(logs))
        r = delete(sh, uid)
        check(r.status_code == 404, "restore: deleting a held person again is 404", f"{r.status_code} {r.text[:150]}")

        p2 = _person(c, made_users, "del2")
        r = delete(sh, p2["id"])
        check(r.status_code == 200 and _held_row(p2["id"])["deleted_at"] is not None
              and _held_row(p2["id"])["deleted_reason"] is None,
              "restore: a delete without a body holds the account with no reason", f"{r.status_code} {r.text[:150]}")
        p3 = _person(c, made_users, "del3")
        for bad, what in (({"reason": "r" * 201}, "a 201-character reason"), ({"reason": "x", "extra": 1}, "an extra field")):
            r = delete(sh, p3["id"], bad)
            check(r.status_code == 422 and _held_row(p3["id"])["deleted_at"] is None,
                  f"restore: a delete with {what} is 422 and holds nothing", f"{r.status_code} {r.text[:150]}")
        r = delete(sh, p3["id"], {"reason": "   "})
        check(r.status_code == 200 and _held_row(p3["id"])["deleted_reason"] is None,
              "restore: a blank reason is no reason", f"{r.status_code} {_held_row(p3['id'])}")

        # ---- Recently deleted
        x_h, x_id = _admin(c, "super_admin")
        p4 = _person(c, made_users, "del4")
        _hold_sql(p4["id"], days_ago=29, admin_id=x_id, reason="old")
        db.sql("DELETE FROM admins WHERE id = %s", x_id)
        for role, h in (("moderator", mh), ("admin", ah)):
            r, _ = deleted_list(h)
            check(r.status_code == 403, f"restore: a {role} can't read Recently deleted", str(r.status_code))
        r, items = deleted_list()
        it = items.get(uid, {})
        check(r.status_code == 200 and it.get("days_left") == 30 and it.get("email") == p["email"]
              and it.get("name") == "del" and it.get("plan") == "plus" and it.get("reason") == "Spam sign-ups"
              and (it.get("deleted_by") or {}).get("id") == s_id
              and (it.get("deleted_by") or {}).get("name") == "ad super_admin" and it.get("deleted_at")
              and it.get("removed_on"),
              "restore: the list shows the person, their plan, who deleted, why and 30 days left", str(it))
        held_at = datetime.fromisoformat(it["deleted_at"]) if it.get("deleted_at") else datetime.now(UTC)
        it4 = items.get(p4["id"], {})
        check(it4.get("days_left") == 1 and it4.get("deleted_by") is None and it4.get("reason") == "old",
              "restore: held 29 days is 1 day left; a deleting admin who is gone is null", str(it4))
        order = [i for i in items if i in (uid, p4["id"])]
        check(order == [uid, p4["id"]], "restore: newest deletion first", str(order))
        check(c.get("/api/admin/deleted-users").status_code in (401, 403), "restore: the list needs a sign-in")

        # ---- restore
        for role, h in (("moderator", mh), ("admin", ah)):
            r = c.post(f"/api/admin/deleted-users/{uid}/restore", headers=h)
            check(r.status_code == 403, f"restore: a {role} can't restore", str(r.status_code))
        r = c.post(f"/api/admin/deleted-users/{uid}/restore", headers=sh)
        check(r.status_code == 200 and r.json().get("restored") is True, "restore: a super admin restores",
              f"{r.status_code} {r.text[:150]}")
        row = _held_row(uid)
        check(row["deleted_at"] is None and row["deleted_by"] is None and row["deleted_reason"] is None,
              "restore: the three columns are cleared", str(row))
        check(c.get(f"/api/admin/users/{uid}", headers=ah).status_code == 200, "restore: their page opens again")
        r = c.get("/api/admin/users", headers=ah, params={"search": hexpart})
        check(r.status_code == 200 and uid in [u["id"] for u in r.json()], "restore: listed in Users again")
        check(uid not in deleted_list()[1], "restore: no longer in Recently deleted")
        r = c.post("/api/auth/login", json={"email": p["email"], "password": PW})
        tok = r.json().get("access_token") if r.status_code == 200 else None
        check(tok is not None and c.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200,
              "restore: they sign in again and the token works", f"{r.status_code} {r.text[:150]}")
        check(_counts(uid) == counts_before, "restore: the counts equal the counts before",
              f"{counts_before} -> {_counts(uid)}")
        logs = _target_logs("user_restored", uid)
        check(len(logs) == 1 and logs[0]["admin_id"] == s_id and logs[0]["target_user_email"] == p["email"]
              and logs[0]["details"] == f"held since {_yangon_day(held_at)} (Yangon)",
              "restore: one user_restored log naming the Yangon day of the hold", str(logs))
        r = c.post(f"/api/admin/deleted-users/{uid}/restore", headers=sh)
        check(r.status_code == 409 and _code(r) == "not_deleted", "restore: restoring again is 409 not_deleted",
              f"{r.status_code} {r.text[:150]}")
        r = c.post(f"/api/admin/deleted-users/{uuid.uuid4()}/restore", headers=sh)
        check(r.status_code == 404 and _code(r) == "not_found", "restore: an unknown id is 404 not_found",
              f"{r.status_code} {r.text[:150]}")

        # ---- two super admins press Restore at once
        p5 = _person(c, made_users, "del5")
        delete(sh, p5["id"])
        results = []
        gate = threading.Barrier(2)

        def press():
            cl = httpx.Client(base_url=BASE, timeout=60)
            gate.wait()
            results.append(cl.post(f"/api/admin/deleted-users/{p5['id']}/restore", headers=sh))
        ts = [threading.Thread(target=press) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        got = sorted(r_.status_code for r_ in results)
        check(got == [200, 409] and len(_target_logs("user_restored", p5["id"])) == 1,
              "restore: two restores at once give one 200, one 409 and one log row", str(got))

        # ---- remove for good now
        p6 = _person(c, made_users, "del6")
        book6 = db.sql("SELECT id FROM books WHERE person_id = %s", p6["id"])[0]["id"]
        delete(sh, p6["id"])
        for role, h in (("moderator", mh), ("admin", ah)):
            r = c.post(f"/api/admin/deleted-users/{p6['id']}/remove", headers=h, json={"confirm_email": p6["email"]})
            check(r.status_code == 403, f"restore: a {role} can't remove for good", str(r.status_code))
        r = c.post(f"/api/admin/deleted-users/{p6['id']}/remove", headers=sh, json={"confirm_email": "wrong@example.com"})
        check(r.status_code == 409 and _code(r) == "confirm_mismatch" and _held_row(p6["id"]) is not None,
              "restore: a wrong email is 409 confirm_mismatch and removes nothing", f"{r.status_code} {r.text[:150]}")
        r = c.post(f"/api/admin/deleted-users/{p6['id']}/remove", headers=sh, json={"confirm_email": "x", "more": 1})
        check(r.status_code == 422, "restore: remove with an extra field is 422", str(r.status_code))
        r = c.post(f"/api/admin/deleted-users/{p6['id']}/remove", headers=sh,
                   json={"confirm_email": f"  {p6['email'].upper()} "})
        check(r.status_code == 200 and r.json().get("removed") is True and _held_row(p6["id"]) is None
              and not db.sql("SELECT 1 FROM books WHERE id = %s", book6),
              "restore: the email (any case, spaces) removes the person and their book for good",
              f"{r.status_code} {r.text[:150]}")
        logs = _target_logs("user_removed_for_good", p6["id"])
        check(len(logs) == 1 and logs[0]["admin_id"] == s_id and logs[0]["target_user_email"] == p6["email"]
              and (logs[0]["details"] or "").startswith("removed now, ") and "days early" in (logs[0]["details"] or ""),
              "restore: one user_removed_for_good log", str(logs))
        r = c.post(f"/api/admin/deleted-users/{p6['id']}/remove", headers=sh, json={"confirm_email": p6["email"]})
        check(r.status_code == 404 and _code(r) == "not_found", "restore: removing a removed person is 404",
              f"{r.status_code} {r.text[:150]}")
        r = c.post(f"/api/admin/deleted-users/{p2['id']}/restore", headers=sh)
        r = c.post(f"/api/admin/deleted-users/{p2['id']}/remove", headers=sh, json={"confirm_email": p2["email"]})
        check(r.status_code == 409 and _code(r) == "not_deleted" and _held_row(p2["id"]) is not None,
              "restore: removing a person who is not held is 409 not_deleted", f"{r.status_code} {r.text[:150]}")

        # ---- "Remove now" and "Restore" pressed at the same moment: exactly one wins, and only the winner is logged
        race_ok, race_seen = [], []
        for i in range(4):
            pr = _person(c, made_users, f"rr{i}")
            delete(sh, pr["id"])
            out = {}
            gate = threading.Barrier(2)

            def do_remove():
                cl = httpx.Client(base_url=BASE, timeout=60)
                gate.wait()
                out["remove"] = cl.post(f"/api/admin/deleted-users/{pr['id']}/remove", headers=sh,
                                        json={"confirm_email": pr["email"]})

            def do_restore():
                cl = httpx.Client(base_url=BASE, timeout=60)
                gate.wait()
                time.sleep(0.02 * i)
                out["restore"] = cl.post(f"/api/admin/deleted-users/{pr['id']}/restore", headers=sh)
            ts = [threading.Thread(target=do_remove), threading.Thread(target=do_restore)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            rm, rs = out["remove"], out["restore"]
            n_rm, n_rs = len(_target_logs("user_removed_for_good", pr["id"])), len(_target_logs("user_restored", pr["id"]))
            gone = _held_row(pr["id"]) is None and not db.sql("SELECT 1 FROM users WHERE id = %s", pr["id"])
            if rm.status_code == 200:
                ok = rs.status_code == 404 and _code(rs) == "not_found" and gone and (n_rm, n_rs) == (1, 0)
            else:
                ok = (rs.status_code == 200 and rm.status_code == 409 and _code(rm) == "not_deleted" and not gone
                      and (n_rm, n_rs) == (0, 1))
            race_ok.append(ok)
            race_seen.append((rm.status_code, rs.status_code, n_rm, n_rs))
        check(all(race_ok),
              "restore: remove now and restore at once: (200 remove + 404 restore) or (200 restore + 409 not_deleted), "
              "one log row for the winner and none for the loser", str(race_seen))

        # ---- a held family owner removed for good: the admin member takes over and is told
        o = _person(c, made_users, "fo")
        fa = _person(c, made_users, "fa")
        fm_ = _person(c, made_users, "fm")
        set_plan_sql(o["id"], "plus", in_days(40))
        fid, mids = _family(c, o, f"Del fam {uuid.uuid4().hex[:6]}", [fm_, fa])
        families.append(fid)
        c.patch(f"/api/family/members/{mids[fa['id']]}", headers=o["h"], json={"role": "admin"})
        delete(sh, o["id"])
        check(_owners(fid) == [mids[o["id"]]], "restore: a held owner stays the family's owner", str(_owners(fid)))
        r = c.post(f"/api/admin/deleted-users/{o['id']}/remove", headers=sh, json={"confirm_email": o["email"]})
        check(r.status_code == 200 and _owners(fid) == [mids[fa["id"]]] and _notices(fa["id"], "family_owner") == 1
              and _notices(fm_["id"], "family_owner") == 0,
              "restore: removing a held owner hands the family to the admin member, who is told",
              f"{r.status_code} {_owners(fid)} {mids}")

        _section_hold_gaps(c, ah, sh, a_id, made_users, families)
    finally:
        for f in families:
            if f:
                db.sql("DELETE FROM families WHERE id = %s", f)
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM upgrade_requests WHERE user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM payments WHERE user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


def _section_hold_gaps(c, ah, sh, a_id, made_users, families):
    """The Task 1 review's items: a held member inherits a family only when nobody else can and is never handed one
    (I1, M4), is never invited twice
    (M2); a held person's request and notes can't be handled by id (M1); a plan or trial change racing a hold
    writes nothing (M3)."""
    def self_delete(u):
        return c.request("DELETE", "/api/auth/delete-account", headers=u["h"], json={"password": PW})

    # I1 + M4 + M2: owner O, admin B (held), member C
    o = _person(c, made_users, "io")
    b = _person(c, made_users, "ib")
    cc = _person(c, made_users, "ic")
    set_plan_sql(o["id"], "plus", in_days(40))
    fid, mids = _family(c, o, f"Heir fam {uuid.uuid4().hex[:6]}", [b, cc])
    families.append(fid)
    c.patch(f"/api/family/members/{mids[b['id']]}", headers=o["h"], json={"role": "admin"})
    check(fid and all(mids.values()), "gaps: a family with an admin and a member", str(mids))
    _hold_sql(b["id"])
    r = c.post("/api/family/transfer-ownership", headers=o["h"], json={"member_id": mids[b["id"]]})
    check(r.status_code == 403 and _code(r) == "not_allowed" and _owners(fid) == [mids[o["id"]]],
          "gaps: ownership can't be handed to a held member (M4)", f"{r.status_code} {r.text[:150]}")
    r = c.post("/api/family/invites", headers=o["h"], json={"email": b["email"]})
    pend = db.sql("SELECT 1 FROM family_invites WHERE family_id = %s AND lower(email) = %s AND status = 'pending'",
                  fid, b["email"].lower())
    check(r.status_code == 409 and _code(r) == "already_in_family" and not pend,
          "gaps: inviting a held member's email is 409 already_in_family (M2)", f"{r.status_code} {r.text[:150]}")
    r = self_delete(o)
    check(r.status_code == 200 and _owners(fid) == [mids[cc["id"]]] and _notices(cc["id"], "family_owner") == 1,
          "gaps: a self-deleting owner whose only admin is held hands over to the member, not the held admin (I1)",
          f"{r.status_code} {_owners(fid)} {mids}")
    brow = (db.sql("SELECT role, status FROM family_members WHERE id = %s", mids[b["id"]]) or [{}])[0]
    check(brow.get("role") == "admin" and brow.get("status") == "active",
          "gaps: the held admin stays an active admin of the family", str(brow))

    # I1: the only other account member is held -> the family is kept, the held member is its owner; after a restore
    # they own it and can act
    o2 = _person(c, made_users, "io2")
    b2 = _person(c, made_users, "ib2")
    set_plan_sql(o2["id"], "plus", in_days(40))
    fid2, mids2 = _family(c, o2, f"Heir fam2 {uuid.uuid4().hex[:6]}", [b2])
    families.append(fid2)
    _hold_sql(b2["id"], admin_id=None)
    r = self_delete(o2)
    check(r.status_code == 200 and db.sql("SELECT 1 FROM families WHERE id = %s", fid2)
          and _owners(fid2) == [mids2[b2["id"]]] and _held_row(b2["id"])["deleted_at"] is not None,
          "gaps: a self-deleting owner whose only other member is held: the family stays, the held member owns it (I1)",
          f"{r.status_code} {r.text[:150]} {_owners(fid2)}")
    r = c.post(f"/api/admin/deleted-users/{b2['id']}/restore", headers=sh)
    v = c.get("/api/family", headers=b2["h"])
    me = (v.json().get("me") or {}) if v.status_code == 200 else {}
    check(r.status_code == 200 and v.status_code == 200 and me.get("role") == "owner"
          and me.get("member_id") == mids2[b2["id"]],
          "gaps: after a restore the held heir is the family's owner (I1)", f"{r.status_code} {v.status_code} {me}")

    # M1: a held person's upgrade request and notes can't be handled by id
    q = _person(c, made_users, "im1")
    r = c.post("/api/plan/upgrade-request", headers=q["h"], json={"plan": "pro"})
    req = (db.sql("SELECT id FROM upgrade_requests WHERE user_id = %s AND status = 'pending'", q["id"]) or [{}])[0].get("id")
    r = c.post(f"/api/admin/users/{q['id']}/notes", headers=sh, json={"body": "gap note"})
    note = r.json().get("id") if r.status_code == 201 else None
    check(req and note, "gaps: a person with a pending request and a note", f"{req} {note}")
    _hold_sql(q["id"])
    for verb in ("done", "dismiss"):
        r = c.post(f"/api/admin/upgrade-requests/{req}/{verb}", headers=ah)
        check(r.status_code == 404, f"gaps: {verb} on a held person's request is 404 (M1)", f"{r.status_code} {r.text[:150]}")
    check(db.sql("SELECT status FROM upgrade_requests WHERE id = %s", req)[0]["status"] == "pending"
          and not _target_logs("upgrade_request_dismissed", q["id"]) and not _target_logs("upgrade_request_done", q["id"]),
          "gaps: the held person's request stays pending, nothing logged")
    r = c.patch(f"/api/admin/notes/{note}", headers=sh, json={"body": "changed"})
    check(r.status_code == 404, "gaps: editing a held person's note is 404 (M1)", f"{r.status_code} {r.text[:150]}")
    r = c.delete(f"/api/admin/notes/{note}", headers=sh)
    check(r.status_code == 404, "gaps: deleting a held person's note is 404 (M1)", f"{r.status_code} {r.text[:150]}")
    check(db.sql("SELECT body FROM admin_user_notes WHERE id = %s", note) == [{"body": "gap note"}],
          "gaps: the held person's note is unchanged")
    _unhold_sql(q["id"])
    r = c.post(f"/api/admin/upgrade-requests/{req}/dismiss", headers=ah)
    check(r.status_code == 200, "gaps: (control) cleared, the request can be dismissed", f"{r.status_code} {r.text[:150]}")
    r = c.patch(f"/api/admin/notes/{note}", headers=sh, json={"body": "changed"})
    check(r.status_code == 200, "gaps: (control) cleared, the author edits the note", f"{r.status_code} {r.text[:150]}")

    # M3: a plan change or more trial days racing a hold writes nothing
    w = _person(c, made_users, "im3")
    set_plan_sql(w["id"], "plus", in_days(5), trial=True)
    t = _person(c, made_users, "im3t")
    set_plan_sql(t["id"], "plus", in_days(5), trial=True)

    def money_rows(uid):
        return (len(db.sql("SELECT 1 FROM plan_periods WHERE user_id = %s", uid)),
                len(db.sql("SELECT 1 FROM payments WHERE user_id = %s", uid)))

    async def race():
        import admin_routes
        from fastapi import HTTPException
        from sql import plan_periods as ppdb, users as udb
        out = {}
        stale = await udb.get_user(w["id"])  # read before the hold commits
        _hold_sql(w["id"])
        try:
            await admin_routes.apply_plan({"_id": a_id, "email": "ad-race@example.com"}, stale, "pro",
                                          datetime.now(UTC) + timedelta(days=30), 0)
            out["plan"] = "applied"
        except HTTPException as e:
            out["plan"] = e.status_code
        _hold_sql(t["id"])
        try:
            out["trial"] = await ppdb.extend_trial(t["id"], 3, datetime.now(UTC))
        except LookupError:
            out["trial"] = "refused"
        return out
    before_w, before_t = money_rows(w["id"]), periods_end(t["id"])
    got = _backend_async(race)
    check(got.get("plan") == 404 and money_rows(w["id"]) == before_w,
          "gaps: a plan change that reaches the lock after a hold is 404 and writes no plan or payment (M3)",
          f"{got} {before_w} -> {money_rows(w['id'])}")
    check(got.get("trial") == "refused" and periods_end(t["id"]) == before_t,
          "gaps: more trial days that reach the lock after a hold are refused and move nothing (M3)",
          f"{got} {before_t} -> {periods_end(t['id'])}")


def periods_end(uid):
    return [r["ends_at"] for r in db.sql("SELECT ends_at FROM plan_periods WHERE user_id = %s ORDER BY id", uid)]


# --------------------------------------------------------------------------------------------------------- purge
def _add_outflow(uid, amount=7):
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
           "VALUES (%s, %s, 'outflow', %s, %s, 'usd', now(), %s)", str(uuid.uuid4()), book,
           db.category_id("outflow", "Food & Daily Living", "Groceries"), amount, db.account_id(book, "usd"))
    return book


def _past_stub_purge():
    """The stub runs the real purge hourly at minute 50 Yangon time (minute 20 UTC). Wait out that moment, so a check
    that leaves a held row for the test's own purge is not emptied by the stub's. (The checks also assert by row id,
    never by the global count, so a stale held row from another run can't change them.)"""
    now = datetime.now(UTC)
    if (now.minute == 19 and now.second >= 30) or now.minute == 20:
        time.sleep((now.replace(minute=21, second=0, microsecond=0) - now).total_seconds())


def section_purge():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        _past_stub_purge()
        sh, s_id = _admin(c, "super_admin")
        made_admins.append(s_id)

        async def purge():
            import account_hold
            return await account_hold.purge_due()

        # ---- who is removed
        old, young, free, gone_book = (_person(c, made_users, n) for n in ("old", "young", "free", "x"))
        for p in (old, young, free):
            _add_outflow(p["id"])
        old_book = db.sql("SELECT id FROM books WHERE person_id = %s", old["id"])[0]["id"]
        _hold_sql(old["id"], 31, s_id, "old")
        _hold_sql(young["id"], 29, s_id, "young")
        _hold_sql(gone_book["id"], 31, s_id)
        young_counts, free_counts = _counts(young["id"]), _counts(free["id"])
        n = _backend_async(purge)
        check(isinstance(n, int), "purge: it answers a count (not asserted exactly: the stub's own run or an old held row may share it)", str(n))
        check(not db.sql("SELECT 1 FROM users WHERE id = ANY(%s)", [old["id"], gone_book["id"]]),
              "purge: both accounts held 31 days are removed (checked by id)")
        check(not db.sql("SELECT 1 FROM users WHERE id = %s", old["id"])
              and not db.sql("SELECT 1 FROM books WHERE id = %s", old_book)
              and not db.sql("SELECT 1 FROM transactions WHERE book_id = %s", old_book),
              "purge: the account held 31 days is removed with its book and entries")
        check(_counts(young["id"]) == young_counts, "purge: an account held 29 days is untouched")
        check(_counts(free["id"]) == free_counts, "purge: an account that is not held is untouched")
        logs = _target_logs("user_removed_for_good", old["id"])
        check(len(logs) == 1 and logs[0]["admin_id"] is None and logs[0]["admin_email"] == "system"
              and logs[0]["target_user_email"] == old["email"],
              "purge: one log row, admin system with no admin id, naming the person", str(logs))
        _backend_async(purge)
        check(len(_target_logs("user_removed_for_good", old["id"])) == 1
              and _counts(young["id"]) == young_counts,
              "purge: a second run removes nothing more of the same people (still one log row, the young one untouched)")
        r = c.get("/api/admin/logs/filters", headers=sh)
        emails = r.json().get("admin_emails", []) if r.status_code == 200 else []
        check(r.status_code == 200 and "system" in emails and len(set(emails)) == len(emails),
              "purge: the Activity log's admin dropdown lists \"system\" once (the purge's rows can be filtered)",
              r.text[:200])
        r = c.get("/api/admin/logs?limit=100&admin_email=system", headers=sh)
        rows = r.json() if r.status_code == 200 else []
        check(any(x["target_user_email"] == old["email"] and x["admin_id"] is None for x in rows),
              "purge: filtering the log by \"system\" lists the purge's row", r.text[:200])

        # ---- a row that goes away between the list and the removal is skipped; one failure doesn't stop the rest
        ghost, real = _person(c, made_users, "ghost"), _person(c, made_users, "real")
        _hold_sql(real["id"], 40, s_id)

        async def with_ghost():
            import account_hold
            from sql import users as udb
            orig = udb.due_for_removal

            async def listed(cutoff):
                return ["ad-no-such-id"] + await orig(cutoff)
            udb.due_for_removal = listed
            try:
                return await account_hold.purge_due()
            finally:
                udb.due_for_removal = orig
        _past_stub_purge()
        n = _backend_async(with_ghost)
        check(not db.sql("SELECT 1 FROM users WHERE id = %s", real["id"]),
              "purge: an id with no row is skipped and the next one is removed", str(n))

        async def with_failure():
            import account_hold
            from families import service as fs
            orig = fs.before_account_delete

            async def boom(uid):
                if uid == f1["id"]:
                    raise RuntimeError("boom")
                return await orig(uid)
            fs.before_account_delete = boom
            try:
                return await account_hold.purge_due()
            finally:
                fs.before_account_delete = orig
        f1, f2 = _person(c, made_users, "f1"), _person(c, made_users, "f2")
        _hold_sql(f1["id"], 40, s_id)
        _hold_sql(f2["id"], 39, s_id)
        _past_stub_purge()
        n = _backend_async(with_failure)
        left = [r["id"] for r in db.sql("SELECT id FROM users WHERE id = ANY(%s)", [f1["id"], f2["id"]])]
        check(left == [f1["id"]],
              "purge: one account that fails is skipped (still held, no log) and the next one is removed",
              f"{n} {left}")
        check(not _target_logs("user_removed_for_good", f1["id"]), "purge: no log row for the one that failed")
        db.sql("DELETE FROM users WHERE id = %s", f1["id"])

        # ---- families at removal
        owner, mem = _person(c, made_users, "own"), _person(c, made_users, "mem")
        solo_owner, outsider = _person(c, made_users, "solo"), _person(c, made_users, "out")
        set_plan_sql(owner["id"], "plus", in_days(40))
        set_plan_sql(solo_owner["id"], "plus", in_days(40))
        fid1, _m = _family(c, solo_owner, "ad solo family", [])
        fid2, mids = _family(c, owner, "ad other family", [mem])
        _hold_sql(solo_owner["id"], 31, s_id)
        _hold_sql(mem["id"], 31, s_id)
        _past_stub_purge()
        n = _backend_async(purge)
        check(not db.sql("SELECT 1 FROM users WHERE id = ANY(%s)", [solo_owner["id"], mem["id"]])
              and not db.sql("SELECT 1 FROM families WHERE id = %s", fid1),
              "purge: a held owner alone in a Plus family: the family is gone with them", f"{n} {fid1}")
        mrow = db.sql("SELECT status, user_id FROM family_members WHERE id = %s", mids[mem["id"]])
        check(db.sql("SELECT 1 FROM families WHERE id = %s", fid2) and mrow
              and mrow[0]["status"] == "former" and mrow[0]["user_id"] is None,
              "purge: a held member of another family becomes a former member (user_id NULL)", str(mrow))

        # ---- the re-check under the lock
        late = _person(c, made_users, "late")
        _hold_sql(late["id"], 1, s_id)
        late_counts = _counts(late["id"])

        async def early():
            import account_hold
            return await account_hold.remove_for_good(late["id"],
                                                      due_before=datetime.now(UTC) - timedelta(days=30))
        check(_backend_async(early) is None and _counts(late["id"]) == late_counts,
              "purge: remove_for_good with a cutoff before the hold removes nothing (None)")

        # ---- a remove that loses to a restore removes nothing (deterministic: restore, then the purge's remove)
        async def stale_remove():
            import account_hold
            await account_hold.restore(late["id"])
            return await account_hold.remove_for_good(late["id"], due_before=datetime.now(UTC))
        check(_backend_async(stale_remove) is None and _counts(late["id"]) == late_counts
              and db.sql("SELECT deleted_at FROM users WHERE id = %s", late["id"])[0]["deleted_at"] is None,
              "purge: a remove that reaches the lock after a restore removes nothing")

        # ---- purge and restore at the same moment (Review Focus 2)
        outcomes = []
        for i in range(4):
            r = _person(c, made_users, f"race{i}")
            _add_outflow(r["id"])
            _hold_sql(r["id"], 31, s_id)
            before = _counts(r["id"])
            res = {}

            def do_purge():
                res["purge"] = _backend_async(purge)

            def do_restore():
                time.sleep(0.05 * i)
                res["restore"] = c.post(f"/api/admin/deleted-users/{r['id']}/restore", headers=sh).status_code
            ts = [threading.Thread(target=do_purge), threading.Thread(target=do_restore)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            now = _counts(r["id"])
            held = (db.sql("SELECT deleted_at FROM users WHERE id = %s", r["id"]) or [{"deleted_at": 1}])[0]["deleted_at"]
            if res.get("restore") == 200:
                ok = now == before and held is None
            else:
                ok = res.get("restore") == 404 and now["users"] == 0 and now["transactions"] == 0
            outcomes.append((res, ok))
        check(all(ok for _r, ok in outcomes),
              "purge: purge and restore at the same moment: restored whole, or removed (restore 404); never both, no 500",
              str(outcomes))

        # ---- the job is registered
        async def jobs():
            import scheduler
            s = scheduler.start_scheduler()
            try:
                j = s.get_job("purge_held_accounts")
                return j and (j.name, str(j.trigger), j.misfire_grace_time, j.coalesce)
            finally:
                s.shutdown(wait=False)
        got = _backend_async(jobs)
        check(bool(got) and got[0] == "Remove accounts held for 30 days" and "minute='50'" in got[1]
              and got[2] == 3600 and got[3] is True,
              "purge: the scheduler registers purge_held_accounts hourly at minute 50", str(got))
    finally:
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------- currency
def section_currency():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    seeds = None
    try:
        # ---- the pure helpers
        from currency_admin_routes import alias_owner, clean_aliases, switch_off_refusal
        check(clean_aliases([" Ks ", "ks", "", "XTA", "Toe"], "xta") == ["ks", "toe"],
              "currency: clean_aliases lowercases, trims, drops empties, the own code and duplicates")
        for bad, what in ((["w%d" % i for i in range(21)], "21 words"), (["x" * 21], "a 21-character word")):
            try:
                clean_aliases(bad, "xta")
                ok = False
            except ValueError:
                ok = True
            check(ok, f"currency: clean_aliases refuses {what}")
        check(len(clean_aliases(["w%d" % i for i in range(20)], "xta")) == 20 and clean_aliases(["x" * 20], "xta"),
              "currency: clean_aliases accepts 20 words and a 20-character word")
        rows = [{"code": "mmk", "active": True, "aliases": ["k", "ks"]}, {"code": "usd", "active": True, "aliases": []},
                {"code": "xta", "active": False, "aliases": []}]
        check(alias_owner("ks", rows, "xta") == "mmk" and alias_owner(" USD ", rows, "xta") == "usd"
              and alias_owner("ks", rows, "mmk") is None and alias_owner("zzz", rows, "xta") is None,
              "currency: alias_owner names another currency holding the word as alias or code")
        check(switch_off_refusal("mmk", rows) == "signup_currency" and switch_off_refusal("usd", rows) is None,
              "currency: the sign-up currency (kyat) is never switched off; dollars may be")
        only = [{"code": "xta", "active": True, "aliases": []}, {"code": "usd", "active": False, "aliases": []}]
        check(switch_off_refusal("xta", only) == "last_active" and switch_off_refusal("usd", only) is None,
              "currency: the last switched-on currency is never switched off")

        # ---- set up
        db.sql("DELETE FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))
        seeds = db.sql("SELECT code, position, active FROM currencies ORDER BY position, code")
        ah, admin_id = _admin(c, "admin")
        sh, super_id = _admin(c, "super_admin")
        mh, mod_id = _admin(c, "moderator")
        made_admins += [admin_id, super_id, mod_id]
        p = _person(c, made_users, "cur")

        # ---- who may
        r = c.get("/api/admin/currencies", headers=mh)
        items = r.json().get("items") if r.status_code == 200 else []
        mmk = next((i for i in items if i["code"] == "mmk"), {})
        check(r.status_code == 200 and "ks" in mmk.get("aliases", []) and mmk.get("signup_default") is True
              and next((i for i in items if i["code"] == "usd"), {}).get("signup_default") is False,
              "currency: a moderator reads the list with aliases and the sign-up flag", f"{r.status_code} {r.text[:200]}")
        check(c.get("/api/admin/currencies").status_code in (401, 403), "currency: the list needs an admin sign-in")
        body = {"code": "xta", "symbol": "T$", "name": "Test dollar", "decimals": 2}
        for verb, path, payload in (("post", "", body), ("patch", "/xta", {"symbol": "Q"}),
                                    ("put", "/order", {"codes": ["mmk", "usd", "thb"]})):
            r = getattr(c, verb)("/api/admin/currencies" + path, headers=mh, json=payload)
            check(r.status_code == 403, f"currency: a moderator is refused {verb.upper()} {path or '/'}", str(r.status_code))
        check(not db.sql("SELECT 1 FROM currencies WHERE code = 'xta'"), "currency: the refused moderator write made nothing")

        # ---- add
        last_pos = max(s["position"] for s in seeds)
        r = c.post("/api/admin/currencies", headers=ah, json={"code": " XTA ", "symbol": "T$", "name": "Test dollar",
                                                               "decimals": 2, "aliases": ["tdollar"]})
        j = r.json() if r.status_code == 201 else {}
        check(r.status_code == 201 and j.get("code") == "xta" and j.get("position") == last_pos + 1
              and j.get("aliases") == ["tdollar"] and j.get("active") is True and j.get("decimals") == 2,
              "currency: an admin adds a currency (code stored lowercase, last position)", f"{r.status_code} {r.text[:200]}")
        pub = c.get("/api/currencies").json().get("items", [])
        check(any(i["code"] == "xta" and i["active"] for i in pub),
              "currency: the public list shows the new currency at once")
        r = c.put("/api/auth/currency", headers=p["h"], json={"default_currency": "xta"})
        check(r.status_code == 200, "currency: a person can pick the new currency at once", f"{r.status_code} {r.text[:150]}")
        r = c.post("/api/admin/currencies", headers=ah, json=body)
        check(r.status_code == 409 and _code(r) == "currency_exists", "currency: the same code again is 409 currency_exists",
              f"{r.status_code} {r.text[:150]}")
        for bad in ({**body, "code": "xt"}, {**body, "code": "x1a"}, {**body, "code": ""}, {**body, "decimals": 3},
                    {**body, "decimals": -1}, {**body, "code": "xtc", "symbol": ""}, {**body, "code": "xtc", "extra": 1}):
            r = c.post("/api/admin/currencies", headers=ah, json=bad)
            check(r.status_code == 422, f"currency: POST {str({k: v for k, v in bad.items() if k != 'name'})[:60]} is 422",
                  f"{r.status_code} {r.text[:150]}")
        check(not db.sql("SELECT 1 FROM currencies WHERE code IN ('xt', 'x1a', 'xtc')"), "currency: refused adds wrote nothing")
        for words, owner in ((["KS"], "mmk"), ([" Kyat "], "mmk"), (["\u1000\u103b\u1015\u103a"], "mmk"), (["usd"], "usd"),
                             (["THB"], "thb")):
            r = c.post("/api/admin/currencies", headers=ah, json={**body, "code": "xtb", "aliases": words})
            d = _detail(r)
            check(r.status_code == 409 and d.get("code") == "alias_taken" and d.get("currency") == owner,
                  f"currency: adding the word {words[0]!r} is 409 alias_taken naming {owner}", f"{r.status_code} {r.text[:150]}")
        check(not db.sql("SELECT 1 FROM currencies WHERE code = 'xtb'"), "currency: the refused adds left no xtb")
        r = c.post("/api/admin/currencies", headers=ah, json={**body, "code": "xtb", "aliases": ["w" * 21]})
        check(r.status_code == 422 and _code(r) == "bad_aliases", "currency: a 21-character word is 422 bad_aliases",
              f"{r.status_code} {r.text[:150]}")

        # ---- edit
        for bad in ({"decimals": 0}, {"code": "xtb"}, {}, {"symbol": ""}, {"symbol": None}):
            r = c.patch("/api/admin/currencies/xta", headers=ah, json=bad)
            check(r.status_code == 422, f"currency: PATCH {bad} is 422", f"{r.status_code} {r.text[:150]}")
        for bad, want in (({}, "no_changes"), ({"symbol": None}, "bad_value"), ({"name": None}, "bad_value"),
                          ({"active": None}, "bad_value")):
            r = c.patch("/api/admin/currencies/xta", headers=ah, json=bad)
            check(r.status_code == 422 and _code(r) == want, f"currency: PATCH {bad} is 422 {want}",
                  f"{r.status_code} {r.text[:150]}")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"symbol": "TT", "aliases": ["tdollar", "tdl"]})
        check(r.status_code == 200 and r.json().get("symbol") == "TT" and r.json().get("aliases") == ["tdollar", "tdl"],
              "currency: an admin changes the sign and the words", f"{r.status_code} {r.text[:150]}")
        # a new currency's code may not be another currency's word (xta now holds the word "tdl")
        r = c.post("/api/admin/currencies", headers=ah, json={**body, "code": "tdl"})
        check(r.status_code == 409 and _code(r) == "alias_taken" and _detail(r).get("currency") == "xta"
              and not db.sql("SELECT 1 FROM currencies WHERE code = 'tdl'"),
              "currency: adding a code that is another currency's word is 409 alias_taken naming that currency",
              f"{r.status_code} {r.text[:150]}")
        det = [x["details"] for x in _logs(admin_id, "currency_updated")]
        check(len(det) == 1 and "symbol T$ -> TT" in det[0] and "aliases tdollar -> tdollar, tdl" in det[0]
              and det[0].startswith("XTA:"), "currency: the log names both changes", str(det))
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"symbol": "TT"})
        check(r.status_code == 200 and len(_logs(admin_id, "currency_updated")) == 1,
              "currency: a change that changes nothing writes no log")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"aliases": ["ks"]})
        check(r.status_code == 409 and _detail(r).get("code") == "alias_taken" and _detail(r).get("currency") == "mmk",
              "currency: a word of another currency can't be added by an edit", f"{r.status_code} {r.text[:150]}")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"name_my": "\u1000\u103b\u1015\u103a\u1010\u1005\u103a"})
        check(r.status_code == 200 and r.json().get("name_my"), "currency: an admin sets the Myanmar name")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"name_my": ""})
        check(r.status_code == 200 and r.json().get("name_my") is None, "currency: an empty Myanmar name clears it")

        # ---- switch off and on
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"active": False})
        check(r.status_code == 200 and r.json().get("active") is False, "currency: an admin switches a currency off",
              f"{r.status_code} {r.text[:150]}")
        r = c.put("/api/auth/currency", headers=p["h"], json={"default_currency": "xta"})
        check(r.status_code == 422 and _code(r) == "currency_not_available",
              "currency: a switched-off currency can't be picked", f"{r.status_code} {r.text[:150]}")
        pub = c.get("/api/currencies").json().get("items", [])
        check(any(i["code"] == "xta" and i["active"] is False for i in pub),
              "currency: the public list shows it switched off at once")
        # retired, not gone: a person whose default currency and an entry are in it still reads their profile and book
        book = db.sql("SELECT id FROM books WHERE person_id = %s", p["id"])[0]["id"]
        eid = str(uuid.uuid4())
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'outflow', %s, 9, 'xta', now(), %s)", eid, book,
               db.category_id("outflow", "Food & Daily Living", "Groceries"), db.account_id(book, "xta"))
        me = c.get("/api/auth/me", headers=p["h"])
        listed = c.get("/api/transactions", headers=p["h"])
        check(me.status_code == 200 and me.json().get("default_currency") == "xta"
              and listed.status_code == 200 and any(t.get("id") == eid and t.get("currency") == "xta" for t in listed.json()),
              "currency: a person with a switched-off default currency and an entry in it still reads profile and book",
              f"{me.status_code} {listed.status_code} {listed.text[:150]}")
        check(len(_logs(admin_id, "currency_switched_off")) == 1 and _logs(admin_id, "currency_switched_off")[0]["details"] == "XTA"
              and _logs(admin_id, "currency_switched_off")[0]["target_user_id"] is None,
              "currency: switching off is logged without a person")
        r = c.patch("/api/admin/currencies/mmk", headers=ah, json={"active": False})
        check(r.status_code == 409 and _code(r) == "signup_currency", "currency: the sign-up currency can't be switched off",
              f"{r.status_code} {r.text[:150]}")
        r = c.patch("/api/admin/currencies/usd", headers=ah, json={"active": False})
        back = c.patch("/api/admin/currencies/usd", headers=ah, json={"active": True})
        check(r.status_code == 200 and r.json().get("active") is False and back.status_code == 200,
              "currency: dollars can be switched off (and on again)", f"{r.status_code} {r.text[:150]} {back.status_code}")
        r = c.patch("/api/admin/currencies/xta", headers=sh, json={"active": True})
        check(r.status_code == 200 and r.json().get("active") is True and len(_logs(super_id, "currency_switched_on")) == 1,
              "currency: a super admin switches it back on (and the log is theirs)")
        r = c.patch("/api/admin/currencies/zzz", headers=ah, json={"symbol": "Q"})
        check(r.status_code == 404 and _code(r) == "currency_not_found", "currency: an unknown code is 404 currency_not_found",
              f"{r.status_code} {r.text[:150]}")
        # the last switched-on currency: only xta stays on
        keep = {s["code"]: s["active"] for s in seeds}
        db.sql("UPDATE currencies SET active = (code = 'xta')")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"active": False})
        check(r.status_code == 409 and _code(r) == "last_active", "currency: the last switched-on currency can't be switched off",
              f"{r.status_code} {r.text[:150]}")
        for code, was in keep.items():
            db.sql("UPDATE currencies SET active = %s WHERE code = %s", was, code)

        # ---- order
        codes = [r_["code"] for r_ in db.sql("SELECT code FROM currencies ORDER BY position, code")]
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": codes[:-1]})
        check(r.status_code == 422 and _code(r) == "bad_order", "currency: an order missing a code is 422 bad_order")
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": codes + [codes[0]]})
        check(r.status_code == 422 and _code(r) == "bad_order", "currency: an order with a code twice is 422 bad_order")
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": ["x" * 3] + codes[1:]})
        check(r.status_code == 422 and _code(r) == "bad_order", "currency: an order with an unknown code is 422 bad_order")
        new_order = list(reversed(codes))
        before_logs = len(_logs(admin_id, "currencies_reordered"))
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": new_order})
        got = [i["code"] for i in r.json().get("items", [])] if r.status_code == 200 else []
        pos = [x["code"] for x in db.sql("SELECT code FROM currencies ORDER BY position")]
        poss = [x["position"] for x in db.sql("SELECT position FROM currencies ORDER BY position")]
        check(r.status_code == 200 and got == new_order and pos == new_order and poss == list(range(1, len(codes) + 1)),
              "currency: a full new order is saved with positions 1..n", f"{r.status_code} {got} {pos} {poss}")
        check(len(_logs(admin_id, "currencies_reordered")) == before_logs + 1, "currency: the new order is logged once")
        pub = [i["code"] for i in c.get("/api/currencies").json().get("items", [])]
        check(pub == new_order, "currency: the public list follows the new order at once", str(pub))
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": new_order})
        check(r.status_code == 200 and len(_logs(admin_id, "currencies_reordered")) == before_logs + 1,
              "currency: the same order again is 200 and writes no new log")

        # ---- two admins at once with the same new word
        db.sql("DELETE FROM currencies WHERE code = 'xtb'")
        results = {}
        gate = threading.Barrier(2)

        def run(name, fn):
            cl = httpx.Client(base_url=BASE, timeout=60)
            gate.wait()
            results[name] = fn(cl)

        t1 = threading.Thread(target=run, args=("add", lambda cl: cl.post(
            "/api/admin/currencies", headers=ah, json={"code": "xtb", "symbol": "B", "name": "Test b", "decimals": 0,
                                                       "aliases": ["samew"]})))
        t2 = threading.Thread(target=run, args=("edit", lambda cl: cl.patch(
            "/api/admin/currencies/xta", headers=sh, json={"aliases": ["samew"]})))
        t1.start(); t2.start(); t1.join(); t2.join()
        ok_n = sum(1 for r_ in results.values() if r_.status_code in (200, 201))
        bad_n = sum(1 for r_ in results.values() if r_.status_code == 409 and _code(r_) == "alias_taken")
        holders = db.sql("SELECT code FROM currencies WHERE 'samew' = ANY(aliases)")
        check(ok_n == 1 and bad_n == 1 and len(holders) == 1,
              "currency: two admins adding the same new word at once: one wins, one is 409 alias_taken",
              f"{[(k, v.status_code) for k, v in results.items()]} holders {holders}")

        # ---- two admins add the same new code at once
        db.sql("DELETE FROM currencies WHERE code = 'xtb'")
        results.clear()
        gate = threading.Barrier(2)
        mk = lambda cl: cl.post("/api/admin/currencies", headers=ah, json={"code": "xtb", "symbol": "B", "name": "Test b", "decimals": 0})  # noqa: E731
        t1 = threading.Thread(target=run, args=("one", mk))
        t2 = threading.Thread(target=run, args=("two", mk))
        t1.start(); t2.start(); t1.join(); t2.join()
        codes_ = sorted(v.status_code for v in results.values())
        check(codes_ == [201, 409] and len(db.sql("SELECT 1 FROM currencies WHERE code = 'xtb'")) == 1,
              "currency: two admins adding the same new code at once: one 201, one 409", str(codes_))
    finally:
        # put the seeds back, then remove the test currencies and everything that used them
        _cleanup(made_users, [])
        db.sql("DELETE FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))
        if seeds:
            for s in seeds:
                db.sql("UPDATE currencies SET position = %s, active = %s WHERE code = %s",
                       s["position"], s["active"], s["code"])
        try:
            ah2, aid2 = _admin(c, "admin")  # any admin write re-reads the server's list from the table
            made_admins.append(aid2)
            c.put("/api/admin/currencies/order",
                  headers=ah2, json={"codes": [s["code"] for s in (seeds or [])]})
        except Exception:  # noqa: BLE001
            pass
        _cleanup([], made_admins)


# ------------------------------------------------------------------------------------------------------------ families
def _fam_h(p):
    return {**p["h"], "X-Book": "family"}


def _all_text(*responses):
    return " ".join(r.text for r in responses)


def section_families():
    """Family books: read-only for every role, deleted items as counts only, the family on a person's page."""
    import httpx
    import re
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins, families, books = [], [], [], []
    tag = uuid.uuid4().hex[:8]
    secret, goal_name = f"ad-secret-{uuid.uuid4().hex[:8]}", f"ad-goal-{uuid.uuid4().hex[:8]}"
    try:
        ah, a_id = _admin(c, "admin")
        mh, m_id = _admin(c, "moderator")
        sh, s_id = _admin(c, "super_admin")
        made_admins += [a_id, m_id, s_id]
        roles = {"admin": ah, "moderator": mh, "super_admin": sh}
        base = "/api/admin/family-books"

        # ---- who may: every role reads; a stranger and an app user don't; nothing writes
        calls = [base, base + "/stats", base + "/no-such-family"]
        for role, h in roles.items():
            got = [c.get(p, headers=h).status_code for p in calls]
            check(got == [200, 200, 404], f"families: {role} reads the list and the stats (and a missing id is 404)", got)
        check(all(c.get(p).status_code == 401 for p in calls), "families: no sign-in -> 401 on every route")
        stranger = _person(c, made_users, f"stranger{tag}")
        got = [c.get(p, headers=stranger["h"]).status_code for p in calls]
        check(all(s in (401, 403) for s in got), "families: an app user's token is refused", got)
        r = c.get(base + "/no-such-family", headers=ah)
        check(_code(r) == "family_not_found", "families: unknown id -> 404 family_not_found", r.text[:200])
        got = [c.request(m, p, headers=sh).status_code
               for m, p in (("POST", base), ("PATCH", base + "/x"), ("DELETE", base + "/x"), ("PUT", base + "/x"),
                            ("POST", base + "/stats"))]
        check(all(s == 405 for s in got), "families: no write method exists, even for a super admin", got)

        before = c.get(base + "/stats", headers=ah).json()

        # ---- two families, as the app makes them
        owner = _person(c, made_users, f"ownera{tag}")
        set_plan_sql(owner["id"], "plus")
        adm = _person(c, made_users, f"adminmem{tag}")
        fid, mids = _family(c, owner, f"ad-fam-a-{tag}", [adm])
        families.append(fid)
        check(bool(fid) and all(mids.values()), "families: setup, A's family with its admin member", (fid, mids))
        if not (fid and all(mids.values())):
            return
        book_a = db.sql("SELECT id FROM books WHERE family_id = %s", fid)[0]["id"]
        books.append(book_a)
        r = c.patch(f"/api/family/members/{mids[adm['id']]}", headers=owner["h"], json={"role": "admin"})
        check(r.status_code == 200, "families: the member becomes a family admin", r.text[:200])
        r = c.post("/api/family/placeholders", headers=owner["h"], json={"display_name": "Kid"})
        check(r.status_code == 200, "families: a placeholder is added", r.text[:200])
        out_email, old_email = f"ad-out-{uuid.uuid4().hex[:8]}@example.com", f"ad-old-{uuid.uuid4().hex[:8]}@example.com"
        r1 = c.post("/api/family/invites", headers=owner["h"], json={"email": out_email})
        r2 = c.post("/api/family/invites", headers=owner["h"], json={"email": old_email})
        check(r1.status_code in (200, 201) and r2.status_code in (200, 201), "families: two invites are sent",
              (r1.status_code, r2.status_code, r2.text[:200]))
        db.sql("UPDATE family_invites SET expires_at = now() - interval '2 days' WHERE family_id = %s AND email = %s",
               fid, old_email)

        day = datetime.now(UTC).replace(microsecond=0, tzinfo=None).isoformat()
        entry = {"type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "date": day,
                 "currency": "mmk"}
        r = c.post("/api/transactions", headers=_fam_h(adm), json={**entry, "amount": 12345, "description": secret})
        eid = r.json().get("id") if r.status_code == 200 else None
        check(eid is not None, "families: the admin member adds a family entry", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/goals", headers=_fam_h(adm), json={"name": goal_name, "target_amount": 500000,
                                                              "goal_type": "savings", "currency": "mmk",
                                                              "initial_contribution": 0})
        gid = r.json().get("id") if r.status_code == 200 else None
        check(gid is not None, "families: the admin member adds a family goal", f"{r.status_code} {r.text[:200]}")
        r1 = c.delete(f"/api/transactions/{eid}", headers=_fam_h(adm))
        r2 = c.delete(f"/api/goals/{gid}", headers=_fam_h(adm))
        check(r1.status_code == 200 and r2.status_code == 200, "families: both are deleted",
              (r1.status_code, r1.text[:150], r2.status_code, r2.text[:150]))
        n = db.sql("SELECT count(*) AS n FROM book_deletions WHERE book_id = %s", book_a)[0]["n"]
        check(n == 2, "families: two book_deletions rows exist", n)

        # B: made on Plus, then the owner's plan ends: read-only, no entries
        owner_b = _person(c, made_users, f"ownerb{tag}")
        set_plan_sql(owner_b["id"], "plus")
        fid_b, _ = _family(c, owner_b, f"ad-fam-b-{tag}", [])
        families.append(fid_b)
        set_plan_sql(owner_b["id"], "free")

        def rows(h, **params):
            r = c.get(base, headers=h, params=params)
            return r.json().get("items", []) if r.status_code == 200 else []

        # ---- the list
        a_rows = rows(ah, search=f"ad-fam-a-{tag}")
        a = a_rows[0] if len(a_rows) == 1 else {}
        check(len(a_rows) == 1 and a.get("id") == fid, "families: search by the family name finds family A only",
              [x.get("name") for x in a_rows])
        o = a.get("owner") or {}
        check(o.get("user_id") == owner["id"] and o.get("name") == f"ownera{tag}" and o.get("email") == owner["email"]
              and o.get("held") is False, "families: the owner's id, name and full e-mail show for an admin", o)
        check(a.get("plan") == "plus" and a.get("read_only") is False and a.get("over_limit") is False
              and a.get("members") == 2 and a.get("placeholders") == 1,
              "families: plan plus, writable, 2 members, 1 placeholder", {k: a.get(k) for k in ("plan", "read_only", "over_limit", "members", "placeholders")})
        check(a.get("entries") == 0 and a.get("last_entry_at") is None,
              "families: the deleted entry is not counted and leaves no last-entry date", (a.get("entries"), a.get("last_entry_at")))
        r = c.post("/api/transactions", headers=_fam_h(adm), json={**entry, "amount": 777, "description": "ad-keep"})
        check(r.status_code == 200, "families: a kept family entry is added", r.text[:200])
        a = (rows(ah, search=f"ad-fam-a-{tag}") or [{}])[0]
        check(a.get("entries") == 1 and a.get("last_entry_at") is not None,
              "families: one entry counted and the newest entry's time shows", (a.get("entries"), a.get("last_entry_at")))
        m_rows = rows(mh, search=f"ad-fam-a-{tag}")
        mo = (m_rows[0].get("owner") if m_rows else None) or {}
        check(mo.get("email") not in (None, owner["email"]) and "\u2022" in (mo.get("email") or ""),
              "families: a moderator sees the owner's e-mail masked", mo.get("email"))
        free_rows = rows(ah, plan="free", search=tag)
        check([x["id"] for x in free_rows] == [fid_b] and free_rows[0].get("read_only") is True
              and free_rows[0].get("plan") == "free", "families: plan=free finds B only and it is read-only",
              [(x["name"], x["plan"]) for x in free_rows])
        check([x["id"] for x in rows(ah, plan="plus", search=tag)] == [fid], "families: plan=plus finds A only")
        check(rows(ah, plan="pro", search=tag) == [], "families: plan=pro finds none of them")
        by_owner = rows(ah, search=f"ownera{tag}")
        check([x["id"] for x in by_owner] == [fid], "families: search by the owner's name finds A",
              [x["name"] for x in by_owner])
        mail_part = owner["email"].split("-")[-1].split("@")[0]
        check(rows(ah, search=mail_part) == [] and rows(mh, search=mail_part) == [] and
              rows(ah, search=owner["email"]) == [] and rows(mh, search=owner["email"]) == [],
              "families: search by the owner's e-mail finds nothing, for admin and moderator")
        page = rows(ah, search=tag, skip=1, limit=1)
        check(len(page) == 1 and rows(ah, search=tag, limit=1)[0]["id"] != page[0]["id"],
              "families: skip and limit page the list")
        check(c.get(base, headers=ah, params={"plan": "gold"}).status_code == 422 and
              c.get(base, headers=ah, params={"limit": 101}).status_code == 422 and
              c.get(base, headers=ah, params={"skip": -1}).status_code == 422,
              "families: a bad plan, limit or skip is 422")

        # ---- the stats
        after = c.get(base + "/stats", headers=ah).json()
        check(after["families"] - before["families"] == 2 and after["deleted_30d"] - before["deleted_30d"] == 2
              and after["read_only"] - before["read_only"] == 1,
              "families: stats +2 families, +2 deleted in 30 days, +1 read-only", (before, after))
        check(after["members"] - before["members"] == 3 and after["placeholders"] - before["placeholders"] == 1,
              "families: stats count active account members and placeholders", (before, after))
        check(c.get(base + "/stats", headers=mh).json() == after, "families: a moderator sees the same stats")
        check(rows(ah, search=f"%{tag}") == [] and rows(ah, search=f"ad-fam-_-{tag}") == []
              and rows(ah, search="\\") == [] and len(rows(ah, search=f"ad-fam-a-{tag}")) == 1,
              "families: % and _ in a search are matched literally (not as wildcards)")

        # ---- a member whose profile name is blank is shown by their e-mail: masked for a moderator
        owner_c = _person(c, made_users, f"ownerc{tag}")
        db.sql("UPDATE users SET name = '' WHERE id = %s", owner_c["id"])
        set_plan_sql(owner_c["id"], "plus")
        fid_c, _ = _family(c, owner_c, f"ad-fam-c-{tag}", [])
        families.append(fid_c)
        inv_email = f"ad-inv-{uuid.uuid4().hex[:8]}@example.com"
        r = c.post("/api/family/invites", headers=owner_c["h"], json={"email": inv_email})
        check(bool(fid_c) and r.status_code in (200, 201), "families: C's blank-named owner sends an invite",
              (fid_c, r.status_code, r.text[:150]))
        dc_admin = c.get(f"{base}/{fid_c}", headers=ah).json()
        dc_mod = c.get(f"{base}/{fid_c}", headers=mh).json()
        check([m["display_name"] for m in dc_admin.get("members") or []] == [owner_c["email"]]
              and [i["invited_by"] for i in dc_admin.get("invites") or []] == [owner_c["email"]],
              "families: an admin sees the blank-named member's e-mail as their name",
              ([m["display_name"] for m in dc_admin.get("members") or []]))
        mod_names = [m["display_name"] for m in dc_mod.get("members") or []] + \
                    [i["invited_by"] for i in dc_mod.get("invites") or []]
        check(len(mod_names) == 2 and all("\u2022" in n and n != owner_c["email"] for n in mod_names)
              and owner_c["email"] not in c.get(f"{base}/{fid_c}", headers=mh).text,
              "families: a moderator sees that name masked (members and invited by)", mod_names)
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role, status) "
               "VALUES (%s, %s, %s, 'placeholder', NULL, 'active')", str(uuid.uuid4()), fid_c, owner_c["email"])
        check(owner_c["email"] not in c.get(f"{base}/{fid_c}", headers=mh).text,
              "families: nor does the e-mail show anywhere else in the detail for a moderator")
        mid_c = db.sql("SELECT id FROM family_members WHERE family_id = %s AND role = 'owner'", fid_c)[0]["id"]
        book_c = db.sql("SELECT id FROM books WHERE family_id = %s", fid_c)[0]["id"]
        db.sql("INSERT INTO book_deletions (id, book_id, item_type, item_id, deleted_by_member_id, title, snapshot) "
               "VALUES (%s, %s, 'entry', 'x', %s, 'ad-t', '{}'::jsonb)", str(uuid.uuid4()), book_c, mid_c)
        dc_mod = c.get(f"{base}/{fid_c}", headers=mh)
        bm_c = (dc_mod.json().get("deletions") or {}).get("by_member") or []
        check(len(bm_c) == 1 and "\u2022" in bm_c[0]["display_name"] and owner_c["email"] not in dc_mod.text,
              "families: and in the deletions by member", bm_c)
        r = c.get(f"{base}/{fid_c}", headers=ah)
        check((r.json().get("deletions") or {}).get("by_member", [{}])[0].get("display_name") == owner_c["email"],
              "families: an admin sees the full name there")
        # the list row: a blank-named owner's name is their e-mail, so it is masked for a moderator
        # (the list reads users.name, so give the owner an e-mail-like name: the "@" masking applies)
        owner_c_name = f"ad-ownername-{tag}@example.com"
        db.sql("UPDATE users SET name = %s WHERE id = %s", owner_c_name, owner_c["id"])
        l_mod = rows(mh, search=f"ad-fam-c-{tag}")
        lo_mod = (l_mod[0].get("owner") if l_mod else None) or {}
        l_adm = rows(ah, search=f"ad-fam-c-{tag}")
        lo_adm = (l_adm[0].get("owner") if l_adm else None) or {}
        check(lo_adm.get("name") == owner_c_name and "\u2022" in (lo_mod.get("name") or "")
              and lo_mod.get("name") != owner_c_name and owner_c_name not in json.dumps(l_mod),
              "families: an e-mail-like owner name in the list is masked for a moderator, in full for an admin",
              (lo_mod, lo_adm))
        check(lo_adm.get("email") == owner_c["email"] and "\u2022" in (lo_mod.get("email") or "")
              and owner_c["email"] not in json.dumps(l_mod),
              "families: the owner's e-mail in the list is masked for a moderator, in full for an admin",
              (lo_mod.get("email"), lo_adm.get("email")))
        # an invite linked to a placeholder named like an e-mail: linked_to is masked for a moderator
        link_mid = str(uuid.uuid4())
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role, status) "
               "VALUES (%s, %s, %s, 'placeholder', NULL, 'active')", link_mid, fid_c, f"ad-link-{tag}@example.com")
        db.sql("UPDATE family_invites SET link_member_id = %s WHERE family_id = %s AND email = %s", link_mid, fid_c, inv_email)
        inv_mod = (c.get(f"{base}/{fid_c}", headers=mh).json().get("invites") or [{}])[0]
        inv_adm = (c.get(f"{base}/{fid_c}", headers=ah).json().get("invites") or [{}])[0]
        check(inv_adm.get("linked_to") == f"ad-link-{tag}@example.com" and "\u2022" in (inv_mod.get("linked_to") or "")
              and f"ad-link-{tag}@example.com" not in c.get(f"{base}/{fid_c}", headers=mh).text,
              "families: an invite's linked_to is masked for a moderator, in full for an admin", (inv_mod, inv_adm))

        # ---- the detail
        d = c.get(f"{base}/{fid}", headers=ah).json()
        fam = d.get("family") or {}
        check(fam.get("id") == fid and fam.get("name") == f"ad-fam-a-{tag}" and fam.get("plan") == "plus"
              and fam.get("read_only") is False and fam.get("over_limit") is False and fam.get("currency"),
              "families: detail family head", fam)
        check(d.get("owner") == {"user_id": owner["id"], "held": False} and
              (c.get(f"{base}/{fid}", headers=mh).json().get("owner") or {}).get("user_id") == owner["id"],
              "families: detail names the owner and says they are not held", d.get("owner"))
        lim = d.get("limits") or {}
        check(lim.get("max_members", 0) > 0 and lim.get("max_placeholders", 0) > 0, "families: detail limits", lim)
        members = d.get("members") or []
        got = sorted((m["kind"], m["role"], m["status"]) for m in members)
        check(got == [("account", "admin", "active"), ("account", "owner", "active"), ("placeholder", None, "active")],
              "families: members with kinds, roles and statuses", got)
        dele = d.get("deletions") or {}
        check(dele.get("days") == 30 and dele.get("total") == 2
              and dele.get("by_type") == {"entry": 1, "move": 0, "goal": 1, "budget": 0}, "families: deletions by kind",
              dele)
        bm = dele.get("by_member") or []
        check(len(bm) == 1 and bm[0].get("display_name") == f"adminmem{tag}" and bm[0].get("count") == 2
              and bm[0].get("member_id") == mids[adm["id"]], "families: deletions by the member who deleted", bm)
        invites = {i["email"]: i for i in d.get("invites") or []}
        check(invites.get(out_email, {}).get("status") == "pending" and invites.get(old_email, {}).get("status") == "expired"
              and sorted(i["status"] for i in invites.values()) == ["accepted", "expired", "pending"],
              "families: invites pending, expired (computed) and accepted", {k: v["status"] for k, v in invites.items()})
        check(invites.get(out_email, {}).get("invited_by") == f"ownera{tag}", "families: the invite shows who sent it",
              invites.get(out_email))
        row = db.sql("SELECT status FROM family_invites WHERE family_id = %s AND email = %s", fid, old_email)
        check(row and row[0]["status"] == "pending", "families: reading wrote nothing (the overdue invite is still pending)", row)
        dm = c.get(f"{base}/{fid}", headers=mh).json()
        shown = [i["email"] for i in dm.get("invites") or []]
        check(len(shown) == 3 and out_email not in shown and old_email not in shown and all("\u2022" in e for e in shown),
              "families: a moderator sees invite e-mails masked", shown)
        check(d.get("ai_cost_month") == 0, "families: no AI cost yet", d.get("ai_cost_month"))
        for cost in (0.25, 0.1):
            db.sql("INSERT INTO ai_usage (id, book_id, feature_type, provider, model_name, estimated_cost_usd) "
                   "VALUES (%s, %s, 'insight', 'openai', 'ad-model', %s)", str(uuid.uuid4()), book_a, cost)
        d2 = c.get(f"{base}/{fid}", headers=ah).json()
        check(abs(d2.get("ai_cost_month", -1) - 0.35) < 1e-9, "families: this month's AI cost of the book", d2.get("ai_cost_month"))
        db.sql("INSERT INTO ai_usage (id, book_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
               "VALUES (%s, %s, 'insight', 'openai', 'ad-model', 5, now() - interval '70 days')", str(uuid.uuid4()), book_a)
        d3 = c.get(f"{base}/{fid}", headers=ah).json()
        check(abs(d3.get("ai_cost_month", -1) - 0.35) < 1e-9, "families: an older month's AI cost is not counted", d3.get("ai_cost_month"))
        db_b = c.get(f"{base}/{fid_b}", headers=ah).json()
        check((db_b.get("family") or {}).get("read_only") is True and (db_b.get("deletions") or {}).get("total") == 0
              and (db_b.get("deletions") or {}).get("by_member") == [], "families: B is read-only with no deletions", db_b.get("family"))

        # ---- nothing secret leaks (Review Focus 5)
        for role in ("admin", "moderator", "super_admin"):
            h = roles[role]
            text = _all_text(c.get(base, headers=h, params={"search": tag}), c.get(base + "/stats", headers=h),
                             c.get(f"{base}/{fid}", headers=h), c.get(f"{base}/{fid_b}", headers=h),
                             c.get(f"/api/admin/users/{owner['id']}", headers=h))
            check("ad-secret-" not in text and "ad-goal-" not in text and not re.search(r"\b12345\b", text)
                  and secret not in text and goal_name not in text,
                  f"families: no deleted item's text or amount in any response ({role})")
            check("ad-keep" not in text and not re.search(r"\b777\b", text),
                  f"families: nor a kept entry's text or amount, nor the person's page ({role})")
            check(not any(f'"{k}"' in text for k in ("title", "snapshot", "description", "amount", "item_id")),
                  f"families: no item field names in any response ({role})")

        # ---- the family on a person's page
        r = c.get(f"/api/admin/users/{owner['id']}", headers=ah)
        check((r.json() or {}).get("family") == {"id": fid, "name": f"ad-fam-a-{tag}", "role": "owner", "members": 2,
                                                  "placeholders": 1}, "families: the owner's page names the family", r.json().get("family"))
        r = c.get(f"/api/admin/users/{adm['id']}", headers=mh)
        check((r.json().get("family") or {}).get("role") == "admin", "families: the member's page shows their role",
              r.json().get("family"))
        r = c.get(f"/api/admin/users/{stranger['id']}", headers=ah)
        check(r.status_code == 200 and r.json().get("family") is None, "families: a person in no family has family null",
              r.text[:200])

        # ---- a held owner: the family stays listed, flagged
        _hold_sql(owner["id"], 0, s_id)
        h_rows = rows(ah, search=f"ad-fam-a-{tag}")
        ho = (h_rows[0].get("owner") if h_rows else None) or {}
        check(len(h_rows) == 1 and ho.get("held") is True, "families: a held owner's family is still listed, owner flagged held",
              h_rows)
        m_held = rows(mh, search=f"ad-fam-a-{tag}")
        mho = (m_held[0].get("owner") if m_held else None) or {}
        check(mho.get("held") is True and mho.get("email") != owner["email"] and "\u2022" in (mho.get("email") or ""),
              "families: a moderator still gets a held owner's e-mail masked", mho)
        rd = c.get(f"{base}/{fid}", headers=ah)
        check(rd.status_code == 200 and (rd.json().get("owner") or {}) == {"user_id": owner["id"], "held": True},
              "families: and its detail opens, saying the owner is held", rd.text[:200])
        _unhold_sql(owner["id"])

        # ---- over the plan's limit (members, then placeholders), the limits read from the detail
        lims = c.get(f"{base}/{fid}", headers=ah).json().get("limits") or {}
        max_members, max_ph = lims.get("max_members", 0), lims.get("max_placeholders", 0)
        check(max_members >= 2 and max_ph >= 1, "families: the plan's limits are read from the detail", lims)
        need = max_members - 2 + 1
        for i in range(need):
            extra = _person(c, made_users, f"extra{i}{tag}", verified=False)
            db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role, status) "
                   "VALUES (%s, %s, %s, %s, 'account', 'member', 'active')", str(uuid.uuid4()), fid, extra["id"],
                   f"extra{i}")
        a = (rows(ah, search=f"ad-fam-a-{tag}") or [{}])[0]
        check(a.get("members") == max_members + 1 and a.get("over_limit") is True,
              "families: more members than the plan allows -> over_limit in the list", (a.get("members"), max_members))
        check((c.get(f"{base}/{fid}", headers=mh).json().get("family") or {}).get("over_limit") is True,
              "families: and in the detail")
        db.sql("DELETE FROM family_members WHERE family_id = %s AND display_name LIKE 'extra%%'", fid)
        a = (rows(ah, search=f"ad-fam-a-{tag}") or [{}])[0]
        check(a.get("members") == 2 and a.get("over_limit") is False, "families: back within the limit", a.get("over_limit"))
        for i in range(max_ph):  # A has 1 placeholder: this makes max_ph + 1
            db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role, status) "
                   "VALUES (%s, %s, %s, 'placeholder', NULL, 'active')", str(uuid.uuid4()), fid, f"ph{i}")
        a = (rows(ah, search=f"ad-fam-a-{tag}") or [{}])[0]
        check(a.get("placeholders") == max_ph + 1 and a.get("over_limit") is True,
              "families: more placeholders than the plan allows -> over_limit too", (a.get("placeholders"), max_ph))
    finally:
        if books:
            db.sql("DELETE FROM ai_usage WHERE book_id = ANY(%s)", books)
        if families:
            db.sql("DELETE FROM families WHERE id = ANY(%s)", families)
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# --------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    k = db.sql("SELECT count(*) AS n FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))[0]["n"]
    fam = db.sql("SELECT count(*) AS n FROM families WHERE name LIKE %s", PREFIX + "fam-%")[0]["n"]
    check(n == 0 and m == 0 and k == 0 and fam == 0,
          "clean: no throwaway users, admins, test currencies or families are left",
          f"users {n}, admins {m}, currencies {k}, families {fam}")


SECTIONS = {"hold": section_hold, "restore": section_restore, "purge": section_purge, "currency": section_currency,
            "families": section_families, "clean": section_clean}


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
