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


async def main():
    migration_checks()


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0 if all(t.results) else 1)
