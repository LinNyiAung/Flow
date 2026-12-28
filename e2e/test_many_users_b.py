"""Many-users speed rewrites, part B (small leftovers, Task 6): every rewrite is checked against the code it replaced.

The old queries are copied into this file (OLD_*) and run on the same seeded data as the new ones, so a figure that
moved shows as a difference. The rewrites run in-process against the test database, but the stub server must be up: most
sections create their people over HTTP.

Sections (named on the command line, all by default):
  plancounts -- admin_routes._plan_counts (one query) against one count_users per plan, with and without a condition.
  funnel     -- sql.growth.funnel_steps on the March 2002 cohort of test_admin_growth (A-G): the exact counts, and the old
                implementation's answer at four `now`s.
  weeks      -- sql.growth.week_groups against the old implementation (weeks 1-4 of the same cohort).
  lapsed     -- sql.growth.lapsed (list and count) against the old DISTINCT ON over every paid period, on nine seeded
                people (one whose older paid period ended in the window but whose latest ended before it, one held
                account, two whose periods end at the same instant).
  paidtime   -- sql.growth.paid_counts_at (one query) against one query per instant, with a repeated instant, none, an
                instant exactly on a period's end, and instants before any history.
  features   -- ai_usage feature_stats + feature_unique_totals against the old array_agg answer, per feature and in total
                (a person on two features, a family book, a deleted family's rows, a window).
  actions    -- sql.admins._distinct_actions against SELECT DISTINCT action ... ORDER BY action.
  claims     -- sql.local_job_runs.claimed_for: only this job's live claims on the asked dates (a stale one is left out).
  shared     -- sql.db.shared_reads: one connection for the block's reads (gather too), a failed read, writes and a
                transaction inside, a task that outlives the block, a cancelled read, a lost connection, more blocks at
                once than the pool has connections; the pool's size, and that nothing is left taken.
  opening    -- GET /api/opening: every part equals its own address's answer (a person with a bit of everything, in both
                languages and in zones on two sides of the date line; a brand-new person), X-Book changes nothing, the
                refusals are GET /api/auth/me's, a failing part is left out, how many connections it takes and that its
                shared block never writes. (Maintenance: test_app_control.)
Test people carry the prefix grw- (test_admin_growth's helpers); everything is deleted in finally.
"""
import asyncio
import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

import test_admin_growth as G  # noqa: E402  (its helpers: people, entries, periods, AI rows; its main is guarded)

db = G.db
failures = 0
BASE = G.BASE


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


_run = G._backend_async


# ------------------------------------------------------------------------------------------------------ plan counts
def section_plancounts():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        from plan_fixture import in_days, set_plan_sql
        free, plus, pro, gone, life = (G._person(c, made, f"pc{k}", verified=False) for k in range(5))
        set_plan_sql(plus["id"], "plus", in_days(20))
        set_plan_sql(pro["id"], "pro", in_days(20))
        set_plan_sql(gone["id"], "plus", in_days(-3))     # ran out, the expiry job has not closed it
        set_plan_sql(life["id"], "plus", None)            # lifetime
        import admin_routes
        from sql import users as users_db
        from subscription_service import active_paid_filter, active_plan_filter, effectively_free_filter

        async def both(*conditions):
            now = datetime.now(UTC)
            new = await admin_routes._plan_counts(now, *conditions)
            old = {"free": await users_db.count_users(effectively_free_filter(now), *conditions),
                   "plus": await users_db.count_users(active_plan_filter("plus", now), *conditions),
                   "pro": await users_db.count_users(active_plan_filter("pro", now), *conditions),
                   "paid": await users_db.count_users(active_paid_filter(now), *conditions)}
            return new, old

        new, old = _run(both)
        check(new == old, "plancounts: the one-query counts equal one count per plan", f"{new} vs {old}")
        mine = [p["id"] for p in (free, plus, pro, gone, life)]

        async def mine_only():
            now = datetime.now(UTC)
            return await admin_routes._plan_counts(now, users_db.users.c.id.in_(mine))
        got = _run(mine_only)
        check(got == {"free": 2, "plus": 2, "pro": 1, "paid": 3},
              "plancounts: free, expired and lifetime plans are counted as before (2 free, 2 plus, 1 pro, 3 paid)", str(got))
        check(list(got) == ["free", "plus", "pro", "paid"], "plancounts: the keys keep their order", str(list(got)))

        async def with_cond():
            from sql.users import users
            return await both(users.c.id.in_(mine))
        new, old = _run(with_cond)
        check(new == old, "plancounts: the same with an extra condition", f"{new} vs {old}")
    finally:
        G._cleanup(made, [])


# ---------------------------------------------------------------------------------------------------------- funnel
async def old_funnel_steps(start, end, now):
    """sql.growth.funnel_steps before Task 6 (DISTINCT reads of every cohort entry, open-ended activity pairs)."""
    import growth
    from sqlalchemy import distinct, func, select, union
    from sql.db import fetch_all
    from sql.growth import _active_pairs_for, _cohort, _ids
    from sql.tables import books, budgets, goals, transactions
    cohort = _cohort(start, end)
    members = await fetch_all(select(cohort.c.id, cohort.c.created_at, cohort.c.is_verified))
    ids = select(cohort.c.id)
    first_entry = await _ids(select(books.c.person_id.label("user_id")).distinct()
                             .select_from(transactions.join(books, books.c.id == transactions.c.book_id))
                             .where(books.c.person_id.in_(ids)))
    budget_or_goal = await _ids(union(
        select(books.c.person_id.label("user_id")).select_from(budgets.join(books, books.c.id == budgets.c.book_id))
        .where(books.c.person_id.in_(ids)),
        select(books.c.person_id.label("user_id")).select_from(goals.join(books, books.c.id == goals.c.book_id))
        .where(books.c.person_id.in_(ids))).subquery("owners").select())
    pairs = _active_pairs_for(ids, start)
    joined = pairs.join(cohort, cohort.c.id == pairs.c.user_id)
    week1 = await _ids(select(pairs.c.user_id).select_from(joined)
                       .where(pairs.c.happened >= cohort.c.created_at,
                              pairs.c.happened < cohort.c.created_at + timedelta(days=7))
                       .group_by(pairs.c.user_id).having(func.count(distinct(pairs.c.day)) >= 3))
    after30 = await _ids(select(pairs.c.user_id).distinct().select_from(joined)
                         .where(pairs.c.happened >= cohort.c.created_at + timedelta(days=30)))
    all_ids = {m["id"] for m in members}
    had_week = {m["id"] for m in members if m["created_at"] <= now - timedelta(days=7)}
    had_30 = {m["id"] for m in members if m["created_at"] <= now - timedelta(days=30)}
    counts = {
        "signed_up": (len(all_ids), len(all_ids)),
        "verified": (sum(1 for m in members if m["is_verified"]), len(all_ids)),
        "first_entry": (len(first_entry & all_ids), len(all_ids)),
        "budget_or_goal": (len(budget_or_goal & all_ids), len(all_ids)),
        "active_week1": (len(week1 & had_week), len(had_week)),
        "active_after_30": (len(after30 & had_30), len(had_30)),
    }
    return [{"id": step, "count": counts[step][0], "counted": counts[step][1]} for step in growth.STEP_IDS]


async def old_week_groups(starts, now):
    """sql.growth.week_groups before Task 6 (activity pairs open-ended)."""
    import growth
    from sqlalchemy import distinct, func, select
    from sql.db import fetch_one
    from sql.growth import _active_pairs_for, _cohort
    from sql.trends import start_instant
    out = []
    for monday in starts:
        start, end = start_instant(monday), start_instant(monday + timedelta(days=7))
        cohort = _cohort(start, end)
        people = (await fetch_one(select(func.count().label("n")).select_from(cohort)))["n"]
        shares = [None] * 4
        if people:
            pairs = _active_pairs_for(select(cohort.c.id), start)
            created = cohort.c.created_at
            filters = [func.count(distinct(pairs.c.user_id)).filter(
                (pairs.c.happened >= created + timedelta(days=7 * (k - 1)))
                & (pairs.c.happened < created + timedelta(days=7 * k))).label(f"w{k}") for k in range(1, 5)]
            row = await fetch_one(select(*filters).select_from(pairs.join(cohort, cohort.c.id == pairs.c.user_id)))
            shares = [growth.share(row[f"w{k}"], people) if growth.week_share_ready(monday, k, now) else None
                      for k in range(1, 5)]
        out.append({"week_start": monday.isoformat(), "people": people, "shares": shares})
    return out


def section_funnel():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        G._funnel_people(c, made)
        from sql import growth as growth_db
        start, end = G._yangon(2002, 3, 1, 0, 0), G._yangon(2002, 4, 1, 0, 0)
        want = [("signed_up", 6, 6), ("verified", 4, 6), ("first_entry", 3, 6), ("budget_or_goal", 2, 6),
                ("active_week1", 2, 6), ("active_after_30", 2, 6)]
        for label, now in (("long after", datetime.now(UTC)), ("on 20 April 2002", G._yangon(2002, 4, 20)),
                           ("on 10 March 2002", G._yangon(2002, 3, 10)), ("on 5 May 2002", G._yangon(2002, 5, 5))):
            async def both():
                return await growth_db.funnel_steps(start, end, now), await old_funnel_steps(start, end, now)
            new, old = _run(both)
            check(new == old, f"funnel: the March 2002 steps equal the old answer ({label})", f"{new} vs {old}")
            if label == "long after":
                got = [(s["id"], s["count"], s["counted"]) for s in new]
                check(got == want, "funnel: the March 2002 steps are the exact counts the funnel suite pins", str(got))
    except Exception as e:  # noqa: BLE001
        check(False, "funnel: a step runs", repr(e)[:300])
    finally:
        G._cleanup(made, [])


def section_weeks():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        G._funnel_people(c, made)
        from sql import growth as growth_db
        starts = [date(2002, 3, 4), date(2002, 3, 11), date(2002, 3, 18), date(2002, 3, 25), date(2002, 4, 1)]
        for label, now in (("long after", datetime.now(UTC)), ("on 20 April 2002", G._yangon(2002, 4, 20)),
                           ("on 12 March 2002", G._yangon(2002, 3, 12))):
            async def both():
                return await growth_db.week_groups(starts, now), await old_week_groups(starts, now)
            new, old = _run(both)
            check(new == old, f"weeks: five weekly groups equal the old answer ({label})", f"{new} vs {old}")
            if label == "long after":
                check([g["people"] for g in new] == [2, 1, 2, 1, 1],
                      "weeks: the seven people of the seed fall into the weeks 2, 1, 2, 1, 1", str([g["people"] for g in new]))
                check(any(any(s for s in g["shares"] if s) for g in new), "weeks: some week has a non-zero share",
                      str(new))
    except Exception as e:  # noqa: BLE001
        check(False, "weeks: a step runs", repr(e)[:300])
    finally:
        G._cleanup(made, [])


# ---------------------------------------------------------------------------------------------------------- lapsed
async def old_lapsed(since, now, skip, limit):
    """sql.growth.lapsed before Task 6 (DISTINCT ON over every paid period)."""
    from sqlalchemy import and_, exists, func, not_, select
    from sql import users as users_db
    from sql.db import fetch_all, fetch_one
    from sql.growth import covers, paid_period, real_end
    from sql.tables import payments, plan_periods, users
    pp, cover = plan_periods, plan_periods.alias("cover")
    latest = (select(pp.c.user_id, pp.c.plan, real_end(pp).label("ended_at"))
              .where(paid_period(pp), pp.c.starts_at <= now)
              .distinct(pp.c.user_id).order_by(pp.c.user_id, pp.c.starts_at.desc(), pp.c.id.desc()).subquery("latest"))
    covering = exists().where(cover.c.user_id == latest.c.user_id, covers(cover, now))
    paid_months = (select(func.coalesce(func.sum(payments.c.months), 0))
                   .where(payments.c.user_id == latest.c.user_id, payments.c.amount_mmk > 0).scalar_subquery())
    frm = latest.join(users, users.c.id == latest.c.user_id)
    where = [users_db.not_deleted(), latest.c.ended_at >= since, latest.c.ended_at <= now, not_(covering)]
    rows = await fetch_all(
        select(latest.c.user_id, users.c.name, users.c.email, latest.c.plan.label("was_on"), latest.c.ended_at,
               paid_months.label("paid_months"))
        .select_from(frm).where(*where).order_by(latest.c.ended_at.desc(), latest.c.user_id).offset(skip).limit(limit))
    total = (await fetch_one(select(func.count().label("n")).select_from(frm).where(*where)))["n"]
    return [{**r, "paid_months": int(r["paid_months"])} for r in rows], total


def _seed_periods(c, made):
    """Nine people with periods relative to now; returns {label: person}."""
    now = datetime.now(UTC)
    d = lambda n: now - timedelta(days=n)  # noqa: E731
    P = {k: G._person(c, made, "lp" + k, verified=False) for k in ("l1", "l2", "l3", "l4", "l5", "l6", "l7", "l8", "l9")}
    G._closed(P["l1"]["id"], "plus", "admin", d(70), d(10), payment_amount=15000)         # lapsed 10 days ago
    G._closed(P["l2"]["id"], "pro", "admin", d(200), d(100), payment_amount=27000)        # ended before the window
    G._closed(P["l3"]["id"], "plus", "admin", d(100), d(20), payment_amount=15000)
    G._period(P["l3"]["id"], "plus", "admin", d(20), now + timedelta(days=10), payment_amount=15000)  # running: not lapsed
    G._closed(P["l4"]["id"], "plus", "admin", d(80), d(5), payment_amount=15000)
    G._closed(P["l4"]["id"], "plus", "admin", d(3), d(1), payment_amount=0)                # a gift is not a paid period
    G._closed(P["l5"]["id"], "plus", "admin", d(200), d(40), payment_amount=15000)         # ended in the window ...
    G._closed(P["l5"]["id"], "pro", "admin", d(150), d(120), payment_amount=27000)         # ... but the latest ended before
    G._closed(P["l6"]["id"], "plus", "admin", d(90), d(10), payment_amount=15000)
    G._period(P["l6"]["id"], "plus", "trial", d(2), now + timedelta(days=5))               # a trial covers now: not lapsed
    G._closed(P["l7"]["id"], "pro", "admin", d(50), d(12), payment_amount=27000)
    G._closed(P["l8"]["id"], "plus", "admin", d(70), d(10), payment_amount=15000)         # like l1, but a held account
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", P["l8"]["id"])
    G._closed(P["l9"]["id"], "plus", "admin", d(70), d(10), payment_amount=15000)         # ends at l1's very instant
    return P


def section_lapsed():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        P = _seed_periods(c, made)
        from sql import growth as growth_db
        now = datetime.now(UTC)
        mine = {P[k]["id"]: k for k in P}
        for since_days in (60, 30, 400):
            since = now - timedelta(days=since_days)

            async def both():
                return await growth_db.lapsed(since, now, 0, 500), await old_lapsed(since, now, 0, 500)
            new, old = _run(both)
            check(new == old, f"lapsed: the list and its count equal the old answer (last {since_days} days)",
                  f"{len(new[0])}/{new[1]} vs {len(old[0])}/{old[1]}")
            if since_days == 60:
                got = sorted(mine[r["user_id"]] for r in new[0] if r["user_id"] in mine)
                check(got == ["l1", "l4", "l7", "l9"],
                      "lapsed: of the nine only l1, l4, l7 and l9 are back on Free (last 60 days)", str(got))

        async def paged():
            return await growth_db.lapsed(now - timedelta(days=60), now, 1, 2), await old_lapsed(now - timedelta(days=60), now, 1, 2)
        new, old = _run(paged)
        check(new == old, "lapsed: a page with skip and limit equals the old answer", "")
    except Exception as e:  # noqa: BLE001
        check(False, "lapsed: a step runs", repr(e)[:300])
    finally:
        G._cleanup(made, [])


# -------------------------------------------------------------------------------------------------------- paidtime
async def old_paid_counts_at(instants):
    from sqlalchemy import distinct, func, select
    from sql.db import fetch_one
    from sql.growth import _current_account, covers, paid_period
    from sql.tables import plan_periods
    pp = plan_periods
    out = []
    for t in instants:
        row = await fetch_one(
            select(func.count(distinct(pp.c.user_id)).filter(pp.c.plan == "plus").label("plus"),
                   func.count(distinct(pp.c.user_id)).filter(pp.c.plan == "pro").label("pro"))
            .where(paid_period(pp), _current_account(pp), covers(pp, t)))
        out.append({"plus": row["plus"], "pro": row["pro"]})
    return out


def section_paidtime():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        P = _seed_periods(c, made)
        from sql import growth as growth_db
        now = datetime.now(UTC)
        instants = [now - timedelta(days=n) for n in (0, 5, 15, 30, 65, 90, 150, 250, 5000)]
        instants.insert(3, instants[1])                      # a repeated instant keeps its place
        l1_end = db.sql("SELECT ended_at FROM plan_periods WHERE user_id = %s", P["l1"]["id"])[0]["ended_at"]
        instants.append(l1_end)                              # exactly on a period's end
        instants.append(datetime(1999, 1, 1, tzinfo=UTC))    # before any history

        async def both():
            return await growth_db.paid_counts_at(instants), await old_paid_counts_at(instants)
        new, old = _run(both)
        check(new == old and len(new) == len(instants), "paidtime: one query per list equals one query per instant",
              f"{new} vs {old}")
        check(new[3] == new[1] and new[-1] == {"plus": 0, "pro": 0},
              "paidtime: a repeated instant gives the same counts, and an instant before any history is 0 and 0", str(new))
        check(_run(lambda: growth_db.paid_counts_at([])) == [], "paidtime: no instants, no rows", "")

        async def mine_at(t):
            # the seeded people only: a gift or trial or held person is left out as before
            from sqlalchemy import distinct, func, select
            from sql.db import fetch_one
            from sql.growth import _current_account, covers, paid_period
            from sql.tables import plan_periods as pp
            row = await fetch_one(select(func.count(distinct(pp.c.user_id)).label("n")).where(
                paid_period(pp), _current_account(pp), covers(pp, t), pp.c.user_id.in_(made)))
            return row["n"]
        n_now, n_30 = _run(lambda: mine_at(now)), _run(lambda: mine_at(now - timedelta(days=30)))
        check((n_now, n_30) == (1, 6), "paidtime: of the nine, 1 is paid now and 6 were 30 days ago (a gift, a trial and "
              "a held account never count)", f"{(n_now, n_30)}")
    except Exception as e:  # noqa: BLE001
        check(False, "paidtime: a step runs", repr(e)[:300])
    finally:
        G._cleanup(made, [])


# --------------------------------------------------------------------------------------------------------- features
def _old_feature_shape(rows_by_feature):
    """The old route's arithmetic on array_agg id lists: {feature: (users, books)} and the union totals."""
    users_all, books_all = set(), set()
    per = {}
    for feature, rows in rows_by_feature.items():
        u = {r["user_id"] for r in rows if r["user_id"] is not None}
        b = {r["book_id"] for r in rows if r["user_id"] is None and r["book_id"] is not None}
        per[feature] = (len(u), len(b))
        users_all |= u
        books_all |= b
    return per, (len(users_all), len(books_all))


def section_features():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, families = [], []
    try:
        a, b = G._person(c, made, "fa1", verified=False), G._person(c, made, "fb1", verified=False)
        fam, book, dead = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        db.sql("INSERT INTO families (id, name) VALUES (%s, %s)", fam, G.PREFIX + "family")
        families.append(fam)
        db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", book, fam)
        y = lambda day: datetime(2008, 5, day, 12, tzinfo=UTC)  # noqa: E731
        features = ("budget_suggestion", "budget_auto_create")

        def usage(uid, bid, feature, at, usd="0.10"):
            db.sql("INSERT INTO ai_usage (id, user_id, book_id, feature_type, provider, model_name, estimated_cost_usd, "
                   "total_tokens, created_at) VALUES (%s, %s, %s, %s, 'openai', %s, %s, 100, %s)",
                   str(uuid.uuid4()), uid, bid, feature, G.AI_MODEL, usd, at)
        usage(a["id"], None, "budget_suggestion", y(1))
        usage(a["id"], None, "budget_suggestion", y(2))
        usage(a["id"], None, "budget_auto_create", y(3))        # a is on both features: one person in the total
        usage(b["id"], None, "budget_suggestion", y(4))
        usage(None, book, "budget_auto_create", y(5))           # a family book's own spend
        usage(None, book, "budget_suggestion", y(6))            # the same book on the other feature: one book in total
        usage(None, None, "budget_suggestion", y(7))            # a deleted family's: in requests and cost only
        usage(a["id"], None, "budget_suggestion", datetime(2008, 6, 20, tzinfo=UTC))   # outside the window below
        usage(a["id"], None, "chat", y(8))                      # another feature: not in this answer

        from sql import ai_usage as usage_db
        import admin_routes
        start, end = datetime(2008, 5, 1, tzinfo=UTC), datetime(2008, 5, 31, tzinfo=UTC)

        async def new_answer():
            rows = await usage_db.feature_stats(features, start, end)
            totals = await usage_db.feature_unique_totals(features, start, end)
            return rows, totals
        rows, totals = _run(new_answer)
        raw = {f: db.sql("SELECT user_id, book_id FROM ai_usage WHERE model_name = %s AND feature_type = %s "
                         "AND created_at >= %s AND created_at <= %s", G.AI_MODEL, f, start, end) for f in features}
        per, total = _old_feature_shape(raw)
        got = {r["feature_type"]: (r["unique_users"], r["unique_books"]) for r in rows if r["feature_type"] in per}
        # other suites' rows have other models: only compare the features' people and books of this suite's rows
        only_mine = db.sql("SELECT count(*) AS n FROM ai_usage WHERE model_name <> %s AND created_at >= %s AND "
                           "created_at <= %s AND feature_type = ANY(%s)", G.AI_MODEL, start, end, list(features))[0]["n"]
        check(only_mine == 0, "features: no other suite's rows in May 2008 (the comparison is on this seed only)",
              str(only_mine))
        check(got == per, "features: per-feature distinct people and books equal the old id lists' sizes",
              f"{got} vs {per}")
        check((totals["unique_users"], totals["unique_books"]) == total,
              "features: the total's distinct people and books equal the union of the old id lists", f"{totals} vs {total}")
        check(per == {"budget_suggestion": (2, 1), "budget_auto_create": (1, 1)} and total == (2, 1),
              "features: exact numbers (suggestion 2 people + 1 book, auto-create 1 + 1, total 2 people and 1 book)",
              f"{per} {total}")
        stats = admin_routes._feature_stats(rows, features, totals)
        check(stats["total"]["requests"] == 7 and stats["total"]["tokens"] == 700 and stats["total"]["cost"] == 0.7
              and stats["total"]["unique_users"] == 2 and stats["total"]["unique_books"] == 1
              and stats["budget_suggestion"]["requests"] == 5 and stats["budget_auto_create"]["unique_users"] == 1
              and set(stats) == set(features) | {"total"},
              "features: the route's answer shape (requests 7, tokens 700, cost 0.7, keys) is unchanged", str(stats))
    except Exception as e:  # noqa: BLE001
        check(False, "features: a step runs", repr(e)[:300])
    finally:
        db.sql("DELETE FROM ai_usage WHERE model_name = %s", G.AI_MODEL)
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        G._cleanup(made, [])


# --------------------------------------------------------------------------------------------------------- actions
def section_actions():
    mark = G.PREFIX + uuid.uuid4().hex[:6]
    ids = []
    try:
        from sql import admins as admins_db
        names = [f"{mark}_b", f"{mark}_a", f"{mark}_a", f"{mark}_exported"]
        for n in names:
            i = str(uuid.uuid4())
            ids.append(i)
            db.sql("INSERT INTO admin_action_logs (id, admin_email, action) VALUES (%s, %s, %s)", i, "x@example.com", n)
        new = _run(admins_db._distinct_actions)
        old = db.sql("SELECT DISTINCT action FROM admin_action_logs ORDER BY action")
        check([r["action"] for r in new] == [r["action"] for r in old],
              "actions: the hopping read gives the same distinct actions in the same order as SELECT DISTINCT", "")
        got = [r["action"] for r in new if r["action"].startswith(mark)]
        check(got == sorted(set(names)), "actions: the seeded actions are each listed once, in order", str(got))
        choices = _run(admins_db.log_filter_choices)
        check(set(choices) == {"actions", "admin_emails"} and choices["actions"] == [r["action"] for r in old],
              "actions: log_filter_choices keeps its shape and actions", "")
    finally:
        if ids:
            db.sql("DELETE FROM admin_action_logs WHERE id = ANY(%s)", ids)


# ---------------------------------------------------------------------------------------------------------- claims
def section_claims():
    job, other = "grw_job_" + uuid.uuid4().hex[:6], "grw_other_" + uuid.uuid4().hex[:6]
    today = datetime.now(UTC).date()  # the stub's scheduler deletes claims older than 7 days every 15 minutes
    try:
        from sql import local_job_runs as runs_db
        rows = [(job, "s-done", today, "now()", "now()"),
                (job, "s-running", today, "now()", None),
                (job, "s-stale", today, "now() - interval '2 hours'", None),
                (job, "s-yesterday", today - timedelta(days=1), "now()", "now()"),
                (job, "s-old", today - timedelta(days=5), "now()", "now()"),
                (other, "s-other-job", today, "now()", "now()")]
        for j, s, d, claimed, done in rows:
            db.sql(f"INSERT INTO local_job_runs (job, subject_id, local_date, claimed_at, done_at) "
                   f"VALUES (%s, %s, %s, {claimed}, {'now()' if done else 'NULL'})", j, s, d)
        got = _run(lambda: runs_db.claimed_for(job, {today}))
        check(got == {("s-done", today), ("s-running", today)},
              "claims: one job and one date: its done and running claims, not the stale one, another job's or another date's",
              str(got))
        got = _run(lambda: runs_db.claimed_for(job, {today, today - timedelta(days=1)}))
        check(got == {("s-done", today), ("s-running", today), ("s-yesterday", today - timedelta(days=1))},
              "claims: two dates give both days' live claims (and still not the one 5 days back)", str(got))
        check(_run(lambda: runs_db.claimed_for(job, set())) == set(), "claims: no dates, no claims", "")
        check(_run(lambda: runs_db.claimed_for("grw_nothing", {today})) == set(), "claims: a job with no claims is empty", "")
    finally:
        db.sql("DELETE FROM local_job_runs WHERE job = ANY(%s)", [job, other])


# --------------------------------------------------------------------------------------------------------- shared
def section_shared():
    from sqlalchemy import text, update
    from sql import db as sqldb
    from sql.tables import users
    made = []
    PID = text("SELECT pg_backend_pid()")

    async def pid():
        return await sqldb.fetch_value(PID)

    async def slow_pid(seconds):
        return await sqldb.fetch_value(text(f"SELECT pg_backend_pid() FROM pg_sleep({seconds})"))

    def taken():
        return sqldb.get_engine().sync_engine.pool.checkedout()

    try:
        import httpx
        person = G._person(httpx.Client(base_url=BASE, timeout=60), made, "shared", verified=False)

        async def pool_size():
            pool = sqldb.get_engine().sync_engine.pool
            return pool.size(), pool._max_overflow
        check(_run(pool_size) == (20, 0), "shared: the pool keeps 20 connections and opens none on top", str(_run(pool_size)))

        async def one_connection():
            async with sqldb.shared_reads():
                pids = [await pid(), *await asyncio.gather(*(pid() for _ in range(10)))]
                rows = await sqldb.fetch_all(text("SELECT g FROM generate_series(1, 3) g"))
                one = await sqldb.fetch_one(text("SELECT 1 AS a, 2 AS b"))
                none = await sqldb.fetch_one(text("SELECT 1 WHERE false"))
                first = await sqldb.fetch_value(text("SELECT now()"))
                await asyncio.sleep(0.02)
                second = await sqldb.fetch_value(text("SELECT now()"))
                inside = (sqldb.in_transaction(), taken())
            return pids, (rows, one, none), first < second, inside, taken()
        pids, shapes, moves_on, inside, after = _run(one_connection)
        check(len(set(pids)) == 1, "shared: every read of the block is on one connection, asyncio.gather's too", str(pids))
        check(shapes == ([{"g": 1}, {"g": 2}, {"g": 3}], {"a": 1, "b": 2}, None),
              "shared: the reads answer as outside a block", str(shapes))
        check(moves_on, "shared: no transaction is open (now() moves on between two reads)")
        check(inside == (False, 1) and after == 0,
              "shared: in_transaction() is False, one connection is taken, and it is given back", f"{inside} {after}")

        async def one_error():
            async with sqldb.shared_reads():
                before = await pid()
                got = await asyncio.gather(pid(), sqldb.fetch_value(text("SELECT 1/0")), pid(), return_exceptions=True)
                last = await pid()
            return before, got, last, taken()
        before, got, last, after = _run(one_error)
        check(got[0] == got[2] == last == before and isinstance(got[1], Exception) and after == 0,
              "shared: an error in one read doesn't spoil the others", f"{before} {got} {last} {after}")

        async def writes():
            out = {}

            async def name():
                return await sqldb.fetch_value(users.select().with_only_columns(users.c.name).where(users.c.id == person["id"]))

            def rename(to):
                return update(users).where(users.c.id == person["id"]).values(name=to)
            async with sqldb.shared_reads():
                shared = await pid()
                out["rows"] = await sqldb.execute(rename("written"))
                out["read back"] = await name()
                row = await sqldb.write_returning(rename("returned").returning(users.c.name))
                out["returning"] = (row, await name())
                try:
                    async with sqldb.transaction():
                        await sqldb.execute(rename("undone"))
                        out["in transaction"] = (await name(), await pid() != shared, sqldb.in_transaction())
                        async with sqldb.shared_reads():
                            out["block in transaction"] = await name()
                        raise RuntimeError("undo")
                except RuntimeError:
                    pass
                out["after"] = (await name(), await pid() == shared, sqldb.in_transaction())
                async with sqldb.shared_reads():
                    out["nested"] = (await pid() == shared, taken())
                out["still open"] = await pid() == shared
            out["taken"] = taken()
            return out
        out = _run(writes)
        check(out == {"rows": 1, "read back": "written", "returning": ({"name": "returned"}, "returned"),
                      "in transaction": ("undone", True, True), "block in transaction": "undone",
                      "after": ("returned", True, False), "nested": (True, 1), "still open": True, "taken": 0},
              "shared: writes and a transaction() inside keep their own connection; a transaction's reads see its writes",
              str(out))

        async def outliving():
            go = asyncio.Event()

            async def later():
                await go.wait()
                return await pid()
            async with sqldb.shared_reads():
                shared = await pid()
                late = asyncio.create_task(later())
                running = asyncio.create_task(slow_pid(0.3))
                waiting = asyncio.create_task(pid())
                await asyncio.sleep(0.1)  # running holds the connection, waiting waits for it, late has not asked
            ended = running.done() and running.result() == shared
            go.set()
            others = [isinstance(p, int) for p in await asyncio.gather(late, waiting)]
            return ended, others, taken()
        got = _run(outliving)
        check(got == (True, [True, True], 0),
              "shared: the block waits for the read in progress; tasks that outlive it read the normal way", str(got))

        async def cancelled():
            async with sqldb.shared_reads():
                await pid()
                task = asyncio.create_task(slow_pid(5))
                await asyncio.sleep(0.1)
                task.cancel()
                ended = (await asyncio.gather(task, return_exceptions=True))[0]
                after = await asyncio.wait_for(asyncio.gather(pid(), pid()), 60)  # (a busy computer is slow)
            return isinstance(ended, asyncio.CancelledError), all(isinstance(p, int) for p in after), taken()
        got = _run(cancelled)
        check(got == (True, True, 0), "shared: a cancelled read leaves the others working and nothing taken", str(got))

        async def lost():
            async with sqldb.shared_reads():
                shared = await pid()
                async with sqldb.transaction() as conn:
                    await conn.execute(text(f"SELECT pg_terminate_backend({shared}, 10000)"))  # waits until it is gone
                try:
                    failed = await pid() is None
                except Exception:  # noqa: BLE001 - the read that finds the connection gone fails, as in a transaction
                    failed = True
                other = await pid()
            return failed, isinstance(other, int) and other != shared, taken()
        got = _run(lost)
        check(got == (True, True, 0), "shared: a lost connection costs one read; the next take their own", str(got))

        async def many():
            async def block():
                async with sqldb.shared_reads():
                    return len({await pid(), await pid(), await pid()})
            got = await asyncio.wait_for(asyncio.gather(*(block() for _ in range(60))), 120)
            async with sqldb.transaction():  # a connection that was AUTOCOMMIT is a normal one again
                first = await sqldb.fetch_value(text("SELECT now()"))
                await asyncio.sleep(0.02)
                frozen = first == await sqldb.fetch_value(text("SELECT now()"))
            async with sqldb.get_engine().connect() as conn:
                level = await conn.get_isolation_level()
            return set(got), frozen, level, taken()
        got = _run(many)
        check(got == ({1}, True, "READ COMMITTED", 0),
              "shared: 60 blocks at once end, and the connections come back out of AUTOCOMMIT", str(got))
    finally:
        G._cleanup(made, [])


# --------------------------------------------------------------------------------------------------------- opening
def _opening_keys(zone, currency, lang="en"):
    """The 15 addresses, with the week's dates as the phone in `zone` writes them now."""
    from urllib.parse import quote
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo(zone)).date()
    week = quote(f"{today - timedelta(days=6)}T00:00:00.000", safe="")
    return {"/api/auth/me", f"/api/app/config?lang={lang}", "/api/plan", "/api/family", "/api/transactions?limit=30&skip=0",
            f"/api/transactions?limit=10000&skip=0&transaction_type=outflow&start_date={week}&end_date={today}",
            f"/api/dashboard/balance?currency={currency}", "/api/goals/summary", "/api/categories/inflow", "/api/categories/outflow",
            "/api/goals?status_filter=active", "/api/notifications/unread-count", "/api/budgets?active_only=true",
            "/api/chat/history?limit=50", "/api/accounts"}


def _opening_person(c, made):
    """A person with entries (one with Myanmar text, one on each of the last 9 days), a second account, a budget, two
    goals (one achieved), a conversation, notifications, and a family with a pending and an expired invite."""
    from plan_fixture import in_days, set_plan_sql
    p = G._person(c, made, "opening")
    set_plan_sql(p["id"], "plus", in_days(20))

    def post(path, **body):
        r = c.post(path, headers=p["h"], json=body)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"POST {path}: {r.status_code} {r.text[:300]}")
        return r.json()
    now = datetime.now(G.YANGON).replace(tzinfo=None, microsecond=0)

    def entry(type_, main, sub, amount, at, description, currency="mmk"):
        return post("/api/transactions", type=type_, main_category=main, sub_category=sub, amount=amount,
                    currency=currency, date=at.isoformat(), description=description)
    db.sql("DELETE FROM notifications WHERE user_id = %s", p["id"])
    entry("inflow", "Employment Income", "Salary", 900000.55, now - timedelta(days=9), "pay")
    entry("inflow", "Employment Income", "Salary", 120, now, "dollars", currency="usd")
    entry("outflow", "Food & Daily Living", "Groceries", 1500.4, now, "ဈေးဝယ် \"quoted\" \\ 🙂 & more")
    for back in range(9):
        entry("outflow", "Food & Daily Living", "Groceries", 1000 + back, now - timedelta(days=back), f"day {back}")
    post("/api/accounts", name="KBZ ဘဏ်", kind="bank", currency="mmk", opening_balance=5000)
    post("/api/goals", name="ခရီး", target_amount=100000, goal_type="savings", initial_contribution=2500, currency="mmk",
         target_date=str(now.date() + timedelta(days=90)))
    post("/api/goals", name="done", target_amount=10, goal_type="savings", initial_contribution=10, currency="usd")
    post("/api/budgets", name="food", period="custom", start_date=str(now.date() - timedelta(days=3)),
         end_date=str(now.date() + timedelta(days=20)), total_budget=50000, currency="mmk",
         category_budgets=[{"main_category": "Food & Daily Living", "allocated_amount": 50000}])
    G._chat(p["id"], datetime.now(UTC))
    for read in (False, False, True):
        db.sql("INSERT INTO notifications (id, user_id, type, title, message, is_read) VALUES (%s, %s, 'goal_progress', "
               "'t', 'm', %s)", str(uuid.uuid4()), p["id"], read)
    p["family"] = post("/api/family", name="Opening မိသားစု")["family"]["id"]
    post("/api/family/placeholders", display_name="Grandma")
    for label in ("waiting", "late"):
        post("/api/family/invites", email=f"{G.PREFIX}{label}-{uuid.uuid4().hex[:8]}@example.com")
    db.sql("UPDATE family_invites SET created_at = now() - interval '30 days', expires_at = now() - interval '1 day' "
           "WHERE family_id = %s AND email LIKE %s", p["family"], G.PREFIX + "late-%")
    return p


def section_opening():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, families = [], []

    def opening(h, lang="en"):
        r = c.get(f"/api/opening?lang={lang}", headers=h)
        if r.status_code != 200:
            raise RuntimeError(f"GET /api/opening: {r.status_code} {r.text[:300]}")
        return r.json()["parts"]

    def compare(who, h, zone, currency, lang="en"):
        parts = opening(h, lang)
        want = _opening_keys(zone, currency, lang)
        check(set(parts) == want, f"opening: {who}: the 15 addresses", f"{set(parts) ^ want}")
        for key, part in parts.items():
            own = c.get(key, headers=h)
            check(own.status_code == 200 and own.json() == part,
                  f"opening: {who}: {key.split('&start')[0]} is what its own address answers",
                  f"{own.status_code} {own.text[:300]} vs {str(part)[:300]}")
        return parts

    def week(parts):
        return next(v for k, v in parts.items() if "transaction_type" in k)
    try:
        p = _opening_person(c, made)
        families.append(p["family"])

        def invites():
            return sorted(x["status"] for x in db.sql("SELECT status FROM family_invites WHERE family_id = %s", p["family"]))
        check(invites() == ["pending", "pending"], "opening: the late invite isn't marked yet", str(invites()))
        first = opening(p["h"])
        check(invites() == ["expired", "pending"] and len(first["/api/family"]["invites"]) == 1,
              "opening: it lists the waiting invite and marks the late one, as GET /api/family does",
              f"{invites()} {first['/api/family']}")

        parts = compare("a person with everything", p["h"], "Asia/Yangon", "mmk")
        check(len(parts["/api/transactions?limit=30&skip=0"]) == 12 and len(week(parts)) == 8
              and len(parts["/api/accounts"]["accounts"]) >= 2 and len(parts["/api/budgets?active_only=true"]) == 1
              and len(parts["/api/goals?status_filter=active"]) == 1
              and parts["/api/goals/summary"]["total_goals"] == 2
              and any(m["main_category"] == "Employment Income" for m in parts["/api/categories/inflow"])
              and any(m["main_category"] == "Food & Daily Living" for m in parts["/api/categories/outflow"])
              and len(parts["/api/chat/history?limit=50"]) == 1 and len(parts["/api/family"]["members"]) == 2
              and parts["/api/notifications/unread-count"]["unread_count"] >= 2 and parts["/api/plan"]["plan"] == "plus",
              "opening: the parts hold the person's things (the week: 7 days of spending)",
              {k: (len(v) if isinstance(v, list) else v) for k, v in parts.items()})
        check(any("ဈေးဝယ်" in (t["description"] or "") for t in week(parts)), "opening: Myanmar text comes through")

        family = opening({**p["h"], "X-Book": "family"})
        check(family == opening(p["h"]), "opening: X-Book: family changes nothing (always the personal book)")
        check(opening({**p["h"], "X-Book": "nonsense"}) == family, "opening: nor does an invalid X-Book")

        db.sql("UPDATE users SET language = 'my' WHERE id = %s", p["id"])
        parts = compare("in Myanmar", p["h"], "Asia/Yangon", "mmk", "my")
        check(parts["/api/auth/me"]["language"] == "my", "opening: the person's language", str(parts["/api/auth/me"]))

        # Kiritimati (+14) and Pago Pago (-11) never have the same date. The first zone is saved as the person's; the
        # second isn't (a day hasn't passed), and still picks the dates, as on the phone.
        for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
            compare(zone, {**p["h"], "X-Timezone": zone}, zone, "mmk")
        saved = db.sql("SELECT timezone FROM users WHERE id = %s", p["id"])[0]["timezone"]
        check(saved == "Pacific/Kiritimati", "opening: the second zone was not saved", saved)
        compare("a zone that doesn't exist", {**p["h"], "X-Timezone": "Mars/Base"}, "Pacific/Kiritimati", "mmk")

        new = G._person(c, made, "new")
        parts = compare("a brand-new person", new["h"], "Asia/Yangon", "mmk")
        check(parts["/api/family"] == {"family": None} and parts["/api/transactions?limit=30&skip=0"] == []
              and parts["/api/goals?status_filter=active"] == [], "opening: a brand-new person's parts are empty", str(parts))
        db.sql("UPDATE users SET default_currency = 'usd' WHERE id = %s", new["id"])
        compare("with dollars as the default", new["h"], "Asia/Yangon", "usd")
        check(c.get("/api/opening", headers=new["h"]).json() == c.get("/api/opening?lang=en", headers=new["h"]).json(),
              "opening: without a language it is English")
        check(db.sql("SELECT count(*) AS n FROM ai_usage WHERE user_id = ANY(%s)", made)[0]["n"] == 0, "opening: no AI call")

        # ---- refusals: the same status and body as GET /api/auth/me
        def refused(name, h, status):
            a, b = c.get("/api/opening?lang=en", headers=h), c.get("/api/auth/me", headers=h)
            check(a.status_code == b.status_code == status and a.json() == b.json()
                  and a.headers.get("www-authenticate") == b.headers.get("www-authenticate"),
                  f"opening: {name}: refused as GET /api/auth/me does", f"{a.status_code} {a.text[:200]} vs {b.status_code} {b.text[:200]}")
        refused("no token", {}, 401)
        refused("a bad token", {"Authorization": "Bearer not.a.token"}, 401)
        for name, column, status in (("suspended", "suspended_at", 423), ("held after a delete", "deleted_at", 401)):
            db.sql(f"UPDATE users SET {column} = now() WHERE id = %s", new["id"])
            refused(name, new["h"], status)
            db.sql(f"UPDATE users SET {column} = NULL WHERE id = %s", new["id"])
        db.sql("UPDATE users SET is_verified = false WHERE id = %s", new["id"])
        refused("not verified", new["h"], 403)
        db.sql("UPDATE users SET is_verified = true, password_version = password_version + 1 WHERE id = %s", new["id"])
        refused("signed out by a new password", new["h"], 401)

        # ---- in-process: what it costs, and a part that fails
        _opening_inside(p, G._person(c, made, "plain"))
    finally:
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        G._cleanup(made, [])


def _opening_inside(owner, plain):
    import httpx
    from sqlalchemy import event, text
    import goal_routes
    import main
    from sql import db as sqldb

    async def ask(h):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://e2e") as ac:
            r = await ac.get("/api/opening?lang=en", headers=h)
        return r.status_code, set(r.json().get("parts", {}))

    async def cost(h):
        engine = sqldb.get_engine().sync_engine
        await sqldb.fetch_value(text("SELECT 1"))  # the first connection's own set-up queries
        taken, writes = [], []

        def checkout(*_):
            taken.append(engine.pool.checkedout())

        def statement(conn, cursor, sql, *_):
            # WITH ... SELECT reads too, unless something in it writes
            words = set(sql.upper().split())
            if not sql.lstrip().upper().startswith(("SELECT", "WITH")) or words & {"INSERT", "UPDATE", "DELETE", "MERGE"}:
                writes.append((sql.split()[0].upper(), engine.pool.checkedout()))
        event.listen(engine, "checkout", checkout)
        event.listen(engine, "before_cursor_execute", statement)
        status, keys = await ask(h)
        return status, len(keys), len(taken), writes, engine.pool.checkedout()
    got = _run(lambda: cost(plain["h"]))
    check(got == (200, 15, 2, [], 0), "opening: two connections in turn (the sign-in, the parts) and no write", str(got))
    got = _run(lambda: cost(owner["h"]))
    check(got == (200, 15, 3, [("UPDATE", 1)], 0),
          "opening: a family adds one write (its expired invites), made when no other connection is held", str(got))

    everything = _opening_keys("Pacific/Kiritimati", "mmk")  # the zone saved for the owner above
    real = goal_routes.goals_db.list_goals

    async def broken(book_id, *, status=None, **kw):
        if status is not None:
            return await sqldb.fetch_all(text("SELECT 1/0"))  # a real database error on the shared connection
        return await real(book_id, status=status, **kw)

    async def unreadable(book_id, **kw):
        return [{"_id": None}]  # rows the route can't turn into its answer

    async def no_count(user_id):
        raise RuntimeError("no count")
    for name, module, attribute, fake, missing in (
            ("a database error", goal_routes.goals_db, "list_goals", broken, {"/api/goals?status_filter=active"}),
            ("a broken row", goal_routes.goals_db, "list_goals", unreadable,
             {"/api/goals?status_filter=active", "/api/goals/summary"}),
            ("a route's own 500", main.notifications_db, "unread_count", no_count, {"/api/notifications/unread-count"})):
        saved = getattr(module, attribute)
        setattr(module, attribute, fake)
        try:
            status, keys = _run(lambda: ask(owner["h"]))
        finally:
            setattr(module, attribute, saved)
        check(status == 200 and everything - keys == missing and keys <= everything,
              f"opening: {name}: that part is left out, the rest come", f"{status} missing {everything - keys}")


SECTIONS = {"plancounts": section_plancounts, "funnel": section_funnel, "weeks": section_weeks,
            "lapsed": section_lapsed, "paidtime": section_paidtime, "features": section_features,
            "actions": section_actions, "claims": section_claims,
            "shared": section_shared, "opening": section_opening}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        try:
            SECTIONS[name]()
        except Exception as e:  # noqa: BLE001
            check(False, f"{name}: the section runs", repr(e)[:300])
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
