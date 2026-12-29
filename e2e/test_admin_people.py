"""Admin redesign Step 2, Round A: a person (docs/superpowers/specs/2026-12-19-admin-step2-round-a-design.md).

Sections (named on the command line, all by default):
  mask -- a moderator never gets a full email: masked text everywhere, and the users search only finds an email
    when the search text is the whole address.
  signin -- the sign-in card: last sign-in time, reset-code lockout, and the admin unlock.
  fix -- the "Fix it" tools: release a stuck report, write the weekly insight again, send a plan refresh.
  notes -- private notes on a person: who reads, adds, edits and deletes, and what the logs hold.
  tags -- tags on people: the tag list and its management, a person's tags, the list filter and the logs.
  bulk -- one action on several ticked people: messages, plan gifts, extensions and tags; who fails and why.
  csv -- the users list as a CSV file and the matching-people count, with the list's own filters.
  clean -- no throwaway users, admins or families are left; keep this section last.
"""
import asyncio
import json
import os
import sys
import time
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
PREFIX = "ap-"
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
    email, pw = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com", "ap-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"ap {role}", "email": email,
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


def _detail(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return None
    return d if isinstance(d, dict) else {"raw": d}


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
    return db.sql("SELECT admin_email, target_user_email, details FROM admin_action_logs "
                  "WHERE target_user_id = %s AND action = %s", uid, action)


# --------------------------------------------------------------------------------------------------------------- mask
def section_mask():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins, fb_ids, families = [], [], [], []
    saved_settings = None
    ah = None
    try:
        from admin_utils import MASK, email_for, mask_email
        check(MASK == "\u2022\u2022\u2022", "mask: MASK is three bullets")
        pure = {"maung@gmail.com": "ma\u2022\u2022\u2022@gmail.com", "ab@x.com": "a\u2022\u2022\u2022@x.com",
                "a@x.com": "a\u2022\u2022\u2022@x.com", "Ma.Ung+x@Gmail.COM": "Ma\u2022\u2022\u2022@Gmail.COM",
                "no-at-sign": "\u2022\u2022\u2022", "": "", None: None}
        for given, want in pure.items():
            got = mask_email(given)
            check(got == want, f"mask: mask_email({given!r}) is {want!r}", repr(got))
        e = "maung@gmail.com"
        check(email_for("moderator", e) == mask_email(e) and email_for("admin", e) == e
              and email_for("super_admin", e) == e and email_for("weird", e) == mask_email(e),
              "mask: email_for is full for admin and super admin and masked for any other role")

        ah, admin_id = _admin(c, "admin")
        mh, mod_id = _admin(c, "moderator")
        made_admins += [admin_id, mod_id]
        tag = uuid.uuid4().hex[:6]
        name = f"mk{tag}"
        p = _person(c, made_users, name)
        hexpart = p["email"].rsplit("-", 1)[1].split("@")[0]

        def users(h, search):
            r = c.get("/api/admin/users", headers=h, params={"search": search})
            return [u["email"] for u in r.json()] if r.status_code == 200 else None

        r = c.get("/api/admin/users", headers=mh, params={"search": name})
        rows = r.json() if r.status_code == 200 else []
        check([u["email"] for u in rows] == [mask_email(p["email"])] and p["email"] not in r.text,
              "mask: a moderator's users list shows the masked email only", f"{r.status_code} {r.text[:200]}")
        check(users(ah, name) == [p["email"]], "mask: an admin's users list shows the full email")

        check(users(mh, hexpart) == [], "mask: a moderator searching a piece of the email finds nobody",
              str(users(mh, hexpart)))
        check(users(ah, hexpart) == [p["email"]], "mask: an admin searching a piece of the email finds the person")
        check(users(mh, "  " + p["email"].upper() + "  ") == [mask_email(p["email"])],
              "mask: a moderator searching the whole email (upper case, spaces) finds the person, masked",
              str(users(mh, "  " + p["email"].upper() + "  ")))
        check(users(mh, p["email"][:-1]) == [], "mask: the email minus its last character finds nobody (moderator)")

        # Review focus 1: a stored mixed-case address
        mixed = f"{PREFIX}Ma.Ung+{hexpart}@Gmail.COM"
        db.sql("UPDATE users SET email = %s WHERE id = %s", mixed, p["id"])
        want = mask_email(mixed)
        check(want == "ap\u2022\u2022\u2022@Gmail.COM", "mask: the mixed-case address masks to its first two characters",
              want)
        got = users(mh, "  " + mixed.lower() + "  ")
        check(got == [want], "mask: a moderator searching a mixed-case address with spaces finds it, masked", str(got))
        got = users(mh, "  " + mixed.upper() + "  ")
        check(got == [want], "mask: ... in upper case too", str(got))
        check(users(mh, mixed[:-1]) == [], "mask: the mixed-case address minus one character finds nobody")
        check(users(ah, mixed[:-1]) == [mixed], "mask: an admin finds it with a piece of it")
        db.sql("UPDATE users SET email = %s WHERE id = %s", p["email"], p["id"])

        # detail
        r = c.get(f"/api/admin/users/{p['id']}", headers=mh)
        check(r.status_code == 200 and r.json()["email"] == mask_email(p["email"]) and p["email"] not in r.text,
              "mask: a moderator's user detail shows the masked email", f"{r.status_code} {r.text[:200]}")
        r = c.get(f"/api/admin/users/{p['id']}", headers=ah)
        check(r.status_code == 200 and r.json()["email"] == p["email"], "mask: an admin's user detail shows the full email")

        # upgrade request
        r = c.post("/api/plan/upgrade-request", headers=p["h"], json={"plan": "plus"})
        check(r.status_code == 200, "mask: the person asks for an upgrade", f"{r.status_code} {r.text[:200]}")
        r = c.get("/api/admin/upgrade-requests", headers=mh)
        mine = [x for x in (r.json() if r.status_code == 200 else []) if x["user_id"] == p["id"]]
        check(len(mine) == 1 and mine[0]["email"] == mask_email(p["email"]) and p["email"] not in r.text,
              "mask: a moderator's upgrade requests carry the masked email", f"{r.status_code} {mine}")
        r = c.get("/api/admin/upgrade-requests", headers=ah)
        mine = [x for x in (r.json() if r.status_code == 200 else []) if x["user_id"] == p["id"]]
        check(len(mine) == 1 and mine[0]["email"] == p["email"], "mask: an admin's upgrade requests carry the full email")

        # feedback
        fid = str(uuid.uuid4())
        fb_ids.append(fid)
        db.sql("INSERT INTO feedback (id, user_id, category, message, status) "
               "VALUES (%s, %s, 'general', 'hello there', 'pending')", fid, p["id"])
        r = c.get("/api/admin/feedback", headers=mh, params={"limit": 100})
        mine = [x for x in (r.json() if r.status_code == 200 else []) if x["id"] == fid]
        check(len(mine) == 1 and mine[0]["user_email"] == mask_email(p["email"]),
              "mask: a moderator's feedback list carries the masked email", f"{r.status_code} {mine}")
        r = c.get("/api/admin/feedback", headers=ah, params={"limit": 100})
        mine = [x for x in (r.json() if r.status_code == 200 else []) if x["id"] == fid]
        check(len(mine) == 1 and mine[0]["user_email"] == p["email"], "mask: an admin's feedback list carries the full email")

        # AI usage: a person and a family book they own
        db.sql("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
               "VALUES (%s, %s, 'chat', 'gemini', 'm', 1, now())", f"ap-ai-{uuid.uuid4().hex[:10]}", p["id"])
        set_plan_sql(p["id"], "pro", in_days(30))
        r = c.post("/api/family", headers=p["h"], json={"name": f"Mask fam {tag}"})
        fid_family = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
        book = (db.sql("SELECT id FROM books WHERE family_id = %s", fid_family) or [{}])[0].get("id") if fid_family else None
        check(book is not None, "mask: the person creates a family", f"{r.status_code} {r.text[:200]}")
        if fid_family:
            families.append(fid_family)
        if book:
            db.sql("INSERT INTO ai_usage (id, book_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
                   "VALUES (%s, %s, 'weekly_insight', 'gemini', 'm', 1, now())", f"ap-ai-{uuid.uuid4().hex[:10]}", book)

        def usage(h):
            r = c.get("/api/admin/ai-usage/users", headers=h, params={"limit": 100})
            return r.json() if r.status_code == 200 else []
        rows = usage(mh)
        person_rows = [x for x in rows if x["user_id"] == p["id"]]
        book_rows = [x for x in rows if x["book_id"] == book] if book else []
        check(len(person_rows) == 1 and person_rows[0]["user_email"] == mask_email(p["email"]),
              "mask: a moderator's AI usage row for the person carries the masked email", str(person_rows))
        check(len(book_rows) == 1 and book_rows[0]["user_email"] == "Family book \u00b7 owner " + mask_email(p["email"]),
              "mask: ... and the family book's label carries the masked owner email", str(book_rows))
        rows = usage(ah)
        person_rows = [x for x in rows if x["user_id"] == p["id"]]
        book_rows = [x for x in rows if x["book_id"] == book] if book else []
        check(len(person_rows) == 1 and person_rows[0]["user_email"] == p["email"]
              and len(book_rows) == 1 and book_rows[0]["user_email"] == "Family book \u00b7 owner " + p["email"],
              "mask: an admin sees both full", f"{person_rows} {book_rows}")

        # app control testers
        r = c.get("/api/admin/app-control", headers=ah)
        saved_settings = r.json()["settings"] if r.status_code == 200 else None
        if saved_settings is not None:
            body = json.loads(json.dumps(saved_settings))
            body["maintenance"]["testers"] = [p["email"]]
            r = c.put("/api/admin/app-control", headers=ah, json=body)
            check(r.status_code == 200, "mask: an admin sets a tester", f"{r.status_code} {r.text[:200]}")
            r = c.get("/api/admin/app-control", headers=mh)
            testers = r.json()["settings"]["maintenance"]["testers"] if r.status_code == 200 else None
            check(testers == [mask_email(p["email"])], "mask: a moderator sees the testers masked", str(testers))
            r = c.get("/api/admin/app-control", headers=ah)
            testers = r.json()["settings"]["maintenance"]["testers"] if r.status_code == 200 else None
            check(testers == [p["email"]], "mask: an admin sees the testers in full", str(testers))
            r = c.get("/api/admin/app-control", headers=mh)
            again = c.get("/api/admin/app-control", headers=ah).json()["settings"]["maintenance"]["testers"]
            check(again == [p["email"]], "mask: masking a moderator's copy does not change the stored settings",
                  str(again))
    finally:
        if saved_settings is not None and ah is not None:
            c.put("/api/admin/app-control", headers=ah, json=saved_settings)
        if fb_ids:
            db.sql("DELETE FROM feedback WHERE id = ANY(%s)", fb_ids)
        for f in families:
            db.sql("DELETE FROM ai_usage WHERE book_id IN (SELECT id FROM books WHERE family_id = %s)", f)
            db.sql("DELETE FROM families WHERE id = %s", f)
        if made_users:
            db.sql("DELETE FROM ai_usage WHERE user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------- signin
def section_signin():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        ah, a1 = _admin(c, "admin")
        mh, a2 = _admin(c, "moderator")
        made_admins.extend([a1, a2])
        p = _person(c, made_users, "signin")
        now = datetime.now(UTC)

        def last_in(uid):
            return db.sql("SELECT last_sign_in_at AS t FROM users WHERE id = %s", uid)[0]["t"]

        t = last_in(p["id"])
        check(t is not None and abs((now - t).total_seconds()) < 60, "signin: a sign-in records the time", str(t))
        c.post("/api/auth/login", json={"email": p["email"], "password": "wrong-password"})
        check(last_in(p["id"]) == t, "signin: a wrong password leaves it unchanged")
        c.post("/api/auth/renew-session", headers=p["h"])
        check(last_in(p["id"]) == t, "signin: renewing the session leaves it unchanged")
        q = _person(c, made_users, "signin-unv", verified=False)
        r = c.post("/api/auth/login", json={"email": q["email"], "password": PW})
        check(r.status_code == 403 and last_in(q["id"]) is None, "signin: an unverified person's login leaves it NULL",
              f"{r.status_code} {last_in(q['id'])}")

        import test_api as tapi
        r = c.get("/api/auth/verify-email", params={"email": q["email"], "token": tapi.make_old_link(q["email"])})
        check(r.status_code == 200 and db.sql("SELECT is_verified FROM users WHERE id = %s", q["id"])[0]["is_verified"]
              and last_in(q["id"]) is None, "signin: verifying the email with an old link does not count as a sign-in",
              f"{r.status_code} {last_in(q['id'])}")
        q2 = _person(c, made_users, "signin-code", verified=False)
        r = tapi.verify_with_code(q2["email"], PW, tapi.current_verify_code(q2["email"]))
        t = last_in(q2["id"])
        check(r.status_code == 200 and t is not None and abs((datetime.now(UTC) - t).total_seconds()) < 60,
              "signin: verifying the email with the code signs in, and records the time", f"{r.status_code} {t}")
        s = _person(c, made_users, "signin-susp")
        before = last_in(s["id"])
        r = c.post(f"/api/admin/users/{s['id']}/suspend", headers=ah, json={"reason": "test"})
        r2 = c.post("/api/auth/login", json={"email": s["email"], "password": PW})
        check(r.status_code == 200 and r2.status_code == 423 and last_in(s["id"]) == before,
              "signin: a suspended person's login leaves it unchanged", f"{r.status_code} {r2.status_code}")

        stored_verified = db.sql("SELECT verified_at FROM users WHERE id = %s", p["id"])[0]["verified_at"]
        for who, h in (("moderator", mh), ("admin", ah)):
            r = c.get(f"/api/admin/users/{p['id']}", headers=h)
            si = r.json().get("sign_in") if r.status_code == 200 else None
            iso = lambda d: d.astimezone(UTC) if d else None
            ok = (si is not None and si["is_verified"] is True and si["reset_locked_until"] is None
                  and si["last_sign_in_at"] is not None
                  and iso(datetime.fromisoformat(si["last_sign_in_at"].replace("Z", "+00:00"))) == iso(last_in(p["id"]))
                  and (stored_verified is None) == (si["verified_at"] is None))
            check(ok, f"signin: a {who} sees the sign-in card", str(si))

        r = c.post(f"/api/admin/users/{p['id']}/reset-code", headers=ah)
        check(r.status_code == 200, "signin: an admin sends a reset code", f"{r.status_code} {r.text[:200]}")
        db.sql("UPDATE password_resets SET locked_until = now() + interval '30 minutes', attempts = 5, "
               "attempts_since = now() WHERE user_id = %s", p["id"])
        locked = db.sql("SELECT locked_until FROM password_resets WHERE user_id = %s", p["id"])[0]["locked_until"]
        si = c.get(f"/api/admin/users/{p['id']}", headers=ah).json().get("sign_in") or {}
        got = si.get("reset_locked_until")
        check(got is not None and datetime.fromisoformat(got.replace("Z", "+00:00")).astimezone(UTC)
              == locked.astimezone(UTC), "signin: the detail shows the lock time", str(si))

        r = c.post(f"/api/admin/users/{p['id']}/unlock-reset-codes", headers=mh)
        check(r.status_code == 403, "signin: a moderator cannot unlock", str(r.status_code))
        row = db.sql("SELECT attempts, locked_until FROM password_resets WHERE user_id = %s", p["id"])[0]
        check(row["locked_until"] is not None and row["attempts"] == 5,
              "signin: after the moderator's 403 the lock is still there", str(row))
        r = c.post(f"/api/admin/users/{p['id']}/unlock-reset-codes", headers=ah)
        check(r.status_code == 200 and r.json() == {"unlocked": True}, "signin: an admin unlocks",
              f"{r.status_code} {r.text[:200]}")
        row = db.sql("SELECT locked_until, attempts, attempts_since FROM password_resets WHERE user_id = %s",
                     p["id"])[0]
        check(row["locked_until"] is None and row["attempts_since"] is None and row["attempts"] == 0,
              "signin: the lock, attempts and window are cleared", str(row))
        check(len(_logs(p["id"], "user_reset_codes_unlocked")) == 1, "signin: the unlock is logged once")
        r = c.post(f"/api/admin/users/{p['id']}/reset-code", headers=ah)
        check(r.status_code == 200, "signin: a new code can be sent right after (limiter forgotten)",
              f"{r.status_code} {r.text[:200]}")

        r = c.post(f"/api/admin/users/{p['id']}/unlock-reset-codes", headers=ah)
        check(r.status_code == 409 and _detail(r).get("code") == "not_locked", "signin: a second unlock is not_locked",
              f"{r.status_code} {r.text[:200]}")
        db.sql("UPDATE password_resets SET locked_until = now() - interval '1 minute' WHERE user_id = %s", p["id"])
        si = c.get(f"/api/admin/users/{p['id']}", headers=ah).json().get("sign_in") or {}
        check(si.get("reset_locked_until") is None, "signin: a lock in the past shows as none", str(si))
        r = c.post(f"/api/admin/users/{p['id']}/unlock-reset-codes", headers=ah)
        check(r.status_code == 409 and _detail(r).get("code") == "not_locked", "signin: a past lock is not_locked",
              f"{r.status_code}")
        db.sql("DELETE FROM password_resets WHERE user_id = %s", p["id"])
        r = c.post(f"/api/admin/users/{p['id']}/unlock-reset-codes", headers=ah)
        check(r.status_code == 409 and _detail(r).get("code") == "not_locked", "signin: no row is not_locked",
              f"{r.status_code}")
        r = c.post(f"/api/admin/users/{uuid.uuid4()}/unlock-reset-codes", headers=ah)
        check(r.status_code == 404, "signin: an unknown person is 404", str(r.status_code))
    finally:
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- trial
def _iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def section_trial():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        ah, a1 = _admin(c, "admin")
        mh, a2 = _admin(c, "moderator")
        made_admins.extend([a1, a2])
        p = _person(c, made_users, "trial")
        uid = p["id"]
        tok = f"ap-tok-{uuid.uuid4().hex}"
        _add_device(uid, tok)
        set_plan_sql(uid, "plus", in_days(5), trial=True)
        db.sql("UPDATE plan_periods SET reminder_soon_at = now(), reminder_last_at = now() "
               "WHERE user_id = %s AND ended_at IS NULL", uid)
        before = db.sql("SELECT id, ends_at FROM plan_periods WHERE user_id = %s AND ended_at IS NULL", uid)[0]
        n_periods = db.sql("SELECT count(*) AS n FROM plan_periods WHERE user_id = %s", uid)[0]["n"]
        pushes = _pushes_to(tok)

        r = c.post(f"/api/admin/users/{uid}/trial-days", headers=ah, json={"days": 14, "reason": "  helped us test  "})
        check(r.status_code == 200, "trial: an admin gives 14 more days", f"{r.status_code} {r.text[:200]}")
        body = r.json() if r.status_code == 200 else {}
        row = db.sql("SELECT id, source, ends_at, ended_at, reminder_soon_at, reminder_last_at FROM plan_periods "
                     "WHERE user_id = %s AND ended_at IS NULL", uid)
        row = row[0] if row else {}
        check(row.get("id") == before["id"] and row.get("source") == "trial" and row.get("ended_at") is None
              and abs((row["ends_at"] - before["ends_at"]).total_seconds() - 14 * 86400) < 1,
              "trial: the same period ends 14 days later", str(row))
        check(row.get("reminder_soon_at") is None and row.get("reminder_last_at") is None,
              "trial: both reminder stamps are cleared", str(row))
        check(db.sql("SELECT count(*) AS n FROM payments WHERE user_id = %s", uid)[0]["n"] == 0
              and db.sql("SELECT count(*) AS n FROM plan_periods WHERE user_id = %s", uid)[0]["n"] == n_periods,
              "trial: no payment and no new period")
        check(body.get("devices") == 1 and "trial_ends_at" in body and "previous_ends_at" in body
              and abs((_iso(body["trial_ends_at"]) - row["ends_at"]).total_seconds()) < 1
              and abs((_iso(body["previous_ends_at"]) - before["ends_at"]).total_seconds()) < 1,
              "trial: the answer has both dates and the device count", str(body))
        d = c.get(f"/api/admin/users/{uid}", headers=ah).json()
        check(d.get("trial_ends_at") and abs((_iso(d["trial_ends_at"]) - row["ends_at"]).total_seconds()) < 1
              and d.get("effective_plan") == "plus", "trial: the detail shows the new end and Plus",
              str({k: d.get(k) for k in ("trial_ends_at", "effective_plan")}))
        check(_pushes_to(tok) == pushes + 1, "trial: one silent refresh went to the device",
              f"{pushes} -> {_pushes_to(tok)}")
        logs = _logs(uid, "user_trial_extended")
        det = logs[0]["details"] if len(logs) == 1 else ""
        check(len(logs) == 1 and before["ends_at"].astimezone(UTC).isoformat()[:19] in det
              and row["ends_at"].astimezone(UTC).isoformat()[:19] in det and "helped us test" in det
              and "+14 days" in det, "trial: logged once with both dates and the reason", str(logs))

        r = c.post(f"/api/admin/users/{uid}/trial-days", headers=ah, json={"days": 7})
        end2 = db.sql("SELECT ends_at FROM plan_periods WHERE user_id = %s AND ended_at IS NULL", uid)[0]["ends_at"]
        check(r.status_code == 200 and abs((end2 - before["ends_at"]).total_seconds() - 21 * 86400) < 1,
              "trial: two extensions add up (21 days)", f"{r.status_code}")

        set_plan_sql(uid, "plus", in_days(-1), trial=True)
        lapsed = db.sql("SELECT ends_at FROM plan_periods WHERE user_id = %s AND ended_at IS NULL", uid)[0]["ends_at"]
        r = c.post(f"/api/admin/users/{uid}/trial-days", headers=ah, json={"days": 7})
        same = db.sql("SELECT ends_at FROM plan_periods WHERE user_id = %s AND ended_at IS NULL", uid)[0]["ends_at"]
        check(r.status_code == 409 and _detail(r).get("code") == "no_trial" and same == lapsed,
              "trial: a trial past its end is no_trial and unchanged", f"{r.status_code} {r.text[:200]}")

        set_plan_sql(uid, "free")
        r = c.post(f"/api/admin/users/{uid}/trial-days", headers=ah, json={"days": 7})
        check(r.status_code == 409 and _detail(r).get("code") == "no_trial", "trial: a free person is no_trial",
              f"{r.status_code}")
        set_plan_sql(uid, "plus", in_days(30))
        r = c.post(f"/api/admin/users/{uid}/trial-days", headers=ah, json={"days": 7})
        check(r.status_code == 409 and _detail(r).get("code") == "no_trial", "trial: an admin plan is no_trial",
              f"{r.status_code}")

        set_plan_sql(uid, "plus", in_days(5), trial=True)
        for bad in ({"days": 0}, {"days": 91}, {"days": "x"}, {}, {"days": 5, "reason": "x" * 201}):
            r = c.post(f"/api/admin/users/{uid}/trial-days", headers=ah, json=bad)
            check(r.status_code == 422, f"trial: {str(bad)[:30]} is refused", str(r.status_code))
        r = c.post(f"/api/admin/users/{uid}/trial-days", headers=mh, json={"days": 7})
        check(r.status_code == 403, "trial: a moderator cannot", str(r.status_code))
        r = c.post(f"/api/admin/users/{uuid.uuid4()}/trial-days", headers=ah, json={"days": 7})
        check(r.status_code == 404, "trial: an unknown person is 404", str(r.status_code))
    finally:
        _cleanup(made_users, made_admins)


# ---------------------------------------------------------------------------------------------------------------- fix
def _book_of(uid):
    return db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]


def _pending_report(book, minutes_old, counted_for=None, family=False):
    """A pending custom report `minutes_old` minutes old holding one counted use of `counted_for` (a counter row with
    used = 3 is made for them). Returns its id."""
    rid = str(uuid.uuid4())
    key = ["insight_custom", "month", "2026-12-01"] + ([counted_for] if family else [])
    db.sql("INSERT INTO custom_insights (id, book_id, start_date, end_date, status, counter_keys, created_at) "
           "VALUES (%s, %s, '2026-12-01', '2026-12-07', 'pending', %s::jsonb, now() - %s * interval '1 minute')",
           rid, book, json.dumps([key]), minutes_old)
    return rid


def _used(uid):
    rows = db.sql("SELECT used FROM usage_counters WHERE user_id = %s AND feature = 'insight_custom' "
                  "AND period_start = '2026-12-01'", uid)
    return rows[0]["used"] if rows else None


def _set_used(uid, n):
    db.sql("INSERT INTO usage_counters (user_id, feature, period, period_start, used) "
           "VALUES (%s, 'insight_custom', 'month', '2026-12-01', %s) "
           "ON CONFLICT (user_id, feature, period, period_start) DO UPDATE SET used = EXCLUDED.used", uid, n)


def _push_types(token):
    """The "type" of every message sent to the device, oldest first."""
    out = []
    if os.path.exists(OUTBOX):
        for line in open(OUTBOX, encoding="utf-8"):
            if '"fcm_send"' in line:
                rec = json.loads(line)
                if rec.get("token") == token:
                    out.append((rec.get("data") or {}).get("type"))
    return out


def section_fix():
    import threading
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins, families = [], [], []
    try:
        ah, a1 = _admin(c, "admin")
        mh, a2 = _admin(c, "moderator")
        made_admins.extend([a1, a2])
        p = _person(c, made_users, "fix")
        uid, book = p["id"], _book_of(p["id"])
        rel = lambda h, u=uid: c.post(f"/api/admin/users/{u}/fix/release-stuck-report", headers=h)

        # --- release a stuck report
        r = rel(ah)
        check(r.status_code == 409 and _detail(r).get("code") == "nothing_stuck", "fix: no pending report is nothing_stuck",
              f"{r.status_code} {r.text[:200]}")
        young = _pending_report(book, 2)
        r = rel(ah)
        st = db.sql("SELECT status FROM custom_insights WHERE id = %s", young)[0]["status"]
        check(r.status_code == 409 and _detail(r).get("code") == "nothing_stuck" and st == "pending",
              "fix: a report 2 minutes old is nothing_stuck and stays pending", f"{r.status_code} {st}")
        d = c.get(f"/api/admin/users/{uid}", headers=ah).json()
        created = db.sql("SELECT created_at FROM custom_insights WHERE id = %s", young)[0]["created_at"]
        since = (d.get("fix") or {}).get("stuck_report_since")
        check(since is not None and abs((_iso(since) - created).total_seconds()) < 1,
              "fix: the detail shows when the pending report began", str(d.get("fix")))
        db.sql("DELETE FROM custom_insights WHERE id = %s", young)

        old = _pending_report(book, 10)
        _set_used(uid, 3)
        notes = db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND type = 'custom_insight_failed'",
                       uid)[0]["n"]
        r = rel(ah)
        row = db.sql("SELECT status, completed_at FROM custom_insights WHERE id = %s", old)[0]
        check(r.status_code == 200 and r.json() == {"released": 1} and row["status"] == "failed"
              and row["completed_at"] is not None, "fix: a report 10 minutes old is released (failed, completed)",
              f"{r.status_code} {r.text[:200]} {row}")
        check(_used(uid) == 2, "fix: its counted use is given back", str(_used(uid)))
        n2 = db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND type = 'custom_insight_failed'",
                    uid)[0]["n"]
        check(n2 == notes + 1, "fix: the person gets a 'not created' notice", f"{notes} -> {n2}")
        logs = _logs(uid, "user_stuck_report_released")
        check(len(logs) == 1 and logs[0]["details"] == "1 report(s)", "fix: the release is logged once", str(logs))
        r = rel(ah)
        check(r.status_code == 409 and _detail(r).get("code") == "nothing_stuck", "fix: releasing again is nothing_stuck",
              f"{r.status_code}")
        check(c.get(f"/api/admin/users/{uid}", headers=ah).json().get("fix", {}).get("stuck_report_since") is None,
              "fix: the detail shows nothing stuck afterwards")

        # --- a family book's report: only the ones the person asked for
        set_plan_sql(uid, "pro", in_days(30))
        r = c.post("/api/family", headers=p["h"], json={"name": f"Fix fam {uuid.uuid4().hex[:6]}"})
        fam = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
        check(fam is not None, "fix: the person creates a family", f"{r.status_code} {r.text[:200]}")
        if fam:
            families.append(fam)
            fbook = db.sql("SELECT id FROM books WHERE family_id = %s", fam)[0]["id"]
            other = _person(c, made_users, "fix-other")
            theirs = _pending_report(fbook, 10, counted_for=other["id"], family=True)
            r = rel(ah)
            st = db.sql("SELECT status FROM custom_insights WHERE id = %s", theirs)[0]["status"]
            check(r.status_code == 409 and st == "pending", "fix: another member's family report is left alone",
                  f"{r.status_code} {st}")
            db.sql("DELETE FROM custom_insights WHERE id = %s", theirs)
            mine = _pending_report(fbook, 10, counted_for=uid, family=True)
            _set_used(uid, 3)
            r = rel(ah)
            st = db.sql("SELECT status FROM custom_insights WHERE id = %s", mine)[0]["status"]
            check(r.status_code == 200 and r.json() == {"released": 1} and st == "failed" and _used(uid) == 2,
                  "fix: a family report the person asked for is released and given back",
                  f"{r.status_code} {r.text[:100]} {st} {_used(uid)}")
        check(rel(mh).status_code == 403, "fix: a moderator cannot release")
        check(c.post(f"/api/admin/users/{uuid.uuid4()}/fix/release-stuck-report", headers=ah).status_code == 404,
              "fix: releasing for an unknown person is 404")

        # --- write the weekly insight again
        q = _person(c, made_users, "fix-ins")
        qid, qbook = q["id"], _book_of(q["id"])
        set_plan_sql(qid, "plus", in_days(30))
        regen = lambda h, u=qid: c.post(f"/api/admin/users/{u}/fix/regenerate-insight", headers=h)
        acc = c.post("/api/accounts", headers=q["h"], json={"name": "A1", "kind": "cash", "currency": "usd",
                                                            "opening_balance": 0}).json()["id"]
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("Asia/Yangon")).date()  # the app's weeks are Yangon weeks, not UTC ones
        wed = today - timedelta(days=today.weekday()) - timedelta(days=7) + timedelta(days=2)
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'outflow', (SELECT id FROM categories LIMIT 1), 12, 'usd', %s, %s)",
               str(uuid.uuid4()), qbook, datetime(wed.year, wed.month, wed.day, 12, 0), acc)
        spent = lambda: db.sql("SELECT coalesce(sum(used), 0) AS n FROM usage_counters WHERE user_id = %s "
                               "AND feature = 'insight_weekly'", qid)[0]["n"]
        used0 = spent()
        ai_rows = lambda: db.sql("SELECT count(*) AS n FROM ai_usage WHERE user_id = %s", qid)[0]["n"]
        ai0 = ai_rows()
        r = regen(ah)
        check(r.status_code == 202 and r.json().get("queued") is True and r.json().get("retry_at"),
              "fix: an admin starts the weekly insight again (202)", f"{r.status_code} {r.text[:200]}")
        row = None
        for _ in range(60):
            rows = db.sql("SELECT generated_at, is_placeholder FROM insights WHERE book_id = %s AND insight_type = 'weekly' "
                          "AND NOT is_placeholder ORDER BY generated_at DESC", qbook)
            if rows:
                row = rows[0]
                break
            time.sleep(0.5)
        check(row is not None, "fix: a new real weekly insight is written within 30 seconds",
              str(db.sql("SELECT count(*) AS n FROM insights WHERE book_id = %s", qbook)))
        check(spent() == used0, "fix: the person's weekly allowance is not used", f"{used0} -> {spent()}")
        check(ai_rows() > ai0, "fix: the AI cost is recorded on the person", f"{ai0} -> {ai_rows()}")
        logs = db.sql("SELECT timestamp FROM admin_action_logs WHERE target_user_id = %s AND action = %s", qid,
                      "user_insight_regenerated")
        check(len(logs) == 1, "fix: the rewrite is logged once", str(logs))
        d = c.get(f"/api/admin/users/{qid}", headers=ah).json().get("fix") or {}
        check(row is not None and d.get("weekly_insight_at") and abs((_iso(d["weekly_insight_at"]) - row["generated_at"]).total_seconds()) < 1
              and logs and d.get("insight_regenerate_after")
              and abs((_iso(d["insight_regenerate_after"]) - logs[0]["timestamp"]).total_seconds() - 86400) < 1,
              "fix: the detail shows the insight time and the 24 hour limit", str(d))
        r = regen(ah)
        check(r.status_code == 409 and _detail(r).get("code") == "too_soon"
              and _detail(r).get("retry_at") and abs((_iso(_detail(r)["retry_at"]) - _iso(d["insight_regenerate_after"])).total_seconds()) < 1,
              "fix: a second rewrite is too_soon with the same retry time", f"{r.status_code} {r.text[:200]}")
        check(regen(mh).status_code == 403, "fix: a moderator cannot rewrite")
        check(c.post(f"/api/admin/users/{uuid.uuid4()}/fix/regenerate-insight", headers=ah).status_code == 404,
              "fix: rewriting for an unknown person is 404")

        # Review focus 2: two at once
        z = _person(c, made_users, "fix-race")
        set_plan_sql(z["id"], "plus", in_days(30))
        codes = []

        def press():
            with httpx.Client(base_url=BASE, timeout=60) as cc:
                codes.append(cc.post(f"/api/admin/users/{z['id']}/fix/regenerate-insight", headers=ah).status_code)
        ts = [threading.Thread(target=press) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        time.sleep(1)
        check(sorted(codes) == [202, 409], "fix: two rewrites at once give one 202 and one 409", str(codes))
        check(len(_logs(z["id"], "user_insight_regenerated")) == 1, "fix: ... and one log row")

        # the plan lock and the cost cap hold; no book
        fr = _person(c, made_users, "fix-free")
        r = c.post(f"/api/admin/users/{fr['id']}/fix/regenerate-insight", headers=ah)
        check(r.status_code == 409 and _detail(r).get("code") == "plan_locked"
              and not _logs(fr["id"], "user_insight_regenerated"),
              "fix: a Free person is plan_locked and nothing is logged", f"{r.status_code} {r.text[:200]}")
        cp = _person(c, made_users, "fix-cap")
        set_plan_sql(cp["id"], "plus", in_days(30))
        db.sql("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
               "VALUES (%s, %s, 'chat', 'gemini', 'm', 100000, now())", f"ap-ai-{uuid.uuid4().hex[:10]}", cp["id"])
        r = c.post(f"/api/admin/users/{cp['id']}/fix/regenerate-insight", headers=ah)
        check(r.status_code == 409 and _detail(r).get("code") == "cost_cap" and not _logs(cp["id"], "user_insight_regenerated"),
              "fix: a person at the monthly cost cap is cost_cap and nothing is logged", f"{r.status_code} {r.text[:200]}")
        nb = _person(c, made_users, "fix-nobook")
        set_plan_sql(nb["id"], "plus", in_days(30))
        try:
            db.sql("DELETE FROM books WHERE person_id = %s", nb["id"])
            r = c.post(f"/api/admin/users/{nb['id']}/fix/regenerate-insight", headers=ah)
            check(r.status_code == 409 and _detail(r).get("code") == "no_book" and not _logs(nb["id"], "user_insight_regenerated"),
                  "fix: a person with no book is no_book and nothing is logged", f"{r.status_code} {r.text[:200]}")
        except Exception as e:  # noqa: BLE001
            check(False, "fix: no_book setup", repr(e))

        # a report whose job is still alive here is never released (in-process: the stub's own task set is not reachable)
        sr = _person(c, made_users, "fix-running")
        sbook = _book_of(sr["id"])
        rid = _pending_report(sbook, 10)

        async def running_case():
            import custom_insights_service as cis
            task = asyncio.get_running_loop().create_task(asyncio.sleep(30))
            task.set_name(f"custom-insight-{rid}")
            cis._running_reports.add(task)
            try:
                try:
                    await cis.release_stuck_for(sr["id"], datetime.now(UTC))
                    return "released"
                except cis.ReportStillRunning:
                    return "still_running"
            finally:
                cis._running_reports.discard(task)
                task.cancel()
        res = _backend_async(running_case)
        st = db.sql("SELECT status FROM custom_insights WHERE id = %s", rid)[0]["status"]
        check(res == "still_running" and st == "pending", "fix: a report whose job is alive is still_running, untouched",
              f"{res} {st}")

        # suspended / reports paused
        s = _person(c, made_users, "fix-susp")
        c.post(f"/api/admin/users/{s['id']}/suspend", headers=ah, json={"reason": "test"})
        r = c.post(f"/api/admin/users/{s['id']}/fix/regenerate-insight", headers=ah)
        check(r.status_code == 409 and _detail(r).get("code") == "user_suspended",
              "fix: a suspended person is user_suspended", f"{r.status_code} {r.text[:200]}")
        check(not _logs(s["id"], "user_insight_regenerated"), "fix: ... and nothing is logged")
        r = c.get("/api/admin/app-control", headers=ah)
        saved = r.json()["settings"] if r.status_code == 200 else None
        if saved is not None:
            try:
                body = json.loads(json.dumps(saved))
                body["switches"]["reports"]["paused"] = True
                r = c.put("/api/admin/app-control", headers=ah, json=body)
                w = _person(c, made_users, "fix-paused")
                r2 = c.post(f"/api/admin/users/{w['id']}/fix/regenerate-insight", headers=ah)
                check(r.status_code == 200 and r2.status_code == 409 and _detail(r2).get("code") == "reports_paused",
                      "fix: paused reports are reports_paused", f"{r.status_code} {r2.status_code} {r2.text[:200]}")
            finally:
                c.put("/api/admin/app-control", headers=ah, json=saved)
        else:
            check(False, "fix: read app control", str(r.status_code))

        # --- refresh the plan
        t1, t2 = f"ap-tok-{uuid.uuid4().hex}", f"ap-tok-{uuid.uuid4().hex}"
        f = _person(c, made_users, "fix-refresh")
        fid = f["id"]
        refresh = lambda h, u=fid: c.post(f"/api/admin/users/{u}/fix/refresh-plan", headers=h)
        r = refresh(ah)
        check(r.status_code == 200 and r.json() == {"devices": 0}, "fix: a person with no device gets {devices: 0}",
              f"{r.status_code} {r.text[:200]}")
        check(len(_logs(fid, "user_plan_refresh_sent")) == 1, "fix: ... and it is logged")
        _add_device(fid, t1)
        _add_device(fid, t2)
        b1, b2 = len(_push_types(t1)), len(_push_types(t2))
        r = refresh(ah)
        check(r.status_code == 200 and r.json() == {"devices": 2}, "fix: two devices give {devices: 2}",
              f"{r.status_code} {r.text[:200]}")
        check(_push_types(t1)[b1:] == ["subscription_updated"] and _push_types(t2)[b2:] == ["subscription_updated"],
              "fix: each device got one silent subscription_updated", f"{_push_types(t1)[b1:]} {_push_types(t2)[b2:]}")
        logs = _logs(fid, "user_plan_refresh_sent")
        check(sorted(x["details"] for x in logs) == ["0 devices", "2 devices"], "fix: the refresh is logged", str(logs))
        check(refresh(mh).status_code == 403, "fix: a moderator cannot refresh")
        check(c.post(f"/api/admin/users/{uuid.uuid4()}/fix/refresh-plan", headers=ah).status_code == 404,
              "fix: refreshing an unknown person is 404")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        if made_users:
            db.sql("DELETE FROM ai_usage WHERE user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------- notes
def section_notes():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        ah, a_id = _admin(c, "admin")
        oh, o_id = _admin(c, "admin")
        sh, s_id = _admin(c, "super_admin")
        mh, m_id = _admin(c, "moderator")
        made_admins += [a_id, o_id, s_id, m_id]
        p = _person(c, made_users, "notes")
        uid = p["id"]
        url = f"/api/admin/users/{uid}/notes"
        a_email = db.sql("SELECT email FROM admins WHERE id = %s", a_id)[0]["email"]

        r = c.post(url, headers=ah, json={"body": "  hello  "})
        n1 = r.json() if r.status_code == 201 else {}
        check(r.status_code == 201 and n1.get("body") == "hello" and n1.get("admin_email") == a_email
              and n1.get("mine") is True and n1.get("edited_at") is None and n1.get("user_id") == uid,
              "notes: adding trims the text and records the author", f"{r.status_code} {r.text[:200]}")
        for bad in ("", "   ", "x" * 2001):
            r = c.post(url, headers=ah, json={"body": bad})
            check(r.status_code == 422, f"notes: a body of {len(bad)} characters is 422", str(r.status_code))
        r = c.post(url, headers=ah, json={"body": "x" * 2000})
        check(r.status_code == 201, "notes: exactly 2000 characters is accepted", str(r.status_code))
        r = c.post(url, headers=ah, json={"body": "hi", "extra": 1})
        check(r.status_code == 422, "notes: an unknown field is 422", str(r.status_code))
        my = "\u1019\u103e\u1010\u103a\u1005\u102f \u1041"
        r = c.post(url, headers=ah, json={"body": my})
        n2 = r.json() if r.status_code == 201 else {}
        got = [x["body"] for x in c.get(url, headers=ah).json().get("items", [])]
        check(r.status_code == 201 and my in got, "notes: Myanmar text reads back equal", str(got)[:200])
        check(got[0] == my and got[-1] == "hello", "notes: the list is newest first", str([g[:10] for g in got]))

        r = c.get(url, headers=mh)
        items = r.json().get("items", []) if r.status_code == 200 else []
        check(r.status_code == 200 and len(items) == 3 and all(i["mine"] is False for i in items),
              "notes: a moderator reads the notes, none of them mine", f"{r.status_code} {r.text[:200]}")
        check(c.post(url, headers=mh, json={"body": "no"}).status_code == 403, "notes: a moderator cannot add")

        r = c.patch(f"/api/admin/notes/{n1['id']}", headers=ah, json={"body": " changed "})
        check(r.status_code == 200 and r.json().get("body") == "changed" and r.json().get("edited_at"),
              "notes: the author edits and edited_at is set", f"{r.status_code} {r.text[:200]}")
        check(c.patch(f"/api/admin/notes/{n1['id']}", headers=ah, json={"body": " "}).status_code == 422,
              "notes: an empty edit is 422")
        r = c.patch(f"/api/admin/notes/{n1['id']}", headers=oh, json={"body": "mine now"})
        check(r.status_code == 403 and _detail(r).get("code") == "not_author",
              "notes: another admin cannot edit", f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/admin/notes/{n1['id']}", headers=oh)
        check(r.status_code == 403 and _detail(r).get("code") == "not_author",
              "notes: another admin cannot delete", f"{r.status_code} {r.text[:200]}")
        check(c.patch(f"/api/admin/notes/{n1['id']}", headers=sh, json={"body": "x"}).status_code == 403,
              "notes: a super admin cannot edit someone else's note")
        check(c.delete(f"/api/admin/notes/{n1['id']}", headers=mh).status_code == 403,
              "notes: a moderator cannot delete")
        r = c.delete(f"/api/admin/notes/{n1['id']}", headers=sh)
        check(r.status_code == 200 and r.json() == {"deleted": True}, "notes: a super admin deletes another's note",
              f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/admin/notes/{n2['id']}", headers=ah)
        check(r.status_code == 200, "notes: the author deletes their own", str(r.status_code))
        ghost = str(uuid.uuid4())
        check(c.patch(f"/api/admin/notes/{ghost}", headers=ah, json={"body": "x"}).status_code == 404
              and c.delete(f"/api/admin/notes/{ghost}", headers=ah).status_code == 404,
              "notes: an unknown note is 404 for PATCH and DELETE")
        check(c.get(f"/api/admin/users/{ghost}/notes", headers=ah).status_code == 404
              and c.post(f"/api/admin/users/{ghost}/notes", headers=ah, json={"body": "x"}).status_code == 404,
              "notes: an unknown person is 404 for GET and POST")

        for action, n in (("user_note_added", 3), ("user_note_edited", 1), ("user_note_deleted", 2)):
            check(len(_logs(uid, action)) == n, f"notes: {action} is logged {n} time(s)", str(len(_logs(uid, action))))
        named = [x["target_user_email"] for a in ("user_note_added", "user_note_edited", "user_note_deleted")
                 for x in _logs(uid, a)]
        check(len(named) == 6 and all(e == p["email"] for e in named),
              "notes: every note log row names the person (their real email)", str(named))
        texts = ("hello", "changed", my, "x" * 50)
        leaked = [x["details"] for a in ("user_note_added", "user_note_edited", "user_note_deleted")
                  for x in _logs(uid, a) if any(t in (x["details"] or "") for t in texts)]
        check(not leaked, "notes: no log line holds a note's text", str(leaked))

        # the author is deleted: the note stays, the name goes, the email snapshot stays
        r = c.post(url, headers=oh, json={"body": "from the other admin"})
        n3 = r.json()["id"]
        o_email = db.sql("SELECT email FROM admins WHERE id = %s", o_id)[0]["email"]
        db.sql("DELETE FROM admins WHERE id = %s", o_id)
        made_admins.remove(o_id)
        got = [i for i in c.get(url, headers=ah).json().get("items", []) if i["id"] == n3]
        check(len(got) == 1 and got[0]["admin_id"] is None and got[0]["admin_name"] is None
              and got[0]["admin_email"] == o_email and got[0]["mine"] is False,
              "notes: deleting the author keeps the note with admin_id and admin_name null", str(got))

        # the person is deleted: their notes go
        db.sql("DELETE FROM users WHERE id = %s", uid)
        made_users.remove(uid)
        left = db.sql("SELECT count(*) AS n FROM admin_user_notes WHERE user_id = %s", uid)[0]["n"]
        check(left == 0, "notes: deleting the person removes their notes", str(left))
    finally:
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# --------------------------------------------------------------------------------------------------------------- tags
def _tag_logs(action, like):
    return db.sql("SELECT admin_email, details FROM admin_action_logs WHERE action = %s AND details LIKE %s",
                  action, like)


def section_tags():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    beta_id = None
    try:
        db.sql("DELETE FROM admin_tags WHERE lower(name) = 'beta'")
        ah, a_id = _admin(c, "admin")
        mh, m_id = _admin(c, "moderator")
        made_admins += [a_id, m_id]
        a_email = db.sql("SELECT email FROM admins WHERE id = %s", a_id)[0]["email"]
        p = _person(c, made_users, "tagged")
        q = _person(c, made_users, "plain")
        uid = p["id"]

        r = c.get("/api/admin/tags", headers=ah)
        items = {i["name"]: i for i in r.json().get("items", [])} if r.status_code == 200 else {}
        check(r.status_code == 200 and items.get("Tester", {}).get("tone") == "blue"
              and items.get("VIP", {}).get("tone") == "gold" and items.get("Shop owner", {}).get("tone") == "jade",
              "tags: the three seeds are listed with their tones", f"{r.status_code} {r.text[:200]}")
        check({"id", "name", "tone", "count", "created_at"} <= set(items.get("VIP", {})),
              "tags: a listed tag has id, name, tone, count, created_at", str(items.get("VIP")))

        r = c.post("/api/admin/tags", headers=ah, json={"name": " Beta ", "tone": "red"})
        beta = r.json() if r.status_code == 201 else {}
        beta_id = beta.get("id")
        check(r.status_code == 201 and beta.get("name") == "Beta" and beta.get("tone") == "red" and beta_id,
              "tags: creating trims the name", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/admin/tags", headers=ah, json={"name": "beta", "tone": "blue"})
        check(r.status_code == 409 and _detail(r).get("code") == "tag_exists",
              "tags: a name taken in another case is 409 tag_exists", f"{r.status_code} {r.text[:200]}")
        for name, tone in (("", "red"), ("   ", "red"), ("x" * 25, "red"), ("Ok", "pink")):
            r = c.post("/api/admin/tags", headers=ah, json={"name": name, "tone": tone})
            check(r.status_code == 422, f"tags: name {name[:5]!r} len {len(name)} tone {tone} is 422",
                  str(r.status_code))
        check(c.post("/api/admin/tags", headers=ah, json={"name": "x" * 24, "tone": "grey"}).status_code == 201,
              "tags: a 24 character name is accepted")
        db.sql("DELETE FROM admin_tags WHERE name = %s", "x" * 24)

        check(c.get("/api/admin/tags", headers=mh).status_code == 200, "tags: a moderator reads the tags")
        check(c.post("/api/admin/tags", headers=mh, json={"name": "Mod", "tone": "red"}).status_code == 403,
              "tags: a moderator cannot create")
        check(c.patch(f"/api/admin/tags/{beta_id}", headers=mh, json={"tone": "blue"}).status_code == 403,
              "tags: a moderator cannot edit")
        check(c.delete(f"/api/admin/tags/{beta_id}", headers=mh).status_code == 403,
              "tags: a moderator cannot delete")
        check(c.put(f"/api/admin/users/{uid}/tags", headers=mh, json={"tag_ids": []}).status_code == 403,
              "tags: a moderator cannot set a person's tags")

        r = c.patch(f"/api/admin/tags/{beta_id}", headers=ah, json={"name": "vip"})
        check(r.status_code == 409 and _detail(r).get("code") == "tag_exists",
              "tags: renaming onto another tag's name is 409", f"{r.status_code} {r.text[:200]}")
        r = c.patch(f"/api/admin/tags/{beta_id}", headers=ah, json={"tone": "grey"})
        check(r.status_code == 200 and r.json().get("tone") == "grey" and r.json().get("name") == "Beta",
              "tags: recolouring works", f"{r.status_code} {r.text[:200]}")
        check(c.patch(f"/api/admin/tags/{beta_id}", headers=ah, json={}).status_code == 422,
              "tags: a patch with nothing in it is 422")
        check(c.patch("/api/admin/tags/nope", headers=ah, json={"tone": "red"}).status_code == 404,
              "tags: patching an unknown tag is 404")
        r = c.patch(f"/api/admin/tags/{beta_id}", headers=ah, json={"name": "BETA"})
        check(r.status_code == 200 and r.json().get("name") == "BETA",
              "tags: changing only the case of its own name is allowed", f"{r.status_code} {r.text[:200]}")
        c.patch(f"/api/admin/tags/{beta_id}", headers=ah, json={"name": "Beta", "tone": "red"})

        r = c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": [beta_id, "vip", "vip"]})
        names = [t["name"] for t in r.json().get("tags", [])] if r.status_code == 200 else []
        check(r.status_code == 200 and names == ["Beta", "VIP"],
              "tags: setting tags ignores duplicates and lists by name", f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": ["vip", "nope"]})
        check(r.status_code == 404 and _detail(r).get("code") == "tag_not_found",
              "tags: an unknown tag id is 404 tag_not_found", f"{r.status_code} {r.text[:200]}")
        have = db.sql("SELECT tag_id FROM user_tags WHERE user_id = %s ORDER BY tag_id", uid)
        check([h["tag_id"] for h in have] == sorted([beta_id, "vip"]),
              "tags: nothing changed after the refused set", str(have))
        check(c.put("/api/admin/users/nobody/tags", headers=ah, json={"tag_ids": []}).status_code == 404,
              "tags: an unknown person is 404")
        check(c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": ["x"] * 51}).status_code == 422,
              "tags: more than 50 ids is 422")

        r = c.get("/api/admin/users", headers=ah, params={"search": PREFIX + "tagged"})
        rows = r.json() if r.status_code == 200 else []
        row = next((x for x in rows if x["id"] == uid), {})
        check([t["name"] for t in row.get("tags", [])] == ["Beta", "VIP"]
              and set(row["tags"][0]) == {"id", "name", "tone"}, "tags: a list row carries its tags", str(row.get("tags")))
        r = c.get("/api/admin/users", headers=ah, params={"search": PREFIX, "tag": beta_id})
        ids = [x["id"] for x in r.json()] if r.status_code == 200 else []
        check(ids == [uid], "tags: ?tag filters to the tagged person", str(ids))
        r = c.get("/api/admin/users", headers=ah, params={"search": PREFIX, "tag": "nope"})
        check(r.status_code == 200 and r.json() == [], "tags: an unknown tag filter gives []", r.text[:200])
        r = c.get("/api/admin/users", headers=mh, params={"search": "tagged"})  # a moderator's search is by name
        check(r.status_code == 200 and any(x["id"] == uid and len(x["tags"]) == 2 for x in r.json()),
              "tags: a moderator sees the tags in the list", r.text[:200])
        r = c.get(f"/api/admin/users/{uid}", headers=ah)
        check([t["name"] for t in r.json().get("tags", [])] == ["Beta", "VIP"], "tags: the detail carries the tags",
              r.text[:200])
        q_row = next((x for x in c.get("/api/admin/users", headers=ah, params={"search": PREFIX + "plain"}).json()
                      if x["id"] == q["id"]), {})
        check(q_row.get("tags") == [], "tags: an untagged person has an empty list", str(q_row.get("tags")))

        r = c.get("/api/admin/tags", headers=ah)
        count = {i["id"]: i["count"] for i in r.json().get("items", [])}
        check(count.get(beta_id) == 1, "tags: the count for Beta is 1", str(count))

        r = c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": []})
        check(r.status_code == 200 and r.json().get("tags") == [], "tags: an empty set clears", r.text[:200])
        c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": [beta_id]})
        r = c.delete(f"/api/admin/tags/{beta_id}", headers=ah)
        check(r.status_code == 200 and r.json() == {"removed_from": 1}, "tags: deleting says who lost it",
              f"{r.status_code} {r.text[:200]}")
        left = db.sql("SELECT count(*) AS n FROM user_tags WHERE tag_id = %s", beta_id)[0]["n"]
        check(left == 0, "tags: the person no longer has the deleted tag", str(left))
        check(c.delete(f"/api/admin/tags/{beta_id}", headers=ah).status_code == 404,
              "tags: deleting it again is 404")
        beta_id = None

        check(len(_tag_logs("tag_created", "Beta%")) >= 1, "tags: tag_created is logged")
        check(len(_tag_logs("tag_updated", "%")) >= 1, "tags: tag_updated is logged")
        dl = [x for x in _tag_logs("tag_deleted", "Beta, on 1 people%") if x["admin_email"] == a_email]
        check(len(dl) == 1 and dl[0]["admin_email"] == a_email, "tags: tag_deleted logs name and count", str(dl))
        ch = _logs(uid, "user_tags_changed")
        check(len(ch) == 3 and any("added: Beta, VIP" in x["details"] for x in ch)
              and any("removed: Beta, VIP" in x["details"] for x in ch), "tags: user_tags_changed is logged "
              "with added and removed names", str([x["details"] for x in ch]))
        check(all(x["target_user_email"] == p["email"] for x in ch),
              "tags: user_tags_changed rows name the person (their real email)", str([x["target_user_email"] for x in ch]))
        n_before = len(ch)
        c.put(f"/api/admin/users/{uid}/tags", headers=ah, json={"tag_ids": []})
        check(len(_logs(uid, "user_tags_changed")) == n_before, "tags: nothing changed means no log row")
    finally:
        if beta_id:
            db.sql("DELETE FROM admin_tags WHERE id = %s", beta_id)
        db.sql("DELETE FROM admin_tags WHERE lower(name) = 'beta'")
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
        db.sql("DELETE FROM admin_action_logs WHERE action LIKE %s AND details LIKE %s", "tag_%", "Beta%")
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- bulk
def _plan_now(uid):
    r = db.sql("SELECT subscription_type, subscription_expires_at FROM user_plan_now WHERE user_id = %s", uid)
    return r[0] if r else {}


def _bulk(c, h, ids, action, **extra):
    return c.post("/api/admin/users/bulk", headers=h, json={"user_ids": ids, "action": action, **extra})


def section_bulk():
    import calendar
    import httpx
    from zoneinfo import ZoneInfo
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        ah, a_id = _admin(c, "admin")
        mh, m_id = _admin(c, "moderator")
        made_admins += [a_id, m_id]
        a_email = db.sql("SELECT email FROM admins WHERE id = %s", a_id)[0]["email"]
        a = _person(c, made_users, "bulka")
        b = _person(c, made_users, "bulkb")
        s = _person(c, made_users, "bulks")
        db.sql("UPDATE users SET suspended_at = now() WHERE id = %s", s["id"])
        today = datetime.now(ZoneInfo("Asia/Yangon")).date()
        msg = {"title": "Hello", "message": "A note", "notification_type": "admin_announcement"}

        r = _bulk(c, ah, [], "message", **msg)
        check(r.status_code == 422, "bulk: no ids is 422", str(r.status_code))
        r = _bulk(c, ah, [f"x{i}" for i in range(101)], "message", **msg)
        check(r.status_code == 422, "bulk: 101 ids is 422", str(r.status_code))
        r = _bulk(c, ah, [a["id"]], "explode")
        check(r.status_code == 422, "bulk: an unknown action is 422", str(r.status_code))
        r = _bulk(c, ah, [a["id"]], "message", message="x", notification_type="admin_announcement")
        check(r.status_code == 422, "bulk: a message without a title is 422", str(r.status_code))
        r = _bulk(c, ah, [a["id"]], "give_plan", plan="plus", until=today.isoformat())
        check(r.status_code == 422, "bulk: give_plan until today is 422", str(r.status_code))
        r = _bulk(c, ah, [a["id"]], "extend_plan", months=13)
        check(r.status_code == 422, "bulk: 13 months is 422", str(r.status_code))
        r = c.post("/api/admin/users/bulk", headers=ah, json={"user_ids": [a["id"]], "action": "add_tag",
                                                              "tag_id": "vip", "sneaky": 1})
        check(r.status_code == 422, "bulk: an extra field is 422", str(r.status_code))
        r = _bulk(c, mh, [a["id"]], "message", **msg)
        check(r.status_code == 403, "bulk: a moderator is refused", str(r.status_code))

        # Review Focus 4: a repeated id, a suspended person, an unknown id.
        r = _bulk(c, ah, [a["id"], b["id"], a["id"], s["id"], "nope"], "message", **msg)
        body = r.json() if r.status_code == 200 else {}
        failed = {f["id"]: f for f in body.get("failed", [])}
        check(r.status_code == 200 and body.get("done") == [a["id"], b["id"]], "bulk: message done for a and b once",
              f"{r.status_code} {r.text[:300]}")
        check(failed.get(s["id"], {}).get("reason") == "user_suspended"
              and failed.get("nope", {}).get("reason") == "not_found" and len(failed) == 2
              and all(f.get("message") for f in failed.values()),
              "bulk: the suspended and the unknown id fail with their reasons", str(body.get("failed")))
        for who in (a, b):
            n = db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND title = 'Hello'",
                       who["id"])[0]["n"]
            check(n == 1 and len(_logs(who["id"], "user_message_sent")) == 1,
                  "bulk: one notification and one log each", f"{n} {_logs(who['id'], 'user_message_sent')}")
        check(db.sql("SELECT count(*) AS n FROM notifications WHERE user_id = %s", s["id"])[0]["n"] == 0,
              "bulk: the suspended person got nothing")

        # give_plan: a gift, 0 Ks.
        r = _bulk(c, ah, [a["id"], b["id"]], "give_plan", plan="plus", until=(today + timedelta(days=30)).isoformat())
        check(r.status_code == 200 and r.json().get("done") == [a["id"], b["id"]] and not r.json().get("failed"),
              "bulk: give_plan done for both", f"{r.status_code} {r.text[:300]}")
        for who in (a, b):
            plan = _plan_now(who["id"])
            pay = db.sql("SELECT amount_mmk FROM payments WHERE user_id = %s", who["id"])
            ends = plan.get("subscription_expires_at")
            local = ends.astimezone(ZoneInfo("Asia/Yangon")) if ends else None
            check(plan.get("subscription_type") == "plus" and len(pay) == 1 and pay[0]["amount_mmk"] == 0
                  and local is not None and local.date() == today + timedelta(days=30) and local.hour == 23,
                  "bulk: plus until the end of that Yangon day, one payment of 0 Ks", f"{plan} {pay}")

            check(len(_logs(who["id"], "updated_user_subscription")) == 1
                  and db.sql("SELECT count(*) AS n FROM plan_periods WHERE user_id = %s AND source = 'admin' "
                             "AND ended_at IS NULL", who["id"])[0]["n"] == 1,
                  "bulk: give_plan logs updated_user_subscription and opens one admin plan period")

        # give_plan never lowers or shortens a paid plan (the one-click grant's rule); the others still get it.
        far = datetime.now(UTC).year + 2
        g_pro, g_life, g_long, g_free, g_short = (_person(c, made_users, f"bulkg{i}") for i in range(5))
        set_plan_sql(g_pro["id"], "pro", datetime(far, 6, 1, tzinfo=UTC))
        set_plan_sql(g_life["id"], "plus", None)
        set_plan_sql(g_long["id"], "plus", datetime(far, 6, 1, tzinfo=UTC))
        set_plan_sql(g_short["id"], "plus", in_days(5))
        before = {w["id"]: _plan_now(w["id"]) for w in (g_pro, g_life, g_long)}
        ids = [g_pro["id"], g_life["id"], g_long["id"], g_free["id"], g_short["id"]]
        r = _bulk(c, ah, ids, "give_plan", plan="plus", until=(today + timedelta(days=30)).isoformat())
        body = r.json() if r.status_code == 200 else {}
        failed = {x["id"]: x["reason"] for x in body.get("failed", [])}
        check(r.status_code == 200 and body.get("done") == [g_free["id"], g_short["id"]]
              and failed == {g_pro["id"]: "would_downgrade", g_life["id"]: "would_downgrade",
                             g_long["id"]: "would_downgrade"},
              "bulk: give_plan skips a higher, lifetime or longer plan with would_downgrade, others done",
              f"{r.status_code} {r.text[:400]}")
        check(all(_plan_now(k) == v for k, v in before.items()), "bulk: the refused people's plans are unchanged")
        check(_plan_now(g_short["id"]).get("subscription_expires_at") > in_days(20)
              and _plan_now(g_free["id"]).get("subscription_type") == "plus",
              "bulk: a shorter plan and a free person are given the gift")

        # a trial that ends after the gift is kept; one that ends sooner takes the gift
        g_tlong, g_tshort = _person(c, made_users, "bulkgtl"), _person(c, made_users, "bulkgts")
        set_plan_sql(g_tlong["id"], "plus", in_days(60), trial=True)
        set_plan_sql(g_tshort["id"], "plus", in_days(5), trial=True)
        trial_kept = _plan_now(g_tlong["id"])
        r = _bulk(c, ah, [g_tlong["id"], g_tshort["id"]], "give_plan", plan="plus",
                  until=(today + timedelta(days=30)).isoformat())
        body = r.json() if r.status_code == 200 else {}
        failed = {x["id"]: x["reason"] for x in body.get("failed", [])}
        check(r.status_code == 200 and body.get("done") == [g_tshort["id"]]
              and failed == {g_tlong["id"]: "would_downgrade"},
              "bulk: give_plan skips a trial that ends after the gift (would_downgrade), a sooner trial is done",
              f"{r.status_code} {r.text[:400]}")
        check(_plan_now(g_tlong["id"]) == trial_kept and _plan_now(g_tshort["id"]).get("subscription_expires_at")
              > in_days(20), "bulk: the longer trial is unchanged and the shorter one now runs to the gift's end")

        # extend_plan: paid people only.
        year = datetime.now(UTC).year + 1
        e1 = datetime(year, 3, 15, 10, 0, tzinfo=UTC)
        e2 = datetime(year, 12, 31, 10, 0, tzinfo=UTC)
        c1, c2 = _person(c, made_users, "bulkc1"), _person(c, made_users, "bulkc2")
        t, f, life = (_person(c, made_users, "bulkt"), _person(c, made_users, "bulkf"), _person(c, made_users, "bulkl"))
        set_plan_sql(c1["id"], "pro", e1)
        set_plan_sql(c2["id"], "plus", e2)
        set_plan_sql(t["id"], "plus", in_days(5), trial=True)
        set_plan_sql(life["id"], "plus", None)
        trial_before = _plan_now(t["id"])
        r = _bulk(c, ah, [c1["id"], c2["id"], t["id"], f["id"], life["id"]], "extend_plan", months=2)
        body = r.json() if r.status_code == 200 else {}
        failed = {x["id"]: x["reason"] for x in body.get("failed", [])}
        check(r.status_code == 200 and body.get("done") == [c1["id"], c2["id"]]
              and failed == {t["id"]: "not_paid", f["id"]: "not_paid", life["id"]: "lifetime"},
              "bulk: extend_plan done for paid, not_paid for trial and free, lifetime for no end",
              f"{r.status_code} {r.text[:400]}")
        end1 = _plan_now(c1["id"]).get("subscription_expires_at")
        end2 = _plan_now(c2["id"]).get("subscription_expires_at")
        last = calendar.monthrange(year + 1, 2)[1]
        check(end1 == datetime(year, 5, 15, 10, 0, tzinfo=UTC), "bulk: a mid-month end moves 2 months", str(end1))
        check(end2 == datetime(year + 1, 2, last, 10, 0, tzinfo=UTC), "bulk: a month-end day is clamped", str(end2))
        pay = db.sql("SELECT amount_mmk FROM payments WHERE user_id = %s", c1["id"])
        check(len(pay) == 1 and pay[0]["amount_mmk"] == 0 and _plan_now(c1["id"]).get("subscription_type") == "pro",
              "bulk: extending is a 0 Ks gift on the same plan", str(pay))
        check(_plan_now(t["id"]) == trial_before, "bulk: the trial is untouched")
        check(len(_logs(c1["id"], "updated_user_subscription")) == 1
              and db.sql("SELECT count(*) AS n FROM plan_periods WHERE user_id = %s", c1["id"])[0]["n"] == 2,
              "bulk: extending logs updated_user_subscription and writes a plan period")
        # Months are Yangon calendar months at the same Yangon time of day.
        y3 = _person(c, made_users, "bulky")
        yz = ZoneInfo("Asia/Yangon")
        set_plan_sql(y3["id"], "plus", datetime(year, 3, 1, 2, 0, tzinfo=yz).astimezone(UTC))
        r = _bulk(c, ah, [y3["id"]], "extend_plan", months=1)
        got = _plan_now(y3["id"]).get("subscription_expires_at")
        check(r.status_code == 200 and got == datetime(year, 4, 1, 2, 0, tzinfo=yz).astimezone(UTC),
              "bulk: one month from Yangon 1 March 02:00 is Yangon 1 April 02:00", f"{r.text[:200]} {got}")
        # The extension guard (it runs under the row lock) refuses a plan or end that changed since it was read.
        from fastapi import HTTPException
        import users_bulk_routes
        end = datetime(year, 8, 1, 10, 0, tzinfo=UTC)
        guard = users_bulk_routes._extend_guard("plus", end)
        for label, doc, want in (("the same plan and end", {"subscription_type": "plus",
                                                            "subscription_expires_at": end}, None),
                                 ("another plan", {"subscription_type": "pro", "subscription_expires_at": end},
                                  "changed"),
                                 ("another end", {"subscription_type": "plus",
                                                  "subscription_expires_at": end + timedelta(days=30)}, "changed")):
            try:
                guard(doc)
                code = None
            except HTTPException as e:
                code = e.detail.get("code")
            check(code == want, f"bulk: the extension guard with {label} gives {want}", str(code))
        r = c.post("/api/admin/users/bulk", headers=ah, json={"user_ids": [""], "action": "add_tag", "tag_id": "vip"})
        check(r.status_code == 422, "bulk: an empty id is 422", str(r.status_code))
        r = c.post("/api/admin/users/bulk", headers=ah, json={"user_ids": ["x" * 65], "action": "add_tag",
                                                              "tag_id": "vip"})
        check(r.status_code == 422, "bulk: a 65 character id is 422", str(r.status_code))

        # tags
        r = _bulk(c, ah, [a["id"], b["id"]], "add_tag", tag_id="vip")
        has = {x["user_id"] for x in db.sql("SELECT user_id FROM user_tags WHERE tag_id = 'vip' AND user_id = ANY(%s)",
                                            [a["id"], b["id"]])}
        check(r.status_code == 200 and r.json().get("done") == [a["id"], b["id"]] and has == {a["id"], b["id"]},
              "bulk: add_tag tags both", f"{r.status_code} {r.text[:200]}")
        check(all(len(_logs(w["id"], "user_tag_added")) == 1 for w in (a, b)), "bulk: user_tag_added is logged")
        check(all(_logs(w["id"], "user_tag_added")[0]["target_user_email"] == w["email"] for w in (a, b)),
              "bulk: user_tag_added names the person (their real email)")
        r = _bulk(c, ah, [a["id"], b["id"]], "add_tag", tag_id="vip")
        check(r.status_code == 200 and r.json().get("done") == [a["id"], b["id"]]
              and all(len(_logs(w["id"], "user_tag_added")) == 1 for w in (a, b)),
              "bulk: tagging again is done with no new log row", f"{r.status_code} {r.text[:200]}")
        r = _bulk(c, ah, [a["id"], b["id"]], "remove_tag", tag_id="vip")
        left = db.sql("SELECT count(*) AS n FROM user_tags WHERE tag_id = 'vip' AND user_id = ANY(%s)",
                      [a["id"], b["id"]])[0]["n"]
        check(r.status_code == 200 and left == 0 and all(len(_logs(w["id"], "user_tag_removed")) == 1 for w in (a, b)),
              "bulk: remove_tag takes it off, logged", f"{r.status_code} {left}")
        check(all(_logs(w["id"], "user_tag_removed")[0]["target_user_email"] == w["email"] for w in (a, b)),
              "bulk: user_tag_removed names the person (their real email)")
        r = _bulk(c, ah, [a["id"], b["id"]], "add_tag", tag_id="nope")
        left = db.sql("SELECT count(*) AS n FROM user_tags WHERE user_id = ANY(%s)", [a["id"], b["id"]])[0]["n"]
        check(r.status_code == 404 and _detail(r).get("code") == "tag_not_found" and left == 0,
              "bulk: an unknown tag is 404 and nobody changes", f"{r.status_code} {r.text[:200]} {left}")
        check(a_email != "", "bulk: admin present")
    finally:
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM notifications WHERE user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM payments WHERE user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# ---------------------------------------------------------------------------------------------------------------- csv
def section_csv():
    import csv
    import io
    import httpx
    from zoneinfo import ZoneInfo
    import users_csv
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        for raw in ("=1+1", "+95 9", "-x", "@x", "\tx", "\rx"):
            check(users_csv.safe_cell(raw) == "'" + raw, f"csv: safe_cell prefixes {raw!r}")
        check(users_csv.safe_cell("a-b") == "a-b" and users_csv.safe_cell("Ko Ko") == "Ko Ko",
              "csv: safe_cell leaves plain text alone")
        check(users_csv.MAX_EXPORT_ROWS == 10000, "csv: the limit is 10,000 rows")

        ah, a_id = _admin(c, "admin")
        mh, m_id = _admin(c, "moderator")
        made_admins += [a_id, m_id]
        names = ["=1+1", 'Ko, "Ko"\nline two', "မောင်မောင်", "Plain Person"]
        people = [_person(c, made_users, f"csv{i}") for i in range(4)]
        for p, n in zip(people, names):
            db.sql("UPDATE users SET name = %s WHERE id = %s", n, p["id"])
        c.put(f"/api/admin/users/{people[0]['id']}/tags", headers=ah, json={"tag_ids": ["vip", "tester"]})
        db.sql("UPDATE users SET suspended_at = now() WHERE id = %s", people[1]["id"])
        today = datetime.now(ZoneInfo("Asia/Yangon")).date().isoformat()
        exports = 0

        r = c.get("/api/admin/users/export.csv", headers=ah, params={"search": PREFIX + "csv"})
        exports += 1
        cd = r.headers.get("content-disposition", "")
        check(r.status_code == 200 and r.headers.get("content-type", "").startswith("text/csv")
              and f'filename="toe-pwar-users-{today}.csv"' in cd, "csv: 200, text/csv, dated file name",
              f"{r.status_code} {r.headers} {r.text[:100]}")
        check(r.content.startswith(b"\xef\xbb\xbf"), "csv: starts with the byte-order mark")
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"), newline="")))
        check(rows and rows[0] == users_csv.COLUMNS, "csv: the header row is the columns", str(rows[:1]))
        col = {n: i for i, n in enumerate(users_csv.COLUMNS)}
        by_email = {row[col["Email"]]: row for row in rows[1:]}
        check(len(rows) == 5 and set(by_email) == {p["email"] for p in people},
              "csv: one row per person, full emails for an admin", f"{len(rows)} {list(by_email)}")
        cells = [by_email.get(p["email"], [""] * 12)[col["Name"]] for p in people]
        check(cells == ["'=1+1", 'Ko, "Ko"\nline two', "မောင်မောင်", "Plain Person"],
              "csv: formula guarded, comma/quote/line break kept in one cell, Myanmar intact", repr(cells))
        row0 = by_email.get(people[0]["email"], [""] * 12)
        created = db.sql("SELECT created_at FROM users WHERE id = %s", people[0]["id"])[0]["created_at"]
        check(row0[col["Joined"]] == created.astimezone(ZoneInfo("Asia/Yangon")).strftime("%Y-%m-%d %H:%M"),
              "csv: Joined is Yangon time", row0[col["Joined"]])
        check(row0[col["Tags"]] == "Tester; VIP" and row0[col["Plan"]] == "Free" and row0[col["Suspended"]] == "No"
              and row0[col["Language"]] == "English" and row0[col["Currency"]] == row0[col["Currency"]].upper(),
              "csv: tags joined, plan, language, currency, not suspended", str(row0))
        check(by_email[people[1]["email"]][col["Suspended"]] == "Yes", "csv: a suspended person says Yes")

        r = c.get("/api/admin/users/export.csv", headers=ah, params={"search": PREFIX + "csv", "tag": "vip"})
        exports += 1
        rows_tag = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"), newline="")))
        check(len(rows_tag) == 2 and rows_tag[1][col["Email"]] == people[0]["email"], "csv: the tag filter narrows",
              str(len(rows_tag)))
        r = c.get("/api/admin/users/export.csv", headers=ah, params={"search": PREFIX + "csv", "status": "suspended"})
        exports += 1
        rows_s = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"), newline="")))
        check(len(rows_s) == 2 and rows_s[1][col["Email"]] == people[1]["email"], "csv: the status filter narrows",
              str(len(rows_s)))

        check(r.headers.get("cache-control") == "no-store" and "x-truncated" not in r.headers,
              "csv: no-store, and no truncation marker for a small export", str(dict(r.headers)))

        # Formula starts over HTTP (every one), plan cells, sort.
        frm = [_person(c, made_users, f"frm{i}") for i in range(8)]
        for p, n in zip(frm, ["+95 9", "-x", "@x", "\tx", "\rx", "Life", "Paid", "Trial"]):
            db.sql("UPDATE users SET name = %s WHERE id = %s", n, p["id"])
        paid_end = datetime(datetime.now(UTC).year + 1, 6, 1, 10, 0, tzinfo=UTC)
        set_plan_sql(frm[5]["id"], "plus", None)
        set_plan_sql(frm[6]["id"], "pro", paid_end)
        trial_end = in_days(5)
        set_plan_sql(frm[7]["id"], "plus", trial_end, trial=True)
        r = c.get("/api/admin/users/export.csv", headers=ah, params={"search": PREFIX + "frm", "sort": "oldest"})
        exports += 1
        got = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"), newline="")))[1:]
        check([row[col["Name"]] for row in got] == ["'+95 9", "'-x", "'@x", "'\tx", "'\rx", "Life", "Paid", "Trial"],
              "csv: + - @ tab and CR starts are guarded over HTTP, oldest first", repr([row[0] for row in got]))
        r2 = c.get("/api/admin/users/export.csv", headers=ah, params={"search": PREFIX + "frm", "sort": "newest"})
        exports += 1
        newest = [row[col["Email"]] for row in list(csv.reader(io.StringIO(r2.content.decode("utf-8-sig"),
                                                                          newline="")))[1:]]
        check(newest == [row[col["Email"]] for row in reversed(got)], "csv: newest first is the reverse of oldest",
              str(newest))
        life, paid, trial = got[5], got[6], got[7]
        yz = ZoneInfo("Asia/Yangon")
        check((life[col["Plan"]], life[col["Plan ends"]], life[col["Trial ends"]]) == ("Plus", "No end date", ""),
              "csv: a lifetime plan says No end date", str(life))
        check((paid[col["Plan"]], paid[col["Plan ends"]], paid[col["Trial ends"]])
              == ("Pro", paid_end.astimezone(yz).strftime("%Y-%m-%d %H:%M"), ""), "csv: a paid plan has its end",
              str(paid))
        check(trial[col["Plan"]] == "Plus" and trial[col["Plan ends"]] == ""
              and trial[col["Trial ends"]] == trial_end.astimezone(yz).strftime("%Y-%m-%d %H:%M"),
              "csv: a trial has Trial ends and no Plan ends", str(trial))
        check(life[col["Transactions"]] == "0" and life[col["Last active"]] == "",
              "csv: no entries means 0 transactions and an empty Last active", str(life))

        for params, want in (({"search": PREFIX + "csv"}, 4), ({"search": PREFIX + "csv", "tag": "vip"}, 1),
                             ({"search": PREFIX + "csv", "status": "suspended"}, 1),
                             ({"search": PREFIX + "csv", "status": "active"}, 3),
                             ({"search": PREFIX + "csv", "subscription_type": "plus"}, 0)):
            r = c.get("/api/admin/users/count", headers=ah, params=params)
            lst = c.get("/api/admin/users", headers=ah, params={**params, "limit": 100}).json()
            check(r.status_code == 200 and r.json() == {"count": want} and len(lst) == want,
                  f"csv: count {params} is {want} and matches the list", f"{r.status_code} {r.text[:100]} {len(lst)}")

        for path in ("/api/admin/users/export.csv", "/api/admin/users/count"):
            check(c.get(path, headers=mh).status_code == 403, f"csv: a moderator is refused {path}")

        logs = db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s AND action = 'users_exported'", a_id)
        check(len(logs) == exports and any(x["details"].startswith("4 rows; search=" + PREFIX + "csv") for x in logs)
              and any("tag=VIP" in x["details"] for x in logs),
              "csv: each export is logged with its row count and filters", str([x["details"] for x in logs]))
    finally:
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0, "clean: no throwaway users or admins are left", f"users {n}, admins {m}")


SECTIONS = {"mask": section_mask, "signin": section_signin, "trial": section_trial, "fix": section_fix,
            "notes": section_notes, "tags": section_tags, "bulk": section_bulk, "csv": section_csv,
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
