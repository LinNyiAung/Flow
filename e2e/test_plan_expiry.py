"""Plan expiry (Plus and Pro): downgrade job, notification, refresh push, admin counts/broadcast targeting."""
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, UTC

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402
from plan_fixture import move_plan_end_sql, periods_of, set_plan_sql  # noqa: E402

os.chdir(stubenv.BACKEND)
import httpx  # noqa: E402

import subscription_service as ss  # noqa: E402
stubenv.patch_loaded_modules()

db = __import__("pgcompat").get_db()

def ACTIVE(now=None):
    """Mongo-style filter equivalent of subscription_service.active_paid_filter (for pgcompat)."""
    now = now or datetime.now(UTC)
    return {"subscription_type": {"$in": ["plus", "pro"]}, "$or": [{"subscription_expires_at": None}, {"subscription_expires_at": {"$gt": now}}]}


def FREE(now=None):
    now = now or datetime.now(UTC)
    return {"$or": [{"subscription_type": {"$nin": ["plus", "pro"]}}, {"subscription_expires_at": {"$lte": now}}]}
c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=60)
H = lambda t: {"Authorization": f"Bearer {t}"}
now = datetime.now(UTC)
results = []


def check(ok, name, detail=""):
    results.append(ok)
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def user(tag, sub="free", expires=None, lang="en", fcm=None):
    email = f"px-{tag}-{uuid.uuid4().hex[:5]}@example.com"
    c.post("/api/auth/register", json={"name": tag, "email": email, "password": "secret123"})
    db.users.update_one({"email": email}, {"$set": {"is_verified": True, "language": lang}})
    u = db.users.find_one({"email": email})
    if sub != "free":
        set_plan_sql(u["_id"], sub, expires)
    if fcm:  # a signed-in device
        db.sql("INSERT INTO user_devices (id, user_id, token, session_expires_at) VALUES (%s, %s, %s, %s)",
               str(uuid.uuid4()), u["_id"], fcm, datetime.now(UTC) + timedelta(days=30))
    return u["_id"], c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]


# fresh population for exact counts
db.users.delete_many({"email": {"$regex": "^px-"}})
expired_en, tok_expired = user("expired-en", "plus", now - timedelta(days=5), "en", fcm="fcm-token-expired-en")
expired_my, _ = user("expired-my", "pro", now - timedelta(hours=2), "my")
active, tok_active = user("active", "plus", now + timedelta(days=20))
lifetime, _ = user("lifetime", "pro", None)
free, _ = user("free", "free", None)
race, _ = user("race", "plus", now - timedelta(minutes=1))
lapsed, _ = user("lapsed", "pro", now - timedelta(days=90), fcm="fcm-token-lapsed")
ids = [expired_en, expired_my, active, lifetime, free, race, lapsed]
scope = {"_id": {"$in": ids}}

# --- admin counts BEFORE the job already treat expired as free
check(db.users.count_documents({**scope, **ACTIVE(now)}) == 2, "active-paid filter: only the active + lifetime users")
check(db.users.count_documents({**scope, **FREE(now)}) == 5, "effectively-free filter: free + the 4 expired users")

# --- paid features stop at expiry even before the job runs
r = c.get("/api/insights", headers=H(tok_expired))
check(r.status_code == 403 and r.json().get("detail", {}).get("code") == "plan_feature_locked",
      "expired user is already blocked from paid features (plan_feature_locked) before the job", f"{r.status_code}")
r = c.get("/api/insights", headers=H(tok_active))
check(r.status_code != 403, "active Plus user still has access", f"{r.status_code}")

# --- race: an admin extends 'race' before the job's conditional update lands
real_expire = ss.periods_db.expire_if_unchanged
race_period = periods_of(race)[0]["id"]


async def expire_after_admin_extension(period_id, ends_at):
    # An admin extends 'race' after the job read its period but before the job's conditional close lands.
    if period_id == race_period:
        move_plan_end_sql(race, now + timedelta(days=30))
    return await real_expire(period_id, ends_at)

pushes = []
ss.send_push = lambda tokens, title, body, data: (pushes.append((tokens, title, data))
                                                  or {"success": len(tokens), "failure": 0, "unregistered": []})
ss.periods_db.expire_if_unchanged = expire_after_admin_extension


async def run_job_twice():
    first = await ss.expire_paid_plans(now)
    ss.periods_db.expire_if_unchanged = real_expire
    second = await ss.expire_paid_plans(now)
    return first, second

n, n2 = asyncio.run(run_job_twice())


def closed_expired(uid):
    """The person's latest period was closed by the expiry: 'expired', at its own end (the old premium_ended_at)."""
    p = (periods_of(uid) or [{}])[0]
    return p.get("end_reason") == "expired" and p.get("ended_at") is not None and p.get("ended_at") == p.get("ends_at")


downgraded_here = sum(closed_expired(u) for u in ids)
# n can include expired users left behind by other suites; count only this test's users.
check(downgraded_here == 3 and n >= 3, f"job downgraded exactly this test's 3 expired users (got {downgraded_here}; job total {n})")
docs_lapsed = db.users.find_one({"_id": lapsed})
check(docs_lapsed is not None, "lapsed user exists")
check(docs_lapsed["subscription_type"] == "free", "user whose plan lapsed 90 days ago is downgraded too")
docs = {d["_id"]: d for d in db.users.find(scope)}
check(docs[expired_en]["subscription_type"] == "free" and docs[expired_my]["subscription_type"] == "free", "expired users are now subscription_type=free")
check(docs[expired_en].get("subscription_expires_at") is not None and closed_expired(expired_en),
      "old expiry kept and the period closed 'expired' at its end (history)")
check(docs[race]["subscription_type"] == "plus", "admin extension made just before the downgrade wins (race user stays plus)")
check(docs[active]["subscription_type"] == "plus" and docs[lifetime]["subscription_type"] == "pro" and docs[free]["subscription_type"] == "free",
      "active, lifetime and free users untouched")

notes = {d["user_id"]: d for d in db.notifications.find({"type": "subscription_expired", "user_id": {"$in": ids}})}
check(set(notes) == {expired_en, expired_my}, "'plan has ended' notification only for recently ended plans (none for the 90-day-lapsed user)", f"{list(notes)}")
en, my = notes.get(expired_en, {}), notes.get(expired_my, {})
check(en.get("title") == "Your Plus Plan Has Ended" and "Plus plan ended on" in en.get("message", ""), "English notification text names the Plus plan", json.dumps(en, default=str)[:200])
check("Pro" in my.get("title", "") and any("က" <= ch <= "႟" for ch in my.get("message", "")), "Myanmar notification for a Myanmar-language user, naming the Pro plan",
      json.dumps(my, ensure_ascii=False, default=str)[:200])
print("   EN:", en.get("message"))
print("   MY:", my.get("message"))

check(pushes == [(["fcm-token-expired-en"], None, {"type": "subscription_updated", "subscription_type": "free"})],
      "silent (data-only) refresh push sent once, only to the recently-ended user's device (not the lapsed one)", f"{pushes}")

check(n2 == 0 and db.notifications.count_documents({"type": "subscription_expired", "user_id": {"$in": ids}}) == 2,
      "second run changes nothing and sends no duplicate notification")

# --- the app can list the new notification type
r = c.get("/api/notifications", headers=H(tok_expired))
types = [x.get("type") for x in (r.json() if r.status_code == 200 else [])]
check("subscription_expired" in types, "GET /api/notifications returns the subscription_expired notification", f"{r.status_code} {types[:5]}")

# --- admin endpoints use the same rule
from passlib.context import CryptContext  # noqa: E402
ae = f"px-admin-{uuid.uuid4().hex[:5]}@example.com"
db.admins.insert_one({"_id": str(uuid.uuid4()), "name": "PX", "email": ae, "password": CryptContext(schemes=["bcrypt"]).hash("px-admin-pw"),
                      "role": "super_admin", "created_at": now, "last_login": None})
AD = H(c.post("/api/admin/login", json={"email": ae, "password": "px-admin-pw"}).json()["access_token"])
st = c.get("/api/admin/stats/users", headers=AD).json()
truth_p = db.users.count_documents(ACTIVE())
truth_f = db.users.count_documents(FREE())
check(st.get("paid_users") == truth_p and st.get("free_users") == truth_f and truth_p + truth_f == st.get("total_users")
      and st.get("plus_users") + st.get("pro_users") == truth_p and "premium_users" not in st,
      f"admin stats: paid {st.get('paid_users')} (plus {st.get('plus_users')} + pro {st.get('pro_users')}) + free {st.get('free_users')} = total {st.get('total_users')}")
bs = c.get("/api/admin/broadcast-stats", headers=AD).json()
check(bs.get("paid_users") == truth_p and bs.get("free_users") == truth_f, "broadcast reach counts use the same rule", json.dumps(bs))
move_plan_end_sql(active, now - timedelta(minutes=5))  # expired, job not run yet
bs2 = c.get("/api/admin/broadcast-stats", headers=AD).json()
check(bs2.get("paid_users") == truth_p - 1 and bs2.get("free_users") == truth_f + 1, "a just-expired user moves from paid to free in admin counts before the job runs")

print("\nPLAN EXPIRY:", sum(results), "pass,", len(results) - sum(results), "fail")
