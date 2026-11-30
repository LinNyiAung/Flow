"""Money e2e (docs/superpowers/specs/2026-11-30-money-and-trends-design.md).

Sections (named on the command line, all by default):
  grants -- a payment row is recorded with each plan grant (the plan editor and the one-click grant): the price rules,
    the typed amount, renewals, downgrades, trials, the log line, the limits, and two saves at once.
  estimate -- the one-time estimate of older grants (the migration's build_estimates, on hand-made inputs).
  clean -- no throwaway users, admins or payments are left; keep this section last.

Most checks run over HTTP against the stub. The pure pricing functions and the concurrent saves run in-process
(marked "in-process" in their names).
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
PREFIX = "mn-"
PW = "secret123"
ADMIN_PW = "mn-admin-pass-1"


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
    db.admins.insert_one({"_id": aid, "name": f"mn {role}", "email": email,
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


def _set_plan(uid, plan, ends=None, trial_ends=None):
    db.sql("UPDATE users SET subscription_type = %s, subscription_expires_at = %s, trial_ends_at = %s WHERE id = %s",
           plan, ends, trial_ends, uid)


def _payments(uid):
    return db.sql("SELECT * FROM payments WHERE user_id = %s ORDER BY created_at", uid)


def _iso(dt):
    return dt.isoformat()


def _put(c, h, uid, plan, ends, amount="absent"):
    body = {"subscription_type": plan, "subscription_expires_at": _iso(ends) if ends else None}
    if amount != "absent":
        body["amount_received_mmk"] = amount
    return c.put(f"/api/admin/users/{uid}/subscription", headers=h, json=body)


def _cleanup(made_users, made_admins):
    # A deleted user's payments stay (user_id becomes NULL), so remove them by the throwaway email first.
    db.sql("DELETE FROM payments WHERE user_email LIKE %s", PREFIX + "%")
    if made_users:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
    db.sql("DELETE FROM admin_action_logs WHERE admin_email LIKE %s", PREFIX + "%")


# ------------------------------------------------------------------------------------------------------------ grants
def section_grants():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    old_prices = db.sql("SELECT plan, price_monthly_mmk, price_yearly_mmk FROM plan_settings")
    try:
        # Prices: Plus 15,000 a month and 150,000 a year, Pro 25,000 a month and no yearly price. The yearly goes first
        # when clearing (a yearly price needs a monthly one).
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 15000, price_yearly_mmk = 150000 WHERE plan = 'plus'")
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 25000, price_yearly_mmk = NULL WHERE plan = 'pro'")

        # ---- the pure functions
        import money_pricing as mp
        check([mp.months_from_days(d) for d in (30, 365, 45, 14)] == [1, 12, 2, 0],
              "grants: in-process, months_from_days 30 -> 1, 365 -> 12, 45 -> 2, 14 -> 0")
        prices = {"plus": {"monthly": 15000, "yearly": 150000}, "pro": {"monthly": 25000, "yearly": None},
                  "free": {"monthly": None, "yearly": None}}
        got = [mp.list_price_mmk("plus", 3, prices), mp.list_price_mmk("plus", 12, prices),
               mp.list_price_mmk("plus", 14, prices), mp.list_price_mmk("pro", 12, prices),
               mp.list_price_mmk("free", 3, prices), mp.list_price_mmk("plus", 3, {})]
        check(got == [45000, 150000, 180000, 300000, 0, 0],
              "grants: in-process, list_price_mmk 3 -> 45,000, 12 -> 150,000, 14 -> 180,000, pro 12 -> 300,000, no price -> 0",
              str(got))

        h, aid, admin_email = _admin(c, "admin")
        made_admins.append(aid)
        now = datetime.now(UTC)

        # ---- a free user given Plus for 30 days: the list price
        u = _person(c, made_users, "free30")
        r = _put(c, h, u["id"], "plus", now + timedelta(days=30))
        rows = _payments(u["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["months"] == 1 and rows[0]["amount_mmk"] == 15000
              and rows[0]["source"] == "list_price" and rows[0]["list_price_mmk"] == 15000 and rows[0]["plan"] == "plus"
              and rows[0]["user_email"] == u["email"] and rows[0]["admin_id"] == aid,
              "grants: Plus for 30 days with an empty box records 1 month at the list price 15,000",
              f"{r.status_code} {r.text[:200]} {rows}")
        check(r.json().get("payment") == {"months": 1, "amount_mmk": 15000, "source": "list_price"},
              "grants: the plan editor's answer carries the payment", r.text[:200])
        logs = db.sql("SELECT details FROM admin_action_logs WHERE action = 'updated_user_subscription' "
                      "AND target_user_email = %s", u["email"])
        check(len(logs) == 1 and logs[0]["details"].endswith("Ks, list price)") and "15,000" in logs[0]["details"],
              "grants: the plan-change log line ends with the amount and 'list price'", str(logs))

        # ---- an unchanged re-save records nothing
        ends = db.sql("SELECT subscription_expires_at AS e FROM users WHERE id = %s", u["id"])[0]["e"]
        r = _put(c, h, u["id"], "plus", ends)
        check(r.status_code == 200 and len(_payments(u["id"])) == 1 and r.json().get("payment") is None,
              "grants: an unchanged re-save records no new row", f"{r.text[:200]} {len(_payments(u['id']))}")

        # ---- a typed amount, and a typed 0
        u = _person(c, made_users, "typed")
        r = _put(c, h, u["id"], "plus", now + timedelta(days=30), 12000)
        rows = _payments(u["id"])
        check(len(rows) == 1 and rows[0]["amount_mmk"] == 12000 and rows[0]["source"] == "entered"
              and rows[0]["months"] == 1 and rows[0]["list_price_mmk"] is None,
              "grants: a typed 12,000 is recorded as entered", f"{r.text[:200]} {rows}")
        logs = db.sql("SELECT details FROM admin_action_logs WHERE action = 'updated_user_subscription' "
                      "AND target_user_email = %s", u["email"])
        check(len(logs) == 1 and logs[0]["details"].endswith("12,000 Ks, typed)"),
              "grants: the log line says 'typed' for a typed amount", str(logs))
        u = _person(c, made_users, "gift")
        r = _put(c, h, u["id"], "plus", now + timedelta(days=30), 0)
        rows = _payments(u["id"])
        check(len(rows) == 1 and rows[0]["amount_mmk"] == 0 and rows[0]["source"] == "entered",
              "grants: a typed 0 is recorded as entered, 0 Ks", f"{r.text[:200]} {rows}")
        logs = db.sql("SELECT details FROM admin_action_logs WHERE action = 'updated_user_subscription' "
                      "AND target_user_email = %s", u["email"])
        check(len(logs) == 1 and logs[0]["details"].endswith("0 Ks, free)"),
              "grants: the log line says 'free' for a typed 0", str(logs))

        # ---- a renewal on a running plan counts from its end date, not from today (Review Focus 2)
        u = _person(c, made_users, "renew")
        end = now + timedelta(days=20)
        _set_plan(u["id"], "plus", end)
        r = _put(c, h, u["id"], "plus", end + timedelta(days=90))
        rows = _payments(u["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["months"] == 3 and rows[0]["amount_mmk"] == 45000,
              "grants: a renewal to the end date + 90 days records 3 months, 45,000", f"{r.text[:200]} {rows}")

        # ---- a downgrade (Review Focus 5): nothing with an empty box, a row of 0 months with a typed amount
        u = _person(c, made_users, "down")
        end = now + timedelta(days=40)
        _set_plan(u["id"], "pro", end)
        r = _put(c, h, u["id"], "plus", end)
        check(r.status_code == 200 and len(_payments(u["id"])) == 0 and r.json().get("payment") is None,
              "grants: Pro running, saved as Plus with an empty box, records nothing", f"{r.text[:200]}")
        _set_plan(u["id"], "pro", end)
        r = _put(c, h, u["id"], "plus", end, 5000)
        rows = _payments(u["id"])
        check(len(rows) == 1 and rows[0]["months"] == 0 and rows[0]["amount_mmk"] == 5000 and rows[0]["source"] == "entered",
              "grants: the same downgrade with 5,000 typed records a row with 0 months", f"{r.text[:200]} {rows}")

        # ---- Free, an end date in the past, no end date
        u = _person(c, made_users, "tofree")
        _set_plan(u["id"], "plus", now + timedelta(days=20))
        r = _put(c, h, u["id"], "free", None)
        check(r.status_code == 200 and len(_payments(u["id"])) == 0, "grants: a change to Free records nothing", r.text[:200])
        r = _put(c, h, u["id"], "free", None, 9000)
        check(r.status_code == 200 and len(_payments(u["id"])) == 0,
              "grants: a change to Free records nothing even with an amount typed", r.text[:200])
        u = _person(c, made_users, "past")
        r = _put(c, h, u["id"], "plus", now - timedelta(days=1))
        check(r.status_code == 200 and len(_payments(u["id"])) == 0, "grants: an end date in the past records nothing",
              r.text[:200])
        r = _put(c, h, u["id"], "plus", now - timedelta(days=2), 9000)
        check(r.status_code == 200 and len(_payments(u["id"])) == 0,
              "grants: an end date in the past records nothing even with an amount typed", r.text[:200])
        u = _person(c, made_users, "noend")
        r = _put(c, h, u["id"], "plus", None)
        check(r.status_code == 200 and len(_payments(u["id"])) == 0,
              "grants: no end date with an empty box records nothing", r.text[:200])
        _set_plan(u["id"], "free")
        r = _put(c, h, u["id"], "plus", None, 7000)
        rows = _payments(u["id"])
        check(len(rows) == 1 and rows[0]["amount_mmk"] == 7000 and rows[0]["months"] == 0 and rows[0]["source"] == "entered",
              "grants: no end date with 7,000 typed records the row", f"{r.text[:200]} {rows}")

        # ---- a far-future end date (more months than the table holds): the save works, no row
        u = _person(c, made_users, "farfuture")
        r = _put(c, h, u["id"], "plus", now + timedelta(days=365 * 150))
        check(r.status_code == 200 and r.json().get("payment") is None and len(_payments(u["id"])) == 0,
              "grants: an end date 150 years out is saved (200), with no payment", f"{r.status_code} {r.text[:200]}")
        check(db.sql("SELECT subscription_type AS s FROM users WHERE id = %s", u["id"])[0]["s"] == "plus",
              "grants: the far-future plan change itself went through")
        big = {"plus": {"monthly": 30_000_000, "yearly": None}}
        q = mp.quote_payment({"subscription_type": "free"}, "plus", now + timedelta(days=120), None, now, big)
        check(q.records is False and q.reason == "too_long",
              "grants: in-process, a list price over 100,000,000 records nothing (too_long)", str(q))

        # ---- a trial user counts as a purchase, from now
        u = _person(c, made_users, "trial")
        trial_end = now + timedelta(days=10)
        _set_plan(u["id"], "plus", trial_end, trial_end)
        r = _put(c, h, u["id"], "plus", now + timedelta(days=30))
        rows = _payments(u["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["months"] == 1 and rows[0]["amount_mmk"] == 15000,
              "grants: a trial user given Plus for 30 days records 1 month (the base is now)", f"{r.text[:200]} {rows}")

        # ---- the one-click grant of an upgrade request
        u = _person(c, made_users, "grantyear")
        db.sql("INSERT INTO upgrade_requests (id, user_id, plan, status, billing) VALUES (%s, %s, 'plus', 'pending', 'year')",
               str(uuid.uuid4()), u["id"])
        rid = db.sql("SELECT id FROM upgrade_requests WHERE user_id = %s", u["id"])[0]["id"]
        r = c.post(f"/api/admin/upgrade-requests/{rid}/grant", headers=h)
        rows = _payments(u["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["months"] == 12 and rows[0]["amount_mmk"] == 150000
              and rows[0]["source"] == "list_price",
              "grants: granting a yearly request with no body records 12 months, 150,000", f"{r.status_code} {r.text[:200]} {rows}")
        check(r.json().get("payment") == {"months": 12, "amount_mmk": 150000, "source": "list_price"},
              "grants: the grant's answer carries the payment", r.text[:300])
        u = _person(c, made_users, "granttyped")
        rid = str(uuid.uuid4())
        db.sql("INSERT INTO upgrade_requests (id, user_id, plan, status, billing) VALUES (%s, %s, 'plus', 'pending', 'year')",
               rid, u["id"])
        r = c.post(f"/api/admin/upgrade-requests/{rid}/grant", headers=h, json={"amount_received_mmk": 100000})
        rows = _payments(u["id"])
        check(r.status_code == 200 and len(rows) == 1 and rows[0]["amount_mmk"] == 100000 and rows[0]["source"] == "entered"
              and rows[0]["months"] == 12,
              "grants: granting with 100,000 typed records 100,000 as entered", f"{r.status_code} {r.text[:200]} {rows}")

        # ---- the limits of the box, on both routes
        u = _person(c, made_users, "limits")
        for bad in (-1, 100000001):
            r = _put(c, h, u["id"], "plus", now + timedelta(days=30), bad)
            check(r.status_code == 422, f"grants: amount_received_mmk {bad} is 422 on the plan editor", str(r.status_code))
            r = c.post(f"/api/admin/upgrade-requests/{uuid.uuid4()}/grant", headers=h, json={"amount_received_mmk": bad})
            check(r.status_code == 422, f"grants: amount_received_mmk {bad} is 422 on the grant", str(r.status_code))
        check(len(_payments(u["id"])) == 0, "grants: nothing was recorded for the refused amounts")

        # ---- a moderator may not change a plan: 403 and no row
        mh, mid, _ = _admin(c, "moderator")
        made_admins.append(mid)
        u = _person(c, made_users, "mod")
        r = _put(c, mh, u["id"], "plus", now + timedelta(days=30))
        check(r.status_code == 403 and len(_payments(u["id"])) == 0, "grants: a moderator's save is 403 and records nothing",
              f"{r.status_code}")

        # ---- two saves of the same plan at once record one payment (Review Focus 1)
        u = _person(c, made_users, "race")
        until = now + timedelta(days=30)

        async def race():
            import admin_routes
            from sql import users as users_db
            user = await users_db.get_user(u["id"])
            admin = {"_id": aid, "email": admin_email, "role": "admin"}
            return await asyncio.gather(admin_routes.apply_plan(admin, user, "plus", until),
                                        admin_routes.apply_plan(admin, user, "plus", until))
        out = _backend_async(race)
        rows = _payments(u["id"])
        check(len(out) == 2 and len(rows) == 1 and rows[0]["months"] == 1 and rows[0]["amount_mmk"] == 15000,
              "grants: in-process, two saves at once record exactly one payment", f"{len(rows)} {rows}")
        check(sum(1 for o in out if o["payment"] is not None) == 1,
              "grants: in-process, only one of the two saves reports a payment")
    finally:
        for r in old_prices:
            db.sql("UPDATE plan_settings SET price_monthly_mmk = %s, price_yearly_mmk = %s WHERE plan = %s",
                   r["price_monthly_mmk"], r["price_yearly_mmk"], r["plan"])
        _cleanup(made_users, made_admins)


# ----------------------------------------------------------------------------------------------------------- estimate
def section_estimate():
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "alembic", "versions",
                        "20261130_f1c3d5e7a9b2_money.py")
    spec = importlib.util.spec_from_file_location("money_migration", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    build = mig.build_estimates

    now = datetime(2026, 12, 1, tzinfo=UTC)
    prices = {"plus": {"monthly": 15000, "yearly": 150000}, "pro": {"monthly": None, "yearly": None}}
    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    def ev(uid, at, plan="plus", email=None, admin="a1"):
        return {"user_id": uid, "user_email": email or f"{uid}@x.com", "plan": plan, "at": at, "admin_id": admin}

    def user(plan="plus", ends=None):
        return {"subscription_type": plan, "subscription_expires_at": ends}

    # The grant line within 60 s gives the length.
    until = (t0 + timedelta(days=90)).date()
    rows = build([ev("u1", t0)], [{"user_id": "u1", "until": until, "at": t0 + timedelta(seconds=30)}],
                 {"u1": user("plus", now)}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 3 and rows[0]["amount_mmk"] == 45000
          and rows[0]["source"] == "estimated" and rows[0]["paid_at"] == t0 and rows[0]["admin_id"] == "a1"
          and rows[0]["user_id"] == "u1" and rows[0]["user_email"] == "u1@x.com" and rows[0]["plan"] == "plus",
          "estimate: a grant line within a minute gives the length (until +90 days = 3 months)", f"{rows}")
    rows = build([ev("u1", t0)], [{"user_id": "u1", "until": until, "at": t0 + timedelta(seconds=90)}],
                 {"u1": user("plus", t0 + timedelta(days=30))}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 1, "estimate: a grant line over a minute away is not used",
          f"{rows}")
    rows = build([ev("u1", t0)], [{"user_id": "u2", "until": until, "at": t0}],
                 {"u1": user("plus", t0 + timedelta(days=30))}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 1, "estimate: another user's grant line is not used", f"{rows}")

    # The last event, same plan: to the current end.
    rows = build([ev("u1", t0)], [], {"u1": user("plus", t0 + timedelta(days=61))}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 2 and rows[0]["amount_mmk"] == 30000,
          "estimate: the user's last event runs to their current end", f"{rows}")
    rows = build([ev("u1", t0)], [], {"u1": user("pro", t0 + timedelta(days=61))}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 1,
          "estimate: the last event with a different plan now counts 1 month", f"{rows}")

    # An earlier event: to the next event.
    t1 = t0 + timedelta(days=60)
    rows = build([ev("u1", t0), ev("u1", t1, "pro")], [], {"u1": user("pro", t1 + timedelta(days=30))}, prices, now)
    rows.sort(key=lambda r: r["paid_at"])
    check(len(rows) == 2 and rows[0]["months"] == 2 and rows[0]["plan"] == "plus" and rows[1]["months"] == 1
          and rows[1]["plan"] == "pro" and rows[1]["amount_mmk"] == 0,
          "estimate: an earlier event runs to the next event; a plan with no price counts 0", f"{rows}")

    # Same-plan events: 10 days later is merged, 40 days later is its own row.
    for gap, want in ((10, 1), (40, 2)):
        rows = build([ev("u1", t0), ev("u1", t0 + timedelta(days=gap))], [],
                     {"u1": user("plus", t0 + timedelta(days=gap + 30))}, prices, now)
        check(len(rows) == want, f"estimate: a same-plan event {gap} days later gives {want} row(s)", f"{rows}")

    # Deleted user and a plan with no end date: 1 month. The email comes from the event.
    rows = build([ev("gone", t0, email="gone@x.com")], [], {}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 1 and rows[0]["user_id"] is None
          and rows[0]["user_email"] == "gone@x.com",
          "estimate: a deleted user counts 1 month, no user id, the email kept", f"{rows}")
    rows = build([ev("u1", t0)], [], {"u1": user("plus", None)}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 1, "estimate: a plan with no end date counts 1 month", f"{rows}")

    # Rounds to 0: skipped. Over the table limits: skipped.
    rows = build([ev("u1", t0)], [], {"u1": user("plus", t0 + timedelta(days=14))}, prices, now)
    check(rows == [], "estimate: a length that rounds to 0 months is skipped", f"{rows}")
    far = (t0 + timedelta(days=365 * 150)).date()
    rows = build([ev("u1", t0)], [{"user_id": "u1", "until": far, "at": t0}], {"u1": user("plus", None)}, prices, now)
    check(rows == [], "estimate: a grant about 150 years out (over 1200 months) makes no row", f"{rows}")
    rows = build([ev("u1", t0)], [{"user_id": "u1", "until": (t0 + timedelta(days=365 * 99)).date(), "at": t0}],
                 {"u1": user("plus", None)}, {"plus": {"monthly": 999_999, "yearly": None}}, now)
    check(rows == [], "estimate: an amount over 100,000,000 makes no row", f"{rows}")

    # Prices: yearly rule from 12 months.
    rows = build([ev("u1", t0)], [{"user_id": "u1", "until": (t0 + timedelta(days=365 + 62)).date(), "at": t0}],
                 {"u1": user("plus", None)}, prices, now)
    check(len(rows) == 1 and rows[0]["months"] == 14 and rows[0]["amount_mmk"] == 150000 + 2 * 15000,
          "estimate: amounts use the listed price rule (14 months = 1 year + 2 months)", f"{rows}")

    # The database half, on a real connection, over log lines in the real formats.
    import sqlalchemy as sa
    engine = sa.create_engine(os.environ.get("E2E_PG_DSN", "postgresql://flow@127.0.0.1:54329/flow_e2e")
                              .replace("postgresql://", "postgresql+psycopg://", 1))
    tag = f"{PREFIX}est-{uuid.uuid4().hex[:6]}"
    live_id, gone_id = f"{tag}-live", f"{tag}-gone"
    live_email, gone_email = f"{tag}-live@example.com", f"{tag}-gone@example.com"
    old_prices = db.sql("SELECT plan, price_monthly_mmk, price_yearly_mmk FROM plan_settings")
    t_plus = datetime.now(UTC).replace(microsecond=0) - timedelta(days=10)
    t_pro = t_plus - timedelta(days=100)
    try:
        db.sql("DELETE FROM payments WHERE source = 'estimated'")
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 15000, price_yearly_mmk = 150000 WHERE plan = 'plus'")
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 40000, price_yearly_mmk = NULL WHERE plan = 'pro'")
        db.sql("INSERT INTO users (id, name, email, password, subscription_type, subscription_expires_at) "
               "VALUES (%s, 'est', %s, 'x', 'plus', %s)", live_id, live_email, t_plus + timedelta(days=90))
        lines = [
            ("updated_user_subscription", live_id, live_email, "Updated subscription to plus (3 months, 45,000 Ks, list price)", t_plus),
            ("upgrade_request_granted", live_id, live_email, f"plus until {(t_plus + timedelta(days=90)).date().isoformat()}", t_plus + timedelta(seconds=20)),
            ("updated_user_subscription", gone_id, gone_email, "Updated subscription to pro", t_pro),
            ("updated_user_subscription", live_id, live_email, "Updated subscription to free", t_plus - timedelta(days=50)),
            ("updated_user_subscription", live_id, live_email, "Updated subscription to enterprise", t_plus - timedelta(days=60)),
        ]
        for action, uid, email, details, ts in lines:
            db.sql("INSERT INTO admin_action_logs (id, admin_id, admin_email, action, target_user_id, target_user_email, "
                   "details, timestamp) VALUES (%s, 'est-admin', 'est@example.com', %s, %s, %s, %s, %s)",
                   str(uuid.uuid4()), action, uid, email, details, ts)

        def run_estimate():
            with engine.begin() as conn:
                mig._estimate_old_grants(conn)
        run_estimate()
        rows = db.sql("SELECT * FROM payments WHERE user_email LIKE %s ORDER BY paid_at", tag + "%")
        check(len(rows) == 2, "estimate: the seeded log gives one row per plus/pro line (free and other plans ignored)",
              f"{rows}")
        gone = next((r for r in rows if r["plan"] == "pro"), {})
        live = next((r for r in rows if r["plan"] == "plus"), {})
        check(gone.get("user_id") is None and gone.get("user_email") == gone_email and gone.get("months") == 1
              and gone.get("amount_mmk") == 40000 and gone.get("source") == "estimated"
              and gone.get("paid_at") == t_pro and gone.get("admin_id") == "est-admin",
              "estimate: a deleted user's line keeps the logged email, no user id, 1 month at the pro price",
              f"{gone}")
        check(live.get("user_id") == live_id and live.get("user_email") == live_email and live.get("months") == 3
              and live.get("amount_mmk") == 45000 and live.get("source") == "estimated"
              and live.get("paid_at") == t_plus and live.get("list_price_mmk") == 45000,
              "estimate: a live user's line takes the grant line's end date (3 months, 45,000 Ks)", f"{live}")
        first = db.sql("SELECT count(*) AS n FROM payments WHERE source = 'estimated'")[0]['n']
        run_estimate()
        again = db.sql("SELECT count(*) AS n FROM payments WHERE source = 'estimated'")[0]["n"]
        check(again == first and first >= 2, "estimate: running it again adds nothing", f"{first} then {again}")
    finally:
        db.sql("DELETE FROM payments WHERE user_email LIKE %s", tag + "%")
        db.sql("DELETE FROM payments WHERE source = 'estimated'")
        db.sql("DELETE FROM admin_action_logs WHERE target_user_id LIKE %s", tag + "%")
        db.sql("DELETE FROM users WHERE id = %s", live_id)
        for r in old_prices:
            db.sql("UPDATE plan_settings SET price_monthly_mmk = %s, price_yearly_mmk = %s WHERE plan = %s",
                   r["price_monthly_mmk"], r["price_yearly_mmk"], r["plan"])
        engine.dispose()

# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s", PREFIX + "%")[0]["n"]
    p = db.sql("SELECT count(*) AS n FROM payments WHERE user_email LIKE %s", PREFIX + "%")[0]["n"]
    check(n == 0 and m == 0 and p == 0, "clean: no throwaway users, admins or payments are left",
          f"users {n}, admins {m}, payments {p}")


SECTIONS = {"grants": section_grants, "estimate": section_estimate, "clean": section_clean}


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
