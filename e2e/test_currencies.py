"""Currencies e2e (docs/superpowers/specs/2026-12-14-currencies-design.md). One function per section, called from main()
(or only the sections named on the command line).

Sections:
  list -- the currencies table and the server list (Task 1): the migration down and up (the table, its three seed rows,
    the six checks replaced by seven foreign keys, an unknown code refused), a downgrade and upgrade with rows in each
    currency, GET /api/currencies (public, position order, no aliases), the 60 s reload of a row added to the table, and
    the formatting helpers of backend/currency_list.py.
  rules -- validation by the list and the switched-off rules (Task 2): what a switched-off currency refuses and allows,
    no account opened on demand in it (personal and family book), a repeat that cannot make its copy is skipped, the
    unknown code is a 422, the Myanmar message, and the Numbers & times amounts (partial maps, the list's keys, no cap).

  guard -- no backend module but currency_list.py spells out a currency symbol or kind (Task 3).
  text -- the one amount format in the notices, the reader's currency names and the family breakdown's decimals, all
    from the list (Task 3).
  notices -- notifications.goal_name became category_id and label (Task 4): the migration's split and round trip,
    the API fields, no stale goal_name caller, the unusual-spending dedupe.

Every section that inserts the test currency `xts` removes it (and what uses it) before it ends.
"""
import asyncio
import os
import re
import sys
import time
import uuid
from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import set_plan_sql, in_days  # noqa: E402

import httpx  # noqa: E402

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"

REV_BEFORE = "d7f1b3a5e9c2"  # the revision the currencies migration revises
REV_BEFORE_KS = "c8d2e5f1a7b3"  # the revision the kyat-sign migration revises
GROC = "outflow:food_daily_living/groceries"
SEED_ROWS = [
    ("mmk", "Ks", "Myanmar Kyat", "မြန်မာကျပ်", 0, 1, True, ["k", "ks", "kyat", "kyats", "ကျပ်"]),
    ("usd", "$", "US Dollar", "အမေရိကန်ဒေါ်လာ", 2, 2, True, ["$", "us$", "dollar", "dollars"]),
    ("thb", "฿", "Thai Baht", "ထိုင်းဘတ်", 2, 3, True, ["฿", "baht", "บาท"]),
]
CHECKED = [("users", "default_currency"), ("transactions", "currency"), ("accounts", "currency"),
           ("repeats", "currency"), ("goals", "currency"), ("budgets", "currency")]


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _tables():
    return {r["table_name"] for r in db.sql(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def _constraints(kind):
    return {r["conname"] for r in db.sql("SELECT conname FROM pg_constraint WHERE contype = %s", kind)}


def _cat(key):
    return db.sql("SELECT * FROM categories WHERE key = %s", key)[0]


def _currency_rows():
    return [(r["code"], r["symbol"], r["name"], r["name_my"], r["decimals"], r["position"], r["active"],
             list(r["aliases"])) for r in db.sql("SELECT * FROM currencies ORDER BY position, code")]


def _get_list():
    return httpx.get(f"{BASE}/api/currencies", timeout=30)


def _wait_for_list(predicate, timeout=75):
    """Poll GET /api/currencies until the server's list (a cache reloaded every 60 s) satisfies `predicate(by_code)`;
    returns the by-code dict, or None on a timeout. Never trust the list to be current right after a change to the table."""
    deadline = time.time() + timeout
    while True:
        by_code = {i["code"]: i for i in _get_list().json()["items"]}
        if predicate(by_code):
            return by_code
        if time.time() >= deadline:
            return None
        time.sleep(2)


def _insert(table, **cols):
    names = list(cols)
    db.sql(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))})",
           *[cols[n] for n in names])


# ------------------------------------------------------------------------------------------------------------ list
def _migration():
    import test_plans as t  # noqa: E402  (alembic helper)
    ok, out = t.alembic("downgrade", REV_BEFORE)
    check(ok, "migration: downgrade to the revision before", out)
    try:
        check("currencies" not in _tables() and "ck_transactions_currency" in _constraints("c"),
              "migration: after the downgrade the table is gone and ck_transactions_currency is back")
    finally:
        ok, out = t.alembic("upgrade", "head")
    check(ok, "migration: upgrade to head", out)
    check(_currency_rows() == SEED_ROWS, "migration: the three seed rows, every column", _currency_rows())
    checks = _constraints("c")
    check(not any(f"ck_{tbl}_currency" in checks or f"ck_{tbl}_{col}" in checks for tbl, col in CHECKED),
          "migration: the six currency checks are gone")
    fks = {r["conname"] for r in db.sql(
        "SELECT conname FROM pg_constraint WHERE contype = 'f' AND confrelid = 'currencies'::regclass")}
    # the seven of this revision, plus book_deletions.currency (added later by the family-deletions revision)
    want = {f"fk_{tbl}_{col}_currencies" for tbl, col in CHECKED + [("notifications", "currency"), ("book_deletions", "currency")]}
    check(fks == want, "migration: the foreign keys to currencies.code (seven, plus book_deletions)", sorted(fks ^ want))
    uid = f"cur-fk-{uuid.uuid4().hex[:8]}"
    book = str(uuid.uuid4())
    try:
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'Cur', %s, 'x')", uid, f"{uid}@example.com")
        db.sql("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s)", book, uid)
        acc = str(uuid.uuid4())
        _insert("accounts", id=acc, book_id=book, kind="cash", name="Cash", currency="usd")
        raised = ""
        try:
            _insert("transactions", id=str(uuid.uuid4()), book_id=book, type="outflow", category_id=_cat(GROC)["id"],
                    amount=Decimal(5), currency="xyz", date=datetime(2026, 11, 20, 10, 0), account_id=acc)
        except Exception as e:  # noqa: BLE001
            raised = f"{type(e).__name__} {e}"
        check("foreign key" in raised.lower() or "ForeignKeyViolation" in raised,
              "migration: an entry in currency 'xyz' is refused by the foreign key", raised)
    finally:
        db.sql("DELETE FROM users WHERE id = %s", uid)


def _downgrade_with_data():
    import test_plans as t  # noqa: E402
    uid = f"cur-dg-{uuid.uuid4().hex[:8]}"
    book = str(uuid.uuid4())
    cat = _cat(GROC)["id"]
    made = {}
    try:
        db.sql("INSERT INTO users (id, name, email, password, default_currency) VALUES (%s, 'Cur', %s, 'x', 'mmk')",
               uid, f"{uid}@example.com")
        db.sql("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s)", book, uid)
        for cur in ("mmk", "usd", "thb"):
            acc, tx, bud, goal, rep = (str(uuid.uuid4()) for _ in range(5))
            made[cur] = dict(acc=acc, tx=tx, bud=bud, goal=goal, rep=rep)
            _insert("accounts", id=acc, book_id=book, kind="cash", name=f"Cash {cur}", currency=cur)
            _insert("transactions", id=tx, book_id=book, type="outflow", category_id=cat, amount=Decimal(10),
                    currency=cur, date=datetime(2026, 11, 20, 10, 0), account_id=acc)
            _insert("budgets", id=bud, book_id=book, name=f"B {cur}", period="monthly", currency=cur,
                    start_date=date(2026, 11, 1), end_date=date(2026, 11, 30), total_budget=Decimal(100))
            _insert("goals", id=goal, book_id=book, name=f"G {cur}", goal_type="savings", currency=cur,
                    target_amount=Decimal(100))
            _insert("repeats", id=rep, book_id=book, type="outflow", category_id=cat, amount=Decimal(10), currency=cur,
                    account_id=acc, frequency="monthly", day_of_month=1, starts_at=datetime(2026, 11, 1, 9, 0),
                    last_created_date=date(2026, 11, 1))
        _insert("notifications", id=str(uuid.uuid4()), user_id=uid, type="goal_achieved", currency="thb")
        ok1, out1 = t.alembic("downgrade", REV_BEFORE)
        ok2, out2 = t.alembic("upgrade", "head")
        check(ok1 and ok2, "downgrade with data: downgrade then upgrade both succeed", out1 + out2)

        def currency_of(table, col, ident):
            rows = db.sql(f"SELECT {col} AS c FROM {table} WHERE id = %s", ident)
            return rows[0]["c"] if rows else None

        intact = all(
            currency_of("accounts", "currency", m["acc"]) == cur and currency_of("transactions", "currency", m["tx"]) == cur
            and currency_of("budgets", "currency", m["bud"]) == cur and currency_of("goals", "currency", m["goal"]) == cur
            and currency_of("repeats", "currency", m["rep"]) == cur for cur, m in made.items())
        check(intact, "downgrade with data: every entry, account, budget, goal and repeat is still there, currency unchanged")
        check(currency_of("users", "default_currency", uid) == "mmk"
              and db.sql("SELECT currency FROM notifications WHERE user_id = %s", uid)[0]["currency"] == "thb",
              "downgrade with data: the default currency and the notice's currency are unchanged")
    finally:
        t.alembic("upgrade", "head")
        db.sql("DELETE FROM users WHERE id = %s", uid)


def _notice_currencies():
    import test_plans as t  # noqa: E402
    uid = f"cur-nt-{uuid.uuid4().hex[:8]}"
    try:
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'Cur', %s, 'x')", uid, f"{uid}@example.com")
        ok1, out1 = t.alembic("downgrade", REV_BEFORE)
        ids = {}
        for cur in ("MMK", "sgd", "thb"):
            ids[cur] = str(uuid.uuid4())
            _insert("notifications", id=ids[cur], user_id=uid, type="goal_achieved", currency=cur)
        ok2, out2 = t.alembic("upgrade", "head")
        check(ok1 and ok2, "notice currencies: downgrade then upgrade succeed with stray notice currencies", out1 + out2)
        got = {cur: db.sql("SELECT currency FROM notifications WHERE id = %s", i)[0]["currency"] for cur, i in ids.items()}
        check(got == {"MMK": "mmk", "sgd": None, "thb": "thb"},
              "notice currencies: 'MMK' becomes 'mmk', an unknown 'sgd' becomes NULL, 'thb' is kept", got)
    finally:
        t.alembic("upgrade", "head")
        db.sql("DELETE FROM users WHERE id = %s", uid)


def _kyat_sign():
    """The migration that renames the seeded kyat sign: 'K' becomes 'Ks', a sign changed by hand stays, and the
    downgrade turns 'Ks' back into 'K'."""
    import test_plans as t  # noqa: E402

    def symbol():
        return db.sql("SELECT symbol FROM currencies WHERE code = 'mmk'")[0]["symbol"]

    def move(direction, revision):
        ok, out = t.alembic(direction, revision)
        check(ok, f"kyat sign: {direction} to {revision}", out)

    try:
        move("downgrade", REV_BEFORE_KS)
        db.sql("UPDATE currencies SET symbol = 'K' WHERE code = 'mmk'")
        move("upgrade", "head")
        check(symbol() == "Ks", "kyat sign: the upgrade turns 'K' into 'Ks'", symbol())
        move("downgrade", REV_BEFORE_KS)
        check(symbol() == "K", "kyat sign: the downgrade turns 'Ks' back into 'K'", symbol())
        db.sql("UPDATE currencies SET symbol = 'MMK' WHERE code = 'mmk'")
        move("upgrade", "head")
        check(symbol() == "MMK", "kyat sign: the upgrade leaves a sign changed by hand", symbol())
        move("downgrade", REV_BEFORE_KS)
        check(symbol() == "MMK", "kyat sign: the downgrade leaves a sign changed by hand", symbol())
    finally:
        t.alembic("upgrade", "head")
        db.sql("UPDATE currencies SET symbol = 'Ks' WHERE code = 'mmk'")


def _endpoint():
    r = _get_list()
    body = r.json() if r.status_code == 200 else {}
    items = body.get("items", [])
    check(r.status_code == 200, "endpoint: GET /api/currencies without a sign-in is 200", r.status_code)
    check([i["code"] for i in items][:3] == ["mmk", "usd", "thb"], "endpoint: codes in position order",
          [i["code"] for i in items])
    check([i["decimals"] for i in items][:3] == [0, 2, 2] and all(i["active"] for i in items[:3]),
          "endpoint: decimals 0, 2, 2 and all active", items)
    check(items and all("aliases" not in i for i in items)
          and set(items[0]) == {"code", "symbol", "name", "name_my", "decimals", "position", "active"},
          "endpoint: each item has exactly code, symbol, name, name_my, decimals, position, active", items[:1])


def _reload():
    try:
        db.sql("DELETE FROM currencies WHERE code = 'xts'")
        # A run within 60 s of an earlier one: the server may still hold the deleted xts, so wait until it is gone.
        check(_wait_for_list(lambda d: "xts" not in d) is not None, "reload: a deleted row leaves the list within 75 s")
        db.sql("INSERT INTO currencies (code, symbol, name, name_my, decimals, position, active, aliases) "
               "VALUES ('xts', 'X', 'Test Currency', NULL, 2, 9, false, '{}')")
        got = _wait_for_list(lambda d: "xts" in d and d["xts"]["active"] is False and d["xts"]["decimals"] == 2)
        found = got["xts"] if got else None
        check(found is not None and found["active"] is False and found["name_my"] is None,
              "reload: a row added to the table shows in the list within 75 s, switched off, with no Myanmar name", found)
        db.sql("UPDATE currencies SET active = true, decimals = 1 WHERE code = 'xts'")
        got = _wait_for_list(lambda d: "xts" in d and d["xts"]["active"] is True and d["xts"]["decimals"] == 1)
        check(got is not None, "reload: a changed row (switched on, 1 decimal) shows in the list within 75 s",
              got and got.get("xts"))
    finally:
        db.sql("DELETE FROM currencies WHERE code = 'xts'")
        _wait_for_list(lambda d: "xts" not in d)


def _helpers():
    import currency_list as cl
    check(cl.format_amount(1000, "mmk") == "Ks1,000", "helpers: 1000 kyat is Ks1,000", cl.format_amount(1000, "mmk"))
    check(cl.format_amount(12.5, "usd") == "$12.50", "helpers: 12.5 dollars is $12.50", cl.format_amount(12.5, "usd"))
    check(cl.format_amount(-1000, "mmk") == "-Ks1,000", "helpers: a negative is -Ks1,000", cl.format_amount(-1000, "mmk"))
    # an exact half is shown rounded up (away from zero, as the app does), and no sign on a rounded-away amount
    for amount, code, want in ((1000.5, "mmk", "Ks1,001"), (1001.5, "mmk", "Ks1,002"), (-1000.5, "mmk", "-Ks1,001"),
                               (0.4, "mmk", "Ks0"), (-0.4, "mmk", "Ks0"), (Decimal("2.5"), "mmk", "Ks3"),
                               (2.675, "usd", "$2.68"), (-2.675, "usd", "-$2.68")):
        got = cl.format_amount(amount, code)
        check(got == want, f"helpers: {amount} {code} shows as {want}", got)
    check(cl.format_amount(300, "thb", with_code=True) == "฿300.00 (THB)", "helpers: with the code",
          cl.format_amount(300, "thb", with_code=True))
    check([cl.prompt_amount(300, x) for x in ("mmk", "usd", "thb")] == ["Ks300", "$300.00", "฿300.00"]
          and cl.examples(500) == ["Ks500", "$500.00", "฿500.00"] and "never write the currency code" in cl.code_rule_text(),
          "helpers: the AI is shown no code beside a sign only one currency has", (cl.examples(500), cl.code_rule_text()))
    check(cl.prompt_amount(1000, "zzz") == "1,000.00 (ZZZ)", "helpers: ... an unknown code (no sign) is shown",
          cl.prompt_amount(1000, "zzz"))
    check(cl.format_amount(1000, "zzz") == "1,000.00", "helpers: an unknown code has no symbol and 2 decimals",
          cl.format_amount(1000, "zzz"))
    check(cl.round_amount(1000.6, "mmk") == 1001.0, "helpers: kyat round to whole", cl.round_amount(1000.6, "mmk"))
    check(cl.alias_map()["ks"] == "mmk" and cl.alias_map()["บาท"] == "thb" and cl.alias_map()["usd"] == "usd",
          "helpers: aliases and codes map to their code")
    check(cl.prompt_list() == '"mmk" (Ks), "usd" ($), "thb" (฿)', "helpers: the prompt list", cl.prompt_list())
    check(cl.name("mmk", "my") == "မြန်မာကျပ်" and cl.name("mmk") == "Myanmar Kyat" and cl.name("zzz") == "ZZZ",
          "helpers: names in both languages, the code when unknown")
    check(cl.is_active("usd") and not cl.is_active("zzz") and cl.get("THB").code == "thb" and cl.decimals("zzz") == 2
          and cl.symbol("zzz") == "", "helpers: get is case-insensitive, unknown codes have defaults")
    # Before the first load the built-in list answers (Review Focus 1): reset the cache to the built-ins.
    saved = cl._items
    try:
        cl._set([cl.CurrencyInfo("xts", "X", "Test Currency", None, 2, 9, True, ())])
        check(cl.get("thb") is None and cl.codes() == ("xts",), "helpers: a loaded list replaces the built-ins")
        cl._set([*cl.BUILT_IN, cl.CurrencyInfo("sgd", "$", "Singapore Dollar", None, 2, 9, False, ())])
        check(cl.examples(5) == ["Ks5", "$5.00 (USD)", "฿5.00", "$5.00 (SGD)"]
              and "only for USD, SGD" in cl.code_rule_text() and cl.format_amount(5, "usd") == "$5.00",
              "helpers: two currencies with one sign are shown to the AI with their codes, the others without",
              (cl.examples(5), cl.code_rule_text()))
        cl._reset()
        check(cl.get("thb").symbol == "฿" and cl.codes() == ("mmk", "usd", "thb")
              and cl.format_amount(1000, "mmk") == "Ks1,000",
              "helpers: before the first load the built-in list answers")

        import sql.currencies as currencies_db
        real = currencies_db.all_rows

        async def failing():
            raise RuntimeError("database down")
        cl._set([cl.CurrencyInfo("xts", "X", "Test Currency", None, 2, 9, True, ())])
        currencies_db.all_rows = failing
        try:
            try:
                asyncio.run(cl.load())
                raised = False
            except RuntimeError:
                raised = True
        finally:
            currencies_db.all_rows = real
        check(raised and cl.codes() == ("xts",), "helpers: a failing load keeps the current list", cl.codes())

        async def empty():
            return []
        cl._set([cl.CurrencyInfo("xts", "X", "Test Currency", None, 2, 9, True, ())])
        currencies_db.all_rows = empty
        try:
            try:
                asyncio.run(cl.load())
                empty_codes = cl.codes()
            except Exception as exc:  # noqa: BLE001 - a load that raises on an empty table is a BUG line, not a crash
                empty_codes = f"raised {exc!r}"
        finally:
            currencies_db.all_rows = real
        check(empty_codes == ("xts",), "helpers: an empty currency table keeps the current list", empty_codes)
    finally:
        cl._set(saved)
    check(cl.CurrencyNotAvailable("xts").code == "xts", "helpers: CurrencyNotAvailable carries its code")


def section_list():
    _migration()
    _downgrade_with_data()
    _notice_currencies()
    _kyat_sign()
    _endpoint()
    _reload()
    _helpers()


# ---------------------------------------------------------------------------------------------------------- rules
EN_MSG = "This currency is no longer available for new items."
MY_MSG = "ဤငွေကြေးကို အသစ်ထည့်ရန် မရနိုင်တော့ပါ။"


def _person(c, tag, made, name):
    """A registered, verified Plus person (a family can be made): {id, h, book}."""
    email = f"cur-{name.lower()}-{tag}@example.com"
    c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
    db.sql("UPDATE users SET is_verified = true WHERE email = %s", email)
    set_plan_sql(db.sql("SELECT id FROM users WHERE email = %s", email)[0]["id"], "plus", in_days(30))
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
    uid = db.sql("SELECT id FROM users WHERE email = %s", email)[0]["id"]
    made.append(uid)
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    return {"id": uid, "h": {"Authorization": f"Bearer {token}"}, "book": book}


def _hold_jobs(person, book):
    """Hold the stub's local-jobs tick for this person and book for the days around today (as test_repeats), so only
    this section's own runs make copies."""
    import local_jobs
    today = datetime.now().date()
    for job in local_jobs.LOCAL_JOBS:
        for offset in (-2, -1, 0, 1, 2):
            db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, done_at) VALUES (%s, %s, %s, now()) "
                   "ON CONFLICT DO NOTHING", job.id, person if job.subject == "person" else book,
                   today + timedelta(days=offset))


def _admin(c):
    import admin_utils
    from datetime import UTC
    email, pw = f"cur-admin-{uuid.uuid4().hex[:8]}@example.com", "cur-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": "cur admin", "email": email,
                          "password": admin_utils.get_password_hash(pw), "role": "admin",
                          "created_at": datetime.now(UTC), "last_login": None})
    r = c.post("/api/admin/login", json={"email": email, "password": pw})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}, aid


def _backend_async(fn):
    """Run backend code in this process (its DB engine binds to the loop: one asyncio.run per call). Its module caches
    are not the server's: it loads what it needs from the database first."""
    async def go():
        from sql import db as sqldb
        try:
            return await fn()
        finally:
            await sqldb.dispose_engine()
    return asyncio.run(go())


def _book_today(book_id):
    async def go():
        from tz_utils import local_today
        from user_zones import book_zone
        return local_today(await book_zone(book_id))
    return _backend_async(go)


def _run_job(book_id):
    """The book's repeats run (the recurring_transactions job) as of the book's today, with the currency list loaded."""
    async def go():
        import currency_list as cl
        import recurring_transaction_service as rts
        from tz_utils import local_today
        from user_zones import book_zone
        stubenv.patch_loaded_modules()
        await cl.load()
        zone = await book_zone(book_id)
        return await rts.recurring_for_book(book_id, local_today(zone), zone)
    return _backend_async(go)


def _in_process_amount(key, currency):
    """tunables.amount_for as this process reads the stored settings (and the list) from the database."""
    async def go():
        import currency_list as cl
        import tunables
        await cl.load()
        await tunables.load()
        return tunables.amount_for(key, currency)
    return _backend_async(go)


def _month_back(d):
    import calendar
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def _code(r):
    try:
        detail = r.json().get("detail")
    except ValueError:
        return None
    return detail.get("code") if isinstance(detail, dict) else None


def _msg(r):
    try:
        detail = r.json().get("detail")
    except ValueError:
        return None
    return detail.get("message") if isinstance(detail, dict) else None


def _count(sql, *args):
    return db.sql(sql, *args)[0]["n"]


def section_rules():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made, families, admins = [], [], []
    cwd = os.getcwd()
    groc = _cat(GROC)["id"]
    start_values = None
    refused = lambda r: r.status_code == 422 and _code(r) == "currency_not_available"  # noqa: E731

    def entry(h, currency, amount=10, when=None, account=None, repeat=None, extra=None):
        body = {"type": "outflow", "category_id": groc, "amount": amount, "currency": currency,
                "date": (when or datetime.now().replace(microsecond=0)).isoformat(), **(extra or {})}
        if account:
            body["account_id"] = account
        if repeat:
            body["recurrence"] = {"enabled": True, "config": repeat}
        return c.post("/api/transactions", headers=h, json=body)

    try:
        os.chdir(stubenv.BACKEND)
        # ---- set up: xts is in the list and switched on
        try:
            db.sql("DELETE FROM currencies WHERE code = 'xts'")
        except Exception:  # noqa: BLE001 - left in use by an earlier failed run: the insert below says so
            pass
        _wait_for_list(lambda d: "xts" not in d)
        db.sql("INSERT INTO currencies (code, symbol, name, name_my, decimals, position, active, aliases) "
               "VALUES ('xts', 'X', 'Test Currency', NULL, 2, 9, true, '{}') ON CONFLICT (code) DO NOTHING")
        ready = _wait_for_list(lambda d: "xts" in d and d["xts"]["active"] is True and d["xts"]["decimals"] == 2)
        check(ready is not None, "rules: setup, xts is in the server's list, switched on")
        a, b = _person(c, tag, made, "A"), _person(c, tag, made, "B")
        _hold_jobs(a["id"], a["book"])
        today = _book_today(a["book"])
        start = datetime.combine(today, dtime(10, 30))
        monthly = {"frequency": "monthly", "day_of_month": today.day}

        def account(h, name, currency):
            r = c.post("/api/accounts", headers=h, json={"name": name, "kind": "cash", "currency": currency,
                                                          "opening_balance": 0})
            return r.json().get("id") if r.status_code == 201 else None

        x1, x2, kyat = account(a["h"], "Xts one", "xts"), account(a["h"], "Xts two", "xts"), account(a["h"], "Kyat", "mmk")
        check(bool(x1 and x2 and kyat), "rules: setup, a person makes two xts accounts and a kyat one while xts is on")
        som = datetime.now().replace(day=1).date()
        r = c.post("/api/budgets", headers=a["h"], json={
            "name": "Xts budget", "period": "monthly", "start_date": som.isoformat(), "currency": "xts",
            "total_budget": 100, "category_budgets": [{"category_id": groc, "allocated_amount": 100}]})
        budget = r.json().get("id") if r.status_code == 200 else None
        check(bool(budget), "rules: setup, a budget in xts while it is on", (r.status_code, r.text[:200]))
        r = c.post("/api/goals", headers=a["h"], json={"name": "Xts goal", "target_amount": 100, "goal_type": "savings",
                                                        "currency": "xts"})
        goal = r.json().get("id") if r.status_code == 200 else None
        check(bool(goal), "rules: setup, a goal in xts while it is on", (r.status_code, r.text[:200]))
        r = entry(a["h"], "xts", 10, start, x1, monthly)
        rep_x1 = r.json().get("id") if r.status_code == 200 else None
        r = entry(a["h"], "xts", 11, start, x1, monthly)
        rep_x2 = r.json().get("id") if r.status_code == 200 else None
        r = entry(a["h"], "mmk", 1000, start, kyat, monthly)
        rep_mmk = r.json().get("id") if r.status_code == 200 else None
        r = entry(a["h"], "mmk", 2000, start, kyat)
        e_mmk = r.json().get("id") if r.status_code == 200 else None
        check(all((rep_x1, rep_x2, rep_mmk, e_mmk)), "rules: setup, two xts repeats, a kyat repeat and a kyat entry")
        ids_before = _count("SELECT count(*) AS n FROM transactions WHERE book_id = %s", a["book"])

        # ---- switch xts off
        db.sql("UPDATE currencies SET active = false WHERE code = 'xts'")
        off = _wait_for_list(lambda d: "xts" in d and d["xts"]["active"] is False)
        check(off is not None, "rules: xts shows as switched off in the server's list within 75 s")

        # ---- refused: 422 currency_not_available
        r = c.put("/api/auth/currency", headers=a["h"], json={"default_currency": "xts"})
        check(refused(r) and _msg(r) == EN_MSG, "rules: the default currency can't be set to a switched-off one, with the "
              "English message", (r.status_code, r.text[:200]))
        r = c.post("/api/accounts", headers=a["h"], json={"name": "Xts late", "kind": "cash", "currency": "xts",
                                                           "opening_balance": 0})
        check(refused(r), "rules: a new account in a switched-off currency is refused", (r.status_code, r.text[:200]))
        r = c.patch(f"/api/accounts/{kyat}", headers=a["h"], json={"currency": "xts"})
        check(refused(r), "rules: an account can't be changed to a switched-off currency", (r.status_code, r.text[:200]))
        r = c.post("/api/budgets", headers=a["h"], json={
            "name": "Xts late", "period": "monthly", "start_date": som.isoformat(), "currency": "xts",
            "total_budget": 100, "category_budgets": [{"category_id": groc, "allocated_amount": 100}]})
        check(refused(r), "rules: a new budget in a switched-off currency is refused", (r.status_code, r.text[:200]))
        r = c.post("/api/goals", headers=a["h"], json={"name": "Xts late", "target_amount": 100, "goal_type": "savings",
                                                        "currency": "xts"})
        check(refused(r), "rules: a new goal in a switched-off currency is refused", (r.status_code, r.text[:200]))
        r = entry(a["h"], "xts", 10, None, x1, monthly)
        check(refused(r), "rules: an entry that starts a repeat in a switched-off currency is refused",
              (r.status_code, r.text[:200]))
        r = c.post("/api/transactions/batch-create", headers=a["h"], json={"transactions": [{
            "type": "outflow", "category_id": groc, "amount": 5, "currency": "xts", "account_id": x1,
            "date": datetime.now().replace(microsecond=0).isoformat(),
            "recurrence": {"enabled": True, "config": monthly}}]})
        check(refused(r), "rules: a batch item that starts a repeat in a switched-off currency is refused",
              (r.status_code, r.text[:200]))
        check(_count("SELECT count(*) AS n FROM transactions WHERE book_id = %s", a["book"]) == ids_before,
              "rules: the refused entries wrote nothing")
        r = c.put(f"/api/transactions/{e_mmk}", headers=a["h"], json={"currency": "xts"})
        check(refused(r), "rules: a kyat entry can't be changed to a switched-off currency", (r.status_code, r.text[:200]))
        r = c.patch(f"/api/repeats/{rep_mmk}", headers=a["h"], json={"currency": "xts"})
        check(refused(r), "rules: a kyat repeat can't be changed to a switched-off currency", (r.status_code, r.text[:200]))
        admin_h, admin_id = _admin(c)
        admins.append(admin_id)
        r = c.put(f"/api/admin/users/{a['id']}/profile", headers=admin_h, json={"default_currency": "xts"})
        check(refused(r), "rules: an admin can't set a person's default currency to a switched-off one",
              (r.status_code, r.text[:200]))

        # ---- allowed: everything else in a switched-off currency works
        r = c.put(f"/api/budgets/{budget}", headers=a["h"], json={"name": "Xts budget renamed"})
        check(r.status_code == 200 and r.json().get("name") == "Xts budget renamed",
              "rules: the name of a budget in a switched-off currency can be changed", (r.status_code, r.text[:200]))
        r = c.put(f"/api/goals/{goal}", headers=a["h"], json={"name": "Xts goal renamed"})
        check(r.status_code == 200 and r.json().get("name") == "Xts goal renamed",
              "rules: the name of a goal in a switched-off currency can be changed", (r.status_code, r.text[:200]))
        r = entry(a["h"], "xts", 7)
        check(r.status_code == 200 and r.json().get("account_id") in (x1, x2),
              "rules: a new entry in a switched-off currency goes on the person's existing account in it",
              (r.status_code, r.text[:200]))
        r = c.post("/api/moves", headers=a["h"], json={"from_account_id": x1, "to_account_id": x2, "amount": 1,
                                                        "date": datetime.now().replace(microsecond=0).isoformat()})
        check(r.status_code in (200, 201), "rules: a move between two accounts in a switched-off currency works",
              (r.status_code, r.text[:200]))
        r = c.get("/api/budgets", headers=a["h"], params={"currency": "xts"})
        check(r.status_code == 200 and [x["id"] for x in r.json()] == [budget],
              "rules: the budgets of a switched-off currency can be listed", (r.status_code, r.text[:200]))
        db.sql("UPDATE repeats SET last_created_date = %s WHERE id = %s", _month_back(today), rep_x1)
        _run_job(a["book"])
        copies = db.sql("SELECT id FROM transactions WHERE repeat_id = %s AND id <> %s", rep_x1, rep_x1)
        check(len(copies) == 1, "rules: a repeat in a switched-off currency still makes its copy", copies)

        # ---- Review Focus 2: no account is opened on demand in a switched-off currency
        r = entry(b["h"], "xts", 10)
        check(refused(r) and _msg(r) == EN_MSG, "rules: Review Focus 2: an entry in a switched-off currency with no "
              "account of the person's in it is refused, in English", (r.status_code, r.text[:200]))
        check(_count("SELECT count(*) AS n FROM accounts WHERE book_id = %s AND currency = 'xts'", b["book"]) == 0,
              "rules: Review Focus 2: no account was opened for that person")
        fr = c.post("/api/family", headers=b["h"], json={"name": f"Cur fam {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", b["id"])
        if fam:
            families.append(fam[0]["id"])
            r = entry({**b["h"], "X-Book": "family"}, "xts", 10)
            check(refused(r), "rules: Review Focus 2: a family entry in a switched-off currency with no wallet is refused",
                  (r.status_code, r.text[:200]))
            check(_count("SELECT count(*) AS n FROM accounts WHERE book_id = %s AND currency = 'xts'", fam[0]["book"]) == 0,
                  "rules: Review Focus 2: no family wallet was opened")
        else:
            check(False, "rules: setup, a family", (fr.status_code, fr.text[:200]))

        # ---- the Myanmar message, and the unknown code
        r = c.put("/api/auth/language", headers=b["h"], json={"language": "my"})
        r = entry(b["h"], "xts", 10)
        check(refused(r) and _msg(r) == MY_MSG, "rules: a person whose language is Myanmar gets the Myanmar message "
              "(the account refusal)", (r.status_code, r.text[:200]))
        r = c.put("/api/auth/currency", headers=b["h"], json={"default_currency": "xts"})
        check(refused(r) and _msg(r) == MY_MSG, "rules: the Myanmar message on the default currency refusal too",
              (r.status_code, r.text[:200]))
        r = entry(a["h"], "zzz", 10)
        check(r.status_code == 422 and _code(r) is None, "rules: an unknown code on an entry is a validation 422",
              (r.status_code, r.text[:200]))
        r = c.get("/api/goals", headers=a["h"], params={"currency": "zzz"})
        check(r.status_code == 422 and _code(r) is None, "rules: an unknown code in a goals filter is a 422",
              (r.status_code, r.text[:200]))
        r = c.get("/api/budgets", headers=a["h"], params={"currency": "XTS "})
        check(r.status_code == 200, "rules: a code is trimmed and lowercased", (r.status_code, r.text[:200]))

        # ---- Numbers & times: amounts per currency of the list
        def tunables_state():
            return c.get("/api/admin/tunables", headers=admin_h).json()

        def put_amounts(key, value):
            return c.put("/api/admin/tunables", headers=admin_h,
                         json={"values": {key: value}, "version": tunables_state()["version"]})

        body = tunables_state()
        by_key = {s["key"]: s for s in body["settings"]}
        start_values = {k: s["value"] for k, s in by_key.items()}
        cur = by_key["large_expense_min"].get("currencies", [])
        check([x["code"] for x in cur][:3] == ["mmk", "usd", "thb"] and "xts" in [x["code"] for x in cur]
              and cur[0]["max"] == 100_000_000 and [x["max"] for x in cur if x["code"] == "xts"] == [None]
              and "currencies" not in by_key["trial_days"],
              "rules: the panel's amounts settings list every currency in order with its largest amount (null: none)", cur)
        r = put_amounts("large_expense_min", {"mmk": 200000})
        got = {s["key"]: s for s in r.json().get("settings", [])}.get("large_expense_min", {}).get("value") \
            if r.status_code == 200 else None
        check(r.status_code == 200 and got == {"mmk": 200000, "usd": 100, "thb": 2000},
              "rules: a partial amounts map saves and reads back merged over the default", (r.status_code, got))
        r = put_amounts("large_expense_min", {"zzz": 5})
        check(r.status_code == 422 and _code(r) == "settings_invalid",
              "rules: an amount for a code that is not in the list is 422 settings_invalid", (r.status_code, r.text[:200]))
        r = put_amounts("large_expense_min", {"usd": 100001})
        check(r.status_code == 422 and _code(r) == "settings_invalid",
              "rules: an amount above the currency's largest is still refused", (r.status_code, r.text[:200]))
        r = put_amounts("large_expense_min", {"xts": 999999999})
        got = {s["key"]: s for s in r.json().get("settings", [])}.get("large_expense_min", {}).get("value") \
            if r.status_code == 200 else None
        check(r.status_code == 200 and got and got.get("xts") == 999999999 and got.get("mmk") == 100000,
              "rules: a currency with no largest amount saves, 999999999", (r.status_code, got))
        check(_in_process_amount("large_expense_min", "xts") == 999999999,
              "rules: amount_for gives the xts amount")
        put_amounts("large_expense_min", {"xts": 100})
        db.sql("DELETE FROM notifications WHERE user_id = %s AND type = 'large_transaction'", a["id"])
        r = entry(a["h"], "xts", 5000)
        deadline, found = time.time() + 15, 0
        while time.time() < deadline and not found:
            found = _count("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND type = 'large_transaction'",
                           a["id"])
            time.sleep(1)
        check(r.status_code == 200 and found == 1, "rules: with an xts amount set, a large xts expense makes its notice",
              (r.status_code, found))
        put_amounts("large_expense_min", start_values["large_expense_min"])
        check(_in_process_amount("large_expense_min", "xts") is None,
              "rules: after removing the setting amount_for xts is None")
        db.sql("DELETE FROM notifications WHERE user_id = %s AND type = 'large_transaction'", a["id"])
        r = entry(a["h"], "xts", 5000)
        time.sleep(4)
        check(r.status_code == 200 and _count("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND "
                                              "type = 'large_transaction'", a["id"]) == 0,
              "rules: with no xts amount a large xts expense makes no large expense notice", r.status_code)

        # T5-S1: a partial map is in force merged over the default at once (no wait for the 60 s reload)
        r = put_amounts("large_expense_min", {"mmk": 200000, "usd": 100})
        got = {s["key"]: s for s in r.json().get("settings", [])}.get("large_expense_min", {}).get("value") \
            if r.status_code == 200 else None
        check(got == {"mmk": 200000, "usd": 100, "thb": 2000},
              "rules: the save answers with the partial amounts map merged over the default", got)
        db.sql("DELETE FROM notifications WHERE user_id = %s AND type = 'large_transaction'", a["id"])
        for _ in range(4):  # a little history: the bar is max(3 x the average, the minimum), the new entry counts in the average
            entry(a["h"], "thb", 10)
        db.sql("DELETE FROM notifications WHERE user_id = %s AND type = 'large_transaction'", a["id"])
        r = entry(a["h"], "thb", 20000)
        deadline, found = time.time() + 15, 0
        while time.time() < deadline and not found:
            found = _count("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND type = 'large_transaction'",
                           a["id"])
            time.sleep(1)
        check(r.status_code == 200 and found == 1,
              "rules: right after that save the thb large-expense check still uses the default 2000", (r.status_code, found))
        put_amounts("large_expense_min", start_values["large_expense_min"])

        # ---- Review Focus 3: a repeat with no account to put its copy on is skipped, the run goes on
        db.sql("UPDATE accounts SET archived_at = now() WHERE book_id = %s AND currency = 'xts'", a["book"])
        db.sql("UPDATE repeats SET last_created_date = %s WHERE id = ANY(%s)", _month_back(today), [rep_x2, rep_mmk])
        # CU-4/CU-5: the xts repeat is daily and three days behind: several copies are due, none can be placed
        db.sql("UPDATE repeats SET frequency = 'daily', day_of_month = NULL, last_created_date = %s WHERE id = %s",
               today - timedelta(days=3), rep_x2)
        import logging
        warned = []

        class _Grab(logging.Handler):
            def emit(self, record):
                warned.append(record.getMessage())
        rts_log = logging.getLogger("recurring_transaction_service")
        grab, old_level = _Grab(level=logging.WARNING), rts_log.level
        rts_log.addHandler(grab)
        rts_log.setLevel(logging.WARNING)
        try:
            _run_job(a["book"])
            crashed = None
        except Exception as e:  # noqa: BLE001
            crashed = f"{type(e).__name__}: {e}"
        finally:
            rts_log.removeHandler(grab)
            rts_log.setLevel(old_level)
        check(len([w for w in warned if rep_x2 in w]) == 1,
              "rules: CU-4/5: several missed copies of the unplaceable xts repeat give one warning in the run, not one "
              "per copy", [w for w in warned if rep_x2 in w])
        check(db.sql("SELECT last_created_date FROM repeats WHERE id = %s", rep_x2)[0]["last_created_date"]
              == today - timedelta(days=3), "rules: CU-4/5: ... and its pointer stays where it was (copies back-fill "
              "once an account exists)")
        check(crashed is None, "rules: Review Focus 3: the run with an unplaceable xts repeat does not crash", crashed)
        check(_count("SELECT count(*) AS n FROM transactions WHERE repeat_id = %s AND id <> %s", rep_x2, rep_x2) == 0,
              "rules: Review Focus 3: no copy is made for the xts repeat")
        check(db.sql("SELECT status FROM repeats WHERE id = %s", rep_x2)[0]["status"] == "active",
              "rules: Review Focus 3: the xts repeat stays active")
        check(_count("SELECT count(*) AS n FROM transactions WHERE repeat_id = %s AND id <> %s", rep_mmk, rep_mmk) == 1,
              "rules: Review Focus 3: the kyat repeat in the same run still makes its copy")
        check(_count("SELECT count(*) AS n FROM accounts WHERE book_id = %s AND currency = 'xts' AND archived_at IS NULL",
                     a["book"]) == 0, "rules: Review Focus 3: no account was opened for it")
    finally:
        os.chdir(cwd)
        try:
            if start_values is not None:
                hh, aid2 = _admin(c)
                admins.append(aid2)
                cur_v = c.get("/api/admin/tunables", headers=hh).json().get("version", 0)
                c.put("/api/admin/tunables", headers=hh, json={"values": {"large_expense_min": start_values[
                    "large_expense_min"]}, "version": cur_v})
        except Exception:  # noqa: BLE001
            pass
        try:
            if families:
                db.sql("DELETE FROM families WHERE id = ANY(%s)", families)
            if made:
                db.sql("DELETE FROM notifications WHERE user_id = ANY(%s)", made)
                db.sql("DELETE FROM users WHERE id = ANY(%s)", made)
            db.sql("DELETE FROM notifications WHERE currency = 'xts'")
            db.sql("DELETE FROM currencies WHERE code = 'xts'")
            if admins:
                db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", admins)
                db.sql("DELETE FROM admins WHERE id = ANY(%s)", admins)
        finally:
            import currency_list as cl
            cl._reset()
            _wait_for_list(lambda d: "xts" not in d)


# ---------------------------------------------------------------------------------------------------------- guard
GUARD_PATTERNS = ['"฿"', "'฿'", '== "mmk"', "== 'mmk'", '"K" if', '"Ks" if', '"USD" if',
                  '== "usd"', "== 'usd'", '== "thb"', "== 'thb'", '== "MMK"', '== "USD"']
GUARD_SKIP_FILES = {"currency_list.py", "generate_mock_data.py",  # the list itself; the mock-data script
                    "admin_routes.py"}  # business money (with money_*.py, plans/, sql/money.py, sql/plans.py)
GUARD_SKIP_DIRS = {"plans", "alembic"}


def section_guard():
    """No server code but the list knows a currency's symbol or kind: a line that spells one out is a BUG."""
    import glob
    root = stubenv.BACKEND
    files = glob.glob(os.path.join(root, "*.py")) + glob.glob(os.path.join(root, "*", "*.py"))
    scanned, hits = 0, []
    for path in sorted(files):
        rel = os.path.relpath(path, root).replace("\\", "/")
        parts = rel.split("/")
        if (parts[-1] in GUARD_SKIP_FILES or parts[-1].startswith("money_") or parts[0] in GUARD_SKIP_DIRS
                or rel in ("sql/money.py", "sql/plans.py")):
            continue
        scanned += 1
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                squeezed = re.sub(r"\s+", "", line).lower().replace("'", '"')  # case-, space- and quote-insensitive
                for pat in GUARD_PATTERNS:
                    if pat in line or re.sub(r"\s+", "", pat).lower().replace("'", '"') in squeezed:
                        hits.append(f"{rel}:{n}: {line.strip()[:90]}")
                        break
    check(scanned > 40, "guard: the scan reads the backend's modules", scanned)
    for hit in hits:
        check(False, "guard: a currency's symbol or kind is spelled out outside the list", hit)
    check(not hits, "guard: no module but the list spells out a currency symbol or kind")


# ----------------------------------------------------------------------------------------------------------- text
def section_text():
    """Text and amounts come from the list (Task 3): the one amount format in the notices, the reader's names for
    currencies, and the family breakdown's rounding at a currency's decimals."""
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made = []
    cwd = os.getcwd()
    groc = _cat(GROC)["id"]
    try:
        os.chdir(stubenv.BACKEND)
        db.sql("DELETE FROM currencies WHERE code = 'xts'")
        a = _person(c, tag, made, "T")
        _hold_jobs(a["id"], a["book"])
        today = _book_today(a["book"])

        def post(body):
            return c.post("/api/transactions", headers=a["h"], json={
                "type": "outflow", "category_id": groc, "date": datetime.now().replace(microsecond=0).isoformat(), **body})

        def notices(kind):
            return [r["message"] for r in db.sql("SELECT message FROM notifications WHERE user_id = %s AND type = %s",
                                                 a["id"], kind)]

        def wait_notice(kind):
            deadline = time.time() + 15
            while time.time() < deadline:
                got = notices(kind)
                if got:
                    return got
                time.sleep(1)
            return []

        # ---- a large kyat expense: Ks150,000, not 150,000 Ks
        for _ in range(5):  # a spending profile first: the bar is the larger of the setting and a multiple of the average
            post({"amount": 1000, "currency": "mmk"})
        r = post({"amount": 150000, "currency": "mmk"})
        got = wait_notice("large_transaction")
        check(r.status_code == 200 and len(got) == 1 and "Ks150,000" in got[0] and "150,000 K" not in got[0],
              "text: a large kyat expense's notice shows Ks150,000", (r.status_code, got))

        # ---- the repeat's "created" notice: Ks5,000 (no .00 for kyat)
        acct = c.post("/api/accounts", headers=a["h"], json={"name": "Kyat T", "kind": "cash", "currency": "mmk",
                                                              "opening_balance": 0}).json().get("id")
        start = datetime.combine(today, dtime(10, 30))
        r = c.post("/api/transactions", headers=a["h"], json={
            "type": "outflow", "category_id": groc, "amount": 5000, "currency": "mmk", "account_id": acct,
            "date": start.isoformat(),
            "recurrence": {"enabled": True, "config": {"frequency": "monthly", "day_of_month": today.day}}})
        rep = r.json().get("id") if r.status_code == 200 else None
        db.sql("UPDATE repeats SET last_created_date = %s WHERE id = %s", _month_back(today), rep)
        _run_job(a["book"])
        got = notices("recurring_transaction_created")
        check(len(got) == 1 and "Ks5,000 " in got[0] and "5,000.00" not in got[0] and "5000.00" not in got[0],
              "text: a kyat repeat's created notice shows Ks5,000", got)

        # ---- the reader's names for currencies come from the list
        async def named():
            import currency_list as cl
            import transaction_routes as tr
            await cl.load()
            return (tr._named_currency("Ks"), tr._named_currency("SGD"), tr._named_currency("฿"),
                    tr._named_currency(" "), tr._named_currency("USD"), hasattr(tr, "_CURRENCY_ALIASES"),
                    tr._currency_rules("mmk"))
        ks, sgd, baht, blank, usd, old, rules = _backend_async(named)
        check(ks == "mmk" and sgd is None and baht == "thb" and blank == "" and usd == "usd",
              "text: _named_currency reads the list's aliases (Ks -> mmk, SGD -> None)", (ks, sgd, baht, blank, usd))
        check(not old, "text: the reader's own alias table is gone")
        check('"mmk" (Ks), "usd" ($), "thb" (฿)' in rules and "no decimals" not in rules,
              "text: the reader's currency sentence is built from the list", rules[:200])

        # ---- an amount in an AI context is in the one format: kyat has no .00 (weekly/custom share this block)
        import insights_service as isv
        goal = {"name": "G", "status": "active", "current_amount": 1000, "target_amount": 5000, "currency": "mmk"}
        ctx = isv.goals_budgets_context([goal, {**goal, "currency": "usd", "name": "U"}], [])
        check("G: Ks1,000 / Ks5,000 (" in ctx and ".00" not in ctx.split("USD")[0] and "U: $1,000.00 / $5,000.00" in ctx,
              "text: a kyat amount in an insight context has no .00 (a dollar amount has cents)", ctx)

        # ---- the family breakdown rounds at the currency's decimals (xts: 1)
        db.sql("INSERT INTO currencies (code, symbol, name, name_my, decimals, position, active, aliases) "
               "VALUES ('xts', 'X', 'Test Currency', NULL, 1, 9, true, '{}') ON CONFLICT (code) DO NOTHING")
        ready = _wait_for_list(lambda d: "xts" in d and d["xts"]["decimals"] == 1)
        check(ready is not None, "text: setup, xts (1 decimal) is in the server's list")

        async def breakdown():
            import currency_list as cl
            from families import breakdown as bd
            await cl.load()
            members = [{"id": "m1", "display_name": "One", "status": "active"},
                       {"id": "m2", "display_name": "Two", "status": "active"}]
            shares = [{"id": "e1", "amount": 1.25, "member_id": "m1"}, {"id": "e1", "amount": 1.25, "member_id": "m2"}]
            return (bd.compute("xts", shares, members), bd.compute("usd", shares, members),
                    bd.compute("mmk", shares, members))
        xts, usd, mmk = _backend_async(breakdown)
        check(xts["total_spent"] == 1.3 and [r["amount"] for r in xts["rows"]] == [0.7, 0.6],
              "text: a family breakdown in xts rounds to 1 place", xts)
        check(usd["total_spent"] == 1.25 and mmk["total_spent"] == 1.0, "text: usd rounds to 2 places, mmk to none",
              (usd, mmk))
    finally:
        os.chdir(cwd)
        try:
            if made:
                db.sql("DELETE FROM notifications WHERE user_id = ANY(%s)", made)
                db.sql("DELETE FROM users WHERE id = ANY(%s)", made)
            db.sql("DELETE FROM currencies WHERE code = 'xts'")
        finally:
            import currency_list as cl
            cl._reset()
            _wait_for_list(lambda d: "xts" not in d)


# -------------------------------------------------------------------------------------------------------- notices
REV_NOTICE_BEFORE = "e8a2c4f6b1d3"  # the revision the notification_label migration revises


def section_notices():
    """notifications.goal_name became category_id and label (Task 4): the migration's split and its round trip, the
    API's fields, and the unusual-spending dedupe on category_id."""
    import httpx
    import test_plans as t  # noqa: E402  (alembic helper)
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made = []
    cwd = os.getcwd()
    cats = db.sql("SELECT id FROM categories WHERE parent_id IS NULL ORDER BY position LIMIT 2")
    real_a, real_b = cats[0]["id"], cats[1]["id"]
    try:
        os.chdir(stubenv.BACKEND)
        a = _person(c, tag, made, "N")
        uid = a["id"]
        ids = {k: str(uuid.uuid4()) for k in "abcdef"}
        want_before = {"a": real_a, "b": real_b, "c": "rent", "d": real_a, "e": "Home", "f": None}
        types = {"a": "unusual_spending", "b": "payment_reminder", "c": "payment_reminder", "d": "goal_progress",
                 "e": "family_invite", "f": "goal_achieved"}
        ok1, out1 = t.alembic("downgrade", REV_NOTICE_BEFORE)
        check(ok1, "notices: downgrade to the revision before", out1)
        try:
            cols = {r["column_name"] for r in db.sql(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'notifications'")}
            check("goal_name" in cols and "label" not in cols and "category_id" not in cols,
                  "notices: after the downgrade the table has goal_name, not label and category_id", sorted(cols))
            for k, i in ids.items():
                _insert("notifications", id=i, user_id=uid, type=types[k], goal_name=want_before[k])
        finally:
            ok2, out2 = t.alembic("upgrade", "head")
        check(ok2, "notices: upgrade to head with the six notices", out2)

        def rows():
            got = {r["id"]: r for r in db.sql("SELECT * FROM notifications WHERE user_id = %s", uid)}
            return {k: (got[i]["category_id"], got[i]["label"]) for k, i in ids.items()}
        got = rows()
        want = {"a": (real_a, None), "b": (real_b, None), "c": (None, "rent"), "d": (None, real_a),
                "e": (None, "Home"), "f": (None, None)}
        check(got == want,
              "notices: a and b (category notices keyed by a category id) get category_id; c, d (a goal notice) and e "
              "get label; f has neither", got)
        cols = {r["column_name"] for r in db.sql(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'notifications'")}
        check("goal_name" not in cols and {"label", "category_id"} <= cols, "notices: goal_name is gone", sorted(cols))
        fks = {r["conname"] for r in db.sql(
            "SELECT conname FROM pg_constraint WHERE contype = 'f' AND conrelid = 'notifications'::regclass")}
        check("fk_notifications_category_id_categories" in fks, "notices: category_id is a foreign key to categories",
              sorted(fks))

        # ---- the round trip gives goal_name back
        ok3, out3 = t.alembic("downgrade", REV_NOTICE_BEFORE)
        try:
            back = {r["id"]: r["goal_name"] for r in db.sql("SELECT id, goal_name FROM notifications WHERE user_id = %s",
                                                             uid)}
            check(ok3 and {k: back.get(i) for k, i in ids.items()} == want_before,
                  "notices: the downgrade gives goal_name back, equal to the original values for a to f",
                  (out3[-200:], back))
        finally:
            ok4, out4 = t.alembic("upgrade", "head")
        check(ok4 and rows() == want, "notices: upgrading again gives the same split", (out4[-200:], rows()))

        # ---- the API: label is the category's current English name, category_id its id, no goal_name key
        r = c.get("/api/notifications", headers=a["h"], params={"limit": 100})
        items = r.json() if r.status_code == 200 else []
        by_id = {i["id"]: i for i in items}
        name_a = db.sql("SELECT name FROM categories WHERE id = %s", real_a)[0]["name"]
        ia, ie = by_id.get(ids["a"], {}), by_id.get(ids["e"], {})
        check(ia.get("label") == name_a and ia.get("category_id") == real_a,
              "notices: the API shows notice a's label as the category's English name, and its category_id",
              (name_a, ia))
        check(ie.get("label") == "Home" and ie.get("category_id") is None,
              "notices: a family-invite notice shows its label and no category_id", ie)
        check(items and not any("goal_name" in i for i in items), "notices: no API item has a goal_name key")

        # ---- create_notification refuses a stale goal_name caller
        async def stale():
            import notification_service as ns
            try:
                await ns.create_notification(uid, "goal_achieved", "T", "M", goal_name="x")
            except TypeError:
                return "TypeError"
            return "accepted"
        check(_backend_async(stale) == "TypeError", "notices: create_notification takes no goal_name any more")

        # ---- dedupe: two unusual-spending runs on one main category and week make one notice
        groc = _cat(GROC)
        main_id = groc["parent_id"]
        acc = str(uuid.uuid4())
        _insert("accounts", id=acc, book_id=a["book"], kind="cash", name="Cash N", currency="usd")
        now = datetime.now().replace(microsecond=0)
        for back, amount in ((15, 10), (17, 10), (19, 10), (21, 10), (23, 10), (1, 900)):
            _insert("transactions", id=str(uuid.uuid4()), book_id=a["book"], type="outflow", category_id=groc["id"],
                    amount=Decimal(amount), currency="usd", date=now - timedelta(days=back), account_id=acc)
        db.sql("DELETE FROM notifications WHERE user_id = %s", uid)

        async def analyse():
            import currency_list as cl
            import notification_service as ns
            import tunables
            stubenv.patch_loaded_modules()
            await cl.load()
            await tunables.load()
            await ns.analyze_unusual_spending(a["book"])
            await ns.analyze_unusual_spending(a["book"])
        _backend_async(analyse)
        got = db.sql("SELECT category_id, label FROM notifications WHERE user_id = %s AND type = 'unusual_spending'", uid)
        check(len(got) == 1 and got[0]["category_id"] == main_id and got[0]["label"] is None,
              "notices: two unusual-spending runs on one main category and week make one notice, keyed by category_id",
              got)
    finally:
        os.chdir(cwd)
        t.alembic("upgrade", "head")
        if made:
            db.sql("DELETE FROM notifications WHERE user_id = ANY(%s)", made)
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


SECTIONS = {"list": section_list, "rules": section_rules, "guard": section_guard, "text": section_text,
            "notices": section_notices}

def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        SECTIONS[name]()
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
