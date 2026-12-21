"""Money e2e (docs/superpowers/specs/2026-11-30-money-and-trends-design.md).

Sections (named on the command line, all by default):
  grants -- a payment row is recorded with each plan grant (the plan editor and the one-click grant): the price rules,
    the typed amount, renewals, downgrades, trials, the log line, the limits, and two saves at once.
  estimate -- the one-time estimate of older grants (the migration's build_estimates, on hand-made inputs).
  money -- the Money API (/api/admin/money): roles, preview, summary by Yangon month, payments, bills, rates, reprice.
  trends -- the Overview trends (/api/admin/stats/trends): daily sign-ups and active people by Yangon day, the totals
    and the previous period, roles and the days check.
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
from plan_fixture import plan_fields, set_plan_sql  # noqa: E402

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
    set_plan_sql(uid, plan, ends, trial=trial_ends is not None)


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
        db.sql("DELETE FROM exchange_rate_changes WHERE admin_id = ANY(%s)", made_admins)  # their rate saves' history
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
        ends = plan_fields(u["id"])["subscription_expires_at"]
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
        check(r.status_code == 400 and len(_payments(u["id"])) == 0,
              "grants: an end date in the past is refused (400) and records nothing", f"{r.status_code} {r.text[:200]}")
        r = _put(c, h, u["id"], "plus", now - timedelta(days=2), 9000)
        check(r.status_code == 400 and len(_payments(u["id"])) == 0,
              "grants: an end date in the past is refused (400) and records nothing even with an amount typed",
              f"{r.status_code} {r.text[:200]}")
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
        check(plan_fields(u["id"])["subscription_type"] == "plus",
              "grants: the far-future plan change itself went through")
        big = {"plus": {"monthly": 30_000_000, "yearly": None}}
        q = mp.quote_payment({"subscription_type": "free"}, "plus", now + timedelta(days=120), None, now, big)
        check(q.records is False and q.reason == "too_long",
              "grants: in-process, a list price over 100,000,000 records nothing (too_long)", str(q))

        # ---- a trial user counts as a purchase, from now
        u = _person(c, made_users, "trial")
        # The trial has 25 days left and the new end is 30 days out: counted from the trial's end that is 5 days
        # (0 months, no row); counted from now it is 1 month.
        trial_end = now + timedelta(days=25)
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
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'est', %s, 'x')", live_id, live_email)
        set_plan_sql(live_id, "plus", t_plus + timedelta(days=90))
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
            # The money migration reads the plan from users.subscription_type / subscription_expires_at, which are gone at
            # head (the plan-history migration). A temp view named users, ahead of public.users on the search path, gives
            # it the same two columns from user_plan_now; it is dropped in the same transaction.
            with engine.begin() as conn:
                conn.execute(sa.text(
                    "CREATE TEMP VIEW users AS SELECT u.id, u.email, p.subscription_type, p.subscription_expires_at "
                    "FROM public.users u JOIN public.user_plan_now p ON p.user_id = u.id"))
                # No try/finally: if the call raises, engine.begin() rolls back and the temp view goes with it, and a
                # DROP on the aborted transaction would hide the original error.
                mig._estimate_old_grants(conn)
                conn.execute(sa.text("DROP VIEW pg_temp.users"))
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

# ------------------------------------------------------------------------------------------------------------- money
def _ym(offset=0):
    """'YYYY-MM' of the Yangon month `offset` months from the real current one."""
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("Asia/Yangon"))
    n = now.year * 12 + now.month - 1 + offset
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def _pay(email, amount, paid_at, source="list_price", plan="plus", months=1, listed=None, uid=None):
    pid = str(uuid.uuid4())
    db.sql("INSERT INTO payments (id, user_id, user_email, plan, months, amount_mmk, source, list_price_mmk, paid_at) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", pid, uid, email, plan, months, amount, source, listed, paid_at)
    return pid


def _ai_usd(month):
    """AI cost in dollars the database holds for a Yangon month ('YYYY-MM')."""
    rows = db.sql("SELECT COALESCE(SUM(estimated_cost_usd), 0) AS s FROM ai_usage "
                  "WHERE to_char(created_at AT TIME ZONE 'Asia/Yangon', 'YYYY-MM') = %s", month)
    return float(rows[0]["s"])


def _month_row(summary, month):
    return next(m for m in summary["months"] if m["month"] == month)


def section_money():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    old_prices = db.sql("SELECT plan, price_monthly_mmk, price_yearly_mmk FROM plan_settings")
    try:
        def clear():
            db.sql("DELETE FROM payments")
            db.sql("DELETE FROM bills")
            db.sql("DELETE FROM exchange_rates")
        clear()
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 15000, price_yearly_mmk = 150000 WHERE plan = 'plus'")
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 25000, price_yearly_mmk = NULL WHERE plan = 'pro'")
        sh, sid, super_email = _admin(c, "super_admin")
        ah, aid, _ = _admin(c, "admin")
        mh, mid, _ = _admin(c, "moderator")
        made_admins += [sid, aid, mid]
        now = datetime.now(UTC)
        this, last = _ym(0), _ym(-1)

        def logs(action):
            return [r["details"] for r in db.sql("SELECT details FROM admin_action_logs WHERE action = %s AND admin_email = %s "
                                                 "ORDER BY timestamp", action, super_email)]

        # ---- roles
        for who, h in (("moderator", mh), ("admin", ah)):
            codes = [c.get(p, headers=h).status_code for p in ("/api/admin/money/summary", "/api/admin/money/payments",
                                                                 "/api/admin/money/bills", "/api/admin/money/rates")]
            check(codes == [403] * 4, f"money: a {who} gets 403 on summary, payments, bills and rates", str(codes))
        r = c.post("/api/admin/money/bills", headers=ah, json={"name": "x", "amount": 1, "currency": "usd",
                                                               "every": "month", "from_month": this})
        check(r.status_code == 403, "money: an admin cannot add a bill (403)", str(r.status_code))
        r = c.get("/api/admin/money/summary")
        check(r.status_code in (401, 403), "money: no token is refused", str(r.status_code))

        # ---- preview
        u = _person(c, made_users, "prev")
        pv = lambda h, uid, plan, ends: c.get("/api/admin/money/preview", headers=h,
                                              params={"user_id": uid, "plan": plan, "expires_at": _iso(ends)})
        r = pv(ah, u["id"], "plus", now + timedelta(days=90))
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("records") is True and j.get("months") == 3 and j.get("amount_mmk") == 45000
              and j.get("source") == "list_price" and j.get("list_price_mmk") == 45000,
              "money: an admin's preview of Plus for 90 days on a free user is 3 months, 45,000, list_price", r.text[:200])
        r = pv(sh, "no-such-user", "plus", now + timedelta(days=90))
        check(r.status_code == 404, "money: preview of an unknown user is 404", str(r.status_code))
        d = _person(c, made_users, "prevdown")
        _set_plan(d["id"], "pro", now + timedelta(days=40))
        j = pv(ah, d["id"], "plus", now + timedelta(days=40)).json()
        check(j.get("records") is False and j.get("reason") == "lower_plan", "money: preview of a downgrade says lower_plan",
              str(j))
        j = pv(ah, u["id"], "plus", now + timedelta(days=365 * 150)).json()
        check(j.get("records") is False and j.get("reason") == "too_long", "money: preview passes too_long through", str(j))
        r = c.get("/api/admin/money/preview", headers=ah, params={"user_id": u["id"], "plan": "gold"})
        check(r.status_code == 422, "money: preview with an unknown plan is 422", str(r.status_code))
        r = c.get("/api/admin/money/preview", headers=ah, params={"user_id": u["id"], "plan": "plus", "expires_at": "soon"})
        check(r.status_code == 422, "money: preview with a bad date is 422", str(r.status_code))

        # ---- Yangon month (Review Focus 3): 2026-10-31T18:00Z is 1 Nov 00:30 in Yangon
        clear()
        fixed = datetime(2026, 10, 31, 18, 0, tzinfo=UTC)
        s = c.get("/api/admin/money/summary", headers=sh).json()
        target = "2026-11"
        if target not in [m["month"] for m in s["months"]]:
            # The window has moved past November 2026: use 00:30 on the 1st of the current Yangon month instead.
            target = this
            y, mo = int(this[:4]), int(this[5:])
            fixed = datetime(y, mo, 1, 0, 30, tzinfo=UTC) - timedelta(hours=6, minutes=30)
        prev_month = _ym(-1) if target == this else "2026-10"
        _pay("mn-midnight@example.com", 1234, fixed, "entered")
        s = c.get("/api/admin/money/summary", headers=sh).json()
        in_target = _month_row(s, target)["money_in_mmk"]
        in_prev = next((m["money_in_mmk"] for m in s["months"] if m["month"] == prev_month), None)
        check(in_target == 1234 and in_prev in (0, None),
              "money: a payment at 18:00Z (00:30 the next day in Yangon) counts in the Yangon month, not the UTC one",
              f"{target}={in_target} {prev_month}={in_prev}")
        check(s["all_time"]["money_in_mmk"] == 1234, "money: all time holds that payment", str(s["all_time"]))
        clear()

        # ---- a deleted user's payment stays (Review Focus 4)
        g = _person(c, made_users, "gone")
        r = _put(c, ah, g["id"], "plus", now + timedelta(days=30), 5000)
        db.sql("DELETE FROM users WHERE id = %s", g["id"])
        made_users.remove(g["id"])
        j = c.get("/api/admin/money/payments", headers=sh).json()
        row = next((i for i in j.get("items", []) if i["user_email"] == g["email"]), None)
        check(r.status_code == 200 and row is not None and row["user_id"] is None and row["amount_mmk"] == 5000,
              "money: a deleted user's payment stays with user_id null and its email", f"{r.status_code} {j}")
        s = c.get("/api/admin/money/summary", headers=sh).json()
        check(s["this_month"]["money_in_mmk"] == 5000 and s["all_time"]["money_in_mmk"] == 5000,
              "money: the deleted user's payment still counts as money in", str(s["this_month"]))
        clear()

        # ---- a deleted user's AI spend stays: a past month's AI cost does not shift
        g = _person(c, made_users, "gone-ai")
        when = now - timedelta(days=35)
        aid_row = str(uuid.uuid4())
        db.sql("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
               "VALUES (%s, %s, 'chat', 'openai', 'gpt-test', 0.5, %s)", aid_row, g["id"], when)
        past = db.sql("SELECT to_char(created_at AT TIME ZONE 'Asia/Yangon', 'YYYY-MM') AS m FROM ai_usage WHERE id = %s",
                      aid_row)[0]["m"]
        before = _month_row(c.get("/api/admin/money/summary", headers=sh).json(), past)["ai_cost_usd"]
        db.sql("DELETE FROM users WHERE id = %s", g["id"])
        made_users.remove(g["id"])
        kept = db.sql("SELECT user_id FROM ai_usage WHERE id = %s", aid_row)
        after = _month_row(c.get("/api/admin/money/summary", headers=sh).json(), past)["ai_cost_usd"]
        check(len(kept) == 1 and kept[0]["user_id"] is None and float(before) >= 0.5 and before == after,
              "money: deleting a user keeps their AI usage row (user_id null) and the past month's AI cost",
              f"{kept} before={before} after={after}")
        db.sql("DELETE FROM ai_usage WHERE id = %s", aid_row)

        # ---- payments list: newest first, paging, shape
        for i in range(3):
            _pay(f"mn-list{i}@example.com", 1000 * (i + 1), now - timedelta(hours=i + 1))
        j = c.get("/api/admin/money/payments", headers=sh, params={"skip": 1, "limit": 1}).json()
        keys = {"id", "user_id", "user_email", "plan", "months", "amount_mmk", "source", "list_price_mmk", "paid_at"}
        check(j.get("total") == 3 and len(j["items"]) == 1 and j["items"][0]["amount_mmk"] == 2000
              and set(j["items"][0]) == keys, "money: payments are newest first, paged, with the fixed fields", str(j))
        for bad in ({"skip": -1}, {"limit": 0}, {"limit": 1000}, {"skip": "x"}):
            r = c.get("/api/admin/money/payments", headers=sh, params=bad)
            check(r.status_code == 422, f"money: payments {bad} is 422", str(r.status_code))
        clear()

        # ---- bills and the rate
        r = c.post("/api/admin/money/rates", headers=sh, json={"mmk_per_usd": 4000, "from_month": _ym(-2)})
        check(r.status_code == 200 and r.json().get("from_month") == _ym(-2) and float(r.json()["mmk_per_usd"]) == 4000,
              "money: a rate of 4,000 from 2 months ago is stored", r.text[:200])
        render = c.post("/api/admin/money/bills", headers=sh, json={"name": "Render", "amount": 7, "currency": "usd",
                                                                     "every": "month", "from_month": _ym(-2)})
        domain = c.post("/api/admin/money/bills", headers=sh, json={"name": "Domain", "amount": 12, "currency": "usd",
                                                                     "every": "year", "from_month": _ym(-2)})
        kyat = c.post("/api/admin/money/bills", headers=sh, json={"name": "Office", "amount": 20000, "currency": "mmk",
                                                                   "every": "month", "from_month": _ym(-2)})
        check(render.status_code == 200 and domain.status_code == 200 and kyat.status_code == 200
              and render.json().get("to_month") is None and render.json().get("every") == "month",
              "money: three bills are added", f"{render.text[:150]} {domain.text[:150]} {kyat.text[:150]}")
        rid, did = render.json()["id"], domain.json()["id"]
        s = c.get("/api/admin/money/summary", headers=sh).json()
        t = s["this_month"]
        ai = _ai_usd(this)
        want = 8 * 4000 + 20000 + ai * 4000
        check(t["bills_usd"] == 8.0 and t["bills_mmk"] == 20000 and t["costs_mmk"] is not None
              and abs(t["costs_mmk"] - want) <= 1 and t["profit_mmk"] == t["money_in_mmk"] - t["costs_mmk"],
              "money: this month bills_usd 8.00, bills_mmk 20,000, costs = 8 x 4000 + 20,000 + AI", f"{t} want {want}")
        check(s["rate"] and s["rate"]["mmk_per_usd"] == 4000 and s["rate"]["from_month"] == _ym(-2),
              "money: the summary names the current rate", str(s["rate"]))
        check(len(s["months"]) == 12 and s["months"][-1]["month"] == this and s["months"][-2]["month"] == last
              and "month" not in s["this_month"] and "month" not in s["all_time"],
              "money: 12 months, oldest first, ending this month", str([m["month"] for m in s["months"]]))
        check(logs("bill_added") == ["Render: 7.00 usd a month from " + _ym(-2),
                                     "Domain: 12.00 usd a year from " + _ym(-2),
                                     "Office: 20000.00 mmk a month from " + _ym(-2)],
              "money: each bill added is logged", str(logs("bill_added")))
        check(len(logs("exchange_rate_set")) == 1, "money: the rate is logged", str(logs("exchange_rate_set")))

        # A payment and an estimated one this month.
        _pay("mn-in@example.com", 100000, now, "entered")
        _pay("mn-est@example.com", 30000, now, "estimated")
        s = c.get("/api/admin/money/summary", headers=sh).json()
        t = s["this_month"]
        check(t["money_in_mmk"] == 130000 and t["estimated_mmk"] == 30000 and t["profit_mmk"] == 130000 - t["costs_mmk"],
              "money: money in adds payments, estimated_mmk sums the estimated rows, profit = in - costs", str(t))
        check(s.get("estimated_rows") == 1, "money: the summary counts the estimated rows", str(s.get("estimated_rows")))

        # Change Render to $9 from this month.
        r = c.post(f"/api/admin/money/bills/{rid}/change", headers=sh, json={"amount": 9, "currency": "usd", "every": "month"})
        new = r.json()
        s = c.get("/api/admin/money/summary", headers=sh).json()
        lst = c.get("/api/admin/money/bills", headers=sh).json()
        renders = [b for b in lst if b["name"] == "Render"]
        check(r.status_code == 200 and new.get("id") != rid and new.get("from_month") == this and new.get("amount") == 9
              and s["last_month"]["bills_usd"] == 8.0 and s["this_month"]["bills_usd"] == 10.0 and len(renders) == 2,
              "money: changing Render to $9 keeps last month at 7 (8 with the domain), this month 9 (10), two Render rows",
              f"{r.status_code} {r.text[:200]} {s['last_month']} {s['this_month']} {renders}")
        old = next(b for b in renders if b["id"] == rid)
        check(old["to_month"] == last and lst.index(new) < lst.index(old),
              "money: the old Render row ends last month and the new one is listed first", str(renders))
        check(len(logs("bill_changed")) == 1, "money: the change is logged", str(logs("bill_changed")))

        # A bill that started this month is changed in place.
        fresh = c.post("/api/admin/money/bills", headers=sh, json={"name": "Fresh", "amount": 5, "currency": "usd",
                                                                    "every": "month", "from_month": this}).json()
        r = c.post(f"/api/admin/money/bills/{fresh['id']}/change", headers=sh,
                   json={"amount": 6, "currency": "usd", "every": "month"})
        n = len([b for b in c.get("/api/admin/money/bills", headers=sh).json() if b["name"] == "Fresh"])
        check(r.status_code == 200 and r.json()["id"] == fresh["id"] and r.json()["amount"] == 6 and n == 1,
              "money: a bill that started this month is changed in place", f"{r.text[:200]} {n}")
        r = c.delete(f"/api/admin/money/bills/{fresh['id']}", headers=sh)
        check(r.status_code == 204 and len(logs("bill_removed")) == 1, "money: a bill is removed (204) and logged",
              f"{r.status_code} {logs('bill_removed')}")
        check(c.delete(f"/api/admin/money/bills/{fresh['id']}", headers=sh).status_code == 404,
              "money: removing a bill twice is 404")

        # Stop the domain at last month.
        r = c.post(f"/api/admin/money/bills/{did}/stop", headers=sh, json={"to_month": last})
        s = c.get("/api/admin/money/summary", headers=sh).json()
        check(r.status_code == 200 and r.json().get("to_month") == last and s["this_month"]["bills_usd"] == 9.0
              and s["last_month"]["bills_usd"] == 8.0, "money: stopping the domain at last month leaves this month at 9",
              f"{r.status_code} {r.text[:200]} {s['this_month']}")
        check(len(logs("bill_ended")) == 1, "money: stopping is logged", str(logs("bill_ended")))
        r = c.post(f"/api/admin/money/bills/{did}/stop", headers=sh, json={"to_month": _ym(-5)})
        check(r.status_code == 422, "money: stopping before the bill started is 422", str(r.status_code))
        check(c.post(f"/api/admin/money/bills/{did}x/stop", headers=sh, json={"to_month": last}).status_code == 404,
              "money: stopping an unknown bill is 404")

        # A second rate from this month: last month keeps 4,000.
        r = c.post("/api/admin/money/rates", headers=sh, json={"mmk_per_usd": 4500, "from_month": this})
        s = c.get("/api/admin/money/summary", headers=sh).json()
        ai_last, ai_this = _ai_usd(last), _ai_usd(this)
        want_last = 8 * 4000 + 20000 + ai_last * 4000
        want_this = 9 * 4500 + 20000 + ai_this * 4500
        check(r.status_code == 200 and abs(s["last_month"]["costs_mmk"] - want_last) <= 1
              and abs(s["this_month"]["costs_mmk"] - want_this) <= 1 and s["rate"]["mmk_per_usd"] == 4500,
              "money: a rate of 4,500 from this month leaves last month on 4,000",
              f"{r.status_code} {s['last_month']} want {want_last}; {s['this_month']} want {want_this}")
        r = c.post("/api/admin/money/rates", headers=sh, json={"mmk_per_usd": 4600, "from_month": this})
        rates = c.get("/api/admin/money/rates", headers=sh).json()
        check(r.status_code == 200 and len(rates) == 2 and rates[0]["from_month"] == this
              and float(rates[0]["mmk_per_usd"]) == 4600 and {"id", "mmk_per_usd", "from_month"} <= set(rates[0]),
              "money: a rate for the same month replaces it; the list is newest first", str(rates))
        # All time: months before the first rate use the first rate; the sum matches the months' sum.
        a = s["all_time"]
        check(a["bills_mmk"] == 3 * 20000 and a["money_in_mmk"] == 130000,
              "money: all time adds every month's kyat bills and payments", str(a))

        # ---- no rate: costs and profit are null everywhere, money in is still filled
        db.sql("DELETE FROM exchange_rates")
        s = c.get("/api/admin/money/summary", headers=sh).json()
        periods = [s["this_month"], s["last_month"], s["all_time"]] + s["months"]
        check(s["rate"] is None and all(p["costs_mmk"] is None and p["profit_mmk"] is None for p in periods)
              and s["this_month"]["money_in_mmk"] == 130000 and s["this_month"]["bills_usd"] == 9.0,
              "money: with no rate costs and profit are null in every period, money in is filled", str(s["this_month"]))
        clear()

        # ---- edit and remove a payment
        p1 = _pay("mn-edit@example.com", 15000, now, "list_price", listed=15000)
        r = c.put(f"/api/admin/money/payments/{p1}", headers=sh, json={"amount_mmk": 10000})
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("source") == "entered" and j.get("amount_mmk") == 10000
              and j.get("list_price_mmk") == 15000 and j.get("id") == p1,
              "money: editing a list_price row makes it entered at 10,000 and keeps the listed price", r.text[:200])
        pe = logs("payment_edited")
        check(len(pe) == 1 and pe[0] == "mn-edit@example.com: 15000 -> 10000 Ks", "money: the edit is logged old -> new",
              str(pe))
        for bad in (-1, 100000001, "x"):
            r = c.put(f"/api/admin/money/payments/{p1}", headers=sh, json={"amount_mmk": bad})
            check(r.status_code == 422, f"money: editing to {bad!r} is 422", str(r.status_code))
        check(c.put("/api/admin/money/payments/nope", headers=sh, json={"amount_mmk": 1}).status_code == 404,
              "money: editing an unknown payment is 404")
        r = c.delete(f"/api/admin/money/payments/{p1}", headers=sh)
        gone = db.sql("SELECT count(*) AS n FROM payments WHERE id = %s", p1)[0]["n"]
        check(r.status_code == 204 and gone == 0 and len(logs("payment_removed")) == 1,
              "money: removing a payment is 204, gone, and logged", f"{r.status_code} {gone}")
        check(c.delete(f"/api/admin/money/payments/{p1}", headers=sh).status_code == 404,
              "money: removing it again is 404")

        # ---- reprice estimates
        est = _pay("mn-re@example.com", 0, now, "estimated", months=3)
        edited = _pay("mn-re2@example.com", 777, now, "entered", months=3)
        r = c.post("/api/admin/money/payments/reprice-estimates", headers=sh)
        a = db.sql("SELECT amount_mmk, list_price_mmk, source FROM payments WHERE id = %s", est)[0]
        b = db.sql("SELECT amount_mmk, source FROM payments WHERE id = %s", edited)[0]
        check(r.status_code == 200 and r.json() == {"updated": 1} and a["amount_mmk"] == 45000
              and a["list_price_mmk"] == 45000 and a["source"] == "estimated" and b["amount_mmk"] == 777
              and b["source"] == "entered",
              "money: reprice sets the estimated row to 45,000 and leaves the edited one", f"{r.text} {a} {b}")
        check(logs("estimates_repriced") == ["Re-priced 1 estimated payment"],
              "money: repricing is logged", str(logs("estimates_repriced")))
        r = c.post("/api/admin/money/payments/reprice-estimates", headers=sh)
        check(r.json() == {"updated": 0}, "money: repricing again changes nothing", r.text)
        db.sql("UPDATE plan_settings SET price_monthly_mmk = 30000000 WHERE plan = 'pro'")
        big = _pay("mn-big@example.com", 5, now, "estimated", plan="pro", months=12)
        r = c.post("/api/admin/money/payments/reprice-estimates", headers=sh)
        got = db.sql("SELECT amount_mmk FROM payments WHERE id = %s", big)[0]["amount_mmk"]
        check(r.status_code == 200 and got == 5, "money: a row whose price would pass 100,000,000 is skipped",
              f"{r.text} {got}")
        clear()

        # ---- validation
        ok = {"name": "N", "amount": 5, "currency": "usd", "every": "month", "from_month": this}
        for label, patch in (("a 61-character name", {"name": "x" * 61}), ("an empty name", {"name": "  "}),
                             ("amount 0", {"amount": 0}), ("amount 1e9", {"amount": 1e9}), ("currency eur", {"currency": "eur"}),
                             ("every week", {"every": "week"}), ("month 2026-13", {"from_month": "2026-13"}),
                             ("month 0000-01", {"from_month": "0000-01"}), ("a missing month", {"from_month": None})):
            r = c.post("/api/admin/money/bills", headers=sh, json={**ok, **patch})
            check(r.status_code == 422, f"money: a bill with {label} is 422", str(r.status_code))
        r = c.post("/api/admin/money/bills", headers=sh, json={k: v for k, v in ok.items() if k != "name"})
        check(r.status_code == 422, "money: a bill with no name is 422", str(r.status_code))
        for bad in (0, -1, 1e6, "x"):
            r = c.post("/api/admin/money/rates", headers=sh, json={"mmk_per_usd": bad, "from_month": this})
            check(r.status_code == 422, f"money: a rate of {bad!r} is 422", str(r.status_code))
        r = c.post("/api/admin/money/rates", headers=sh, json={"mmk_per_usd": 4000, "from_month": "June"})
        check(r.status_code == 422, "money: a rate with a bad month is 422", str(r.status_code))
        r = c.post("/api/admin/money/rates", headers=sh, json={"mmk_per_usd": 4000})
        check(r.status_code == 200 and r.json()["from_month"] == this, "money: a rate with no month starts this month",
              r.text[:200])
        r = c.post("/api/admin/money/bills/nope/change", headers=sh, json={"amount": 1, "currency": "usd", "every": "month"})
        check(r.status_code == 404, "money: changing an unknown bill is 404", str(r.status_code))
        r = c.delete("/api/admin/money/bills/nope", headers=sh)
        check(r.status_code == 404, "money: removing an unknown bill is 404", str(r.status_code))
        # An empty database still answers.
        clear()
        s = c.get("/api/admin/money/summary", headers=sh).json()
        check(s["rate"] is None and s["all_time"]["money_in_mmk"] == 0 and len(s["months"]) == 12
              and s["this_month"]["costs_mmk"] is None, "money: an empty summary is zeros with no rate", str(s["this_month"]))
    finally:
        for r in old_prices:
            db.sql("UPDATE plan_settings SET price_monthly_mmk = %s, price_yearly_mmk = %s WHERE plan = %s",
                   r["price_monthly_mmk"], r["price_yearly_mmk"], r["plan"])
        db.sql("DELETE FROM payments")
        db.sql("DELETE FROM bills")
        db.sql("DELETE FROM exchange_rates")
        _cleanup(made_users, made_admins)


# ------------------------------------------------------------------------------------------------------------- trends
def _yangon_day(ts_sql):
    """The Yangon calendar day (a 'YYYY-MM-DD' string) of a SQL timestamp expression, as the database sees it."""
    return str(db.sql(f"SELECT (({ts_sql}) AT TIME ZONE 'Asia/Yangon')::date AS d")[0]["d"])


def _by_date(rows):
    return {r["date"]: r["count"] for r in rows}


def section_trends():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    try:
        sh, sid, _ = _admin(c, "super_admin")
        mh, mid, _ = _admin(c, "moderator")
        made_admins += [sid, mid]
        url = "/api/admin/stats/trends"

        # ---- access and shape
        check(c.get(url, params={"days": 30}).status_code in (401, 403), "trends: no token is refused")
        for bad in (7, 0, "x"):
            r = c.get(url, params={"days": bad}, headers=mh)
            check(r.status_code == 422, f"trends: days={bad} is 422", str(r.status_code))
        r = c.get(url, headers=mh)
        check(r.status_code == 200 and r.json()["days"] == 30, "trends: days defaults to 30", str(r.status_code))
        r = c.get(url, params={"days": 30}, headers=mh)
        check(r.status_code == 200, "trends: a moderator gets 200", str(r.status_code))
        before30 = r.json()
        before90 = c.get(url, params={"days": 90}, headers=sh).json()
        for days, body in ((30, before30), (90, before90)):
            ds = [e["date"] for e in body["signups"]]
            check(body["days"] == days and len(body["signups"]) == days and len(body["active"]) == days,
                  f"trends: {days} days gives exactly {days} entries for each list", f"{body['days']} {len(ds)}")
            check(ds == sorted(ds) and len(set(ds)) == days and ds == [e["date"] for e in body["active"]],
                  f"trends: {days} days are oldest first, one per day, the same for both lists")
        today = _yangon_day("now()")
        check(before30["signups"][-1]["date"] == today and before30["active"][-1]["date"] == today,
              "trends: the lists end today in Yangon", f"{before30['signups'][-1]['date']} vs {today}")
        check(before90["signups"][-30:] == before30["signups"] and before90["active"][-30:] == before30["active"],
              "trends: the last 30 days of the 90-day answer match the 30-day answer")
        keys = {"days", "signups", "active", "signups_total", "signups_prev_total", "active_total", "active_prev_total"}
        check(set(before30) == keys, "trends: the answer has the agreed fields", str(sorted(before30)))

        # ---- sign-ups, activity, and one person active on two days
        a = _person(c, made_users, "tra")
        b = _person(c, made_users, "trb")
        d = _person(c, made_users, "trd")
        book_of = lambda uid: db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'outflow', %s, 5, 'usd', now()::timestamp, %s)",
               str(uuid.uuid4()), book_of(a["id"]), db.category_id('outflow', 'Food & Daily Living', 'Coffee & Snacks'),
               db.account_id(book_of(a["id"]), "usd"))

        def chat(uid, days_ago, role):
            sid_ = str(uuid.uuid4())
            db.sql("INSERT INTO chat_sessions (id, user_id, book_id) VALUES (%s, %s, %s)", sid_, uid, book_of(uid))
            db.sql("INSERT INTO chat_messages (session_id, role, content, timestamp) "
                   "VALUES (%s, %s, 'hi', now() - make_interval(days => %s))", sid_, role, days_ago)
            return _yangon_day(f"now() - interval '{days_ago} days'")

        day2 = chat(b["id"], 2, "user")        # B chatted 2 days ago
        day1 = chat(a["id"], 1, "user")        # A (who added a transaction today) chatted yesterday too
        chat(d["id"], 3, "assistant")          # an assistant reply is not activity
        after30 = c.get(url, params={"days": 30}, headers=mh).json()
        after90 = c.get(url, params={"days": 90}, headers=mh).json()
        for days, bef, aft in ((30, before30, after30), (90, before90, after90)):
            bs, as_ = _by_date(bef["signups"]), _by_date(aft["signups"])
            check(as_[today] - bs[today] == 3, f"trends/{days}: three new people add 3 to today's sign-ups",
                  f"{bs[today]} -> {as_[today]}")
            check(aft["signups_total"] - bef["signups_total"] == 3, f"trends/{days}: the sign-up total gains 3")
            ba, aa = _by_date(bef["active"]), _by_date(aft["active"])
            check(aa[today] - ba[today] == 1, f"trends/{days}: a transaction adds 1 to today's active",
                  f"{ba[today]} -> {aa[today]}")
            check(aa[day2] - ba[day2] == 1, f"trends/{days}: a chat message 2 days ago adds 1 to that day",
                  f"{ba[day2]} -> {aa[day2]}")
            check(aa[day1] - ba[day1] == 1, f"trends/{days}: a chat message yesterday adds 1 to that day")
            gained = sum(aa.values()) - sum(ba.values())
            check(gained == 3, f"trends/{days}: the assistant's reply adds nothing (3 person-days in all)", str(gained))
            check(aft["active_total"] - bef["active_total"] == 2,
                  f"trends/{days}: a person active on two days counts once in the period total",
                  f"{bef['active_total']} -> {aft['active_total']}")
            check(aft["active_prev_total"] == bef["active_prev_total"] and aft["signups_prev_total"] == bef["signups_prev_total"],
                  f"trends/{days}: the previous period's totals do not move")

        # ---- the period just before: someone who signed up and chatted 35 days ago
        e = _person(c, made_users, "tre")
        db.sql("UPDATE users SET created_at = now() - interval '35 days' WHERE id = %s", e["id"])
        chat(e["id"], 35, "user")
        p30 = c.get(url, params={"days": 30}, headers=mh).json()
        p90 = c.get(url, params={"days": 90}, headers=mh).json()
        check(p30["signups_total"] == after30["signups_total"] and p30["active_total"] == after30["active_total"],
              "trends/30: someone from 35 days ago is not in this period's totals",
              f"{after30['signups_total']} -> {p30['signups_total']}")
        check(p30["signups_prev_total"] - after30["signups_prev_total"] == 1
              and p30["active_prev_total"] - after30["active_prev_total"] == 1,
              "trends/30: a sign-up and a chat message 35 days ago land in the previous 30 days")
        check(p90["signups_total"] - after90["signups_total"] == 1 and p90["active_total"] - after90["active_total"] == 1,
              "trends/90: the same person is inside the 90 days, signed up and active")

        # ---- (Small-leftovers MU-6) the one-read answer equals an independent count of the same activity, in plain SQL
        def expected(days):
            today_d = db.sql("SELECT (now() AT TIME ZONE 'Asia/Yangon')::date AS d")[0]["d"]
            pairs = ("SELECT DISTINCT (t.created_at AT TIME ZONE 'Asia/Yangon')::date AS day, b.person_id AS uid "
                     "FROM transactions t JOIN books b ON b.id = t.book_id WHERE b.person_id IS NOT NULL "
                     "UNION SELECT (m.timestamp AT TIME ZONE 'Asia/Yangon')::date, s.user_id "
                     "FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id WHERE m.role = 'user'")
            first = db.sql("SELECT %s::date - %s AS d", today_d, days - 1)[0]["d"]
            prev_first = db.sql("SELECT %s::date - %s AS d", first, days)[0]["d"]
            per_day = {str(r["day"]): r["n"] for r in db.sql(
                f"SELECT day, count(*) AS n FROM ({pairs}) p WHERE day >= %s GROUP BY day", prev_first)}
            tot = db.sql(f"SELECT count(DISTINCT uid) FILTER (WHERE day >= %s) AS cur, "
                         f"count(DISTINCT uid) FILTER (WHERE day >= %s AND day < %s) AS prev FROM ({pairs}) p",
                         first, prev_first, first)[0]
            return per_day, tot["cur"], tot["prev"], first
        for days in (30, 90):
            got = c.get(url, params={"days": days}, headers=mh).json()
            per_day, cur, prev, first = expected(days)
            series = {e["date"]: e["count"] for e in got["active"]}
            ok = (all(series[k] == per_day.get(k, 0) for k in series)
                  and got["active_total"] == cur and got["active_prev_total"] == prev)
            check(ok, f"trends/{days}: the daily active counts and both totals equal a plain-SQL recount",
                  f"{got['active_total']}/{cur} {got['active_prev_total']}/{prev}")
    finally:
        _cleanup(made_users, made_admins)


# -------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s", PREFIX + "%")[0]["n"]
    p = db.sql("SELECT count(*) AS n FROM payments WHERE user_email LIKE %s", PREFIX + "%")[0]["n"]
    b = db.sql("SELECT count(*) AS n FROM bills")[0]["n"] + db.sql("SELECT count(*) AS n FROM exchange_rates")[0]["n"]
    check(n == 0 and m == 0 and p == 0 and b == 0, "clean: no throwaway users, admins, payments, bills or rates are left",
          f"users {n}, admins {m}, payments {p}, bills and rates {b}")


SECTIONS = {"grants": section_grants, "estimate": section_estimate, "money": section_money,
            "trends": section_trends, "clean": section_clean}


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
