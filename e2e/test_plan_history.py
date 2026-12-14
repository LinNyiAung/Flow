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
"""
import asyncio
import os
import sys
import uuid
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


def migration_checks():
    run = uuid.uuid4().hex[:6]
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
        try:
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

            ok, out = t.alembic("upgrade", "head")
            check(ok and t.current_revision(conn) == at_head, "migration: upgrade to head runs on the seeded people", out)
            check({"plan_periods"} <= t.table_names(conn) and view_exists(conn),
                  "migration: the table and the view exist at head")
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
            conn.execute("DELETE FROM users WHERE id = ANY(%s)", (ids,))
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
            old = conn.execute("SELECT subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial "
                               "FROM users WHERE id = %s", (u,)).fetchone()
            check(old == ("plus", E, None, False), "fixture: the old columns are mirrored", old)

            pf.set_plan_sql(u, "plus", E, trial=True)
            check(derived(conn, [u])[u] == ("plus", E, E, True), "fixture: a trial", derived(conn, [u]).get(u))
            old = conn.execute("SELECT subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial "
                               "FROM users WHERE id = %s", (u,)).fetchone()
            check(old == ("plus", E, E, True), "fixture: a trial mirrors the old columns", old)

            pf.set_plan_sql(u, "free")
            check(derived(conn, [u])[u] == ("free", None, None, True),
                  "fixture: free after a trial keeps the claim (closed trial marker)", derived(conn, [u]).get(u))
            old = conn.execute("SELECT subscription_type, subscription_expires_at, trial_ends_at, has_claimed_free_trial "
                               "FROM users WHERE id = %s", (u,)).fetchone()
            check(old == ("free", None, None, True), "fixture: free mirrors the old columns", old)

            pf.set_plan_sql(u, "pro", NOW - day)
            got = derived(conn, [u])[u]
            check(got[:3] == ("pro", NOW - day, None), "fixture: a paid plan whose end has passed", got)

            pf.set_plan_sql(u, "plus", E)
            n = pf.move_plan_end_sql(u, NOW - hour)
            old = conn.execute("SELECT subscription_expires_at FROM users WHERE id = %s", (u,)).fetchone()[0]
            check(n == 1 and derived(conn, [u])[u][1] == NOW - hour and old == NOW - hour,
                  "fixture: move_plan_end_sql moves the end in the period and the column", (n, old))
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


async def main():
    migration_checks()
    await store_checks()
    fixture_checks()


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0 if all(t.results) else 1)
