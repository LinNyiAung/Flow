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


SECTIONS = {"rates": section_rates, "funnel": section_funnel, "weeks": section_weeks}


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
