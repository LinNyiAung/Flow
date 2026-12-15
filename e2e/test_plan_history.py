"""Plan history: a person's plan as periods (docs/superpowers/specs/2026-12-15-plan-history-design.md).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed. One
asyncio.run(main()) runs the sections.

Sections:
  migration -- Task 1: the plan_periods table, the user_plan_now view and the backfill. Downgrades the SHARED e2e
    database (the one the stub server runs on) to the revision before the plan-history migration, seeds nine people
    through the old plan columns (free, a running trial, pro, lifetime plus that claimed the trial, a lapsed plus the job
    has not downgraded, a downgraded one, an expired trial, a claimed-and-free one, a clamp case), upgrades and checks
    the derived plan of each, the period rows, the schema guards, an up-down-up round trip and the foreign keys
    (Review Focus 5). It leaves the database at head: run nothing else against the stub at the same time.
  store -- Task 2: backend/sql/plan_periods.py called directly: the closing rule, plan changes and reminder-stamp copying,
    the trial claim, the expiry race, the job queries, reminder claims and the history with its admin names.
  fixture -- Task 3: e2e/plan_fixture.py (set_plan_sql, move_plan_end_sql, mark_trial_claimed_sql, periods_of) and the
    pgcompat refusal of plan fields in users writes.
  writers -- Task 4, through the stub: each writer (sign-up, the trial claim, the admin plan editor, the one-click grant,
    the expiry job) leaves the right periods; two trial taps at once (Review Focus 1); an admin acting on a lapsed plan
    the job has not closed (Review Focus 3).
  derived -- Task 4: the plan fields the API shows (/api/auth/me, /api/auth/subscription-status, GET /api/plan and the
    admin detail agree) in each state: new, trial, paid, lifetime, lapsed before and after the job, ended by an admin.
  reminders -- Task 4: the trial and plan-ending reminders, once per period; a plan change keeping the end date sends no
    second one, a new end date in the window re-arms it (Review Focus 4).

  admin -- Task 6: GET /api/admin/users/{id}/plan-history for each admin role, its refusals, and the list after the admin who
    granted a period is deleted (Review Focus 5).

Name sections on the command line to run only those (all by default).
"""
import asyncio
import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plans as t  # noqa: E402  (its alembic / connect / accepted helpers; it also runs stubenv)

BEFORE = "f9b3d5a7c1e4"  # the revision the plan-history migration revises
check = t.check

NOW = datetime.now(UTC).replace(microsecond=0)
E, P, R = NOW + timedelta(days=40), NOW - timedelta(days=10), NOW - timedelta(hours=1)


def seed_user(conn, uid, **cols):
    """A person in the old shape: the plan columns on users."""
    cols = {"id": uid, "name": "t", "email": f"{uid}@planhistory.test", "password": "x", **cols}
    conn.execute(f"INSERT INTO users ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", list(cols.values()))


def derived(conn, ids):
    """uid -> (subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial) from the view."""
    return {r[0]: r[1:] for r in conn.execute(
        "SELECT user_id, subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial "
        "FROM user_plan_now WHERE user_id = ANY(%s)", (list(ids),))}


def periods(conn, uid):
    cur = conn.execute("SELECT * FROM plan_periods WHERE user_id = %s ORDER BY starts_at, id", (uid,))
    names = [c.name for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def row(uid, **over):
    """An insert of a closed plan_periods row (valid unless `over` breaks it)."""
    s = NOW - timedelta(days=30)
    vals = {"id": str(uuid.uuid4()), "user_id": uid, "plan": "plus", "source": "admin", "starts_at": s,
            "ends_at": s + timedelta(hours=1), "ended_at": s + timedelta(hours=1), "end_reason": "expired", **over}
    return (f"INSERT INTO plan_periods ({', '.join(vals)}) VALUES ({', '.join(['%s'] * len(vals))})", list(vals.values()))


def view_exists(conn):
    return bool(conn.execute("SELECT 1 FROM information_schema.views WHERE table_schema = 'public' "
                             "AND table_name = 'user_plan_now'").fetchone())


NINE = ("subscription_type", "subscription_expires_at", "trial_ends_at", "has_claimed_free_trial", "premium_ended_at",
        "trial_reminder_3d_at", "trial_reminder_last_at", "plan_reminder_3d_for", "plan_reminder_last_for")


def old_plan_leftovers(conn):
    """What of the old plan schema on users is still there: the nine columns, the CHECK and ix_users_premium."""
    cols = [c for c in t.column_names(conn, "users") if c in NINE]
    ck = conn.execute("SELECT conname FROM pg_constraint WHERE conname = 'ck_users_subscription_type'").fetchall()
    ix = conn.execute("SELECT indexname FROM pg_indexes WHERE indexname = 'ix_users_premium'").fetchall()
    return sorted(cols), ck, ix


def migration_checks():
    import httpx
    run = uuid.uuid4().hex[:6]
    api_email = f"ph-api-{run}@example.com"  # registered through the API: a person who claimed the trial before the move
    u = {k: f"ph-{k}-{run}" for k in "abcdefghi"}
    ids = list(u.values())
    want = {  # what the view says about each person
        "a": ("free", None, None, False), "b": ("plus", E, E, True), "c": ("pro", E, None, False),
        "d": ("plus", None, None, True), "e": ("plus", P, None, False), "f": ("free", P, None, False),
        "g": ("free", P, None, True), "h": ("free", None, None, True), "i": ("free", P, None, False),
    }
    with t.connect() as conn:
        at_head = t.current_revision(conn)
        check(at_head not in (None, BEFORE), "migration: the e2e database starts past the plan-history revision", at_head)
        left = old_plan_leftovers(conn)
        check(left == ([], [], []), "migration: at head users has none of the nine plan columns, nor ck_users_subscription_type "
              "or ix_users_premium", left)
        try:
            # A person registered through the API (at head), for "migrated people cannot claim a second trial" below.
            with httpx.Client(base_url=BASE, timeout=60) as api:
                api.post("/api/auth/register", json={"name": "ph-api", "email": api_email, "password": "secret123"})
                conn.execute("UPDATE users SET is_verified = true WHERE email = %s", (api_email,))
                login = api.post("/api/auth/login", json={"email": api_email, "password": "secret123"})
            api_token = login.json().get("access_token") if login.status_code == 200 else None
            check(api_token, "migration: a person registered through the API can sign in (set-up)", login.status_code)
            api_uid = conn.execute("SELECT id FROM users WHERE email = %s", (api_email,)).fetchone()[0]

            ok, out = t.alembic("downgrade", BEFORE)
            check(ok and t.current_revision(conn) == BEFORE and "plan_periods" not in t.table_names(conn)
                  and not view_exists(conn), "migration: downgrade to the previous revision drops the table and the view", out)

            seed_user(conn, u["a"])
            seed_user(conn, u["b"], subscription_type="plus", subscription_expires_at=E, trial_ends_at=E,
                      has_claimed_free_trial=True, trial_reminder_3d_at=R)
            seed_user(conn, u["c"], subscription_type="pro", subscription_expires_at=E, plan_reminder_3d_for=E,
                      plan_reminder_last_for=E - timedelta(days=30))
            seed_user(conn, u["d"], subscription_type="plus", has_claimed_free_trial=True)
            seed_user(conn, u["e"], subscription_type="plus", subscription_expires_at=P)
            seed_user(conn, u["f"], subscription_expires_at=P, premium_ended_at=P)
            seed_user(conn, u["g"], subscription_expires_at=P, trial_ends_at=P, has_claimed_free_trial=True)
            seed_user(conn, u["h"], has_claimed_free_trial=True)
            seed_user(conn, u["i"], subscription_expires_at=P, created_at=NOW)
            # The API person: plus, lifetime, claimed (the old columns).
            conn.execute("UPDATE users SET subscription_type = 'plus', subscription_expires_at = NULL, "
                         "has_claimed_free_trial = true WHERE id = %s", (api_uid,))

            ok, out = t.alembic("upgrade", "head")
            check(ok and t.current_revision(conn) == at_head, "migration: upgrade to head runs on the seeded people", out)
            check({"plan_periods"} <= t.table_names(conn) and view_exists(conn),
                  "migration: the table and the view exist at head")
            left = old_plan_leftovers(conn)
            check(left == ([], [], []), "migration: after upgrade users has none of the nine plan columns, nor "
                  "ck_users_subscription_type or ix_users_premium", left)
            with httpx.Client(base_url=BASE, timeout=60) as api:
                r = api.post("/api/auth/claim-free-trial", headers={"Authorization": f"Bearer {api_token}"})
            check(r.status_code == 400 and not [p for p in periods(conn, api_uid) if p["ended_at"] is None and p["source"] == "trial"],
                  "migration: a migrated person (plus lifetime, claimed) cannot claim a second trial: 400", (r.status_code, r.text[:150]))
            got = derived(conn, ids)
            for k, v in want.items():
                check(got.get(u[k]) == v, f"backfill: person {k} derives {v}", got.get(u[k]))

            pb, pc, pd, pg = (periods(conn, u[k]) for k in "bcdg")
            check(len(pb) == 1 and pb[0]["source"] == "trial" and pb[0]["reminder_soon_at"] == R,
                  "backfill: b's period is a trial carrying its reminder stamp", pb)
            check(len(pc) == 1 and pc[0]["source"] == "migrated" and pc[0]["reminder_soon_at"] is not None
                  and pc[0]["reminder_last_at"] is None,
                  "backfill: c's period is migrated, the 3-day reminder counted as sent and the last-day one not", pc)
            check(len(pd) == 2 and sorted(p["source"] for p in pd) == ["migrated", "trial"]
                  and sorted(p["ended_at"] is None for p in pd) == [False, True],
                  "backfill: d has an open migrated period and a closed trial", pd)
            check(len(pg) == 1 and pg[0]["source"] == "trial" and pg[0]["end_reason"] == "expired",
                  "backfill: g has one closed, expired trial", pg)
            pi = periods(conn, u["i"])
            check(len(pi) == 1 and pi[0]["starts_at"] <= pi[0]["ends_at"], "backfill: i's clamped period starts before it ends", pi)
            check(not periods(conn, u["a"]), "backfill: a free person with no history has no period")
            two_open = conn.execute("SELECT user_id FROM plan_periods WHERE ended_at IS NULL GROUP BY user_id "
                                    "HAVING count(*) > 1").fetchall()
            check(not two_open, "backfill: nobody has two open periods", two_open)
            check(conn.execute("SELECT count(*) FROM user_plan_now WHERE user_id = ANY(%s)", (ids,)).fetchone()[0] == 9,
                  "view: one row per person")

            # Schema guards: every probe is rolled back.
            check(not t.accepted(conn, row(u["b"], ended_at=None, end_reason=None, ends_at=None)),
                  "schema: a second open period for a person is rejected")
            check(t.accepted(conn, row(u["b"])), "schema: a closed period beside the open one is accepted")
            for k in "dgh":
                check(not t.accepted(conn, row(u[k], source="trial"))
                      and t.accepted(conn, row(u[k], source="admin")),
                      f"schema: a second trial for {k} is rejected (another kind of period is accepted)")
            check(not t.accepted(conn, row(u["a"], plan="free")) and t.accepted(conn, row(u["a"], plan="pro")),
                  "schema: plan 'free' is rejected")
            check(not t.accepted(conn, row(u["a"], end_reason=None)),
                  "schema: ended_at without an end_reason is rejected")
            check(not t.accepted(conn, row(u["a"], ended_at=None)),
                  "schema: an end_reason without ended_at is rejected")
            check(not t.accepted(conn, row(u["a"], ends_at=NOW - timedelta(days=31))),
                  "schema: ends_at before starts_at is rejected")
            check(not t.accepted(conn, row(u["a"], source="gift")), "schema: an unknown source is rejected")

            # Up-down-up.
            ok, out = t.alembic("downgrade", BEFORE)
            check(ok and "plan_periods" not in t.table_names(conn) and not view_exists(conn),
                  "up_down_up: the second downgrade drops the table and the view", out)
            # The downgrade rebuilds the nine columns from the periods.
            cols = ", ".join(NINE)
            old = {r[0]: dict(zip(NINE, r[1:])) for r in conn.execute(
                f"SELECT id, {cols} FROM users WHERE id = ANY(%s)", (ids,))}
            check(not t.accepted(conn, ("UPDATE users SET subscription_type = 'gold' WHERE id = %s", (u["a"],))),
                  "downgrade: ck_users_subscription_type is back")
            check(conn.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_users_premium'").fetchone() is not None,
                  "downgrade: ix_users_premium is back")
            for k in "bcdefgh":
                o = old.get(u[k], {})
                check((o.get("subscription_type"), o.get("subscription_expires_at"), o.get("has_claimed_free_trial"))
                      == (want[k][0], want[k][1], want[k][3]),
                      f"downgrade: person {k} gets subscription_type, subscription_expires_at and has_claimed_free_trial "
                      "back as seeded", o)
            check(old[u["b"]]["trial_ends_at"] == E and old[u["g"]]["trial_ends_at"] == P,
                  "downgrade: trial_ends_at is back for b (running trial) and g (expired trial)",
                  (old[u["b"]]["trial_ends_at"], old[u["g"]]["trial_ends_at"]))
            check(old[u["f"]]["premium_ended_at"] == P, "downgrade: f's premium_ended_at is the date it lapsed",
                  old[u["f"]]["premium_ended_at"])
            check(old[u["b"]]["trial_reminder_3d_at"] == R, "downgrade: b's trial_reminder_3d_at is the stamp it had",
                  old[u["b"]]["trial_reminder_3d_at"])
            check(old[u["c"]]["plan_reminder_3d_for"] == E and old[u["c"]]["plan_reminder_last_for"] is None,
                  "downgrade: c's plan_reminder_3d_for is its end date; plan_reminder_last_for stays empty (it was for "
                  "another date)", (old[u["c"]]["plan_reminder_3d_for"], old[u["c"]]["plan_reminder_last_for"]))
            ok, out = t.alembic("upgrade", "head")
            got = derived(conn, ids)
            check(ok and all(got.get(u[k]) == want[k] for k in "bcdefghi"),
                  "up_down_up: the same plan for b..i after downgrade and upgrade", f"{out} {got}")

            # Foreign keys (Review Focus 5), last: they change the seeded people.
            pay, req = str(uuid.uuid4()), str(uuid.uuid4())
            conn.execute("INSERT INTO payments (id, user_id, user_email, plan, months, amount_mmk, source, paid_at) "
                         "VALUES (%s, %s, 'c@planhistory.test', 'pro', 1, 1000, 'entered', %s)", (pay, u["c"], NOW))
            conn.execute("INSERT INTO upgrade_requests (id, user_id, plan) VALUES (%s, %s, 'pro')", (req, u["c"]))
            link = row(u["c"], payment_id=pay, upgrade_request_id=req)
            conn.execute(*link)
            conn.execute("DELETE FROM payments WHERE id = %s", (pay,))
            conn.execute("DELETE FROM upgrade_requests WHERE id = %s", (req,))
            r = conn.execute("SELECT payment_id, upgrade_request_id FROM plan_periods WHERE id = %s",
                             (link[1][0],)).fetchone()
            check(r == (None, None), "fk: deleting a payment and an upgrade request leaves the period, links empty", r)
            conn.execute(*row(u["a"]))
            conn.execute("DELETE FROM users WHERE id = %s", (u["a"],))
            check(not conn.execute("SELECT 1 FROM plan_periods WHERE user_id = %s", (u["a"],)).fetchone(),
                  "fk: deleting a person deletes their periods")
        finally:
            ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
            conn.execute("DELETE FROM users WHERE id = ANY(%s) OR email = %s", (ids, api_email))
            check(ok and t.current_revision(conn) == at_head, "migration: the e2e database is left at head", out)


def store_user(conn, uid):
    conn.execute("INSERT INTO users (id, name, email, password) VALUES (%s, 't', %s, 'x')", (uid, f"{uid}@planhistory.test"))


def store_admin(conn, aid):
    conn.execute("INSERT INTO admins (id, name, email, password, role, created_at) VALUES (%s, 'Ada', %s, 'x', "
                 "'super_admin', now())", (aid, f"{aid}@planhistory.test"))


def store_rows(conn, uid):
    cur = conn.execute("SELECT * FROM plan_periods WHERE user_id = %s ORDER BY starts_at, id", (uid,))
    names = [c.name for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


async def store_checks():
    """Section "store" (Task 2): backend/sql/plan_periods.py called directly."""
    from sqlalchemy.exc import IntegrityError
    from sql.db import dispose_engine
    try:
        from sql import plan_periods as pp
    except ImportError as e:
        check(False, "store: backend/sql/plan_periods.py exists", e)
        return

    run = uuid.uuid4().hex[:6]
    u = {k: f"ps-u{k}-{run}" for k in range(1, 16)}
    A = f"ps-admin-{run}"
    now = NOW
    day = timedelta(days=1)
    with t.connect() as conn:
        try:
            store_admin(conn, A)
            for uid in u.values():
                store_user(conn, uid)

            # open_period, current, a second open period
            p1 = await pp.open_period(u[1], "plus", "admin", now - day, None)
            cur = await pp.current(u[1])
            check(cur and cur["id"] == p1["id"] and cur["plan"] == "plus" and cur["ends_at"] is None,
                  "store: open_period (lifetime plus) is the current period", cur)
            try:
                await pp.open_period(u[1], "pro", "admin", now, E)
                check(False, "store: a second open period raises IntegrityError")
            except IntegrityError:
                check(True, "store: a second open period raises IntegrityError")

            # close_current: replaced, and the closing rule for a lapsed period
            c1 = await pp.close_current(u[1], now, "replaced", A)
            check(c1 and c1["ended_at"] == now and c1["end_reason"] == "replaced" and c1["ended_by"] == A
                  and await pp.current(u[1]) is None, "store: close_current closes at now with the reason and admin", c1)
            check(await pp.close_current(u[1], now, "replaced", A) is None,
                  "store: close_current with no current period returns None")
            lapsed_end = now - timedelta(hours=1)
            await pp.open_period(u[2], "plus", "admin", now - 3 * day, lapsed_end)
            c2 = await pp.close_current(u[2], now, "ended_by_admin", A)
            check(c2 and c2["end_reason"] == "expired" and c2["ended_at"] == lapsed_end and c2["ended_by"] is None,
                  "store: a lapsed period closes 'expired' at its own ends_at, ended_by NULL", c2)

            # change_plan: stamp copying
            t1, t2, t3, t4, t5 = (now + timedelta(seconds=i) for i in range(1, 6))
            q = await pp.open_period(u[3], "plus", "admin", now - 5 * day, E)
            check(await pp.claim_reminder(q["id"], "soon", t1), "store: claim_reminder 'soon' on an open row is True")
            n1 = await pp.change_plan(u[3], "pro", E, t2, A)
            old = store_rows(conn, u[3])[0]
            check(n1 and n1["plan"] == "pro" and n1["source"] == "admin" and n1["granted_by"] == A
                  and n1["starts_at"] == t2 and n1["reminder_soon_at"] == t1 and old["end_reason"] == "replaced"
                  and old["ended_by"] == A, "store: change_plan keeps the end date, copies the reminder stamp", n1)
            n2 = await pp.change_plan(u[3], "pro", E + day, t3, A)
            check(n2 and n2["reminder_soon_at"] is None and n2["reminder_last_at"] is None,
                  "store: change_plan to a new end date starts with no reminder stamps", n2)
            tr = await pp.open_period(u[4], "plus", "trial", now - day, E)
            await pp.claim_reminder(tr["id"], "soon", t1)
            n4 = await pp.change_plan(u[4], "plus", E, t2, A)
            check(n4 and n4["reminder_soon_at"] is None and n4["source"] == "admin",
                  "store: a stamp is not copied from a trial", n4)

            # change_plan to Free, and the guard
            before = store_rows(conn, u[3])
            check(await pp.change_plan(u[3], "free", None, t4, A) is None, "store: change_plan to free returns None")
            rows3 = store_rows(conn, u[3])
            last = max(rows3, key=lambda r: r["ended_at"])
            check(last["end_reason"] == "ended_by_admin" and last["ended_by"] == A and last["ended_at"] == t4
                  and await pp.current(u[3]) is None, "store: free closes the current row 'ended_by_admin'", last)
            check(await pp.change_plan(u[3], "free", None, t5, A) is None and store_rows(conn, u[3]) == rows3
                  and len(rows3) == len(before), "store: free again changes no row")
            try:
                await pp.change_plan(u[3], "plus", now - timedelta(seconds=1), t5, A)
                check(False, "store: a paid plan ending before now raises ValueError")
            except ValueError:
                check(store_rows(conn, u[3]) == rows3, "store: a paid plan ending before now raises ValueError, no change")

            # claim_trial
            check(await pp.claim_trial(u[5], now, E), "store: claim_trial on a person with no periods is True")
            r5 = store_rows(conn, u[5])
            check(len(r5) == 1 and (r5[0]["plan"], r5[0]["source"], r5[0]["ends_at"]) == ("plus", "trial", E)
                  and r5[0]["ended_at"] is None, "store: the trial row is open plus/trial ending at ends_at", r5)
            check(not await pp.claim_trial(u[5], now, E) and len(store_rows(conn, u[5])) == 1,
                  "store: a second claim_trial is False, one trial row")
            await pp.open_period(u[6], "pro", "admin", now - day, E)
            check(not await pp.claim_trial(u[6], now, E) and len(store_rows(conn, u[6])) == 1,
                  "store: claim_trial while a pro period runs is False, no trial row")
            lapsed7 = now - timedelta(hours=2)
            await pp.open_period(u[7], "plus", "admin", now - 3 * day, lapsed7)
            check(await pp.claim_trial(u[7], now, E), "store: claim_trial over a lapsed period is True")
            r7 = store_rows(conn, u[7])
            check(len(r7) == 2 and r7[0]["end_reason"] == "expired" and r7[0]["ended_at"] == lapsed7
                  and r7[1]["source"] == "trial" and r7[1]["ended_at"] is None,
                  "store: the lapsed period is closed 'expired' at its ends_at and the trial is open", r7)
            check(await pp.claim_trial(f"ps-nobody-{run}", now, E) is False, "store: claim_trial for no such user is False")

            # job queries (before expiry below touches their rows)
            mine = set(u.values())
            await pp.open_period(u[10], "plus", "admin", now - 3 * day, now - timedelta(minutes=30))  # lapsed
            await pp.open_period(u[11], "pro", "admin", now - day, None)  # lifetime
            await pp.open_period(u[12], "pro", "admin", now - day, now + 20 * day)  # running
            due = [d for d in await pp.due_to_expire(now) if d["_id"] in mine]
            check({d["_id"] for d in due} == {u[10]}, "store: due_to_expire lists lapsed open rows only (not lifetime, "
                  "running or closed)", [d["_id"] for d in due])
            d = due[0] if due else {}
            check(set(d) == {"_id", "period_id", "plan", "source", "ends_at", "language", "timezone"}
                  and d.get("plan") == "plus" and d.get("language") == "en" and d.get("timezone") is None,
                  "store: due_to_expire row shape", d)
            await pp.open_period(u[13], "plus", "trial", now - day, now + day)  # trial in the window
            await pp.open_period(u[14], "plus", "admin", now - day, now + 2 * day)  # paid in the window
            await pp.open_period(u[15], "plus", "trial", now - day, now + 10 * day)  # trial outside it
            soon_t = {d["_id"] for d in await pp.ending_soon(now, now + 3 * day, trial=True)} & mine
            soon_p = {d["_id"] for d in await pp.ending_soon(now, now + 3 * day, trial=False)} & mine
            check(soon_t == {u[13]} and soon_p == {u[14]}, "store: ending_soon splits trials from paid plans, in the window",
                  (soon_t, soon_p))

            # expiry races (Review Focus 2)
            p9 = await pp.open_period(u[9], "plus", "admin", now - 3 * day, now - timedelta(minutes=10))
            check(await pp.expire_if_unchanged(p9["id"], p9["ends_at"]), "store: expire_if_unchanged closes an unchanged row")
            r9 = store_rows(conn, u[9])[0]
            check(r9["ended_at"] == p9["ends_at"] and r9["end_reason"] == "expired" and r9["ended_by"] is None,
                  "store: the expiry closes 'expired' at ends_at", r9)
            check(not await pp.expire_if_unchanged(p9["id"], p9["ends_at"]), "store: a second expire_if_unchanged is False")
            p8 = await pp.open_period(u[8], "plus", "admin", now - 3 * day, now - timedelta(hours=1))
            new8 = await pp.change_plan(u[8], "plus", E, now, A)
            check(not await pp.expire_if_unchanged(p8["id"], p8["ends_at"])
                  and (await pp.current(u[8]))["id"] == new8["id"],
                  "store: an admin change before the job's close wins; the job's close changes nothing")

            # reminder claims
            check(not await pp.claim_reminder(c2["id"], "soon", now), "store: claim_reminder on a closed row is False")
            pr = await pp.open_period(u[1], "plus", "admin", now, now + 2 * day)  # u1 has no open period any more
            won = await asyncio.gather(*[pp.claim_reminder(pr["id"], "last", now) for _ in range(4)])
            check(sorted(won) == [False, False, False, True], "store: four concurrent claim_reminder give one True", won)

            # history
            await pp.change_plan(u[3], "plus", E, now + timedelta(seconds=10), A)  # one more row, open
            hist = await pp.history(u[3])
            # the view's order: ended_at DESC NULLS FIRST, starts_at DESC, id DESC
            want_order = sorted(hist, key=lambda r: (r["ended_at"] is None, r["ended_at"] or now, r["starts_at"], r["id"]),
                                reverse=True)
            check(len(hist) == 4 and hist[0]["ended_at"] is None and hist == want_order
                  and hist[-1]["starts_at"] == now - 5 * day,
                  "store: history is newest first, the open row on top", [(r["plan"], r["ended_at"]) for r in hist])
            check(all(r["granted_by_email"] == f"{A}@planhistory.test" and r["granted_by_name"] == "Ada"
                      for r in hist if r["granted_by"] == A), "store: history carries the granting admin's name and e-mail")
            ended = [r for r in hist if r["ended_by"] == A]
            check(ended and all(r["ended_by_email"] == f"{A}@planhistory.test" for r in ended),
                  "store: history carries the ending admin's e-mail")
            conn.execute("DELETE FROM admins WHERE id = %s", (A,))
            hist2 = await pp.history(u[3])
            check(len(hist2) == len(hist) and all(r["granted_by_name"] is None and r["granted_by_email"] is None
                                                  and r["ended_by_email"] is None for r in hist2),
                  "store: after the admin is deleted the rows stay, with name and e-mail None")
        finally:
            conn.execute("DELETE FROM users WHERE id = ANY(%s)", (list(u.values()),))
            conn.execute("DELETE FROM admins WHERE id = %s", (A,))
            await dispose_engine()


def fixture_checks():
    """Section "fixture" (Task 3): e2e/plan_fixture.py and the pgcompat guard."""
    import pgcompat
    try:
        import plan_fixture as pf
    except ImportError as e:
        check(False, "fixture: e2e/plan_fixture.py exists", e)
        return

    run = uuid.uuid4().hex[:6]
    u = f"pf-u-{run}"
    day, hour = timedelta(days=1), timedelta(hours=1)
    with t.connect() as conn:
        try:
            store_user(conn, u)

            pf.set_plan_sql(u, "plus", E)
            check(derived(conn, [u])[u] == ("plus", E, None, False), "fixture: a paid plan with an end", derived(conn, [u]).get(u))
            check(old_plan_leftovers(conn) == ([], [], []), "fixture: users has no old plan columns to mirror")

            pf.set_plan_sql(u, "plus", E, trial=True)
            check(derived(conn, [u])[u] == ("plus", E, E, True), "fixture: a trial", derived(conn, [u]).get(u))

            pf.set_plan_sql(u, "free")
            check(derived(conn, [u])[u] == ("free", None, None, True),
                  "fixture: free after a trial keeps the claim (closed trial marker)", derived(conn, [u]).get(u))

            pf.set_plan_sql(u, "pro", NOW - day)
            got = derived(conn, [u])[u]
            check(got[:3] == ("pro", NOW - day, None), "fixture: a paid plan whose end has passed", got)

            pf.set_plan_sql(u, "plus", E)
            n = pf.move_plan_end_sql(u, NOW - hour)
            check(n == 1 and derived(conn, [u])[u][1] == NOW - hour,
                  "fixture: move_plan_end_sql moves the end of the current period", (n, derived(conn, [u])[u]))
            check(pf.move_plan_end_sql(f"nobody-{run}", NOW) == 0, "fixture: move_plan_end_sql on nobody updates 0")

            pf.set_plan_sql(u, "free", NOW - day)
            got = derived(conn, [u])[u]
            check(got[0] == "free" and got[1] == NOW - day, "fixture: free with a past end", got)

            for bad, why in ((("free", NOW + day), "free with a future end"), (("plus", None, True), "a trial without an end"),
                             (("free", NOW + day, True), "a free trial"), (("gold", E), "an unknown plan")):
                try:
                    pf.set_plan_sql(u, *bad)
                    raised = False
                except ValueError:
                    raised = True
                check(raised, f"fixture: set_plan_sql refuses {why}")

            pf.set_plan_sql(u, "plus", E)
            pf.mark_trial_claimed_sql(u)
            pf.mark_trial_claimed_sql(u)
            check(derived(conn, [u])[u] == ("plus", E, None, True) and len(pf.periods_of(u)) == 2,
                  "fixture: mark_trial_claimed_sql adds one closed trial marker, once", [(p["plan"], p["source"]) for p in pf.periods_of(u)])
            check(pf.periods_of(u)[0]["ended_at"] is None, "fixture: periods_of lists the open period first")

            try:
                pgcompat.get_db().users.update_one({"_id": u}, {"$set": {"subscription_type": "plus"}})
                raised = False
            except NotImplementedError as e:
                raised = "plan_fixture" in str(e)
            check(raised, "fixture: pgcompat refuses a plan field in a users $set")
            try:
                pgcompat.get_db().users.insert_one({"_id": f"{u}-x", "name": "t", "email": f"{u}-x@planhistory.test",
                                                    "password": "x", "subscription_type": "plus"})
                raised = False
            except NotImplementedError:
                raised = True
            check(raised, "fixture: pgcompat refuses a plan field in a users insert")
        finally:
            conn.execute("DELETE FROM users WHERE id = ANY(%s)", ([u, f"{u}-x"],))


# ---------------------------------------------------------------- Task 4: the server reads and writes plan periods
BASE = "http://127.0.0.1:8765"
FUTURE = "The end date must be in the future"


def api_time(value):
    """A datetime from the API (ISO text; naive means UTC) as an aware datetime; None stays None."""
    if value is None:
        return None
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def secs(when):
    """`when` to whole seconds: an end date sent through the API is stored as sent."""
    return when.replace(microsecond=0)


class Stub:
    """People and one admin on the stub, for the Task 4 sections; clean() removes everything they made."""

    def __init__(self, label):
        import httpx
        import pgcompat
        self.tag = f"{label}-{uuid.uuid4().hex[:5]}"
        self.c = httpx.Client(base_url=BASE, timeout=60)
        self.db = pgcompat.get_db()
        self.made = t.make_admins(self.db, ("admin",))
        self.AD = t.admin_login(self.c, self.made["admin"])
        self.admin_id = self.db.admins.find_one({"email": self.made["admin"]})["_id"]

    def register(self, name):
        email = f"phx-{name}-{self.tag}@example.com"
        self.c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
        self.db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        token = self.c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
        return self.db.users.find_one({"email": email})["_id"], {"Authorization": f"Bearer {token}"}

    def put(self, uid, plan, ends=None, **more):
        """The admin plan editor (PUT /api/admin/users/{id}/subscription)."""
        body = {"subscription_type": plan, **more}
        if ends is not None:
            body["subscription_expires_at"] = ends.isoformat()
        return self.c.put(f"/api/admin/users/{uid}/subscription", headers=self.AD, json=body)

    def claim(self, h):
        return self.c.post("/api/auth/claim-free-trial", headers=h)

    def notes(self, uid, *types):
        return list(self.db.notifications.find({"user_id": uid, "type": {"$in": list(types)}}))

    def seen(self, uid, h):
        """(subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial, effective plan) as the API
        shows it, and the subscription-status body. ("disagree", ...) when /api/auth/me, subscription-status,
        GET /api/plan and the admin detail do not tell the same story."""
        me = self.c.get("/api/auth/me", headers=h).json()
        st = self.c.get("/api/auth/subscription-status", headers=h).json()
        pl = self.c.get("/api/plan", headers=h).json()
        ad = self.c.get(f"/api/admin/users/{uid}", headers=self.AD).json()
        try:
            got = (me["subscription_type"], api_time(me["subscription_expires_at"]), api_time(ad["trial_ends_at"]),
                   me["has_claimed_free_trial"], st["plan"])
            paid = got[4] != "free"
            agree = (st["subscription_type"] == ad["subscription_type"] == got[0]
                     and api_time(st["expires_at"]) == api_time(ad["subscription_expires_at"]) == got[1]
                     and pl["plan"] == ad["effective_plan"] == got[4]
                     and api_time(pl["expires_at"]) == (got[1] if paid else None)
                     and api_time(pl["trial_ends_at"]) == got[2] and pl["is_trial"] == st["is_trial"] == (got[2] is not None))
        except (KeyError, TypeError, AttributeError):
            agree = False
        if not agree:
            return ("disagree", me, st, {k: pl.get(k) for k in ("plan", "expires_at", "is_trial", "trial_ends_at")}, ad), st
        return got, st

    def clean(self):
        try:
            self.db.sql("DELETE FROM payments WHERE user_email LIKE %s", f"phx-%-{self.tag}@example.com")
            self.db.users.delete_many({"email": {"$regex": f"^phx-.*-{self.tag}@"}})
        finally:
            self.db.admins.delete_many({"email": {"$in": list(self.made.values())}})
            self.c.close()


def head(periods):
    """The newest period (periods_of order), or {} when there is none."""
    return periods[0] if periods else {}


async def writers_checks():
    """Section "writers" (Task 4)."""
    import stubenv
    import subscription_service as ss
    import tunables
    from plan_fixture import move_plan_end_sql, periods_of, plan_fields
    from sql.db import dispose_engine
    stubenv.patch_loaded_modules()  # no real push from the in-process job; notices are still stored
    s = Stub("w")
    try:
        await tunables.load()
        days = tunables.get("trial_days")
        E = secs(datetime.now(UTC) + timedelta(days=40))

        uid, h = s.register("trial")
        check(periods_of(uid) == [], "writers: registering adds no period", periods_of(uid))
        before = datetime.now(UTC)
        r = s.claim(h)
        ps = periods_of(uid)
        p = head(ps)
        check(r.status_code == 200 and len(ps) == 1 and (p["plan"], p["source"]) == ("plus", "trial")
              and p["ended_at"] is None and abs(p["starts_at"] - before) < timedelta(seconds=5)
              and p["ends_at"] == p["starts_at"] + timedelta(days=days),
              f"writers: claiming the trial adds one open ('plus', 'trial') period, starting now and ending {days} days "
              "later", (r.status_code, ps))

        r = s.put(uid, "plus", E, amount_received_mmk=5000)
        ps = periods_of(uid)
        pay = s.db.sql("SELECT id FROM payments WHERE user_id = %s", uid)
        trial = next((x for x in ps if x["source"] == "trial"), {})
        new = head(ps)
        check(r.status_code == 200 and trial.get("end_reason") == "replaced" and trial.get("ended_by") == s.admin_id,
              "writers: an admin's Plus closes the running trial 'replaced', ended by that admin", (r.status_code, ps))
        check(len(ps) == 2 and new.get("ended_at") is None
              and (new.get("plan"), new.get("source"), new.get("ends_at")) == ("plus", "admin", E)
              and new.get("granted_by") == s.admin_id and len(pay) == 1 and new.get("payment_id") == pay[0]["id"],
              "writers: and opens ('plus', 'admin') ending E, granted by the admin, linked to the payment it recorded",
              (ps, pay))
        r = s.put(uid, "plus", E)
        check(r.status_code == 200 and periods_of(uid) == ps,
              "writers: re-saving the same plan and end date changes no period", (r.status_code, periods_of(uid)))
        r = s.put(uid, "plus", datetime.now(UTC) - timedelta(minutes=1))
        check(r.status_code == 400 and r.json().get("detail") == FUTURE and periods_of(uid) == ps,
              "writers: Plus with an end a minute ago is a 400 'The end date must be in the future', no period added",
              f"{r.status_code} {r.text[:150]}")
        r = s.put(uid, "free")
        ps = periods_of(uid)
        check(r.status_code == 200 and len(ps) == 2 and head(ps).get("source") == "admin"
              and head(ps).get("end_reason") == "ended_by_admin" and head(ps).get("ended_by") == s.admin_id,
              "writers: Free closes the current period 'ended_by_admin', ended by the admin", ps)
        r = s.put(uid, "free")
        check(r.status_code == 200 and periods_of(uid) == ps, "writers: Free again changes no period")
        uid2, _ = s.register("free-end")
        s.put(uid2, "plus", E)
        r = s.put(uid2, "free", E)
        f = plan_fields(uid2) or {}
        check(r.status_code == 200 and f.get("subscription_type") == "free" and f.get("subscription_expires_at") is None
              and head(periods_of(uid2)).get("end_reason") == "ended_by_admin",
              "writers: an end date sent with Free is ignored (derived expiry None)", (r.status_code, f))

        uid3, h3 = s.register("grant")
        s.c.post("/api/plan/upgrade-request", headers=h3, json={"plan": "pro"})
        rid = (s.db.sql("SELECT id FROM upgrade_requests WHERE user_id = %s", uid3) or [{}])[0].get("id")
        r = s.c.post(f"/api/admin/upgrade-requests/{rid}/grant", headers=s.AD, json={})
        p = head(periods_of(uid3))
        check(rid and r.status_code == 200 and p.get("ended_at") is None
              and (p.get("plan"), p.get("source"), p.get("upgrade_request_id"), p.get("granted_by"))
              == ("pro", "request", rid, s.admin_id),
              "writers: granting a pending Pro request opens ('pro', 'request') linked to the request",
              (r.status_code, p))

        uid4, _ = s.register("job")
        s.put(uid4, "plus", E)
        lapsed = secs(datetime.now(UTC) - timedelta(hours=1))
        move_plan_end_sql(uid4, lapsed)
        await ss.expire_paid_plans()
        ps = periods_of(uid4)
        check(len(ps) == 1 and head(ps).get("end_reason") == "expired" and head(ps).get("ended_at") == lapsed
              and head(ps).get("ended_by") is None and len(s.notes(uid4, "subscription_expired")) == 1,
              "writers: the expiry job closes a lapsed period 'expired' at its own end and stores one notice", ps)
        await ss.expire_paid_plans()
        check(periods_of(uid4) == ps and len(s.notes(uid4, "subscription_expired")) == 1,
              "writers: a second job run closes nothing and sends no second notice")

        # Review Focus 1: two taps at once
        uid5, h5 = s.register("taps")
        gate = threading.Barrier(2)

        def tap(_):
            import httpx
            with httpx.Client(base_url=BASE, timeout=60) as cc:
                gate.wait()
                return cc.post("/api/auth/claim-free-trial", headers=h5).status_code
        with ThreadPoolExecutor(2) as pool:
            codes = sorted(pool.map(tap, range(2)))
        trials = [x for x in periods_of(uid5) if x["source"] == "trial"]
        check(codes == [200, 400] and len(trials) == 1,
              "writers: two trial claims at once give one 200 and one 400, and one trial period (Review Focus 1)",
              (codes, trials))

        # Review Focus 3: an admin acts on a lapsed plan the job has not closed yet
        x, _ = s.register("lapsed-change")
        s.put(x, "plus", E)
        lapsed = secs(datetime.now(UTC) - timedelta(hours=1))
        move_plan_end_sql(x, lapsed)
        r = s.put(x, "pro", E + timedelta(days=5))
        ps = periods_of(x)
        old = next((p for p in ps if p["plan"] == "plus"), {})
        check(r.status_code == 200 and old.get("end_reason") == "expired" and old.get("ended_at") == lapsed
              and old.get("ended_by") is None and head(ps).get("plan") == "pro" and head(ps).get("ended_at") is None,
              "writers: an admin change on a lapsed plan closes it 'expired' at its own end, no admin (Review Focus 3)", ps)
        check(not s.notes(x, "subscription_expired"), "writers: and no 'plan ended' notice is sent")
        await ss.expire_paid_plans()
        check(periods_of(x) == ps and not s.notes(x, "subscription_expired"),
              "writers: a later job run closes nothing and sends nothing for it")
        y, _ = s.register("lapsed-free")
        s.put(y, "plus", E)
        lapsed = secs(datetime.now(UTC) - timedelta(hours=2))
        move_plan_end_sql(y, lapsed)
        r = s.put(y, "free")
        f = plan_fields(y) or {}
        check(r.status_code == 200 and f.get("subscription_type") == "free" and f.get("subscription_expires_at") == lapsed,
              "writers: Free on a lapsed plan keeps its old end as the derived expiry (Review Focus 3)", f)
    finally:
        s.clean()
        await dispose_engine()


async def derived_checks():
    """Section "derived" (Task 4): the plan fields as the API shows them, in each state."""
    import stubenv
    import subscription_service as ss
    from plan_fixture import move_plan_end_sql, periods_of
    from sql.db import dispose_engine
    stubenv.patch_loaded_modules()
    s = Stub("d")
    try:
        E = secs(datetime.now(UTC) + timedelta(days=40))
        lapsed = secs(datetime.now(UTC) - timedelta(hours=1))

        def state(label, want, uid, h, **status):
            got, st = s.seen(uid, h)
            check(got == want and all(st.get(k) == v for k, v in status.items()),
                  f"derived: {label} is {want}", (got, {k: st.get(k) for k in status}))

        uid, h = s.register("new")
        state("a new user", ("free", None, None, False, "free"), uid, h)
        uid, h = s.register("trial")
        s.claim(h)
        T = head(periods_of(uid)).get("ends_at")
        state("a claimed trial", ("plus", T, T, True, "plus"), uid, h)
        uid, h = s.register("plus")
        s.put(uid, "plus", E)
        state("an admin Plus", ("plus", E, None, False, "plus"), uid, h)
        uid, h = s.register("life")
        s.put(uid, "pro")
        state("a lifetime Pro", ("pro", None, None, False, "pro"), uid, h)
        uid, h = s.register("lapsed")
        s.put(uid, "plus", E)
        move_plan_end_sql(uid, lapsed)
        state("an admin Plus moved to an hour ago", ("plus", lapsed, None, False, "free"), uid, h, is_expired=True)
        await ss.expire_paid_plans()
        state("the same after the job", ("free", lapsed, None, False, "free"), uid, h, is_expired=False)
        uid, h = s.register("ended")
        s.put(uid, "plus", E)
        s.put(uid, "free")
        state("an admin Plus, then Free", ("free", None, None, False, "free"), uid, h)
        uid, h = s.register("trial-over")
        s.claim(h)
        move_plan_end_sql(uid, lapsed)
        await ss.expire_paid_plans()
        state("a trial past its end, after the job", ("free", lapsed, None, True, "free"), uid, h)
    finally:
        s.clean()
        await dispose_engine()


async def reminders_checks():
    """Section "reminders" (Task 4): once per period; Review Focus 4."""
    import stubenv
    import subscription_service as ss
    import tunables
    from plan_fixture import move_plan_end_sql, periods_of
    from sql.db import dispose_engine
    stubenv.patch_loaded_modules()
    s = Stub("r")
    try:
        await tunables.load()
        uid, h = s.register("trial")
        s.claim(h)
        move_plan_end_sql(uid, datetime.now(UTC) + timedelta(days=2, hours=12))
        await ss.send_trial_reminders()
        await ss.send_trial_reminders()
        check(len(s.notes(uid, "trial_ending_soon")) == 1 and head(periods_of(uid)).get("reminder_soon_at") is not None,
              "reminders: a trial ending in 2.5 days gets one 'ends soon' across two runs, stamped reminder_soon_at",
              (len(s.notes(uid, "trial_ending_soon")), head(periods_of(uid))))

        uid, _ = s.register("plan")
        s.put(uid, "plus", datetime.now(UTC) + timedelta(days=2, hours=12))
        await ss.send_plan_renewal_reminders()
        await ss.send_plan_renewal_reminders()
        check(len(s.notes(uid, "plan_ending_soon")) == 1 and head(periods_of(uid)).get("reminder_soon_at") is not None,
              "reminders: a Plus plan ending in 2.5 days gets one 'plan ends soon', stamped on its period",
              (len(s.notes(uid, "plan_ending_soon")), head(periods_of(uid))))
        end = head(periods_of(uid)).get("ends_at")
        r = s.put(uid, "pro", end)
        await ss.send_plan_renewal_reminders()
        check(r.status_code == 200 and end is not None and head(periods_of(uid)).get("plan") == "pro"
              and len(s.notes(uid, "plan_ending_soon")) == 1,
              "reminders: Plus -> Pro with the same end date sends no second 'ends soon' (Review Focus 4)",
              (r.status_code, len(s.notes(uid, "plan_ending_soon"))))
        r = s.put(uid, "pro", datetime.now(UTC) + timedelta(days=2))
        await ss.send_plan_renewal_reminders()
        check(r.status_code == 200 and len(s.notes(uid, "plan_ending_soon")) == 2,
              "reminders: a new end date still inside the window re-arms it: one more (Review Focus 4)",
              (r.status_code, len(s.notes(uid, "plan_ending_soon"))))
    finally:
        s.clean()
        await dispose_engine()


async def admin_checks():
    """Section "admin" (Task 6): GET /api/admin/users/{id}/plan-history, and Review Focus 5 through the API."""
    import stubenv
    from sql.db import dispose_engine
    stubenv.patch_loaded_modules()
    s = Stub("a")
    extra = t.make_admins(s.db, ("admin", "moderator", "super_admin"))
    try:
        a_email = s.made["admin"]  # admin A: the Stub's own
        b_email, mod_email, sup_email = extra["admin"], extra["moderator"], extra["super_admin"]
        a_id = s.admin_id
        b_id = s.db.admins.find_one({"email": b_email})["_id"]
        B = t.admin_login(s.c, b_email)
        MOD, SUP = t.admin_login(s.c, mod_email), t.admin_login(s.c, sup_email)

        uid, h = s.register("hist")
        s.claim(h)
        E = secs(datetime.now(UTC) + timedelta(days=40))
        s.put(uid, "plus", E)
        r = s.c.put(f"/api/admin/users/{uid}/subscription", headers=B, json={"subscription_type": "free"})
        url = f"/api/admin/users/{uid}/plan-history"
        check(r.status_code == 200, "admin: set-up: A sets Plus, B sets Free", r.status_code)

        def shape_ok(items):
            if len(items) != 2:
                return False
            new, old = items
            return (new["current"] is False and new["end_reason"] == "ended_by_admin" and new["plan"] == "plus"
                    and new["source"] == "admin" and (new["ended_by"] or {}).get("email") == b_email
                    and (new["granted_by"] or {}).get("email") == a_email
                    and (new["granted_by"] or {}).get("id") == a_id and (new["ended_by"] or {}).get("id") == b_id
                    and api_time(new["ends_at"]) == E and api_time(new["ended_at"]) is not None
                    and new["upgrade_request_id"] is None and "payment_id" in new and "id" in new and "starts_at" in new
                    and old["source"] == "trial" and old["end_reason"] == "replaced" and old["granted_by"] is None
                    and old["current"] is False and old["plan"] == "plus")

        for label, hdr in (("a moderator", MOD), ("an admin", B), ("a super admin", SUP)):
            r = s.c.get(url, headers=hdr)
            body = r.json() if r.status_code == 200 else {}
            check(r.status_code == 200 and shape_ok(body.get("items", [])),
                  f"admin: {label} gets 200 with 2 items, newest first, with the admins' e-mails", (r.status_code, r.text[:600]))
        check(s.c.get(url).status_code == 401, "admin: no token is 401")
        r = s.c.get(url, headers=h)
        check(r.status_code in (401, 403), "admin: a user's app token is 401 or 403", r.status_code)
        r = s.c.get("/api/admin/users/no-such-user/plan-history", headers=SUP)
        check(r.status_code == 404 and r.json().get("detail") == "User not found", "admin: an unknown id is 404 'User not found'",
              (r.status_code, r.text[:100]))

        # an open period shows current true
        uid2, _ = s.register("open")
        s.put(uid2, "pro", E)
        items = s.c.get(f"/api/admin/users/{uid2}/plan-history", headers=MOD).json().get("items", [])
        check(len(items) == 1 and items[0]["current"] is True and items[0]["end_reason"] is None
              and items[0]["ended_by"] is None and items[0]["ended_at"] is None,
              "admin: an open period is current, with no end reason or ender", items)
        uid3, _ = s.register("none")
        r = s.c.get(f"/api/admin/users/{uid3}/plan-history", headers=MOD)
        check(r.status_code == 200 and r.json() == {"items": []}, "admin: a person with no paid plan gets an empty list", r.text[:100])

        # Review Focus 5: delete admin A (the granter) through the super-admin API
        r = s.c.delete(f"/api/admin/admins/{a_id}", headers=SUP)
        check(r.status_code == 200, "admin: a super admin deletes admin A", (r.status_code, r.text[:100]))
        items = s.c.get(url, headers=SUP).json().get("items", [])
        check(len(items) == 2 and items[0]["granted_by"] == {"id": a_id, "name": None, "email": None}
              and (items[0]["ended_by"] or {}).get("email") == b_email,
              "admin: after A is deleted both periods remain and granted_by is {id, name null, email null} (Review Focus 5)",
              items)
    finally:
        try:
            s.db.admins.delete_many({"email": {"$in": list(extra.values())}})
        finally:
            s.clean()
            await dispose_engine()


SECTIONS = ("migration", "store", "fixture", "writers", "derived", "reminders", "admin")


async def main(names):
    if "migration" in names:
        migration_checks()
    if "store" in names:
        await store_checks()
    if "fixture" in names:
        fixture_checks()
    if "writers" in names:
        await writers_checks()
    if "derived" in names:
        await derived_checks()
    if "reminders" in names:
        await reminders_checks()
    if "admin" in names:
        await admin_checks()


if __name__ == "__main__":
    unknown = set(sys.argv[1:]) - set(SECTIONS)
    if unknown:
        sys.exit(f"unknown section(s) {sorted(unknown)}; known: {', '.join(SECTIONS)}")
    asyncio.run(main(sys.argv[1:] or SECTIONS))
    sys.exit(0 if all(t.results) else 1)
