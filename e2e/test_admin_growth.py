"""Admin redesign Step 2, Round D: growth and money (docs/superpowers/specs/2026-12-20-admin-step2-round-d-design.md).

Sections (named on the command line, all by default):
  rates -- dollar-rate history (spec section 5): the migration's exchange_rate_changes table (its columns, the positive
    rate check, the back-fill of every rate row as a "before history" change, proved by a real downgrade, a seeded
    legacy rate and an upgrade, twice; the database is left at head) and the plan_periods(ends_at) index; every
    save through POST /api/admin/money/rates keeps a change row with the previous value (a save of the same value adds
    none and is still logged), two saves at once chain their previous values, GET /rates adds who set it and the change
    count while keeping its keys, GET /rates/changes lists a month's changes newest first (super admin only).
  funnel -- the sign-up funnel (spec section 2): March 2002's cohort of A-G back-dated (steps, the Yangon month edge,
    the median, a held person, a person from 3 days ago, the month query's refusals, the roles, funnel.csv and its log).
  weeks -- the weekly groups: growth.week_starts / week_share_ready / share in-process and sql.growth.week_groups on two
    back-dated people (shares per week, not final yet, a held person, an empty week).
  renewals -- renewals and conversion (spec section 3) in 2003: May 2003's plans up for renewal P1-P8 (renewed in the
    grace, 20 days late, replaced early by a paid plan, replaced 45 days early, taken away, a gift, lapsed, a trial),
    June 2003's same-end plan change P9 (counted once, not a renewal), the waiting count in-process, the reminder rows,
    trial to paid for March-May 2003 (T1-T5, a held person), the roles and the kyat estimate (super admin only),
    month_in_future.
  lists -- the ending and lapsed lists relative to now (L1-L6, Z1-Z5 by id): status, days left, the Yangon-day edges of
    both windows, masked emails and no kyat for a moderator, the days checks, a held person, back_on_free_30d, a running
    trial, renewals.csv and its log.
  paidtime -- paid people over time: sql.growth.paid_counts_at in-process on 2003 periods (a gift and a trial don't
    count, a held person drops out) and the route's 12 months against history_start.
  perplan -- profit per plan (spec section 4) in 2004: February's people (two Plus, one a gift; a Pro; a trial; two
    free), payments and AI calls (a family book's under its owner's plan, an unlinked one, a January one left out),
    sql.money's three readers in-process (a held person drops out of the people, not of the AI cost), GET
    /money/per-plan against money_periods.to_period for the same month (rates for 2004-01 and 2004-03 set by SQL: each
    month's own rate, a 2005 rate changes nothing), money_per_plan.per_plan in-process (0 people, no rate, bill shares),
    the roles and month_in_future.
  bookkeeping -- the monthly bookkeeping CSV (spec section 6) for 2004-02 on perplan's seed plus a test bill ($12.00 a
    year), a listed-price payment, Yangon month edges and a Gemini call: the file's hygiene and name, the header row,
    About lines, a Money in line per payment (short reference, source note, Yangon date), the bill's line at the month's
    rate, AI cost lines per provider, Total lines equal to per-plan's totals and to_period; bookkeeping_csv in-process
    (no rate: empty kyat cells and the About line; a formula-looking bill name; notes and provider labels); this month
    "so far", the default month, month_in_future, the roles and one log row per download.
  privacy -- the round's privacy checks: the bookkeeping file names no test person; the funnel answer and CSV hold no @;
    the ending and lapsed lists give a moderator masked emails and no kyat; every super-admin-only route is 403 for a
    moderator and an admin and every route 401 unauthenticated; the Activity log lists the three downloads under
    downloads, not under changes.
  clean -- nothing this suite makes is left (scoped to its own grw- marks, AI model and 2004-2005 rate rows).

Counts are never asserted globally: tests back-date their own rows into reserved past months (the funnel in 2002,
renewals in 2003, money in 2004, rate changes in 2005), call the routes with month= there, and delete them in finally.
Throwaway people and admins carry the prefix grw-.
"""
import asyncio
import os
import subprocess
import sys
import threading
import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")
PREFIX = "grw-"
AI_MODEL = PREFIX + "model"  # _ai's model name: marks this suite's AI usage rows, a person's or not
PW = "secret123"
YANGON = timezone(timedelta(hours=6, minutes=30))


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
    email, pw = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com", "grw-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"grw {role}", "email": email,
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
    """Delete the throwaway people and admins. A person's payments and AI usage are kept by the database when the person
    goes (their user link becomes NULL), so this suite's own rows of theirs are deleted first, and so are the AI usage
    rows _ai wrote with no person."""
    db.sql("DELETE FROM ai_usage WHERE model_name = %s", AI_MODEL)
    if made_users:
        db.sql("DELETE FROM payments WHERE user_id = ANY(%s)", made_users)
        db.sql("DELETE FROM ai_usage WHERE user_id = ANY(%s)", made_users)
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
        db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", made_admins)


# ----------------------------------------------------------------------------------------------- test-data helpers
def _yangon(y, m, d, hh=12, mm=0):
    """An aware datetime at that Yangon wall-clock time."""
    return datetime(y, m, d, hh, mm, tzinfo=YANGON)


def _backdate_user(uid, at):
    """Make the person look signed up at `at`."""
    db.sql("UPDATE users SET created_at = %s WHERE id = %s", at, uid)


def _entry(c, person, at):
    """An entry recorded through the API with the person's token (dated at `at`'s Yangon wall clock), then made to look
    created at `at`. Returns its id."""
    local = at.astimezone(YANGON).replace(tzinfo=None)
    r = c.post("/api/transactions", headers=person["h"], json={
        "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "amount": 1000,
        "currency": "mmk", "date": local.isoformat(timespec="seconds"), "description": PREFIX + "entry"})
    if r.status_code != 200:
        raise RuntimeError(f"_entry: POST /api/transactions {r.status_code} {r.text[:200]}")
    tid = r.json()["id"]
    db.sql("UPDATE transactions SET created_at = %s WHERE id = %s", at, tid)
    return tid


def _chat(uid, at):
    """A conversation with Ko Toe Pwar on the person's personal book with one message of theirs at `at`. Returns the
    session id."""
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    sid = str(uuid.uuid4())
    db.sql("INSERT INTO chat_sessions (id, user_id, book_id, created_at, updated_at) VALUES (%s, %s, %s, %s, %s)",
           sid, uid, book, at, at)
    db.sql("INSERT INTO chat_messages (session_id, role, content, timestamp) VALUES (%s, 'user', %s, %s)",
           sid, PREFIX + "hello", at)
    return sid


def _payment(uid, plan, months, amount, at, source="entered"):
    """A payments row for the person (paid at `at`); a list_price or estimated row records `amount` as its listed price.
    Returns its id."""
    pid = str(uuid.uuid4())
    email = db.sql("SELECT email FROM users WHERE id = %s", uid)[0]["email"]
    db.sql("INSERT INTO payments (id, user_id, user_email, plan, months, amount_mmk, source, list_price_mmk, paid_at) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
           pid, uid, email, plan, months, amount, source, None if source == "entered" else amount, at)
    return pid


def _period(uid, plan, source, starts_at, ends_at, ended_at=None, end_reason=None, payment_amount=None, soon=None,
            last=None):
    """A plan_periods row (soon / last: its reminder stamps). With `payment_amount` also a typed payments row paid at
    `starts_at` for the period's length in months, linked by payment_id. Returns the period id."""
    payment_id = None
    if payment_amount is not None:
        months = max(1, round((ends_at - starts_at).days / 30.4)) if ends_at is not None else 0
        payment_id = _payment(uid, plan, months, payment_amount, starts_at)
    pid = str(uuid.uuid4())
    db.sql("INSERT INTO plan_periods (id, user_id, plan, source, starts_at, ends_at, ended_at, end_reason, payment_id, "
           "reminder_soon_at, reminder_last_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
           pid, uid, plan, source, starts_at, ends_at, ended_at, end_reason, payment_id, soon, last)
    return pid


def _ai(uid_or_none, at, usd, provider="openai", book_id=None):
    """An ai_usage row costing `usd` dollars at `at` (model name AI_MODEL, so a row with no person is still ours and
    _cleanup removes it). Returns its id."""
    aid = str(uuid.uuid4())
    db.sql("INSERT INTO ai_usage (id, user_id, book_id, feature_type, provider, model_name, estimated_cost_usd, created_at) "
           "VALUES (%s, %s, %s, 'chat', %s, %s, %s, %s)", aid, uid_or_none, book_id, provider, AI_MODEL, usd, at)
    return aid


# --------------------------------------------------------------------------------------------------------------- rates
RATES_URL = "/api/admin/money/rates"
CHANGES_URL = "/api/admin/money/rates/changes"
RATE_YEAR = ("2005-01-01", "2006-01-01")  # rate changes live in 2005
CHANGE_COLUMNS = {
    "id": ("text", "NO"), "from_month": ("date", "NO"), "mmk_per_usd": ("numeric", "NO"),
    "previous_mmk_per_usd": ("numeric", "YES"), "admin_id": ("text", "YES"), "admin_email": ("text", "NO"),
    "changed_at": ("timestamp with time zone", "NO"), "before_history": ("boolean", "NO"),
}
CHANGE_KEYS = {"id", "from_month", "mmk_per_usd", "previous_mmk_per_usd", "admin_email", "admin_name", "changed_at",
               "before_history"}


def _clear_rate_year():
    db.sql("DELETE FROM exchange_rates WHERE from_month >= %s AND from_month < %s", *RATE_YEAR)
    db.sql("DELETE FROM exchange_rate_changes WHERE from_month >= %s AND from_month < %s", *RATE_YEAR)


def _changes_of(month):
    """The change rows of a month (YYYY-MM-01), newest first."""
    return db.sql("SELECT * FROM exchange_rate_changes WHERE from_month = %s ORDER BY changed_at DESC, id", month)


def _num(v):
    return None if v is None else float(v)


def _refused(query, *params):
    """The error class name when the database refuses the statement, else None (it was accepted)."""
    try:
        db.sql(query, *params)
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
    return None


def _rates_schema():
    cols = {r["column_name"]: (r["data_type"], r["is_nullable"]) for r in db.sql(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'exchange_rate_changes'")}
    check(cols == CHANGE_COLUMNS, "rates: exchange_rate_changes has its columns", str(cols))
    precision = db.sql("SELECT column_name, numeric_precision, numeric_scale FROM information_schema.columns "
                       "WHERE table_schema = 'public' AND table_name = 'exchange_rate_changes' AND data_type = 'numeric'")
    check(sorted((r["column_name"], r["numeric_precision"], r["numeric_scale"]) for r in precision)
          == [("mmk_per_usd", 12, 4), ("previous_mmk_per_usd", 12, 4)],
          "rates: both rate columns are numeric(12,4)", str(precision))
    bad_id = PREFIX + uuid.uuid4().hex[:8]
    refused = _refused("INSERT INTO exchange_rate_changes (id, from_month, mmk_per_usd, admin_email) "
                       "VALUES (%s, '2005-12-01', 0, 'x@example.com')", bad_id)
    db.sql("DELETE FROM exchange_rate_changes WHERE id = %s", bad_id)
    check(refused is not None, "rates: a change with a rate of 0 is refused", str(refused))
    idx = db.sql("SELECT indexdef FROM pg_indexes WHERE tablename = 'plan_periods' AND indexname = 'ix_plan_periods_ends_at'")
    check(len(idx) == 1 and "(ends_at)" in idx[0]["indexdef"], "rates: plan_periods has the index ix_plan_periods_ends_at",
          str(idx))
    idx = {r["indexname"] for r in db.sql("SELECT indexname FROM pg_indexes WHERE tablename = 'exchange_rate_changes'")}
    check({"ix_exchange_rate_changes_month_changed", "ix_exchange_rate_changes_changed"} <= idx,
          "rates: exchange_rate_changes has its two indexes", str(idx))


BEFORE_GROWTH = "f9b4c7d2e6a8"  # the revision the growth-and-money migration revises


def _alembic(*args):
    """Run an Alembic command against the e2e database -> (ok, tail of its output). As test_plans.alembic."""
    p = subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", *args], capture_output=True, text=True,
                       cwd=stubenv.BACKEND, env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=300)
    return p.returncode == 0, (p.stdout + p.stderr)[-500:]


def _revision():
    rows = db.sql("SELECT version_num FROM alembic_version")
    return rows[0]["version_num"] if rows else None


def _growth_schema():
    """(the exchange_rate_changes table exists, the plan_periods(ends_at) index exists)."""
    table = db.sql("SELECT to_regclass('public.exchange_rate_changes') IS NOT NULL AS t")[0]["t"]
    index = bool(db.sql("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_plan_periods_ends_at'"))
    return table, index


def _rates_migration():
    """The back-fill through the real migration: down to the revision before, a legacy rate row (distinct set_by and
    created_at, as an old save left them), up to head -> exactly its bf- row; then down and up once more. Whatever
    happens, the database is left at the revision it started at (head)."""
    at_head = _revision()
    check(at_head not in (None, BEFORE_GROWTH), "rates: the e2e database starts past the growth-and-money revision",
          str(at_head))
    if at_head in (None, BEFORE_GROWTH):
        return
    rid = f"{PREFIX}legacy-{uuid.uuid4().hex[:8]}"
    set_by, created = f"{PREFIX}Old-Admin@Example.com", datetime(2005, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)
    want = {"id": "bf-" + rid, "from_month": date(2005, 3, 1), "mmk_per_usd": Decimal("4321.5"),
            "previous_mmk_per_usd": None, "admin_id": None, "admin_email": set_by, "changed_at": created,
            "before_history": True}

    def backfilled():
        return db.sql("SELECT * FROM exchange_rate_changes WHERE from_month = '2005-03-01'")

    try:
        ok, out = _alembic("downgrade", BEFORE_GROWTH)
        check(ok and _revision() == BEFORE_GROWTH and _growth_schema() == (False, False),
              "rates: downgrade to the revision before drops exchange_rate_changes and ix_plan_periods_ends_at", out)
        db.sql("INSERT INTO exchange_rates (id, mmk_per_usd, from_month, set_by, created_at) "
               "VALUES (%s, 4321.5, '2005-03-01', %s, %s)", rid, set_by, created)
        ok, out = _alembic("upgrade", "head")
        check(ok and _revision() == at_head and _growth_schema() == (True, True),
              "rates: upgrade to head brings the table and the index back", out)
        rows = backfilled()
        check(rows == [want], "rates: the migration copies the legacy rate as exactly its bf- row (month, value, no "
                              "previous value, no admin id, admin_email = set_by, changed_at = created_at, before history)",
              f"{rows} want {want}")
        ok1, out1 = _alembic("downgrade", BEFORE_GROWTH)
        down = _growth_schema()
        ok2, out2 = _alembic("upgrade", "head")
        check(ok1 and down == (False, False) and ok2 and _revision() == at_head and _growth_schema() == (True, True),
              "rates: down, up, down and up again: both go and come back", f"{down} {out1} {out2}")
        rows = backfilled()
        check(rows == [want], "rates: the second upgrade back-fills the same single row", f"{rows}")
    finally:
        ok, out = _alembic("upgrade", "head")  # whatever happened above, leave the database at head
        db.sql("DELETE FROM exchange_rates WHERE id = %s", rid)
        if _growth_schema()[0]:
            db.sql("DELETE FROM exchange_rate_changes WHERE id = %s", "bf-" + rid)
        check(ok and _revision() == at_head, "rates: the e2e database is left at head", out)


def _rates_backfill():
    """Every rate row already there has the change row that recorded it (same month and value, made when it was set):
    the migration's back-fill (before_history, no previous value, no admin) or a save through the route since."""
    rows = db.sql(
        "SELECT r.id, r.from_month, r.mmk_per_usd, "
        "  bool_or(c.before_history AND c.id = 'bf-' || r.id AND c.previous_mmk_per_usd IS NULL AND c.admin_id IS NULL "
        "          AND c.admin_email = r.set_by) AS backfilled, "
        "  bool_or(NOT c.before_history) AS saved "
        "FROM exchange_rates r LEFT JOIN exchange_rate_changes c "
        "  ON c.from_month = r.from_month AND c.mmk_per_usd = r.mmk_per_usd AND c.changed_at = r.created_at "
        "GROUP BY r.id, r.from_month, r.mmk_per_usd")
    missing = [(str(r["from_month"]), float(r["mmk_per_usd"])) for r in rows if not (r["backfilled"] or r["saved"])]
    check(not missing, f"rates: each of the {len(rows)} rate rows already there has its change row "
                       f"({sum(1 for r in rows if r['backfilled'])} back-filled as before history)", str(missing))
    odd = db.sql("SELECT id FROM exchange_rate_changes WHERE before_history AND "
                 "(previous_mmk_per_usd IS NOT NULL OR admin_id IS NOT NULL OR id NOT LIKE %s)", "bf-%")
    check(not odd, "rates: every before-history change row is a back-filled one (bf- id, no previous value, no admin)",
          str(odd))


def _rates_saves(c, sh, sid, semail):
    def post(value, month="2005-01"):
        return c.post(RATES_URL, headers=sh, json={"mmk_per_usd": value, "from_month": month})

    def logs():
        return db.sql("SELECT count(*) AS n FROM admin_action_logs WHERE admin_id = %s AND action = 'exchange_rate_set'",
                      sid)[0]["n"]

    r = post(4000)
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and set(body) == {"id", "mmk_per_usd", "from_month"} and body["from_month"] == "2005-01"
          and body["mmk_per_usd"] == 4000,
          "rates: a super admin sets 4,000 for 2005-01 (the answer is unchanged: exactly id, mmk_per_usd, from_month)",
          f"{r.status_code} {r.text[:200]}")
    r = post(4100)
    ch = _changes_of("2005-01-01")
    check(r.status_code == 200 and [(_num(x["mmk_per_usd"]), _num(x["previous_mmk_per_usd"])) for x in ch]
          == [(4100.0, 4000.0), (4000.0, None)],
          "rates: changing it to 4,100 keeps both saves, newest first, each with the value before it", str(ch))
    check(all(not x["before_history"] and x["admin_email"] == semail and x["admin_id"] == sid for x in ch),
          "rates: both change rows are from now on (not before history) and name the super admin", str(ch))
    r = post(4100)
    ch = _changes_of("2005-01-01")
    rate_rows = db.sql("SELECT mmk_per_usd, set_by, created_at FROM exchange_rates WHERE from_month = '2005-01-01'")
    check(r.status_code == 200 and len(ch) == 2 and len(rate_rows) == 1 and _num(rate_rows[0]["mmk_per_usd"]) == 4100,
          "rates: saving 4,100 again adds no change row and leaves one rate row of 4,100", f"{len(ch)} {rate_rows}")
    check(logs() == 3, "rates: all three saves are logged as exchange_rate_set, as before", str(logs()))
    if ch and rate_rows:
        check(ch[0]["changed_at"] == rate_rows[0]["created_at"] and rate_rows[0]["set_by"] == semail,
              "rates: the rate row's set_by and time are those of its newest change", f"{ch[0]['changed_at']} {rate_rows[0]}")


def _rates_lists(c, sh, semail):
    r = c.get(RATES_URL, headers=sh)
    rows = r.json() if r.status_code == 200 else []
    mine = [x for x in rows if x.get("from_month") == "2005-01"]
    row = mine[0] if mine else {}
    check(r.status_code == 200 and len(mine) == 1
          and {"id", "mmk_per_usd", "from_month", "set_by", "set_by_name", "set_at", "changes"} <= set(row)
          and row["mmk_per_usd"] == 4100 and row["set_by"] == semail and row["set_by_name"] == "grw super_admin"
          and row["set_at"] and row["changes"] == 2,
          "rates: GET /rates gives 2005-01 with set_by, set_by_name, set_at and changes 2", f"{r.status_code} {mine}")
    months = [x["from_month"] for x in rows]
    check(months == sorted(months, reverse=True), "rates: GET /rates is still newest month first", str(months))

    r = c.get(CHANGES_URL, headers=sh, params={"month": "2005-01"})
    items = r.json().get("items", []) if r.status_code == 200 else []
    check(r.status_code == 200 and len(items) == 2 and all(set(x) == CHANGE_KEYS for x in items)
          and [(x["mmk_per_usd"], x["previous_mmk_per_usd"]) for x in items] == [(4100, 4000), (4000, None)]
          and all(x["from_month"] == "2005-01" and x["admin_email"] == semail and x["admin_name"] == "grw super_admin"
                  and x["before_history"] is False and x["changed_at"] for x in items),
          "rates: GET /rates/changes?month=2005-01 gives the two changes newest first with the admin's name",
          f"{r.status_code} {r.text[:400]}")
    r = c.get(CHANGES_URL, headers=sh)
    items = r.json().get("items", []) if r.status_code == 200 else []
    stamps = [x["changed_at"] for x in items]
    check(r.status_code == 200 and 2 <= len(items) <= 100 and stamps == sorted(stamps, reverse=True),
          "rates: GET /rates/changes with no month lists at most 100, newest first", f"{r.status_code} {len(items)}")
    for bad in ("2005-13", "2005-1", "1999-12", "june"):
        r = c.get(CHANGES_URL, headers=sh, params={"month": bad})
        check(r.status_code == 422, f"rates: GET /rates/changes?month={bad} is 422", str(r.status_code))
    r = c.get(CHANGES_URL, headers=sh, params={"month": "2005-07"})
    check(r.status_code == 200 and r.json() == {"items": []}, "rates: a month with no changes gives no items",
          f"{r.status_code} {r.text[:200]}")


def _rates_at_once(sh):
    import httpx
    barrier, codes = threading.Barrier(2), {}

    def save(value):
        with httpx.Client(base_url=BASE, timeout=60) as cc:
            barrier.wait()
            codes[value] = cc.post(RATES_URL, headers=sh, json={"mmk_per_usd": value, "from_month": "2005-02"}).status_code

    threads = [threading.Thread(target=save, args=(v,)) for v in (4200, 4300)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ch = _changes_of("2005-02-01")
    rate = db.sql("SELECT mmk_per_usd FROM exchange_rates WHERE from_month = '2005-02-01'")
    pairs = [(_num(x["mmk_per_usd"]), _num(x["previous_mmk_per_usd"])) for x in ch]
    ok = (codes == {4200: 200, 4300: 200} and len(ch) == 2 and {p[0] for p in pairs} == {4200.0, 4300.0}
          and pairs[0][1] == pairs[1][0] and pairs[1][1] is None and len(rate) == 1
          and _num(rate[0]["mmk_per_usd"]) == pairs[0][0])
    check(ok, "rates: two saves at once leave two change rows that chain (newer's previous = older's value) and the "
              "rate row holds the newer value", f"{codes} {pairs} {rate}")


def _rates_roles(c, mod_h, adm_h):
    r = c.get(CHANGES_URL)
    check(r.status_code == 401, "rates: GET /rates/changes unauthenticated is 401", str(r.status_code))
    codes = [c.get(CHANGES_URL, headers=h, params={"month": "2005-01"}).status_code for h in (mod_h, adm_h)]
    check(codes == [403, 403], "rates: a moderator and an admin get 403 on GET /rates/changes", str(codes))
    codes = [c.get(RATES_URL, headers=h).status_code for h in (mod_h, adm_h)]
    check(codes == [403, 403], "rates: a moderator and an admin still get 403 on GET /rates", str(codes))


def section_rates():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_admins = []
    try:
        for step in (_rates_schema, _rates_migration, _rates_backfill):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "rates: a step runs", repr(e)[:300])
        try:
            _clear_rate_year()  # leftovers of an interrupted run
        except Exception as e:  # noqa: BLE001
            check(False, "rates: 2005 rows can be cleared", repr(e)[:300])
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        semail = db.sql("SELECT email FROM admins WHERE id = %s", sid)[0]["email"]
        for step in (lambda: _rates_saves(c, sh, sid, semail), lambda: _rates_lists(c, sh, semail),
                     lambda: _rates_at_once(sh), lambda: _rates_roles(c, mod_h, adm_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "rates: a step runs", repr(e)[:300])
    finally:
        try:
            _clear_rate_year()
        except Exception:  # noqa: BLE001
            db.sql("DELETE FROM exchange_rates WHERE from_month >= %s AND from_month < %s", *RATE_YEAR)
        _cleanup([], made_admins)


# ------------------------------------------------------------------------------------------------------------- funnel
FUNNEL_URL = "/api/admin/growth/funnel"
FUNNEL_CSV_URL = "/api/admin/growth/funnel.csv"
FUNNEL_MONTH = "2002-03"  # the funnel lives in 2002
STEP_ORDER = ["signed_up", "verified", "first_entry", "budget_or_goal", "active_week1", "active_after_30"]


def _steps(body):
    """{step id: (count, counted)} of a funnel answer's steps."""
    return {s["id"]: (s["count"], s["counted"]) for s in body.get("steps", [])}


def _refusal_code(r):
    body = r.json() if r.content else {}
    detail = body.get("detail", body) if isinstance(body, dict) else {}
    return detail.get("code") if isinstance(detail, dict) else None


def _funnel_people(c, made):
    """The March 2002 cohort (A-F, plus G on 1 April 00:10 Yangon), back-dated, with the entries, chats, budget and goal
    the funnel counts. Returns {label: person}."""
    plan = [("fa", _yangon(2002, 3, 4), True), ("fb", _yangon(2002, 3, 10), True), ("fc", _yangon(2002, 3, 12), True),
            ("fd", _yangon(2002, 3, 18), True), ("fe", _yangon(2002, 3, 24), False),
            ("ff", _yangon(2002, 3, 31, 23, 50), False), ("fg", _yangon(2002, 4, 1, 0, 10), True)]
    people = {}
    for label, at, verified in plan:
        p = _person(c, made, label, verified=verified)
        _backdate_user(p["id"], at)
        p["at"] = at
        people[label[1].upper()] = p
    A, B, C, D = (people[k] for k in "ABCD")
    _entry(c, A, A["at"] + timedelta(minutes=12))          # first entry after 12 minutes
    _entry(c, A, _yangon(2002, 3, 5))
    _entry(c, A, _yangon(2002, 3, 6))                      # 3 days in week 1
    _entry(c, A, _yangon(2002, 3, 12))                     # week 2
    _entry(c, A, A["at"] + timedelta(days=31))             # active after 30 days
    _entry(c, B, B["at"] + timedelta(minutes=30))
    _entry(c, B, _yangon(2002, 3, 11))                     # 2 days in week 1
    _entry(c, C, C["at"] + timedelta(hours=2))
    _chat(C["id"], _yangon(2002, 3, 13))                   # a chat-only day
    _entry(c, C, _yangon(2002, 3, 14))                     # 3 days in week 1
    _chat(D["id"], D["at"] + timedelta(days=31))           # chat only, after 30 days
    r = c.post("/api/budgets", headers=A["h"], json={
        "name": PREFIX + "budget", "period": "monthly", "start_date": "2002-03-01", "currency": "mmk",
        "total_budget": 100000, "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 100000}]})
    check(r.status_code == 200, "funnel: set-up: A's budget is created through the API", f"{r.status_code} {r.text[:200]}")
    r = c.post("/api/goals", headers=B["h"], json={"name": PREFIX + "goal", "target_amount": 500000,
                                                     "goal_type": "savings", "initial_contribution": 0, "currency": "mmk"})
    check(r.status_code == 200, "funnel: set-up: B's goal is created through the API", f"{r.status_code} {r.text[:200]}")
    for key in ("A", "B"):
        who = people[key]
        db.sql("UPDATE budgets SET created_at = %s WHERE book_id IN (SELECT id FROM books WHERE person_id = %s)",
               who["at"] + timedelta(hours=1), who["id"])
        db.sql("UPDATE goals SET created_at = %s WHERE book_id IN (SELECT id FROM books WHERE person_id = %s)",
               who["at"] + timedelta(hours=1), who["id"])
    return people


def _funnel_march(c, sh, people):
    r = c.get(FUNNEL_URL, headers=sh, params={"month": FUNNEL_MONTH})
    body = r.json() if r.status_code == 200 else {}
    want = {"signed_up": (6, 6), "verified": (4, 6), "first_entry": (3, 6), "budget_or_goal": (2, 6),
            "active_week1": (2, 6), "active_after_30": (2, 6)}
    check(r.status_code == 200 and set(body) == {"month", "today", "steps", "previous", "first_entry_median_minutes",
                                                 "weeks"}, "funnel: GET /funnel?month=2002-03 as super answers with its keys",
          f"{r.status_code} {r.text[:300]}")
    check([s["id"] for s in body.get("steps", [])] == STEP_ORDER and body.get("month") == FUNNEL_MONTH,
          "funnel: the steps come in the documented order and the month is named", str(body.get("steps")))
    check(_steps(body) == want, "funnel: March 2002 has signed_up 6/6, verified 4/6, first_entry 3/6, budget_or_goal 2/6, "
                                "active_week1 2/6 (chat-only days count), active_after_30 2/6 (A's entry, D's chat)",
          str(_steps(body)))
    check(body.get("first_entry_median_minutes") == 30, "funnel: the median first entry is 30 minutes (12, 30, 120)",
          str(body.get("first_entry_median_minutes")))
    prev = body.get("previous", {})
    check(prev.get("month") == "2002-02" and _steps(prev).get("signed_up") == (0, 0)
          and [s["id"] for s in prev.get("steps", [])] == STEP_ORDER,
          "funnel: previous is 2002-02 with the same steps and nobody signed up", str(prev))
    check(isinstance(body.get("today"), str) and len(body["today"]) == 10 and isinstance(body.get("weeks"), list)
          and len(body["weeks"]) == 5 and all(set(w) == {"week_start", "people", "shares"} and len(w["shares"]) == 4
                                              for w in body["weeks"]),
          "funnel: today is a date and weeks holds 5 groups of 4 shares", str(body.get("weeks"))[:300])
    r = c.get(FUNNEL_URL, headers=sh, params={"month": "2002-04"})
    body = r.json() if r.status_code == 200 else {}
    check(_steps(body).get("signed_up") == (1, 1) and _steps(body.get("previous", {})).get("signed_up") == (6, 6),
          "funnel: G (00:10 Yangon on 1 April) is an April sign-up and F (23:50 on 31 March) a March one",
          str(_steps(body)))


def _funnel_edges(c, sh, made, families):
    """May 2002: the upper edges of the windows and the family book. H: entries on 2 days of week 1 and a third on day
    8 (not active_week1). I: only later entry on day 29 (not after 30). J: only later entry exactly at day 30 (counted).
    K: an entry, 3 entries and a budget in a family book only (counts for nothing)."""
    at = _yangon(2002, 5, 6)
    h, i, j, k = (_person(c, made, label) for label in ("fh2", "fi2", "fj2", "fk2"))
    for p in (h, i, j, k):
        _backdate_user(p["id"], at)
    _entry(c, h, at + timedelta(hours=1))
    _entry(c, h, at + timedelta(days=1))
    _entry(c, h, at + timedelta(days=8))               # day 8: outside week 1
    _entry(c, i, at + timedelta(hours=1))
    _entry(c, i, at + timedelta(days=29))              # day 29: not yet 30 days
    _entry(c, j, at + timedelta(days=30))              # exactly 30 days: counts
    from plan_fixture import set_plan_sql
    set_plan_sql(k["id"], "plus", datetime.now(UTC) + timedelta(days=5))  # a family needs Plus
    r = c.post("/api/family", headers=k["h"], json={"name": PREFIX + "family"})
    fam = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
    check(fam is not None, "funnel: set-up: K creates a family", f"{r.status_code} {r.text[:200]}")
    if fam is None:
        return
    families.append(fam)
    fh = {**k["h"], "X-Book": "family"}
    for d in (1, 2, 3):
        local = (at + timedelta(days=d)).astimezone(YANGON).replace(tzinfo=None)
        r = c.post("/api/transactions", headers=fh, json={
            "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "amount": 1000,
            "currency": "mmk", "date": local.isoformat(timespec="seconds"), "description": PREFIX + "family entry"})
        check(r.status_code == 200, "funnel: set-up: a family entry is added", f"{r.status_code} {r.text[:200]}")
        if r.status_code == 200:
            db.sql("UPDATE transactions SET created_at = %s WHERE id = %s", at + timedelta(days=d), r.json()["id"])
    r = c.post("/api/budgets", headers=fh, json={
        "name": PREFIX + "family budget", "period": "monthly", "start_date": "2002-05-01", "currency": "mmk",
        "total_budget": 100000, "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 100000}]})
    check(r.status_code == 200, "funnel: set-up: a family budget is added", f"{r.status_code} {r.text[:200]}")
    db.sql("UPDATE budgets SET created_at = %s WHERE book_id IN (SELECT id FROM books WHERE family_id = %s)", at, fam)
    in_family = db.sql("SELECT (SELECT count(*) FROM transactions WHERE book_id IN (SELECT id FROM books WHERE family_id = %s)) "
                       "AS t, (SELECT count(*) FROM budgets WHERE book_id IN (SELECT id FROM books WHERE family_id = %s)) "
                       "AS b", fam, fam)[0]
    check(in_family["t"] == 3 and in_family["b"] == 1, "funnel: set-up: the family entries and budget are in the "
                                                        "family book", str(in_family))
    r = c.get(FUNNEL_URL, headers=sh, params={"month": "2002-05"})
    body = r.json() if r.status_code == 200 else {}
    check(_steps(body) == {"signed_up": (4, 4), "verified": (4, 4), "first_entry": (3, 4), "budget_or_goal": (0, 4),
                           "active_week1": (0, 4), "active_after_30": (1, 4)},
          "funnel: day 8 is outside week 1, day 29 is not 30 days, exactly day 30 counts, and a family book's "
          "entries and budget count for nothing", str(_steps(body)))


def _funnel_held(c, sh, people):
    a = people["A"]["id"]
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", a)
    try:
        body = c.get(FUNNEL_URL, headers=sh, params={"month": FUNNEL_MONTH}).json()
        check(_steps(body) == {"signed_up": (5, 5), "verified": (3, 5), "first_entry": (2, 5),
                               "budget_or_goal": (1, 5), "active_week1": (1, 5), "active_after_30": (1, 5)},
              "funnel: holding A drops them from every step and from who was counted", str(_steps(body)))
        check(body.get("first_entry_median_minutes") == 75,
              "funnel: ... and from the median (30 and 120 minutes)", str(body.get("first_entry_median_minutes")))
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", a)
    body = c.get(FUNNEL_URL, headers=sh, params={"month": FUNNEL_MONTH}).json()
    check(_steps(body).get("signed_up") == (6, 6), "funnel: restored, A is back", str(_steps(body)))


def _funnel_timed(c, sh, made):
    """A person who joined 3 days ago: in this month's sign-ups, not among those who had a week."""
    now = datetime.now(UTC)
    p = _person(c, made, "fh")
    _backdate_user(p["id"], now - timedelta(days=3))
    local = (now - timedelta(days=3)).astimezone(YANGON)
    month = f"{local.year:04d}-{local.month:02d}"
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", p["id"])
    try:
        without = c.get(FUNNEL_URL, headers=sh, params={"month": month}).json()
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", p["id"])
    r = c.get(FUNNEL_URL, headers=sh, params={"month": month})
    body = r.json() if r.status_code == 200 else {}
    s, s0 = _steps(body), _steps(without)
    check(s.get("signed_up", (0,))[0] == s0.get("signed_up", (0,))[0] + 1
          and s.get("verified", (0,))[0] == s0.get("verified", (0,))[0] + 1,
          "funnel: a person who joined 3 days ago is in this month's signed_up and verified", f"{s} {s0}")
    check(s.get("active_week1", (0, 0))[1] == s0.get("active_week1", (0, 1))[1]
          and s.get("active_after_30", (0, 0))[1] == s0.get("active_after_30", (0, 1))[1],
          "funnel: ... but not in who had a week (or 30 days) to be active", f"{s} {s0}")
    monday = local.date() - timedelta(days=local.weekday())
    weeks = {w["week_start"]: w for w in c.get(FUNNEL_URL, headers=sh, params={"month": month}).json().get("weeks", [])}
    check(monday.isoformat() in weeks and weeks[monday.isoformat()]["people"] >= 1
          and weeks[monday.isoformat()]["shares"] == [None, None, None, None],
          "funnel: ... and is in their Monday week's group, with no share final yet", str(weeks.get(monday.isoformat())))
    r = c.get(FUNNEL_URL, headers=sh, params={"month": "2100-01"})
    check(r.status_code == 422 and _refusal_code(r) == "month_in_future", "funnel: a month far ahead is 422 month_in_future",
          f"{r.status_code} {r.text[:200]}")
    next_local = _yangon_next_month()
    r = c.get(FUNNEL_URL, headers=sh, params={"month": next_local})
    check(r.status_code == 422 and _refusal_code(r) == "month_in_future",
          "funnel: next month is 422 month_in_future too", f"{next_local} {r.status_code}")
    for bad in ("2002-13", "2002-3", "1999-12", "2101-01", "june"):
        r = c.get(FUNNEL_URL, headers=sh, params={"month": bad})
        check(r.status_code == 422 and _refusal_code(r) is None, f"funnel: month={bad} is 422", str(r.status_code))
    r = c.get(FUNNEL_URL, headers=sh)
    last = _yangon_last_month()
    check(r.status_code == 200 and r.json().get("month") == last, "funnel: no month is the last full Yangon month",
          f"{r.status_code} {r.json().get('month') if r.status_code == 200 else ''} want {last}")


def _yangon_last_month():
    n = datetime.now(UTC).astimezone(YANGON)
    y, m = (n.year, n.month - 1) if n.month > 1 else (n.year - 1, 12)
    return f"{y:04d}-{m:02d}"


def _yangon_next_month():
    n = datetime.now(UTC).astimezone(YANGON)
    y, m = (n.year, n.month + 1) if n.month < 12 else (n.year + 1, 1)
    return f"{y:04d}-{m:02d}"


def _funnel_roles(c, sh, mod_h, adm_h):
    for name, h in (("moderator", mod_h), ("admin", adm_h)):
        r = c.get(FUNNEL_URL, headers=h, params={"month": FUNNEL_MONTH})
        body = r.text
        check(r.status_code == 200 and _steps(r.json()).get("signed_up") == (6, 6),
              f"funnel: a {name} reads the funnel", str(r.status_code))
        check("@" not in body and PREFIX not in body,
              f"funnel: the {name}'s answer holds no email and no test name", body[:200])
        r = c.get(FUNNEL_CSV_URL, headers=h, params={"month": FUNNEL_MONTH})
        check(r.status_code == 403, f"funnel: a {name} gets 403 on funnel.csv", str(r.status_code))
    for url in (FUNNEL_URL, FUNNEL_CSV_URL):
        r = c.get(url, params={"month": FUNNEL_MONTH})
        check(r.status_code == 401, f"funnel: {url} unauthenticated is 401", str(r.status_code))
    r = c.get(FUNNEL_URL, headers=sh, params={"month": FUNNEL_MONTH})
    check("@" not in r.text and PREFIX not in r.text, "funnel: the super admin's answer holds no email and no test name too",
          r.text[:200])


def _funnel_csv(c, sh, sid):
    before = db.sql("SELECT count(*) AS n FROM admin_action_logs WHERE admin_id = %s AND action = 'funnel_exported'",
                    sid)[0]["n"]
    r = c.get(FUNNEL_CSV_URL, headers=sh, params={"month": FUNNEL_MONTH})
    check(r.status_code == 200 and r.headers.get("content-type", "").startswith("text/csv"),
          "funnel: funnel.csv is text/csv for a super admin", f"{r.status_code} {r.headers.get('content-type')}")
    raw = r.content
    check(raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""),
          "funnel: the file starts with the BOM and ends its lines with CRLF", repr(raw[:80]))
    check(r.headers.get("cache-control") == "no-store", "funnel: the download is no-store", str(r.headers.get("cache-control")))
    check('filename="toe-pwar-funnel-2002-03.csv"' in r.headers.get("content-disposition", "")
          and r.headers.get("content-disposition", "").startswith("attachment"),
          "funnel: it is an attachment named toe-pwar-funnel-2002-03.csv", str(r.headers.get("content-disposition")))
    lines = raw.decode("utf-8-sig").split("\r\n")
    check(any(ln.startswith("Verified their email,4,6,") for ln in lines),
          "funnel: the file has a 'Verified their email' line with 4 of 6", str(lines[:12]))
    check(any(ln.startswith("Joined week of,People,Week 1") for ln in lines) and b"@" not in raw
          and PREFIX.encode() not in raw, "funnel: the file has the weekly groups and no person", str(lines[-8:]))
    logs = db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s AND action = 'funnel_exported'", sid)
    check(before == 0 and len(logs) == 1 and logs[0]["details"] == "2002-03",
          "funnel: the download is logged once as funnel_exported with the month", f"{before} {logs}")
    r = c.get(FUNNEL_CSV_URL, headers=sh, params={"month": "2100-01"})
    check(r.status_code == 422 and _refusal_code(r) == "month_in_future", "funnel: funnel.csv for a future month is 422",
          str(r.status_code))


def section_funnel():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins, families = [], [], []
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        people = _funnel_people(c, made)
        for step in (lambda: _funnel_march(c, sh, people), lambda: _funnel_edges(c, sh, made, families),
                     lambda: _funnel_held(c, sh, people),
                     lambda: _funnel_timed(c, sh, made), lambda: _funnel_roles(c, sh, mod_h, adm_h),
                     lambda: _funnel_csv(c, sh, sid)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "funnel: a step runs", repr(e)[:300])
    finally:
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        _cleanup(made, made_admins)


# -------------------------------------------------------------------------------------------------------------- weeks
def _weeks_pure():
    import growth
    starts = growth.week_starts(date(2002, 3, 20), 5)
    check(starts[0] == date(2002, 3, 18) and starts[0].weekday() == 0 and len(starts) == 5
          and all(starts[i] - starts[i + 1] == timedelta(days=7) for i in range(4)),
          "weeks: week_starts gives 5 Mondays, newest first, from the current week", str(starts))
    check(growth.week_starts(date(2002, 3, 18), 1) == [date(2002, 3, 18)]
          and growth.week_starts(date(2002, 3, 24), 1) == [date(2002, 3, 18)],
          "weeks: a Monday and the Sunday after it are in the same week", "")
    ws = date(2002, 3, 4)
    check(growth.week_share_ready(ws, 1, _yangon(2002, 3, 18, 0, 0)) is True
          and growth.week_share_ready(ws, 1, _yangon(2002, 3, 17, 23, 59)) is False
          and growth.week_share_ready(ws, 4, _yangon(2002, 4, 8, 0, 0)) is True
          and growth.week_share_ready(ws, 4, _yangon(2002, 4, 7, 23, 59)) is False,
          "weeks: a share is ready at Yangon midnight of the week's start + 7 + 7k days", "")
    check(growth.share(1, 3) == 0.3333 and growth.share(0, 0) is None and growth.share(2, 2) == 1.0,
          "weeks: share has 4 decimals and is None of nobody", "")


def _weeks_groups(c, made):
    """A (Monday 4 March 2002 12:00) and B (Sunday 10 March 12:00) joined the same week."""
    import growth  # noqa: F401
    from sql import growth as growth_db
    a, b = _person(c, made, "wa"), _person(c, made, "wb")
    at_a, at_b = _yangon(2002, 3, 4), _yangon(2002, 3, 10)
    _backdate_user(a["id"], at_a)
    _backdate_user(b["id"], at_b)
    _entry(c, a, at_a + timedelta(hours=1))
    _entry(c, a, _yangon(2002, 3, 12))                 # A's week 2
    _entry(c, b, _yangon(2002, 3, 11))                 # B's week 1

    async def groups(now):
        return await growth_db.week_groups([date(2002, 3, 4)], now)

    g = _backend_async(lambda: groups(_yangon(2002, 4, 30)))
    row = g[0] if g else {}
    check(row.get("week_start") == "2002-03-04" and row.get("people") == 2 and row.get("shares") == [1.0, 0.5, 0.0, 0.0],
          "weeks: the week of 4 March has 2 people; weeks 1-4 are 1.0, 0.5, 0.0, 0.0", str(g))
    g = _backend_async(lambda: groups(at_b + timedelta(days=10)))
    row = g[0] if g else {}
    check(row.get("people") == 2 and row.get("shares", [0])[0] == 1.0 and row.get("shares", [0, 0])[1:] == [None] * 3,
          "weeks: ten days after B joined, week 1 is final and weeks 2-4 are None", str(g))
    g = _backend_async(lambda: groups(_yangon(2002, 3, 17, 23, 59)))
    check(g and g[0]["shares"] == [None] * 4 and g[0]["people"] == 2,
          "weeks: before the first week ends for the whole group, every share is None", str(g))
    a_held = db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", a["id"])  # noqa: F841
    try:
        g = _backend_async(lambda: groups(_yangon(2002, 4, 30)))
        check(g and g[0]["people"] == 1 and g[0]["shares"] == [1.0, 0.0, 0.0, 0.0],
              "weeks: a held person leaves the group (1 person, week 2 now 0.0)", str(g))
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", a["id"])

    async def empty():
        return await growth_db.week_groups([date(2002, 7, 1)], _yangon(2002, 12, 1))

    g = _backend_async(empty)
    check(g == [{"week_start": "2002-07-01", "people": 0, "shares": [None] * 4}],
          "weeks: a week nobody joined has people 0 and no shares", str(g))


def section_weeks():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        for step in (_weeks_pure, lambda: _weeks_groups(c, made)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "weeks: a step runs", repr(e)[:300])
    finally:
        _cleanup(made, [])


# ----------------------------------------------------------------------------------------------------------- renewals
RENEWALS_URL = "/api/admin/growth/renewals"
ENDING_URL = "/api/admin/growth/ending"
LAPSED_URL = "/api/admin/growth/lapsed"
RENEWALS_CSV_URL = "/api/admin/growth/renewals.csv"
RENEWALS_KEYS = {"month", "grace_days", "renewal", "renewal_previous", "trial_to_paid", "trial_days", "ending_7d",
                 "back_on_free_30d", "paid_over_time", "reminders"}


def _upgrade_request(uid, plan, status, at=None):
    """An upgrade_requests row of the person (`status` pending / done / dismissed). Returns its id."""
    rid = str(uuid.uuid4())
    db.sql("INSERT INTO upgrade_requests (id, user_id, plan, status, created_at) VALUES (%s, %s, %s, %s, %s)",
           rid, uid, plan, status, at or datetime.now(UTC))
    return rid


def _closed(uid, plan, source, starts_at, ends_at, reason="expired", ended_at=None, **kw):
    """A closed period: expired at its own end unless `ended_at` (with `reason`) says otherwise."""
    return _period(uid, plan, source, starts_at, ends_at, ended_at=ended_at or ends_at, end_reason=reason, **kw)


def _renewal_people(c, made):
    """P1-P8 (back-dated to December 2002) with May 2003 ends. Every later or replacing period ends in August 2003."""
    P = {}
    for k in range(1, 9):
        P[k] = _person(c, made, f"rp{k}")
        _backdate_user(P[k]["id"], _yangon(2002, 12, 5))
    y = _yangon
    _closed(P[1]["id"], "plus", "admin", y(2003, 2, 10), y(2003, 5, 10), soon=y(2003, 5, 7))
    _closed(P[1]["id"], "plus", "admin", y(2003, 5, 20), y(2003, 8, 20))            # 10 days late: renewed
    _closed(P[2]["id"], "plus", "admin", y(2003, 2, 12), y(2003, 5, 12))
    _closed(P[2]["id"], "plus", "admin", y(2003, 6, 1), y(2003, 8, 31))             # 20 days late: lapsed
    _closed(P[3]["id"], "plus", "admin", y(2003, 2, 15), y(2003, 5, 15), "replaced", y(2003, 5, 1))
    _closed(P[3]["id"], "pro", "admin", y(2003, 5, 1), y(2003, 8, 15), payment_amount=30000)  # renewed early
    _closed(P[4]["id"], "plus", "admin", y(2003, 2, 25), y(2003, 5, 25), "replaced", y(2003, 4, 10))  # 45 days early
    _closed(P[4]["id"], "pro", "admin", y(2003, 4, 10), y(2003, 8, 10))
    _closed(P[5]["id"], "plus", "admin", y(2003, 2, 20), y(2003, 5, 20), "ended_by_admin", y(2003, 5, 1))
    _closed(P[6]["id"], "plus", "admin", y(2003, 2, 18), y(2003, 5, 18), payment_amount=0)  # a gift
    _closed(P[7]["id"], "plus", "admin", y(2003, 2, 28), y(2003, 5, 28), soon=y(2003, 5, 25), last=y(2003, 5, 27))
    _closed(P[8]["id"], "plus", "trial", y(2003, 4, 20), y(2003, 5, 20))
    # P9, in June so May's numbers stay: Plus to Pro on 8 June keeping the 20 June end (plan_periods.change_plan
    # carries the stamp over), then nothing. One plan, counted once: due 1, lapsed 1. Joined in November 2002, outside
    # May's "3 months before" trial cohort.
    P[9] = _person(c, made, "rp9")
    _backdate_user(P[9]["id"], _yangon(2002, 11, 5))
    _closed(P[9]["id"], "plus", "admin", y(2003, 3, 5), y(2003, 6, 20), "replaced", y(2003, 6, 8), soon=y(2003, 6, 7))
    _closed(P[9]["id"], "pro", "admin", y(2003, 6, 8), y(2003, 6, 20), soon=y(2003, 6, 7))
    return P


def _trial_people(c, made):
    """T1-T5, joined March-May 2003; all their periods end by the end of August 2003."""
    y = _yangon
    T = {}
    for k, at in ((1, y(2003, 3, 10)), (2, y(2003, 4, 5)), (3, y(2003, 5, 2)), (4, y(2003, 5, 20)), (5, y(2003, 3, 25))):
        T[k] = _person(c, made, f"rt{k}")
        _backdate_user(T[k]["id"], at)
    _closed(T[1]["id"], "plus", "trial", y(2003, 3, 10), y(2003, 4, 9))
    _closed(T[1]["id"], "plus", "admin", y(2003, 4, 9), y(2003, 8, 9), payment_amount=20000)   # trial, then paid
    _closed(T[2]["id"], "plus", "trial", y(2003, 4, 5), y(2003, 5, 5))
    _upgrade_request(T[2]["id"], "plus", "dismissed", y(2003, 5, 4))                           # trial, asked, unpaid
    _upgrade_request(T[3]["id"], "pro", "done", y(2003, 5, 2, 13))
    _closed(T[3]["id"], "pro", "request", y(2003, 5, 3), y(2003, 8, 3), payment_amount=30000)  # asked and paid
    _closed(T[5]["id"], "plus", "admin", y(2003, 3, 25), y(2003, 8, 25), payment_amount=0)     # a gift only
    return T


def _renewals_may(c, sh):
    r = c.get(RENEWALS_URL, headers=sh, params={"month": "2003-05"})
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and set(body) == RENEWALS_KEYS, "renewals: GET /renewals?month=2003-05 answers with its keys",
          f"{r.status_code} {r.text[:300]}")
    check(body.get("month") == "2003-05" and body.get("grace_days") == 14, "renewals: the month is named; grace_days 14",
          f"{body.get('month')} {body.get('grace_days')}")
    check(body.get("renewal") == {"due": 4, "renewed": 2, "waiting": 0, "lapsed": 2, "rate": 0.5},
          "renewals: May 2003 has 4 up for renewal (P1, P2, P3, P7; not the 45-days-early plan change, the plan taken "
          "away, the gift or the trial), 2 renewed (10 days late, replaced early), 2 lapsed (20 days late, nothing)",
          str(body.get("renewal")))
    check(body.get("renewal_previous") == {"month": "2003-04", "due": 0, "renewed": 0, "waiting": 0, "lapsed": 0,
                                           "rate": None},
          "renewals: April 2003 is the month before, with nothing up for renewal and no rate", str(body.get("renewal_previous")))
    rem = body.get("reminders", {})
    check(rem.get("month") == "2003-05" and isinstance(rem.get("ends_soon_days"), int)
          and rem.get("rows") == [{"kind": "soon", "sent": 2, "renewed": 1, "lapsed": 1},
                                  {"kind": "last", "sent": 1, "renewed": 0, "lapsed": 1},
                                  {"kind": "none", "sent": 2, "renewed": 1, "lapsed": 1}],
          "renewals: reminders soon {2, 1 renewed, 1 lapsed}, last {1, 0, 1}, none {2, 1, 1}", str(rem))
    ttp = body.get("trial_to_paid", {})
    want = {"from": "2003-03-01", "to": "2003-05-31", "joined": 5, "trial": 2, "asked": 2, "paid": 2,
            "paid_after_asking": 1, "trials_running": 0, "rate": 0.4, "previous_rate": 0.75}
    check(ttp == want, "renewals: trial to paid for March-May 2003: 5 joined, 2 trials, 2 asked, 2 paid (not the gift), "
                       "1 paid after asking, rate 0.4; the 3 months before (P1-P8) 6 of 8 paid", f"{ttp} want {want}")
    check(isinstance(body.get("trial_days"), int) and isinstance(body.get("back_on_free_30d"), int),
          "renewals: trial_days and back_on_free_30d are numbers", f"{body.get('trial_days')} {body.get('back_on_free_30d')}")


def _renewals_same_end(c, sh):
    """June 2003: P9's same-end Plus to Pro switch is one plan up for renewal, lapsed, with one reminder."""
    r = c.get(RENEWALS_URL, headers=sh, params={"month": "2003-06"})
    body = r.json() if r.status_code == 200 else {}
    check(body.get("renewal") == {"due": 1, "renewed": 0, "waiting": 0, "lapsed": 1, "rate": 0.0},
          "renewals: a plan change that keeps the end date is counted once (due 1, lapsed 1, rate 0), not as a renewal",
          f"{r.status_code} {body.get('renewal')}")
    check(body.get("reminders", {}).get("rows") == [{"kind": "soon", "sent": 1, "renewed": 0, "lapsed": 1},
                                                    {"kind": "last", "sent": 0, "renewed": 0, "lapsed": 0},
                                                    {"kind": "none", "sent": 0, "renewed": 0, "lapsed": 0}],
          "renewals: ... and its carried-over reminder stamp is counted once", str(body.get("reminders")))
    check(body.get("renewal_previous", {}).get("due") == 4 and body["renewal_previous"].get("rate") == 0.5,
          "renewals: June's month before is May with its 4 due", str(body.get("renewal_previous")))


def _renewals_must_reach_past(c, sh, made):
    """October 2003, rule (a) of `renews` on its own: a later paid period that starts inside the early window but ends
    BEFORE p's end does not renew p. p is a plain expired period (not replaced), so rule (b) (same_end_change) cannot
    be what keeps it lapsed, and q ends in September so it is not itself up for renewal in October. If rule (a)
    (`q.ends_at IS NULL OR q.ends_at > p.ends_at`) were dropped, q would count as p's renewal: due 1, renewed 1."""
    y = _yangon
    who = _person(c, made, "rp10")
    _backdate_user(who["id"], y(2002, 12, 5))
    _closed(who["id"], "plus", "admin", y(2003, 8, 1), y(2003, 10, 2))               # p: ends 2 October, nothing replaces it
    _closed(who["id"], "pro", "admin", y(2003, 9, 20), y(2003, 9, 30))               # q: starts in the early window, ends before p's end
    body = c.get(RENEWALS_URL, headers=sh, params={"month": "2003-10"}).json()
    check(body.get("renewal") == {"due": 1, "renewed": 0, "waiting": 0, "lapsed": 1, "rate": 0.0},
          "renewals: a paid period that starts in the early window but ends before the old end is not a renewal "
          "(rule a on its own: due 1, lapsed 1)", str(body.get("renewal")))


def _renewals_waiting():
    """In-process with `now` two days after P7's end: P7 is waiting (in the grace), P2's grace has run out."""
    from month_query import month_bounds
    from sql import growth as growth_db
    start, end = month_bounds(date(2003, 5, 1))

    async def go():
        return (await growth_db.renewal_counts(start, end, _yangon(2003, 5, 30)),
                await growth_db.reminder_counts(start, end, _yangon(2003, 5, 30)))
    counts, rows = _backend_async(go)
    check(counts == {"due": 4, "renewed": 2, "waiting": 1, "lapsed": 1, "rate": 0.6667},
          "renewals: two days after P7's end, P7 is waiting and left out of the rate (2 of 3)", str(counts))
    check({r["kind"]: (r["sent"], r["renewed"], r["lapsed"]) for r in rows} == {"soon": (2, 1, 0), "last": (1, 0, 0),
                                                                              "none": (2, 1, 1)},
          "renewals: ... and the reminder rows leave the waiting P7 out of renewed and lapsed", str(rows))


def _renewals_held(c, sh, P, T):
    db.sql("UPDATE users SET deleted_at = now() WHERE id = ANY(%s)", [T[4]["id"], P[2]["id"]])
    try:
        body = c.get(RENEWALS_URL, headers=sh, params={"month": "2003-05"}).json()
        check(body.get("trial_to_paid", {}).get("joined") == 4 and body["trial_to_paid"].get("rate") == 0.5,
              "renewals: holding T4 leaves 4 joined (rate 0.5)", str(body.get("trial_to_paid")))
        check(body.get("renewal") == {"due": 3, "renewed": 2, "waiting": 0, "lapsed": 1, "rate": 0.6667},
              "renewals: holding P2 drops their plan from the renewals", str(body.get("renewal")))
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = ANY(%s)", [T[4]["id"], P[2]["id"]])


def _renewals_roles(c, sh, mod_h, adm_h):
    for name, h in (("moderator", mod_h), ("admin", adm_h), ("super admin", sh)):
        r = c.get(RENEWALS_URL, headers=h, params={"month": "2003-05"})
        body = r.json() if r.status_code == 200 else {}
        e7 = body.get("ending_7d", {})
        check(r.status_code == 200 and body.get("renewal", {}).get("due") == 4, f"renewals: a {name} reads /renewals",
              f"{r.status_code} {r.text[:200]}")
        if name == "super admin":
            check(isinstance(e7.get("count"), int) and isinstance(e7.get("monthly_mmk"), int),
                  "renewals: the super admin's ending_7d has a count and a kyat figure", str(e7))
        else:
            check(isinstance(e7.get("count"), int) and "monthly_mmk" in e7 and e7["monthly_mmk"] is None,
                  f"renewals: the {name}'s ending_7d has a count and monthly_mmk null", str(e7))
    r = c.get(RENEWALS_URL, headers=sh, params={"month": "2100-01"})
    check(r.status_code == 422 and _refusal_code(r) == "month_in_future", "renewals: month=2100-01 is 422 month_in_future",
          f"{r.status_code} {r.text[:200]}")
    r = c.get(RENEWALS_URL, headers=sh, params={"month": "2003-13"})
    check(r.status_code == 422 and _refusal_code(r) is None, "renewals: month=2003-13 is 422", str(r.status_code))
    r = c.get(RENEWALS_URL, headers=sh)
    check(r.status_code == 200 and r.json().get("month") == _yangon_last_month(),
          "renewals: no month is the last full Yangon month", r.text[:120])
    for url in (RENEWALS_URL, ENDING_URL, LAPSED_URL, RENEWALS_CSV_URL):
        r = c.get(url)
        check(r.status_code == 401, f"renewals: {url} unauthenticated is 401", str(r.status_code))


def section_renewals():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins = [], []
    try:
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        P = _renewal_people(c, made)
        T = _trial_people(c, made)
        for step in (lambda: _renewals_may(c, sh), lambda: _renewals_same_end(c, sh),
                     lambda: _renewals_must_reach_past(c, sh, made), _renewals_waiting,
                     lambda: _renewals_held(c, sh, P, T),
                     lambda: _renewals_roles(c, sh, mod_h, adm_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "renewals: a step runs", repr(e)[:300])
    finally:
        _cleanup(made, made_admins)


# -------------------------------------------------------------------------------------------------------------- lists
def _items_by_user(body):
    return {i["user_id"]: i for i in body.get("items", [])}


def _yangon_days_left(ends_at):
    return (ends_at.astimezone(YANGON).date() - datetime.now(UTC).astimezone(YANGON).date()).days


def _list_people(c, made):
    """L1-L4 on open periods ending soon (none is inside a reminder window the job could change a status in: L1's status
    comes from its pending request, L3's last-day stamp outranks any 'soon' stamp the job adds, L2 ends 20 days out,
    beyond the longest ends-soon setting of 14 days, and L4 is a gift, never listed). Z1-Z3 lapsed or not."""
    now = datetime.now(UTC)
    people = {}
    for label in ("L1", "L2", "L3", "L4", "Z1", "Z2", "Z3"):
        people[label] = _person(c, made, "r" + label.lower())
    L1, L2, L3, L4 = (people[k] for k in ("L1", "L2", "L3", "L4"))
    L1["ends"], L2["ends"], L3["ends"], L4["ends"] = (now + timedelta(days=3), now + timedelta(days=20),
                                                      now + timedelta(days=5), now + timedelta(days=2))
    _period(L1["id"], "plus", "admin", now - timedelta(days=27), L1["ends"], soon=now - timedelta(hours=1))
    _upgrade_request(L1["id"], "pro", "pending")
    _period(L2["id"], "pro", "admin", now - timedelta(days=10), L2["ends"])
    _period(L3["id"], "plus", "request", now - timedelta(days=25), L3["ends"], last=now - timedelta(hours=1))
    db.sql("UPDATE users SET name = %s WHERE id = %s", "=grw L3", L3["id"])   # a formula-looking name for the CSV
    _period(L4["id"], "plus", "admin", now - timedelta(days=28), L4["ends"], payment_amount=0)
    Z1, Z2, Z3 = (people[k] for k in ("Z1", "Z2", "Z3"))
    Z1["ended"] = now - timedelta(days=5)
    _closed(Z1["id"], "plus", "admin", now - timedelta(days=95), Z1["ended"])
    _payment(Z1["id"], "plus", 3, 15000, now - timedelta(days=95))
    _payment(Z1["id"], "plus", 6, 30000, now - timedelta(days=200))
    _payment(Z1["id"], "plus", 12, 0, now - timedelta(days=400))          # a gift: not paid months
    _closed(Z2["id"], "plus", "admin", now - timedelta(days=130), now - timedelta(days=40))
    _closed(Z3["id"], "plus", "admin", now - timedelta(days=95), now - timedelta(days=5))
    _period(Z3["id"], "plus", "admin", now - timedelta(days=1), now + timedelta(days=60))  # back on a plan now
    # The Yangon-day edges: L5 ends a minute before the midnight after the 7th day from today (days_left 7: in 7 days),
    # L6 at that midnight (days_left 8: not); Z4 ended at the midnight starting the day 30 days ago (in 30 days), Z5 a
    # minute before it (not). Their statuses are not asserted (the reminder job may stamp L5 and L6).
    today = now.astimezone(YANGON).date()
    edge = datetime.combine(today + timedelta(days=8), datetime.min.time(), tzinfo=YANGON)
    since = datetime.combine(today - timedelta(days=30), datetime.min.time(), tzinfo=YANGON)
    for label in ("L5", "L6", "Z4", "Z5"):
        people[label] = _person(c, made, "r" + label.lower())
    people["L5"]["ends"], people["L6"]["ends"] = edge - timedelta(minutes=1), edge
    _period(people["L5"]["id"], "plus", "admin", now - timedelta(days=20), people["L5"]["ends"])
    _period(people["L6"]["id"], "plus", "admin", now - timedelta(days=20), people["L6"]["ends"])
    _closed(people["Z4"]["id"], "plus", "admin", since - timedelta(days=90), since)
    _closed(people["Z5"]["id"], "plus", "admin", since - timedelta(days=90), since - timedelta(minutes=1))
    return people


def _lists_ending(c, sh, adm_h, mod_h, people):
    L1, L2, L3, L4 = (people[k] for k in ("L1", "L2", "L3", "L4"))
    prices = {r["plan"]: r["price_monthly_mmk"] for r in db.sql("SELECT plan, price_monthly_mmk FROM plan_settings")}
    want_left = {k: {_yangon_days_left(people[k]["ends"])} for k in ("L1", "L3")}
    r = c.get(ENDING_URL, headers=sh, params={"days": 7, "limit": 200})
    body = r.json() if r.status_code == 200 else {}
    for k in ("L1", "L3"):
        want_left[k].add(_yangon_days_left(people[k]["ends"]))
    items = _items_by_user(body)
    check(r.status_code == 200 and set(body) == {"items", "total", "monthly_mmk"} and isinstance(body.get("total"), int),
          "lists: GET /ending?days=7 as super answers items, total, monthly_mmk", f"{r.status_code} {r.text[:200]}")
    i1, i3 = items.get(L1["id"], {}), items.get(L3["id"], {})
    check(set(i1) == {"user_id", "name", "email", "plan", "ends_at", "days_left", "status", "monthly_mmk",
                      "renew_as_before"},  # renew_as_before: Round E (e2e/test_admin_workflow.py section renew)
          "lists: an ending item has its keys", str(i1))
    check(i1.get("status") == "asked_upgrade" and i1.get("days_left") in want_left["L1"] and i1.get("plan") == "plus"
          and i1.get("email") == L1["email"],
          "lists: L1 (Plus, 3 days, asked for Pro) is asked_upgrade with 3 days left and the full email",
          f"{i1} want {want_left['L1']}")
    check(i3.get("status") == "reminded_last" and i3.get("days_left") in want_left["L3"],
          "lists: L3 (last-day stamp) is reminded_last", str(i3))
    check(L2["id"] not in items and L4["id"] not in items, "lists: L2 (20 days) and L4 (a gift) are not in 7 days", "")
    i5 = items.get(people["L5"]["id"], {})
    check(i5.get("days_left") == 7 and people["L6"]["id"] not in items,
          "lists: the 7-day list cuts at the Yangon midnight after the 7th day (L5 at 23:59, 7 days left, is in; L6 at "
          "00:00, 8 days left, is not)", f"{i5} {people['L6']['id'] in items}")
    r14 = c.get(ENDING_URL, headers=sh, params={"days": 14, "limit": 200})
    i6 = _items_by_user(r14.json() if r14.status_code == 200 else {}).get(people["L6"]["id"], {})
    check(i6.get("days_left") == 8, "lists: L6 is in the 14-day list with 8 days left", str(i6))
    left = [i["days_left"] for i in body.get("items", [])]
    check(all(0 <= d <= 7 for d in left), "lists: every item of the 7-day list has 0-7 days left", str(left))
    check(i1.get("monthly_mmk") == prices.get("plus") == LIST_PRICES["plus"] and isinstance(body.get("monthly_mmk"), int)
          and body["monthly_mmk"] >= 2 * LIST_PRICES["plus"],
          "lists: the super admin gets each plan's monthly price and a total in kyat (at least L1's and L3's)",
          f"{i1.get('monthly_mmk')} {prices} {body.get('monthly_mmk')}")
    ends = [i["ends_at"] for i in body.get("items", [])]
    check(ends == sorted(ends) and body.get("total", 0) >= 2, "lists: soonest first", str(ends[:5]))
    r = c.get(ENDING_URL, headers=sh, params={"days": 7, "limit": 1})
    check(r.status_code == 200 and len(r.json().get("items", [])) == 1 and r.json().get("total") == body.get("total"),
          "lists: limit 1 gives one item and the same total", r.text[:200])
    r = c.get(ENDING_URL, headers=sh, params={"days": 30, "limit": 200})
    items30 = _items_by_user(r.json() if r.status_code == 200 else {})
    check(items30.get(L2["id"], {}).get("status") == "none" and items30.get(L2["id"], {}).get("plan") == "pro"
          and L1["id"] in items30 and L4["id"] not in items30,
          "lists: days=30 adds L2 (Pro, no reminder yet) and still not the gift", str(items30.get(L2["id"])))
    check(items30.get(L2["id"], {}).get("monthly_mmk") == prices.get("pro") == LIST_PRICES["pro"],
          "lists: L2's monthly price is Pro's",
          f"{items30.get(L2['id'])} {prices}")
    r = c.get(ENDING_URL, headers=mod_h, params={"days": 7, "limit": 200})
    mbody = r.json() if r.status_code == 200 else {}
    m1 = _items_by_user(mbody).get(L1["id"], {})
    check(r.status_code == 200 and "•" in (m1.get("email") or "") and m1.get("email") != L1["email"]
          and L1["email"] not in r.text,
          "lists: a moderator gets L1's email masked", str(m1))
    check(m1.get("monthly_mmk", 0) is None and mbody.get("monthly_mmk", 0) is None,
          "lists: a moderator gets no kyat (item and total null)", f"{m1} {mbody.get('monthly_mmk')}")
    r = c.get(ENDING_URL, headers=adm_h, params={"days": 7, "limit": 200})
    abody = r.json() if r.status_code == 200 else {}
    a1 = _items_by_user(abody).get(L1["id"], {})
    check(a1.get("email") == L1["email"] and "monthly_mmk" in a1 and a1["monthly_mmk"] is None
          and abody.get("monthly_mmk", 0) is None,
          "lists: an admin gets the full email and no kyat", f"{a1} {abody.get('monthly_mmk')}")
    for bad in ({"days": 10}, {"days": 0}, {"days": "x"}, {"days": 7, "limit": 0}, {"days": 7, "limit": 201},
                {"days": 7, "skip": -1}):
        r = c.get(ENDING_URL, headers=sh, params=bad)
        check(r.status_code == 422, f"lists: /ending with {bad} is 422", str(r.status_code))
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", L1["id"])
    try:
        r = c.get(ENDING_URL, headers=sh, params={"days": 7, "limit": 200})
        check(L1["id"] not in _items_by_user(r.json()), "lists: a held L1 is not in the ending list", "")
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", L1["id"])


def _lists_lapsed(c, sh, adm_h, mod_h, people):
    Z1, Z2, Z3 = (people[k] for k in ("Z1", "Z2", "Z3"))
    r = c.get(LAPSED_URL, headers=sh, params={"days": 30, "limit": 200})
    body = r.json() if r.status_code == 200 else {}
    items = _items_by_user(body)
    z1 = items.get(Z1["id"], {})
    check(r.status_code == 200 and set(body) == {"items", "total"} and isinstance(body.get("total"), int),
          "lists: GET /lapsed?days=30 answers items and total", f"{r.status_code} {r.text[:200]}")
    check(set(z1) == {"user_id", "name", "email", "was_on", "ended_at", "paid_months"}, "lists: a lapsed item has its keys",
          str(z1))
    ended = datetime.fromisoformat(z1["ended_at"]) if z1.get("ended_at") else None
    check(z1.get("was_on") == "plus" and z1.get("paid_months") == 9 and z1.get("email") == Z1["email"]
          and ended is not None and abs((ended - Z1["ended"]).total_seconds()) < 1,
          "lists: Z1 (expired 5 days ago) is back on Free, was on Plus, paid 9 months (not the 0 Ks gift's 12)", str(z1))
    check(Z2["id"] not in items and Z3["id"] not in items,
          "lists: Z2 (ended 40 days ago) and Z3 (on a plan again) are not in the last 30 days", "")
    check(people["Z4"]["id"] in items and people["Z5"]["id"] not in items,
          "lists: the 30-day list starts at the Yangon midnight 30 days ago (Z4 ended at it: in; Z5 a minute before: "
          "not)", f"{people['Z4']['id'] in items} {people['Z5']['id'] in items}")
    ends = [i["ended_at"] for i in body.get("items", [])]
    check(ends == sorted(ends, reverse=True), "lists: newest end first", str(ends[:5]))
    r = c.get(LAPSED_URL, headers=sh, params={"days": 45, "limit": 200})
    check(Z2["id"] in _items_by_user(r.json() if r.status_code == 200 else {}),
          "lists: days=45 reaches Z2", r.text[:200])
    r = c.get(LAPSED_URL, headers=mod_h, params={"days": 30, "limit": 200})
    m1 = _items_by_user(r.json() if r.status_code == 200 else {}).get(Z1["id"], {})
    check(r.status_code == 200 and "•" in (m1.get("email") or "") and Z1["email"] not in r.text,
          "lists: a moderator gets Z1's email masked", str(m1))
    r = c.get(LAPSED_URL, headers=adm_h, params={"days": 30, "limit": 200})
    a1 = _items_by_user(r.json() if r.status_code == 200 else {}).get(Z1["id"], {})
    check(r.status_code == 200 and a1.get("email") == Z1["email"] and a1.get("paid_months") == 9
          and not any("mmk" in k for k in a1) and "mmk" not in r.text,
          "lists: an admin reads /lapsed with Z1's full email and no kyat", str(a1))
    for bad in ({"days": 0}, {"days": 91}, {"days": 30, "limit": 201}):
        r = c.get(LAPSED_URL, headers=sh, params=bad)
        check(r.status_code == 422, f"lists: /lapsed with {bad} is 422", str(r.status_code))
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", Z1["id"])
    try:
        r = c.get(LAPSED_URL, headers=sh, params={"days": 30, "limit": 200})
        check(Z1["id"] not in _items_by_user(r.json()), "lists: a held Z1 is not in the lapsed list", "")
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", Z1["id"])
    t1 = c.get(LAPSED_URL, headers=sh, params={"days": 30}).json().get("total")
    back = c.get(RENEWALS_URL, headers=sh).json().get("back_on_free_30d")
    t2 = c.get(LAPSED_URL, headers=sh, params={"days": 30}).json().get("total")
    check(back in (t1, t2) and back >= 1, "lists: back_on_free_30d is the lapsed list's total for 30 days",
          f"{t1} {back} {t2}")


def _lists_trial_running(c, sh, made):
    """A person who joined now on a trial running 20 more days: in this month's trial to paid as joined, trial and
    trials_running (held / not held, so only this person is compared)."""
    now = datetime.now(UTC)
    p = _person(c, made, "rtr")
    _period(p["id"], "plus", "trial", now - timedelta(minutes=5), now + timedelta(days=20))
    month = f"{now.astimezone(YANGON).year:04d}-{now.astimezone(YANGON).month:02d}"
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", p["id"])
    try:
        without = c.get(RENEWALS_URL, headers=sh, params={"month": month}).json().get("trial_to_paid", {})
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", p["id"])
    r = c.get(RENEWALS_URL, headers=sh, params={"month": month})
    with_ = r.json().get("trial_to_paid", {}) if r.status_code == 200 else {}
    diff = {k: with_.get(k, 0) - without.get(k, 0) for k in ("joined", "trial", "asked", "paid", "trials_running")}
    check(diff == {"joined": 1, "trial": 1, "asked": 0, "paid": 0, "trials_running": 1},
          "lists: a running trial counts in joined, trial and trials_running, not in paid", f"{diff} {with_}")


def _lists_csv(c, sh, sid, adm_h, mod_h, people):
    L1, Z1 = people["L1"], people["Z1"]
    today = datetime.now(UTC).astimezone(YANGON).date().isoformat()
    r = c.get(RENEWALS_CSV_URL, headers=sh, params={"list": "ending", "days": 30})
    raw = r.content
    check(r.status_code == 200 and r.headers.get("content-type", "").startswith("text/csv"),
          "lists: renewals.csv?list=ending&days=30 is text/csv for a super admin", f"{r.status_code} {r.text[:200]}")
    check(raw.startswith(b"\xef\xbb\xbf") and r.headers.get("cache-control") == "no-store"
          and b"\n" not in raw.replace(b"\r\n", b""),
          "lists: the file has a BOM, CRLF lines and is no-store", f"{raw[:40]!r} {r.headers.get('cache-control')}")
    cd = r.headers.get("content-disposition", "")
    check(cd.startswith("attachment") and f'filename="toe-pwar-renewals-ending-30-days-{today}.csv"' in cd,
          "lists: the file is named toe-pwar-renewals-ending-30-days-<today>.csv", cd)
    lines = raw.decode("utf-8-sig").split("\r\n")
    check(lines[0] == "Name,Email,Plan,Ends,Days left,Status", "lists: the ending file's header", lines[0])
    l1 = [ln for ln in lines if L1["email"] in ln]
    check(len(l1) == 1 and ",Plus," in l1[0] and r.headers.get("x-truncated") is None,
          "lists: L1's line has the full email and the plan", str(l1))
    l3 = [ln for ln in lines if people["L3"]["email"] in ln]
    check(len(l3) == 1 and l3[0].startswith("'=grw L3,"), "lists: a name that looks like a formula is guarded", str(l3))
    r = c.get(RENEWALS_CSV_URL, headers=sh, params={"list": "lapsed", "days": 30})
    lines = r.content.decode("utf-8-sig").split("\r\n") if r.status_code == 200 else []
    z1 = [ln for ln in lines if Z1["email"] in ln]
    check(r.status_code == 200 and lines and lines[0] == "Name,Email,Was on,Ended,Paid months"
          and len(z1) == 1 and z1[0].endswith(",9") and ",Plus," in z1[0],
          "lists: the lapsed file has its header and Z1's line with 9 paid months", f"{lines[:1]} {z1}")
    check(f'filename="toe-pwar-renewals-lapsed-30-days-{today}.csv"' in r.headers.get("content-disposition", ""),
          "lists: the lapsed file is named toe-pwar-renewals-lapsed-30-days-<today>.csv",
          str(r.headers.get("content-disposition")))
    for bad in ({"list": "ending", "days": 10}, {"list": "other", "days": 7}, {"list": "lapsed", "days": 91}):
        r = c.get(RENEWALS_CSV_URL, headers=sh, params=bad)
        check(r.status_code == 422, f"lists: renewals.csv with {bad} is 422", str(r.status_code))
    for name, h in (("moderator", mod_h), ("admin", adm_h)):
        r = c.get(RENEWALS_CSV_URL, headers=h, params={"list": "ending", "days": 7})
        check(r.status_code == 403, f"lists: a {name} gets 403 on renewals.csv", str(r.status_code))
    logs = [x["details"] for x in db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s "
                                         "AND action = 'renewals_exported' ORDER BY timestamp", sid)]
    check(len(logs) == 2 and logs[0].startswith("ending, 30 days, ") and logs[0].endswith(" rows")
          and logs[1].startswith("lapsed, 30 days, "),
          "lists: each download is logged once as renewals_exported ('ending, 30 days, N rows')", str(logs))


LIST_PRICES = {"plus": 5000, "pro": 9000}  # monthly prices set for the lists section, the stored ones put back after


def section_lists():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins = [], []
    saved = db.sql("SELECT plan, price_monthly_mmk, price_yearly_mmk FROM plan_settings WHERE plan IN ('plus', 'pro')")
    try:
        for plan, price in LIST_PRICES.items():
            db.sql("UPDATE plan_settings SET price_monthly_mmk = %s WHERE plan = %s", price, plan)
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        people = _list_people(c, made)
        for step in (lambda: _lists_ending(c, sh, adm_h, mod_h, people),
                     lambda: _lists_lapsed(c, sh, adm_h, mod_h, people),
                     lambda: _lists_trial_running(c, sh, made), lambda: _lists_csv(c, sh, sid, adm_h, mod_h, people)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "lists: a step runs", repr(e)[:300])
    finally:
        for row in saved:
            db.sql("UPDATE plan_settings SET price_monthly_mmk = %s, price_yearly_mmk = %s WHERE plan = %s",
                   row["price_monthly_mmk"], row["price_yearly_mmk"], row["plan"])
        _cleanup(made, made_admins)


# ----------------------------------------------------------------------------------------------------------- paidtime
def _paidtime_counts(c, made):
    from sql import growth as growth_db
    instants = [_yangon(2003, 2, 1, 0, 0), _yangon(2003, 3, 1, 0, 0)]

    def counts():
        return _backend_async(lambda: growth_db.paid_counts_at(instants))
    before = counts()
    y = _yangon
    people = [_person(c, made, f"pt{k}") for k in range(4)]
    for p in people:
        _backdate_user(p["id"], y(2002, 12, 5))
    A, B, G, T = people
    _closed(A["id"], "plus", "admin", y(2003, 1, 10), y(2003, 2, 20))           # Plus on 1 Feb, not on 1 Mar
    _period(B["id"], "pro", "admin", y(2003, 1, 15), None)                      # lifetime Pro
    _closed(G["id"], "plus", "admin", y(2003, 1, 12), y(2003, 4, 12), payment_amount=0)  # a gift: not counted
    _closed(T["id"], "plus", "trial", y(2003, 1, 20), y(2003, 2, 19))           # a trial: not counted
    after = counts()

    def diff(a, b):
        return [{k: x[k] - y_[k] for k in ("plus", "pro")} for x, y_ in zip(a, b)]
    check(diff(after, before) == [{"plus": 1, "pro": 1}, {"plus": 0, "pro": 1}],
          "paidtime: on 1 Feb 2003 one Plus and one Pro more; on 1 Mar only the Pro (gift and trial not counted)",
          f"{before} -> {after}")
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", A["id"])
    try:
        held = counts()
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", A["id"])
    check(diff(held, before) == [{"plus": 0, "pro": 1}, {"plus": 0, "pro": 1}],
          "paidtime: a held person drops out", f"{before} -> {held}")
    # Make the plan history look begun 150 days ago (unless something older is there), so the route has months on both
    # sides of history_start.
    db.sql("UPDATE plan_periods SET created_at = now() - interval '150 days' WHERE user_id = %s", B["id"])


def _paidtime_route(c, sh):
    r = c.get(RENEWALS_URL, headers=sh)
    pot = (r.json() if r.status_code == 200 else {}).get("paid_over_time", {})
    months = pot.get("months", [])
    now_local = datetime.now(UTC).astimezone(YANGON)
    cur = f"{now_local.year:04d}-{now_local.month:02d}"
    check(r.status_code == 200 and len(months) == 12 and months[-1].get("month") == cur
          and [m.get("so_far") for m in months] == [False] * 11 + [True],
          "paidtime: 12 months ending with the current one, so_far only on the last", str(months[-2:]))
    labels = [m.get("month") for m in months]
    check(labels == sorted(labels) and len(set(labels)) == 12 and all(set(m) == {"month", "plus", "pro", "so_far"}
                                                                      for m in months),
          "paidtime: oldest first, one of each month, each {month, plus, pro, so_far}", str(labels))
    hs = pot.get("history_start")
    first = db.sql("SELECT min(created_at) AS t FROM plan_periods")[0]["t"]
    want_hs = first.astimezone(YANGON).date().isoformat() if first else None
    check(hs == want_hs, "paidtime: history_start is the Yangon day of the earliest plan_periods.created_at",
          f"{hs} want {want_hs}")
    bad = []
    for m in months:
        y_, mo = int(m["month"][:4]), int(m["month"][5:])
        end = (date(y_ + 1, 1, 1) if mo == 12 else date(y_, mo + 1, 1)) if not m["so_far"] else now_local.date()
        known = m["plus"] is not None and m["pro"] is not None
        unknown = m["plus"] is None and m["pro"] is None
        if hs is None and not unknown:
            bad.append(m)
        elif hs is not None and end < date.fromisoformat(hs) and not unknown:
            bad.append(m)
        elif hs is not None and end > date.fromisoformat(hs) and not known:
            bad.append(m)
    check(not bad, "paidtime: a month that ends before history_start has plus and pro null, a later one numbers", str(bad))
    past = [m for m in months if not m["so_far"]]
    ours = (datetime.now(UTC) - timedelta(days=150)).astimezone(YANGON).date().isoformat()
    check(hs is not None and hs <= ours and (hs != ours or (any(m["plus"] is None for m in past)
                                                            and any(m["plus"] is not None for m in past))),
          "paidtime: with the history begun 150 days ago (the test's back-dated row), older months are null and later "
          "ones counted", f"{hs} {ours} {months}")


def section_paidtime():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins = [], []
    try:
        sh, sid = _admin(c, "super_admin")
        made_admins.append(sid)
        for step in (lambda: _paidtime_counts(c, made), lambda: _paidtime_route(c, sh)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "paidtime: a step runs", repr(e)[:300])
    finally:
        _cleanup(made, made_admins)


# ------------------------------------------------------------------------------------------------------------ perplan
PER_PLAN_URL = "/api/admin/money/per-plan"
MONEY_YEAR = ("2004-01-01", "2005-01-01")  # money figures live in 2004
PLAN_ROWS = ["free", "trial", "plus", "pro"]
ROW_KEYS = {"plan", "people", "money_in_mmk", "ai_cost_usd", "ai_cost_mmk", "bills_mmk", "profit_mmk",
            "ai_cost_per_person_usd", "profit_per_person_mmk"}
TOTAL_KEYS = {"people", "money_in_mmk", "ai_cost_usd", "ai_cost_mmk", "bills_mmk", "profit_mmk"}


def _clear_money_rates():
    """Delete every rate (and rate change) of 2004: the year is this section's."""
    db.sql("DELETE FROM exchange_rates WHERE from_month >= %s AND from_month < %s", *MONEY_YEAR)
    db.sql("DELETE FROM exchange_rate_changes WHERE from_month >= %s AND from_month < %s", *MONEY_YEAR)


def _rate_sql(month, mmk_per_usd):
    """A rate row written by SQL with a test id. Returns its id."""
    rid = PREFIX + uuid.uuid4().hex[:12]
    db.sql("INSERT INTO exchange_rates (id, mmk_per_usd, from_month, set_by) VALUES (%s, %s, %s, %s)",
           rid, mmk_per_usd, month, PREFIX + "rates@example.com")
    return rid


def _money_rates():
    """2004's rates, written by SQL after clearing the year: 4000 from 2004-01 and 5000 from 2004-03."""
    _clear_money_rates()
    _rate_sql("2004-01-01", 4000)
    _rate_sql("2004-03-01", 5000)


def _people_at(at):
    from sql import money as money_db
    return _backend_async(lambda: money_db.people_by_plan_at(at))


def _ai_by_plan(month):
    from month_query import month_bounds
    from sql import money as money_db
    start, end = month_bounds(month)
    return _backend_async(lambda: money_db.ai_cost_by_plan(start, end))


def _rows(body):
    return {r.get("plan"): r for r in body.get("rows", [])}


def _perplan_seed(c, made, families):
    """February 2004's people, back-dated to December 2003, with periods covering all of February and March 2004, their
    payments and AI calls, and a family book owned by the Pro person. Returns {label: person}."""
    y = _yangon
    P = {}
    for label in ("plus", "gift", "pro", "trial", "free1", "free2"):
        p = _person(c, made, "pp" + label, verified=False)
        _backdate_user(p["id"], y(2003, 12, 10))
        P[label] = p
    feb, apr = y(2004, 2, 1, 0, 0), y(2004, 4, 1, 0, 0)
    _closed(P["plus"]["id"], "plus", "admin", feb, apr, payment_amount=15000)
    _closed(P["gift"]["id"], "plus", "admin", feb, apr, payment_amount=0)        # a gift: on Plus all the same
    _closed(P["pro"]["id"], "pro", "admin", feb, apr, payment_amount=27000)
    _closed(P["trial"]["id"], "plus", "trial", feb, apr)
    fam, book = str(uuid.uuid4()), str(uuid.uuid4())
    db.sql("INSERT INTO families (id, name) VALUES (%s, %s)", fam, PREFIX + "family")
    families.append(fam)
    db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", book, fam)
    db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role, status) "
           "VALUES (%s, %s, %s, 'pp owner', 'account', 'owner', 'active')", str(uuid.uuid4()), fam, P["pro"]["id"])
    _ai(P["plus"]["id"], y(2004, 2, 10), "0.50")
    _ai(P["gift"]["id"], y(2004, 2, 11), "0.10")
    _ai(P["pro"]["id"], y(2004, 2, 12), "1.00")
    _ai(P["trial"]["id"], y(2004, 2, 13), "0.20")
    _ai(P["free1"]["id"], y(2004, 2, 14), "0.05")
    _ai(None, y(2004, 2, 15), "0.30", book_id=book)                             # the family book: under pro
    _ai(None, y(2004, 2, 16), "0.40")                                           # no person, no family: unlinked
    _ai(P["pro"]["id"], y(2004, 1, 31, 23, 0), "2.00")                          # January, not February
    _ai(P["pro"]["id"], y(2004, 3, 5), "0.10")                                  # March: at the March rate
    return P


def _perplan_readers(before, P):
    feb = date(2004, 2, 1)
    got = _ai_by_plan(feb)
    want = {"plus": Decimal("0.60"), "pro": Decimal("1.30"), "trial": Decimal("0.20"), "free": Decimal("0.05"),
            "unlinked": Decimal("0.40")}
    check({k: Decimal(got.get(k, 0)) for k in want} == want and set(got) <= set(want),
          "perplan: ai_cost_by_plan(2004-02) is plus 0.60 (a gift's call too), pro 1.30 (with its family book), trial "
          "0.20, free 0.05, unlinked 0.40; the 31 January 23:00 Yangon call is not in it", str(got))
    after = _people_at(_yangon(2004, 3, 1, 0, 0))
    diff = {k: after.get(k, 0) - before.get(k, 0) for k in PLAN_ROWS}
    check(diff == {"free": 2, "trial": 1, "plus": 2, "pro": 1},
          "perplan: people_by_plan_at(1 March 2004) has the test people as plus 2 (a gift too), pro 1, trial 1, free 2",
          f"{before} -> {after}")
    db.sql("UPDATE users SET deleted_at = now() WHERE id = %s", P["free1"]["id"])
    try:
        held = _people_at(_yangon(2004, 3, 1, 0, 0))
        held_ai = _ai_by_plan(feb)
    finally:
        db.sql("UPDATE users SET deleted_at = NULL WHERE id = %s", P["free1"]["id"])
    diff = {k: held.get(k, 0) - before.get(k, 0) for k in PLAN_ROWS}
    check(diff == {"free": 1, "trial": 1, "plus": 2, "pro": 1} and held_ai == got,
          "perplan: a held person drops out of the people but their AI cost stays", f"{diff} {held_ai}")


def _expected_period(month):
    """money_periods.to_period for one month from the same sql/money readers the Money summary uses."""
    import money_periods as mp
    from sql import money as money_db

    async def go():
        return (await money_db.payment_totals_by_month(), await money_db.ai_cost_by_month(),
                await money_db.list_bills(), await money_db.list_rates())
    pay, ai, bills, rates = _backend_async(go)
    current = mp.month_start_of(datetime.now(UTC))
    return mp.to_period([mp.month_figures(month, current, pay, ai, bills, rates)])


def _perplan_route(c, sh, sid):
    r = c.get(PER_PLAN_URL, headers=sh, params={"month": "2004-02"})
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and set(body) == {"month", "so_far", "at", "rate", "rows", "unlinked", "totals"},
          "perplan: GET /money/per-plan?month=2004-02 as super answers with its keys", f"{r.status_code} {r.text[:300]}")
    if r.status_code != 200:
        return
    at = body.get("at")
    check(body.get("month") == "2004-02" and body.get("so_far") is False and at is not None
          and datetime.fromisoformat(at) == _yangon(2004, 3, 1, 0, 0),
          "perplan: a past month is not so far and is counted at the next month's Yangon start", f"{body.get('month')} {at}")
    check(body.get("rate") == {"mmk_per_usd": 4000.0, "from_month": "2004-01"},
          "perplan: February 2004 uses the 2004-01 rate (4000)", str(body.get("rate")))
    rows = _rows(body)
    check([x.get("plan") for x in body.get("rows", [])] == PLAN_ROWS and all(set(x) == ROW_KEYS for x in rows.values())
          and set(body.get("totals", {})) == TOTAL_KEYS and set(body.get("unlinked", {})) == {"ai_cost_usd", "ai_cost_mmk"},
          "perplan: rows free, trial, plus, pro with their keys; totals and unlinked with theirs", str(body)[:400])
    pro, plus = rows.get("pro", {}), rows.get("plus", {})
    check(pro.get("money_in_mmk") == 27000 and pro.get("ai_cost_usd") == 1.3 and pro.get("ai_cost_mmk") == 5200,
          "perplan: the pro row has money in 27000, AI cost $1.30 and 5200 Ks", str(pro))
    check(plus.get("money_in_mmk") == 15000 and plus.get("ai_cost_usd") == 0.6 and plus.get("ai_cost_mmk") == 2400
          and rows.get("free", {}).get("money_in_mmk") == 0 and rows.get("trial", {}).get("money_in_mmk") == 0,
          "perplan: plus has 15000 Ks in (a gift's 0 Ks too) and $0.60; free and trial bring nothing", str(plus))
    check(body.get("unlinked") == {"ai_cost_usd": 0.4, "ai_cost_mmk": 1600},
          "perplan: unlinked AI is $0.40 and 1600 Ks", str(body.get("unlinked")))
    want = _expected_period(date(2004, 2, 1))
    tot = body.get("totals", {})
    check((tot.get("money_in_mmk"), tot.get("ai_cost_usd"), tot.get("profit_mmk"))
          == (want["money_in_mmk"], want["ai_cost_usd"], want["profit_mmk"]) and tot.get("profit_mmk") is not None,
          "perplan: totals money in, AI cost and profit equal money_periods.to_period for 2004-02",
          f"{tot} vs {want}")
    check(tot.get("people") == sum(x.get("people", 0) for x in rows.values())
          and tot.get("ai_cost_usd") == round(sum(x.get("ai_cost_usd", 0) for x in rows.values())
                                              + body["unlinked"]["ai_cost_usd"], 2),
          "perplan: totals people and AI cost add up the rows and the unlinked line", str(tot))
    r3 = c.get(PER_PLAN_URL, headers=sh, params={"month": "2004-03"})
    b3 = r3.json() if r3.status_code == 200 else {}
    pro3 = _rows(b3).get("pro", {})
    check(b3.get("rate", {}) and b3["rate"].get("mmk_per_usd") == 5000.0 and pro3.get("ai_cost_usd") == 0.1
          and pro3.get("ai_cost_mmk") == 500,
          "perplan: March 2004's AI cost converts at the 2004-03 rate (5000)", f"{r3.status_code} {str(b3)[:300]}")
    want3 = _expected_period(date(2004, 3, 1))
    tot3 = b3.get("totals", {})
    check((tot3.get("money_in_mmk"), tot3.get("ai_cost_usd"), tot3.get("profit_mmk"))
          == (want3["money_in_mmk"], want3["ai_cost_usd"], want3["profit_mmk"]),
          "perplan: March 2004's totals equal to_period too", f"{tot3} vs {want3}")
    _perplan_later_rate(c, sh, sid, body)


def _perplan_later_rate(c, sh, sid, body):
    """A 2005 rate saved through POST /rates (in a 2005 month with no rate yet, so only this check's rate row and change
    row are made, and both are deleted by id) leaves the 2004-02 answer identical."""
    taken = {r["m"] for r in db.sql("SELECT to_char(from_month, 'YYYY-MM') AS m FROM exchange_rates "
                                    "WHERE from_month >= %s AND from_month < %s", *RATE_YEAR)}
    free = [m for m in (f"2005-{k:02d}" for k in range(12, 0, -1)) if m not in taken]
    check(bool(free), "perplan: set-up: a 2005 month has no rate yet", str(sorted(taken)))
    if not free:
        return
    month, rid, again = free[0], None, None
    try:
        r = c.post(RATES_URL, headers=sh, json={"mmk_per_usd": 9999, "from_month": month})
        rid = r.json().get("id") if r.status_code == 200 else None
        check(rid is not None, f"perplan: set-up: a {month} rate is saved", f"{r.status_code} {r.text[:200]}")
        again = c.get(PER_PLAN_URL, headers=sh, params={"month": "2004-02"}).json()
    finally:
        changes = [x["id"] for x in db.sql("SELECT id FROM exchange_rate_changes WHERE from_month = %s AND admin_id = %s",
                                           month + "-01", sid)]
        for cid in changes:
            db.sql("DELETE FROM exchange_rate_changes WHERE id = %s", cid)
        if rid:
            db.sql("DELETE FROM exchange_rates WHERE id = %s", rid)
    check(again == body, f"perplan: setting a {month} rate leaves the 2004-02 answer identical",
          f"{str(again)[:300]} vs {str(body)[:300]}")


def _perplan_pure():
    import money_per_plan
    from money_periods import month_start_of
    month, current = date(2004, 2, 1), month_start_of(datetime.now(UTC))
    base = {"month": month, "current": current, "at": _yangon(2004, 3, 1, 0, 0),
            "people": {"free": 2, "trial": 1, "plus": 2, "pro": 0},
            "money_in": {"plus": 15000, "pro": 0},
            "ai_usd": {"free": Decimal("0.05"), "trial": Decimal("0.20"), "plus": Decimal("0.60"), "pro": Decimal("0"),
                       "unlinked": Decimal("0.40")},
            "bills": [{"name": "server", "amount": Decimal("10.00"), "currency": "usd", "every": "month",
                       "from_month": date(2004, 1, 1), "to_month": None}],
            "rates": [{"mmk_per_usd": Decimal("4000"), "from_month": date(2004, 1, 1)}]}
    out = money_per_plan.per_plan(**base)
    rows = _rows(out)
    pro, plus, free = rows.get("pro", {}), rows.get("plus", {}), rows.get("free", {})
    check(pro.get("people") == 0 and pro.get("profit_per_person_mmk") is None and pro.get("ai_cost_per_person_usd") is None,
          "perplan: a row with 0 people has no per-person figures", str(pro))
    check(plus.get("bills_mmk") == 16000 and plus.get("profit_mmk") == -3400 and plus.get("profit_per_person_mmk") == -1700
          and free.get("ai_cost_per_person_usd") == 0.025,
          "perplan: a $10 bill at 4000 shared by 5 people gives Plus (2 people) 16000 Ks; its profit is "
          "15000 - 2400 - 16000; free AI per person $0.025", f"{plus} {free}")
    tot = out.get("totals", {})
    check(tot == {"people": 5, "money_in_mmk": 15000, "ai_cost_usd": 1.25, "ai_cost_mmk": 5000, "bills_mmk": 40000,
                  "profit_mmk": -30000}, "perplan: the totals of the pure example", str(tot))
    out = money_per_plan.per_plan(**{**base, "rates": []})
    mmk = [(r["plan"], k, r[k]) for r in out.get("rows", []) for k in ("ai_cost_mmk", "bills_mmk", "profit_mmk",
                                                                      "profit_per_person_mmk") if r[k] is not None]
    tot = out.get("totals", {})
    check(out.get("rate") is None and not mmk and out.get("unlinked", {}).get("ai_cost_mmk") is None
          and tot.get("ai_cost_mmk") is None and tot.get("bills_mmk") is None and tot.get("profit_mmk") is None
          and _rows(out).get("plus", {}).get("money_in_mmk") == 15000 and tot.get("money_in_mmk") == 15000,
          "perplan: with no rate every kyat cost and profit is null and money in is kept", f"{mmk} {tot}")
    out = money_per_plan.per_plan(**{**base, "people": {"free": 0, "trial": 0, "plus": 0, "pro": 0}})
    check(all(r["bills_mmk"] == 0 for r in out.get("rows", [])) and out.get("totals", {}).get("bills_mmk") == 40000,
          "perplan: with nobody the rows get no bill share (the total keeps the bills)", str(out.get("rows")))


def _perplan_roles(c, sh, mod_h, adm_h):
    for name, h in (("a moderator", mod_h), ("an admin", adm_h)):
        r = c.get(PER_PLAN_URL, headers=h, params={"month": "2004-02"})
        check(r.status_code == 403, f"perplan: {name} is refused (403)", f"{r.status_code} {r.text[:120]}")
    r = c.get(PER_PLAN_URL)
    check(r.status_code == 401, "perplan: unauthenticated is 401", str(r.status_code))
    r = c.get(PER_PLAN_URL, headers=sh, params={"month": "2100-01"})
    check(r.status_code == 422 and _refusal_code(r) == "month_in_future", "perplan: month=2100-01 is 422 month_in_future",
          f"{r.status_code} {r.text[:200]}")
    r = c.get(PER_PLAN_URL, headers=sh)
    body = r.json() if r.status_code == 200 else {}
    now_local = datetime.now(UTC).astimezone(YANGON)
    check(r.status_code == 200 and body.get("month") == f"{now_local.year:04d}-{now_local.month:02d}"
          and body.get("so_far") is True,
          "perplan: no month is the current Yangon month, so far", f"{r.status_code} {r.text[:200]}")


def section_perplan():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins, families = [], [], []
    try:
        _money_rates()
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        before = None
        try:
            before = _people_at(_yangon(2004, 3, 1, 0, 0))
        except Exception as e:  # noqa: BLE001
            check(False, "perplan: people_by_plan_at runs", repr(e)[:300])
        P = _perplan_seed(c, made, families)
        steps = [lambda: _perplan_route(c, sh, sid), _perplan_pure, lambda: _perplan_roles(c, sh, mod_h, adm_h)]
        if before is not None:
            steps.insert(0, lambda: _perplan_readers(before, P))
        for step in steps:
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "perplan: a step runs", repr(e)[:300])
    finally:
        _clear_money_rates()
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        _cleanup(made, made_admins)


# -------------------------------------------------------------------------------------------------------- bookkeeping
BOOKKEEPING_URL = "/api/admin/money/bookkeeping.csv"
BOOK_COLUMNS = ["Section", "Date", "Item", "Plan", "Months", "Listed price (Ks)", "Amount", "Currency",
                "Rate (Ks per $)", "Amount in Ks", "Note"]
BOOK_BILL = PREFIX + "yearly bill"


def _book_bill():
    """The test bill: $12.00 a year from 2004-01 (ending 2004-12, so it counts in no month after the money year).
    Returns its id."""
    bid = PREFIX + uuid.uuid4().hex[:12]
    db.sql("INSERT INTO bills (id, name, amount, currency, every, from_month, to_month) "
           "VALUES (%s, %s, 12.00, 'usd', 'year', '2004-01-01', '2004-12-01')", bid, BOOK_BILL)
    return bid


def _book_rows(raw):
    """A bookkeeping file's rows (the header first), read as CSV."""
    import csv
    import io
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def _book_lines(rows, section):
    """The lines of one section as {column: cell}."""
    return [dict(zip(BOOK_COLUMNS, r)) for r in rows[1:] if r and r[0] == section]


def _book_about(rows):
    return [x["Item"] for x in _book_lines(rows, "About")]


def _book_dollar_lines(rows):
    return [x for x in _book_lines(rows, "Bill") + _book_lines(rows, "AI cost") if x["Currency"] == "USD"]


def _book_reconciles(x, rate):
    """A dollar line adds up on its own: its Rate is `rate` and Amount x Rate, rounded half up to whole kyat, is its
    Amount in Ks."""
    from decimal import ROUND_HALF_UP
    want = (Decimal(x["Amount"]) * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return x["Rate (Ks per $)"] == str(rate) and x["Amount in Ks"] == str(int(want))


def _book_seed(c, made, families):
    """perplan's February 2004 seed, plus a listed-price payment, one at 23:50 Yangon on 29 February (still February),
    one at 23:30 on 31 January (not February) and a Gemini call. Returns (people, February's test payments)."""
    y = _yangon
    P = _perplan_seed(c, made, families)
    _payment(P["pro"]["id"], "pro", 1, 9000, y(2004, 2, 20), source="list_price")
    _payment(P["plus"]["id"], "plus", 1, 5000, y(2004, 2, 29, 23, 50))
    _payment(P["plus"]["id"], "plus", 1, 7000, y(2004, 1, 31, 23, 30))
    _ai(P["free2"]["id"], y(2004, 2, 20), "0.25", provider="gemini")
    ids = [p["id"] for p in P.values()]
    pays = db.sql("SELECT id, user_id, plan, months, amount_mmk, source, list_price_mmk, paid_at FROM payments "
                  "WHERE user_id = ANY(%s) ORDER BY paid_at", ids)
    return P, pays


def _book_file(c, sh, sid, P, pays):
    r = c.get(BOOKKEEPING_URL, headers=sh, params={"month": "2004-02"})
    raw = r.content
    check(r.status_code == 200 and r.headers.get("content-type", "").startswith("text/csv"),
          "bookkeeping: bookkeeping.csv?month=2004-02 is text/csv for a super admin", f"{r.status_code} {r.text[:200]}")
    if r.status_code != 200:
        return
    check(raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
          and r.headers.get("cache-control") == "no-store",
          "bookkeeping: the file has a BOM, CRLF lines and is no-store", f"{raw[:40]!r} {r.headers.get('cache-control')}")
    cd = r.headers.get("content-disposition", "")
    check(cd.startswith("attachment") and 'filename="toe-pwar-bookkeeping-2004-02.csv"' in cd,
          "bookkeeping: it is an attachment named toe-pwar-bookkeeping-2004-02.csv", cd)
    rows = _book_rows(raw)
    check(rows and rows[0] == BOOK_COLUMNS, "bookkeeping: the header row is the documented columns", str(rows[:1]))
    about = _book_about(rows)
    check(any("February 2004" in a for a in about) and "4,000 Ks per $1, set for January 2004" in about
          and not any("so far" in a for a in about),
          "bookkeeping: the About lines name the month and the rate used (4,000 Ks per $1, set for January 2004)",
          str(about))

    money = {x["Item"]: x for x in _book_lines(rows, "Money in")}
    feb = [p for p in pays if _yangon(2004, 2, 1, 0, 0) <= p["paid_at"] < _yangon(2004, 3, 1, 0, 0)]
    lines = {p["id"]: money.get("Payment " + p["id"][:8], {}) for p in feb}
    check(len(feb) == 5 and all(x.get("Amount") == str(p["amount_mmk"]) and x.get("Amount in Ks") == str(p["amount_mmk"])
                                and x.get("Currency") == "MMK" and x.get("Plan") == p["plan"].capitalize()
                                and x.get("Months") == str(p["months"]) for p, x in zip(feb, lines.values())),
          "bookkeeping: a Money in line for each February test payment: Payment <first 8 of its id>, plan, months, "
          "amount in Ks", f"{len(feb)} {list(lines.values())}")
    notes = {(p["source"], p["amount_mmk"]): lines[p["id"]].get("Note") for p in feb}
    check(notes.get(("entered", 0)) == "Free" and notes.get(("entered", 15000)) == "Typed"
          and notes.get(("list_price", 9000)) == "List price",
          "bookkeeping: the gift's line says Free, a typed one Typed, a listed-price one List price", str(notes))
    listed = next((lines[p["id"]] for p in feb if p["source"] == "list_price"), {})
    edge = next((lines[p["id"]] for p in feb if p["amount_mmk"] == 5000), {})
    january = next((p for p in pays if p["amount_mmk"] == 7000), None)
    check(listed.get("Listed price (Ks)") == "9000" and edge.get("Date") == "2004-02-29"
          and january is not None and "Payment " + january["id"][:8] not in money,
          "bookkeeping: the listed price is kept; dates are Yangon days (23:50 on 29 February is 2004-02-29; 23:30 on "
          "31 January is not in February)", f"{listed} {edge}")
    text = raw.decode("utf-8-sig")
    check(not any(p["id"] in text for p in pays), "bookkeeping: no payment's full id is in the file (only the short "
                                                  "reference)", "")

    bills = [x for x in _book_lines(rows, "Bill") if x["Item"] == BOOK_BILL]
    b = bills[0] if bills else {}
    check(len(bills) == 1 and (b.get("Amount"), b.get("Currency"), b.get("Rate (Ks per $)"), b.get("Amount in Ks"))
          == ("1.00", "USD", "4000", "4000") and b.get("Note") == "Yearly bill: 1/12 of $12.00",
          "bookkeeping: the test bill's line is 1.00 USD at 4000 = 4000 Ks with the yearly note", str(bills))

    want = _expected_period(date(2004, 2, 1))
    ai = _book_lines(rows, "AI cost")
    by_item = {x["Item"]: x for x in ai}
    check(round(sum(Decimal(x["Amount"]) for x in ai), 2) == Decimal(str(want["ai_cost_usd"]))
          and by_item.get("OpenAI", {}).get("Amount") == "2.55" and by_item.get("Gemini", {}).get("Amount") == "0.25"
          and by_item.get("Claude", {}).get("Amount") == "0.00",
          "bookkeeping: AI cost lines per provider (OpenAI 2.55, Gemini 0.25, Claude 0.00) add up to the month's AI cost",
          f"{ai} want {want['ai_cost_usd']}")
    check(all(x["Currency"] == "USD" and _book_reconciles(x, 4000) and "UTC" in x["Note"] for x in ai),
          "bookkeeping: each AI cost line is converted at 4000 (Amount x Rate = Amount in Ks) with the UTC note", str(ai))

    per = c.get(PER_PLAN_URL, headers=sh, params={"month": "2004-02"})
    tot = per.json().get("totals", {}) if per.status_code == 200 else {}
    total = {x["Item"]: x["Amount in Ks"] for x in _book_lines(rows, "Total")}
    got = (total.get("Money in"), total.get("Costs"), total.get("Profit"))
    check(tot.get("profit_mmk") is not None
          and got == (str(tot["money_in_mmk"]), str(tot["money_in_mmk"] - tot["profit_mmk"]), str(tot["profit_mmk"]))
          and got == (str(want["money_in_mmk"]), str(want["costs_mmk"]), str(want["profit_mmk"])),
          "bookkeeping: the Total lines (Money in, Costs, Profit) equal per-plan's totals and to_period for 2004-02",
          f"{got} per-plan {tot} to_period {want}")

    r = c.get(BOOKKEEPING_URL, headers=sh, params={"month": "2004-03"})
    rows = _book_rows(r.content) if r.status_code == 200 else []
    ai = {x["Item"]: x for x in _book_lines(rows, "AI cost")}
    bill = [x for x in _book_lines(rows, "Bill") if x["Item"] == BOOK_BILL]
    check(r.status_code == 200 and "5,000 Ks per $1, set for March 2004" in _book_about(rows)
          and ai.get("OpenAI", {}).get("Amount") == "0.10" and ai["OpenAI"].get("Amount in Ks") == "500"
          and all(_book_reconciles(x, 5000) for x in ai.values()) and len(bill) == 1 and _book_reconciles(bill[0], 5000),
          "bookkeeping: the 2004-03 file converts its AI cost ($0.10 -> 500 Ks) and the bill at March's own rate (5000)",
          f"{r.status_code} {list(ai.values())} {bill}")


def _book_pure():
    import money_bookkeeping as bookkeeping
    import money_periods as mp
    month, current = date(2004, 2, 1), mp.month_start_of(datetime.now(UTC))
    pays = [{"id": "aaaaaaaa-1", "plan": "plus", "months": 1, "amount_mmk": 0, "list_price_mmk": None,
             "source": "entered", "paid_at": _yangon(2004, 2, 3)},
            {"id": "bbbbbbbb-2", "plan": "plus", "months": 1, "amount_mmk": 15000, "list_price_mmk": None,
             "source": "entered", "paid_at": _yangon(2004, 2, 4)},
            {"id": "cccccccc-3", "plan": "pro", "months": 3, "amount_mmk": 9000, "list_price_mmk": 9000,
             "source": "estimated", "paid_at": _yangon(2004, 2, 5)}]
    bills = [{"name": "=SUM(A1)", "amount": Decimal("12.00"), "currency": "usd", "every": "year",
              "from_month": date(2004, 1, 1), "to_month": None},
             {"name": "office", "amount": Decimal("300000.00"), "currency": "mmk", "every": "year",
              "from_month": date(2004, 1, 1), "to_month": None}]
    ai = {"openai": Decimal("1.25"), "gemini": Decimal("0"), "claude": Decimal("0"), "mistral": Decimal("0.10")}
    args = (month, current, _yangon(2004, 3, 2, 9, 30), pays, bills, ai)
    rows = _book_rows(bookkeeping.bookkeeping_csv(*args, rates=[]))
    check("No dollar rate set: dollar lines have no kyat" in _book_about(rows),
          "bookkeeping: with no rate an About line says dollar lines have no kyat", str(_book_about(rows)))
    dollar = [x for x in _book_lines(rows, "Bill") + _book_lines(rows, "AI cost") if x["Currency"] == "USD"]
    check(len(dollar) == 5 and all(x["Rate (Ks per $)"] == "" and x["Amount in Ks"] == "" for x in dollar),
          "bookkeeping: ... and every dollar line has empty rate and kyat cells", str(dollar))
    bills_out = {x["Item"]: x for x in _book_lines(rows, "Bill")}
    office = bills_out.get("office", {})
    check("'=SUM(A1)" in bills_out and office.get("Amount in Ks") == "25000" and office.get("Currency") == "MMK"
          and office.get("Note") == "Yearly bill: 1/12 of 300,000.00 Ks",
          "bookkeeping: a bill named =SUM(A1) comes out '=SUM(A1); a kyat bill keeps its kyat with no rate",
          str(list(bills_out.values())))
    total = {x["Item"]: x["Amount in Ks"] for x in _book_lines(rows, "Total")}
    check(total == {"Money in": "24000", "Costs": "", "Profit": ""},
          "bookkeeping: with no rate Costs and Profit are empty and Money in is kept", str(total))
    notes = [x["Note"] for x in _book_lines(rows, "Money in")]
    items = [x["Item"] for x in _book_lines(rows, "AI cost")]
    check(notes == ["Free", "Typed", "Estimated"] and items == ["OpenAI", "Gemini", "Claude", "mistral"],
          "bookkeeping: notes Free, Typed, Estimated; providers OpenAI, Gemini, Claude, then any other by its stored name",
          f"{notes} {items}")
    rates = [{"mmk_per_usd": Decimal("4000"), "from_month": date(2004, 1, 1)}]
    rows = _book_rows(bookkeeping.bookkeeping_csv(*args, rates=rates))
    want = mp.to_period([mp.month_figures(month, current, {month: {"money_in": 24000, "estimated": 9000}},
                                          {month: Decimal("1.35")}, bills, rates)])
    total = {x["Item"]: x["Amount in Ks"] for x in _book_lines(rows, "Total")}
    check(total == {"Money in": "24000", "Costs": str(want["costs_mmk"]), "Profit": str(want["profit_mmk"])},
          "bookkeeping: with a rate the totals are to_period's", f"{total} {want}")
    odd_bills = [{"name": "domain", "amount": Decimal("100.00"), "currency": "usd", "every": "year",
                  "from_month": date(2004, 1, 1), "to_month": None}]
    odd_ai = {"openai": Decimal("0.123456"), "gemini": Decimal("2.345678"), "claude": Decimal("0.004999")}
    rows = _book_rows(bookkeeping.bookkeeping_csv(month, current, _yangon(2004, 3, 2, 9, 30), pays, odd_bills, odd_ai,
                                                  rates=rates))
    dollar = _book_dollar_lines(rows)
    domain = next((x for x in dollar if x["Item"] == "domain"), {})
    want = mp.to_period([mp.month_figures(month, current, {month: {"money_in": 24000, "estimated": 9000}},
                                          {month: sum(odd_ai.values())}, odd_bills, rates)])
    total = {x["Item"]: x["Amount in Ks"] for x in _book_lines(rows, "Total")}
    check(len(dollar) == 4 and all(_book_reconciles(x, 4000) for x in dollar)
          and (domain.get("Amount"), domain.get("Amount in Ks")) == ("8.33", "33320"),
          "bookkeeping: with a 6-decimal AI cost and a $100-a-year bill every dollar line adds up on its own (8.33 x "
          "4000 = 33320 Ks)", str(dollar))
    check(total == {"Money in": "24000", "Costs": str(want["costs_mmk"]), "Profit": str(want["profit_mmk"])}
          and "worked out once from the exact amounts" in next(
              (x["Note"] for x in _book_lines(rows, "Total") if x["Item"] == "Costs"), ""),
          "bookkeeping: ... while the totals stay to_period's, worked out once from the exact amounts (the Costs note "
          "says so)", f"{total} {want}")
    check(bookkeeping.bookkeeping_filename(month) == "toe-pwar-bookkeeping-2004-02.csv",
          "bookkeeping: the file name", bookkeeping.bookkeeping_filename(month))


def _book_more(c, sh, sid, mod_h, adm_h):
    now_local = datetime.now(UTC).astimezone(YANGON)
    current = f"{now_local.year:04d}-{now_local.month:02d}"
    r = c.get(BOOKKEEPING_URL, headers=sh, params={"month": current})
    about = _book_about(_book_rows(r.content)) if r.status_code == 200 else []
    check(r.status_code == 200 and any("so far" in a and "made " in a for a in about),
          "bookkeeping: this month is allowed and its About line says so far (and when it was made)",
          f"{r.status_code} {about}")
    r = c.get(BOOKKEEPING_URL, headers=sh)
    last = _yangon_last_month()
    check(r.status_code == 200 and f'filename="toe-pwar-bookkeeping-{last}.csv"' in r.headers.get("content-disposition", ""),
          "bookkeeping: no month is the last full Yangon month", f"{r.status_code} {r.headers.get('content-disposition')}")
    r = c.get(BOOKKEEPING_URL, headers=sh, params={"month": "2100-01"})
    check(r.status_code == 422 and _refusal_code(r) == "month_in_future", "bookkeeping: month=2100-01 is 422 "
                                                                          "month_in_future", f"{r.status_code} {r.text[:200]}")
    for name, h in (("a moderator", mod_h), ("an admin", adm_h)):
        r = c.get(BOOKKEEPING_URL, headers=h, params={"month": "2004-02"})
        check(r.status_code == 403, f"bookkeeping: {name} is refused (403)", str(r.status_code))
    r = c.get(BOOKKEEPING_URL, params={"month": "2004-02"})
    check(r.status_code == 401, "bookkeeping: unauthenticated is 401", str(r.status_code))
    logs = [x["details"] for x in db.sql("SELECT details FROM admin_action_logs WHERE admin_id = %s "
                                         "AND action = 'bookkeeping_exported' ORDER BY timestamp", sid)]
    check(logs == ["2004-02", "2004-03", f"{current} (so far)", last],
          "bookkeeping: one bookkeeping_exported row per download, with the month ('(so far)' for this month)", str(logs))


def section_bookkeeping():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins, families, bill = [], [], [], None
    try:
        _money_rates()
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        bill = _book_bill()
        P, pays = _book_seed(c, made, families)
        for step in (lambda: _book_file(c, sh, sid, P, pays), _book_pure,
                     lambda: _book_more(c, sh, sid, mod_h, adm_h)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "bookkeeping: a step runs", repr(e)[:300])
    finally:
        if bill:
            db.sql("DELETE FROM bills WHERE id = %s", bill)
        _clear_money_rates()
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        _cleanup(made, made_admins)


# ------------------------------------------------------------------------------------------------------------ privacy
SUPER_ONLY = [(FUNNEL_CSV_URL, {"month": FUNNEL_MONTH}), (RENEWALS_CSV_URL, {"list": "ending", "days": 7}),
              (PER_PLAN_URL, {"month": "2004-02"}), (BOOKKEEPING_URL, {"month": "2004-02"}), (CHANGES_URL, {}),
              (RATES_URL, {})]
MODERATOR_UP = [(FUNNEL_URL, {"month": FUNNEL_MONTH}), (RENEWALS_URL, {}), (ENDING_URL, {"days": 30}),
                (LAPSED_URL, {})]
DOWNLOADS = {"funnel_exported", "renewals_exported", "bookkeeping_exported"}


def _privacy_people(c, made):
    """E (Plus ending in 20 days, outside every reminder window), L (back on Free 5 days ago), F1 and F2 (joined in
    March 2002 with an entry each)."""
    now = datetime.now(UTC)
    E, L = _person(c, made, "pre"), _person(c, made, "prl")
    _period(E["id"], "plus", "admin", now - timedelta(days=10), now + timedelta(days=20))
    _closed(L["id"], "plus", "admin", now - timedelta(days=95), now - timedelta(days=5))
    out = {"E": E, "L": L}
    for k, at in ((1, _yangon(2002, 3, 15)), (2, _yangon(2002, 3, 20))):
        f = _person(c, made, f"prf{k}")
        _backdate_user(f["id"], at)
        _entry(c, f, at + timedelta(hours=1))
        out[f"F{k}"] = f
    return out


def _who(ids):
    """[(id, name, email)] of these people."""
    return [(r["id"], r["name"], r["email"]) for r in db.sql("SELECT id, name, email FROM users WHERE id = ANY(%s)", ids)]


def _leaks(text, people):
    """The names, emails and ids of `people` found in `text`."""
    return [v for p in people for v in p if v and v in text]


def _privacy_bookkeeping(c, sh, money_people):
    r = c.get(BOOKKEEPING_URL, headers=sh, params={"month": "2004-02"})
    text = r.content.decode("utf-8-sig") if r.status_code == 200 else ""
    people = _who([p["id"] for p in money_people.values()])
    rows = _book_rows(r.content) if r.status_code == 200 else []
    check(r.status_code == 200 and len(people) == 6 and len(_book_lines(rows, "Money in")) >= 3
          and not _leaks(text, people),
          "privacy: the 2004-02 bookkeeping file has the test payments but none of the test people's names, emails or "
          "ids", f"{r.status_code} {_leaks(text, people)}")


def _privacy_funnel(c, sh, mod_h, pp):
    people = _who([pp["F1"]["id"], pp["F2"]["id"]])
    r = c.get(FUNNEL_URL, headers=sh, params={"month": FUNNEL_MONTH})
    signed = _steps(r.json()).get("signed_up", (0, 0))[0] if r.status_code == 200 else 0
    check(r.status_code == 200 and signed >= 2 and "@" not in r.text and not _leaks(r.text, people),
          "privacy: the 2002-03 funnel answer counts the test people but holds no @ and no name or id",
          f"{r.status_code} {signed} {_leaks(r.text, people)}")
    m = c.get(FUNNEL_URL, headers=mod_h, params={"month": FUNNEL_MONTH})
    check(m.status_code == 200 and "@" not in m.text and not _leaks(m.text, people),
          "privacy: ... and so does the moderator's", str(m.status_code))
    r = c.get(FUNNEL_CSV_URL, headers=sh, params={"month": FUNNEL_MONTH})
    text = r.content.decode("utf-8-sig") if r.status_code == 200 else ""
    check(r.status_code == 200 and "@" not in text and not _leaks(text, people),
          "privacy: the 2002-03 funnel CSV holds no @ and no name or id", f"{r.status_code} {_leaks(text, people)}")


def _privacy_lists(c, mod_h, made, pp):
    emails = [e for _, _, e in _who(made)]
    r = c.get(ENDING_URL, headers=mod_h, params={"days": 30, "limit": 200})
    body = r.json() if r.status_code == 200 else {}
    e = _items_by_user(body).get(pp["E"]["id"], {})
    check(r.status_code == 200 and "•" in (e.get("email") or "") and not [x for x in emails if x in r.text],
          "privacy: GET /growth/ending?days=30 as a moderator lists E with a masked email and no test email unmasked",
          f"{r.status_code} {e}")
    check("monthly_mmk" in body and body["monthly_mmk"] is None
          and all("monthly_mmk" in i and i["monthly_mmk"] is None for i in body.get("items", [])),
          "privacy: ... and every monthly_mmk (each item's and the total) is null", str(body)[:300])
    r = c.get(LAPSED_URL, headers=mod_h, params={"limit": 200})
    body = r.json() if r.status_code == 200 else {}
    z = _items_by_user(body).get(pp["L"]["id"], {})
    check(r.status_code == 200 and "•" in (z.get("email") or "") and not [x for x in emails if x in r.text]
          and all(i.get(k) is None for i in body.get("items", []) for k in i if "mmk" in k),
          "privacy: GET /growth/lapsed as a moderator lists L with a masked email, no test email unmasked, no kyat",
          f"{r.status_code} {z}")


def _privacy_roles(c, mod_h, adm_h):
    for url, params in SUPER_ONLY:
        codes = [c.get(url, headers=h, params=params).status_code for h in (mod_h, adm_h)] + [
            c.get(url, params=params).status_code]
        check(codes == [403, 403, 401], f"privacy: {url} is 403 for a moderator and an admin, 401 unauthenticated",
              str(codes))
    for url, params in MODERATOR_UP:
        codes = [c.get(url, headers=h, params=params).status_code for h in (mod_h, adm_h)] + [
            c.get(url, params=params).status_code]
        check(codes == [200, 200, 401], f"privacy: {url} is open to a moderator and an admin, 401 unauthenticated",
              str(codes))
    codes = [c.post(RATES_URL, headers=h, json={"mmk_per_usd": 1, "from_month": "2005-11"}).status_code
             for h in (mod_h, adm_h)]
    check(codes == [403, 403], "privacy: a moderator and an admin can't save a rate (403)", str(codes))


def _privacy_logs(c, sh, semail):
    r = c.get(RENEWALS_CSV_URL, headers=sh, params={"list": "ending", "days": 30})
    check(r.status_code == 200, "privacy: set-up: the super admin downloads renewals.csv", str(r.status_code))
    r = c.get("/api/admin/logs", headers=sh, params={"kind": "downloads", "admin_email": semail, "limit": 100})
    got = {x["action"] for x in r.json()} if r.status_code == 200 else set()
    check(r.status_code == 200 and DOWNLOADS <= got and all(a.endswith("_exported") for a in got),
          "privacy: the Activity log's downloads for the test super admin list funnel_exported, renewals_exported and "
          "bookkeeping_exported", f"{r.status_code} {got}")
    r = c.get("/api/admin/logs", headers=sh, params={"kind": "changes", "admin_email": semail, "limit": 100})
    got = {x["action"] for x in r.json()} if r.status_code == 200 else {"?"}
    check(r.status_code == 200 and not (got & DOWNLOADS) and not any(a.endswith("_exported") for a in got),
          "privacy: ... and its changes list none of them", f"{r.status_code} {got}")


def section_privacy():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made, made_admins, families = [], [], []
    try:
        _money_rates()
        sh, sid = _admin(c, "super_admin")
        mod_h, mid = _admin(c, "moderator")
        adm_h, aid = _admin(c, "admin")
        made_admins += [sid, mid, aid]
        semail = db.sql("SELECT email FROM admins WHERE id = %s", sid)[0]["email"]
        money_people = _perplan_seed(c, made, families)
        pp = _privacy_people(c, made)
        for step in (lambda: _privacy_bookkeeping(c, sh, money_people), lambda: _privacy_funnel(c, sh, mod_h, pp),
                     lambda: _privacy_lists(c, mod_h, made, pp), lambda: _privacy_roles(c, mod_h, adm_h),
                     lambda: _privacy_logs(c, sh, semail)):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                check(False, "privacy: a step runs", repr(e)[:300])
    finally:
        _clear_money_rates()
        for f in families:
            db.sql("DELETE FROM families WHERE id = %s", f)
        _cleanup(made, made_admins)


# -------------------------------------------------------------------------------------------------------------- clean
YEARS = ("2004-01-01", "2006-01-01")  # the money year and the rate-change year: rates this suite writes live here


def section_clean():
    """Nothing this suite makes is left. Scoped to its own marks, so rows other suites own can't fail it: the grw-
    prefix (people's and admins' emails, bills, families, budgets, goals, entry descriptions, test rate ids and set_by,
    change rows' admin email or bf-grw- id), AI usage with model grw-model, and log rows of grw- admins."""
    like = PREFIX + "%"
    counts = {
        "users": "SELECT count(*) AS n FROM users WHERE lower(email) LIKE %s",
        "admins": "SELECT count(*) AS n FROM admins WHERE lower(email) LIKE %s",
        "admin logs": "SELECT count(*) AS n FROM admin_action_logs WHERE lower(admin_email) LIKE %s",
        "payments": "SELECT count(*) AS n FROM payments WHERE lower(user_email) LIKE %s",
        "bills": "SELECT count(*) AS n FROM bills WHERE name LIKE %s OR id LIKE %s",
        "families": "SELECT count(*) AS n FROM families WHERE name LIKE %s",
        "budgets": "SELECT count(*) AS n FROM budgets WHERE name LIKE %s",
        "goals": "SELECT count(*) AS n FROM goals WHERE name LIKE %s",
        "entries": "SELECT count(*) AS n FROM transactions WHERE description LIKE %s",
    }
    left = {}
    for name, query in counts.items():
        n = db.sql(query, *([like] * query.count("%s")))[0]["n"]
        if n:
            left[name] = n
    n = db.sql("SELECT count(*) AS n FROM ai_usage WHERE model_name = %s", AI_MODEL)[0]["n"]
    if n:
        left["ai_usage"] = n
    n = db.sql("SELECT count(*) AS n FROM exchange_rates WHERE from_month >= %s AND from_month < %s "
               "AND (id LIKE %s OR lower(set_by) LIKE %s)", *YEARS, like, like)[0]["n"]
    if n:
        left["exchange_rates 2004-2005"] = n
    n = db.sql("SELECT count(*) AS n FROM exchange_rate_changes WHERE from_month >= %s AND from_month < %s "
               "AND (lower(admin_email) LIKE %s OR id LIKE %s)", *YEARS, like, "bf-" + like)[0]["n"]
    if n:
        left["exchange_rate_changes 2004-2005"] = n
    check(not left, "clean: no grw- people, admins, log rows, payments, AI usage, bills, families, budgets, goals, "
                    "entries, or 2004-2005 rates and rate changes of this suite are left", str(left))


SECTIONS = {"rates": section_rates, "funnel": section_funnel, "weeks": section_weeks, "renewals": section_renewals,
            "lists": section_lists, "paidtime": section_paidtime, "perplan": section_perplan,
            "bookkeeping": section_bookkeeping, "privacy": section_privacy, "clean": section_clean}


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
