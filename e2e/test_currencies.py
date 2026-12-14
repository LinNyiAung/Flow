"""Currencies e2e (docs/superpowers/specs/2026-12-14-currencies-design.md). One function per section, called from main()
(or only the sections named on the command line).

Sections:
  list -- the currencies table and the server list (Task 1): the migration down and up (the table, its three seed rows,
    the six checks replaced by seven foreign keys, an unknown code refused), a downgrade and upgrade with rows in each
    currency, GET /api/currencies (public, position order, no aliases), the 60 s reload of a row added to the table, and
    the formatting helpers of backend/currency_list.py.

Every section that inserts the test currency `xts` removes it (and what uses it) before it ends.
"""
import asyncio
import os
import sys
import time
import uuid
from datetime import date, datetime
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

import httpx  # noqa: E402

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"

REV_BEFORE = "d7f1b3a5e9c2"  # the revision the currencies migration revises
GROC = "outflow:food_daily_living/groceries"
SEED_ROWS = [
    ("mmk", "K", "Myanmar Kyat", "မြန်မာကျပ်", 0, 1, True, ["k", "ks", "kyat", "kyats", "ကျပ်"]),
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
    want = {f"fk_{tbl}_{col}_currencies" for tbl, col in CHECKED + [("notifications", "currency")]}
    check(fks == want, "migration: the seven foreign keys to currencies.code", sorted(fks ^ want))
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
        db.sql("INSERT INTO currencies (code, symbol, name, name_my, decimals, position, active, aliases) "
               "VALUES ('xts', 'X', 'Test Currency', NULL, 2, 9, false, '{}')")
        found = None
        deadline = time.time() + 75
        while time.time() < deadline:
            found = next((i for i in _get_list().json()["items"] if i["code"] == "xts"), None)
            if found:
                break
            time.sleep(3)
        check(found is not None and found["active"] is False and found["name_my"] is None,
              "reload: a row added to the table shows in the list within 75 s, switched off, with no Myanmar name", found)
    finally:
        db.sql("DELETE FROM currencies WHERE code = 'xts'")


def _helpers():
    import currency_list as cl
    check(cl.format_amount(1000, "mmk") == "K1,000", "helpers: 1000 kyat is K1,000", cl.format_amount(1000, "mmk"))
    check(cl.format_amount(12.5, "usd") == "$12.50", "helpers: 12.5 dollars is $12.50", cl.format_amount(12.5, "usd"))
    check(cl.format_amount(-1000, "mmk") == "-K1,000", "helpers: a negative is -K1,000", cl.format_amount(-1000, "mmk"))
    check(cl.format_amount(300, "thb", with_code=True) == "฿300.00 (THB)", "helpers: with the code",
          cl.format_amount(300, "thb", with_code=True))
    check(cl.format_amount(1000, "zzz") == "1,000.00", "helpers: an unknown code has no symbol and 2 decimals",
          cl.format_amount(1000, "zzz"))
    check(cl.round_amount(1000.6, "mmk") == 1001.0, "helpers: kyat round to whole", cl.round_amount(1000.6, "mmk"))
    check(cl.alias_map()["ks"] == "mmk" and cl.alias_map()["บาท"] == "thb" and cl.alias_map()["usd"] == "usd",
          "helpers: aliases and codes map to their code")
    check(cl.prompt_list() == '"mmk" (K), "usd" ($), "thb" (฿)', "helpers: the prompt list", cl.prompt_list())
    check(cl.name("mmk", "my") == "မြန်မာကျပ်" and cl.name("mmk") == "Myanmar Kyat" and cl.name("zzz") == "ZZZ",
          "helpers: names in both languages, the code when unknown")
    check(cl.is_active("usd") and not cl.is_active("zzz") and cl.get("THB").code == "thb" and cl.decimals("zzz") == 2
          and cl.symbol("zzz") == "", "helpers: get is case-insensitive, unknown codes have defaults")
    # Before the first load the built-in list answers (Review Focus 1): reset the cache to the built-ins.
    saved = cl._items
    try:
        cl._set([cl.CurrencyInfo("xts", "X", "Test Currency", None, 2, 9, True, ())])
        check(cl.get("thb") is None and cl.codes() == ("xts",), "helpers: a loaded list replaces the built-ins")
        cl._reset()
        check(cl.get("thb").symbol == "฿" and cl.codes() == ("mmk", "usd", "thb")
              and cl.format_amount(1000, "mmk") == "K1,000",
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
    finally:
        cl._set(saved)
    check(cl.CurrencyNotAvailable("xts").code == "xts", "helpers: CurrencyNotAvailable carries its code")


def section_list():
    _migration()
    _downgrade_with_data()
    _notice_currencies()
    _endpoint()
    _reload()
    _helpers()


SECTIONS = {"list": section_list}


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
