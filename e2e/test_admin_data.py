"""Admin redesign Step 2, Round B: deleting and data (docs/superpowers/specs/2026-12-19-admin-step2-round-b-design.md).

Sections (named on the command line, all by default):
  hold -- a held (deleted) account is hidden everywhere: app sign-in, token, reset code, register, the admin lists,
    counts, CSV, bulk, stats, upgrade requests, broadcast reach and the jobs; its family stays; nothing of it is gone.
  currency -- the currencies editor: list, add, edit, switch on and off, order; who may; the word rules and the
    sign-up currency; two admins at once.
  clean -- no throwaway users, admins or test currencies are left; keep this section last.
"""
import asyncio
import json
import os
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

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
    finally:
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        if made_users:
            db.sql("DELETE FROM admin_action_logs WHERE target_user_id = ANY(%s)", made_users)
            db.sql("DELETE FROM upgrade_requests WHERE user_id = ANY(%s)", made_users)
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
        check(switch_off_refusal("usd", rows) == "signup_currency", "currency: the sign-up currency is never switched off")
        only = [{"code": "xta", "active": True, "aliases": []}, {"code": "mmk", "active": False, "aliases": []}]
        check(switch_off_refusal("xta", only) == "last_active" and switch_off_refusal("mmk", only) is None,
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
        check(r.status_code == 200 and "ks" in mmk.get("aliases", []) and mmk.get("signup_default") is False
              and next((i for i in items if i["code"] == "usd"), {}).get("signup_default") is True,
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
        for bad in ({**body, "code": "xt"}, {**body, "code": "x1a"}, {**body, "code": ""}, {**body, "decimals": 5},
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
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"symbol": "TT", "aliases": ["tdollar", "tdl"]})
        check(r.status_code == 200 and r.json().get("symbol") == "TT" and r.json().get("aliases") == ["tdollar", "tdl"],
              "currency: an admin changes the sign and the words", f"{r.status_code} {r.text[:150]}")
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
        check(len(_logs(admin_id, "currency_switched_off")) == 1 and _logs(admin_id, "currency_switched_off")[0]["details"] == "XTA"
              and _logs(admin_id, "currency_switched_off")[0]["target_user_id"] is None,
              "currency: switching off is logged without a person")
        r = c.patch("/api/admin/currencies/usd", headers=ah, json={"active": False})
        check(r.status_code == 409 and _code(r) == "signup_currency", "currency: the sign-up currency can't be switched off",
              f"{r.status_code} {r.text[:150]}")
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


# --------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    k = db.sql("SELECT count(*) AS n FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))[0]["n"]
    check(n == 0 and m == 0 and k == 0, "clean: no throwaway users, admins or test currencies are left",
          f"users {n}, admins {m}, currencies {k}")


SECTIONS = {"hold": section_hold, "currency": section_currency, "clean": section_clean}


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
