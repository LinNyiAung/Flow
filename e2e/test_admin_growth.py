"""Admin redesign Step 2, Round D: growth and money (docs/superpowers/specs/2026-12-20-admin-step2-round-d-design.md).

Sections (named on the command line, all by default):
  rates -- dollar-rate history (spec section 5): the migration's exchange_rate_changes table (its columns, the positive
    rate check, the back-fill of every rate row as a "before history" change, proved by a real downgrade, a seeded
    legacy rate and an upgrade, twice; the database is left at head) and the plan_periods(ends_at) index; every
    save through POST /api/admin/money/rates keeps a change row with the previous value (a save of the same value adds
    none and is still logged), two saves at once chain their previous values, GET /rates adds who set it and the change
    count while keeping its keys, GET /rates/changes lists a month's changes newest first (super admin only).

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


SECTIONS = {"rates": section_rates}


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
