"""Budget categories e2e: a budget line stores its main and sub category in separate columns. One function per
section, called from main() (or only the sections named on the command line).

Sections:
  migration -- the budget sub-category migration on a database seeded in the old shape ("Main - Sub" in
    main_category): upgrade splits on the first " - " (amounts unchanged), downgrade rejoins the original texts, and
    up again splits again (Task 1).
  api -- through the API: create keeps sub_category, the old "Main - Sub" main_category gets 422 on create and PUT,
    a blank sub is stored as NULL, a GET's category_budgets PUT back as-is is accepted, and a PUT keys each line's
    stored spend on (main, sub) so a main line and its own sub line keep their own spent values (Task 1). Needs the
    stub server on 127.0.0.1:8765.
  parity -- spending, totals, alerts, AI and rollover read (main, sub) lines exactly as the old "Main - Sub" texts
    did: a main line counts every sub of its main and a sub line only its own (a purchase in both counts once toward
    total_spent), the default total skips a sub line whose main has its own line, a sub line's alert names it
    'Main - Sub', the AI's "Main - Sub" answer is split into (main, sub), and the non-AI rollover copies keep the sub
    (Task 2). Needs the stub server on 127.0.0.1:8765.
  names -- what a renewed budget is called: "December spending" is followed by "January spending", and a name that isn't
    clearly the month's is kept. Needs the stub server on 127.0.0.1:8765.
"""
import os
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import set_plan_sql, in_days  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0

BEFORE_SUB = "d846defddc6e"  # the revision the budget sub-category migration revises
REV_BUDGET_SUB = "b4c7576d96c6"  # the budget sub-category migration
BASE = "http://127.0.0.1:8765"

# Two real seeded outflow sub-categories of different mains (backend/database.py).
MAIN1, SUB1 = "Food & Daily Living", "Groceries"
MAIN2, SUB2 = "Transportation", "Fuel"


def _line_ids(main_key, sub_key=None):
    """{"category_id", "main_category_id"} of a budget line on the seeded category with these keys (a main-only line when
    sub_key is None): the ids a budget line carries since budgets are stored by category id."""
    main = db.sql("SELECT id FROM categories WHERE key = %s", main_key)[0]["id"]
    sub = db.sql("SELECT id FROM categories WHERE key = %s", sub_key)[0]["id"] if sub_key else main
    return {"category_id": sub, "main_category_id": main}


K_MAIN1, K_SUB1 = "outflow:food_daily_living", "outflow:food_daily_living/groceries"
K_MAIN2, K_SUB2 = "outflow:transportation", "outflow:transportation/fuel"


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _columns(table):
    rows = db.sql("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                  table)
    return {r["column_name"] for r in rows}


def _backend_async(coro_fn):
    """Run backend async code (its DB engine binds to the loop, so one asyncio.run per call and a fresh engine)."""
    import asyncio

    async def go():
        from sql import db as sqldb
        try:
            return await coro_fn()
        finally:
            await sqldb.dispose_engine()
    return asyncio.run(go())


# ------------------------------------------------------------------------------------------------------- migration
def _seed_person(tag):
    """A person and their personal book, inserted with raw SQL (the shape is the same before and after the budget
    migration) -> (user id, book id)."""
    uid, book = f"bc-{tag}", str(uuid.uuid4())
    db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'BC', %s, 'x')", uid, f"bc-{tag}@example.com")
    db.sql("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s)", book, uid)
    return uid, book


def _stored_lines(budget_id):
    """A budget's stored lines in order, with the names read through the category they point at (a main-only line
    has sub_category None); only for a database at the category-ids revision or later."""
    return db.sql("SELECT COALESCE(p.name, c.name) AS main_category, CASE WHEN p.id IS NOT NULL THEN c.name END AS "
                  "sub_category, a.allocated_amount "
                  "FROM budget_allocations a JOIN categories c ON c.id = a.category_id "
                  "LEFT JOIN categories p ON p.id = c.parent_id WHERE a.budget_id = %s ORDER BY a.position", budget_id)


def _allocs(budget_id):
    cols = _columns("budget_allocations")
    if "main_category" not in cols:  # at head: names come from the categories
        return [(r["main_category"], r["sub_category"], r["allocated_amount"]) for r in _stored_lines(budget_id)]
    sub = "sub_category" if "sub_category" in cols else "NULL AS sub_category"
    return [(r["main_category"], r["sub_category"], r["allocated_amount"])
            for r in db.sql(f"SELECT main_category, {sub}, allocated_amount FROM budget_allocations "
                            "WHERE budget_id = %s ORDER BY position", budget_id)]


def section_migration():
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402

    head = head_revision()
    tag = uuid.uuid4().hex[:8]
    budget_id = str(uuid.uuid4())
    uid = None
    old_texts = [f"{MAIN1} - {SUB1}", MAIN2]
    amounts = [Decimal("120.50"), Decimal("80.00")]
    split = [(MAIN1, SUB1, amounts[0]), (MAIN2, None, amounts[1])]
    with t.connect() as conn:
        check(t.current_revision(conn) == head, "migration: the e2e database starts at head", t.current_revision(conn))
    try:
        ok, out = t.alembic("downgrade", BEFORE_SUB)
        check(ok, f"migration: downgrade to {BEFORE_SUB} runs", out)
        if not ok:
            return
        check("sub_category" not in _columns("budget_allocations"),
              "migration: after the downgrade budget_allocations has no sub_category column")
        uid, book = _seed_person(tag)
        db.sql("INSERT INTO budgets (id, book_id, name, period, currency, start_date, end_date, total_budget, status) "
               "VALUES (%s, %s, 'BC', 'monthly', 'usd', now(), now() + interval '30 days', 200, 'active')", budget_id, book)
        for pos, (text, amt) in enumerate(zip(old_texts, amounts)):
            db.sql("INSERT INTO budget_allocations (budget_id, position, main_category, allocated_amount) "
                   "VALUES (%s, %s, %s, %s)", budget_id, pos, text, amt)

        # ---- up
        ok, out = t.alembic("upgrade", "head")
        check(ok, "migration: upgrade head runs on the seeded old shape", out)
        if not ok:
            return
        got = _allocs(budget_id)
        check(got == split, "migration: upgrade splits 'Main - Sub' into (main, sub), a main-only line gets sub NULL, "
                            "amounts unchanged", (got, split))

        # ---- down: the original texts come back
        ok, out = t.alembic("downgrade", BEFORE_SUB)
        check(ok, "migration: downgrade runs on the migrated data", out)
        if not ok:
            return
        check("sub_category" not in _columns("budget_allocations"),
              "migration: downgrade drops budget_allocations.sub_category")
        got = [(m, a) for m, _, a in _allocs(budget_id)]
        check(got == list(zip(old_texts, amounts)), "migration: downgrade rejoins the original 'Main - Sub' texts",
              (got, list(zip(old_texts, amounts))))

        # ---- up again (to this migration's own revision id)
        ok, out = t.alembic("upgrade", REV_BUDGET_SUB)
        check(ok, f"migration: upgrade to {REV_BUDGET_SUB} runs again", out)
        if ok:
            got = _allocs(budget_id)
            check(got == split, "migration: upgrade again splits the lines again", (got, split))
    finally:
        ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "migration: the e2e database is left at head", out)
        if uid:
            db.sql("DELETE FROM users WHERE id = %s", uid)  # cascades to the book, the budget and its lines


# ------------------------------------------------------------------------------------------------------------- api
def _register(c, tag, made, name, plan="plus"):
    """A verified account on `plan` registered through the API -> {"id", "h", "book"}; its id is added to `made`."""
    email = f"bc-{name.lower()}-{tag}@example.com"
    r = c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
    if r.status_code != 200:
        check(False, f"register {name}", f"{r.status_code} {r.text[:200]}")
        return None
    uid = db.sql("SELECT id FROM users WHERE email = %s", email)[0]["id"]
    made.append(uid)
    db.sql("UPDATE users SET is_verified = true WHERE id = %s", uid)
    set_plan_sql(uid, plan, in_days(30))
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json().get("access_token")
    book = (db.sql("SELECT id FROM books WHERE person_id = %s", uid) or [{}])[0].get("id")
    return {"id": uid, "h": {"Authorization": f"Bearer {token}"}, "book": book}


def _lines(body):
    return [(x.get("main_category"), x.get("sub_category"), x.get("allocated_amount"))
            for x in (body or {}).get("category_budgets") or []]


def _som(book):
    """Midnight (UTC-marked) of the first of the month on the book's own calendar: the server decides active/upcoming on
    the book's day, which near a month boundary is not the test machine's day."""
    from tz_utils import local_today, zone_for
    rows = db.sql("SELECT u.timezone FROM books b JOIN users u ON u.id = b.person_id WHERE b.id = %s", book)
    first = local_today(zone_for(rows[0]["timezone"] if rows else None)).replace(day=1)
    return datetime(first.year, first.month, 1, tzinfo=UTC)


def section_api():
    import httpx

    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made = []

    def create(lines, total=150, name="BC"):
        return c.post("/api/budgets", headers=P["h"], json={
            "name": name, "period": "monthly", "start_date": _som(P["book"]).isoformat(), "currency": "usd",
            "total_budget": total, "category_budgets": lines})

    try:
        P = _register(c, tag, made, "Cats")
        if P is None:
            return

        # ---- create keeps sub
        r = create([{"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 100},
                    {"main_category": MAIN2, "sub_category": None, "allocated_amount": 50}])
        want = [(MAIN1, SUB1, 100), (MAIN2, None, 50)]
        body = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and _lines(body) == want,
              "create keeps sub: the POST response has main_category / sub_category per line", (r.status_code, r.text[:300]))
        bid = body.get("id")
        g = c.get(f"/api/budgets/{bid}", headers=P["h"]) if bid else None
        check(g is not None and g.status_code == 200 and _lines(g.json()) == want,
              "create keeps sub: a GET returns the same main_category / sub_category",
              g.text[:300] if g is not None else "no budget")
        stored = _stored_lines(bid) if bid else []
        check([(s["main_category"], s["sub_category"]) for s in stored] == [(MAIN1, SUB1), (MAIN2, None)],
              "create keeps sub: the stored rows point at the main's and the sub's category", stored)

        # ---- old format refused
        r = create([{"main_category": f"{MAIN1} - {SUB1}", "allocated_amount": 100}])
        check(r.status_code == 422, "old format refused: POST with main_category 'Main - Sub' gets 422",
              (r.status_code, r.text[:200]))
        if bid:
            r = c.put(f"/api/budgets/{bid}", headers=P["h"],
                      json={"category_budgets": [{"main_category": f"{MAIN1} - {SUB1}", "allocated_amount": 100}]})
            check(r.status_code == 422, "old format refused: PUT with main_category 'Main - Sub' gets 422",
                  (r.status_code, r.text[:200]))

        # ---- blank sub is null
        r = create([{"main_category": MAIN1, "sub_category": "", "allocated_amount": 70},
                    {"main_category": MAIN2, "sub_category": "   ", "allocated_amount": 30}], total=100, name="BC blank")
        body = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and _lines(body) == [(MAIN1, None, 70), (MAIN2, None, 30)],
              "blank sub is null: a blank sub_category is returned as null", (r.status_code, r.text[:300]))
        blank_id = body.get("id")
        stored = _stored_lines(blank_id) if blank_id else []
        check(len(stored) == 2 and all(s["sub_category"] is None for s in stored),
              "blank sub is null: a blank sub_category is stored as a main-only line", stored)

        r = create([{"main_category": MAIN1, "sub_category": f"  {SUB1}  ", "allocated_amount": 40}], total=40,
                   name="BC padded")
        padded = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and _lines(padded) == [(MAIN1, SUB1, 40)],
              "blank sub is null: a padded sub_category is stripped", (r.status_code, r.text[:300]))

        # ---- GET round-trips
        if bid:
            got = c.get(f"/api/budgets/{bid}", headers=P["h"]).json()
            r = c.put(f"/api/budgets/{bid}", headers=P["h"], json={"category_budgets": got.get("category_budgets")})
            check(r.status_code == 200 and _lines(r.json()) == want,
                  "GET round-trips: PUT with a GET's category_budgets array gets 200 and keeps the lines",
                  (r.status_code, r.text[:300]))

        # ---- PUT returns each line's computed spent
        _put_returns_each_lines_spent(c, create, P)
    finally:
        if made:
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


def _put_returns_each_lines_spent(c, create, P):
    """A main line and its own sub line share main_category: the PUT's response must carry each line's own spent,
    percentage and exceeded, worked out from the entries for its new allocation (no collision on main_category)."""
    r = create([{"main_category": MAIN1, "sub_category": None, "allocated_amount": 300},
                {"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 100}], total=300, name="BC spent")
    bid = (r.json() if r.status_code == 200 else {}).get("id")
    check(bool(bid), "PUT returns each line's spent: the budget with a main line and its own sub line is created",
          (r.status_code, r.text[:200]))
    if not bid:
        return
    # Entries (SQL): Groceries 120 and Restaurants 30. The main line (all of Food) counts 150, the sub line 120.
    acct = c.post("/api/accounts", headers=P["h"],
                  json={"name": "BC cash", "kind": "cash", "currency": "usd", "opening_balance": 0}).json()["id"]
    when = _som(P["book"]).replace(day=2, hour=12, tzinfo=None)  # the budget's month: the book's, not UTC's
    for key, amount in ((K_SUB1, 120), ("outflow:food_daily_living/restaurants", 30)):
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'outflow', (SELECT id FROM categories WHERE key = %s), %s, 'usd', %s, %s)",
               str(uuid.uuid4()), P["book"], key, Decimal(amount), when, acct)
    # Changed allocations, and the sub line first: the order must not matter either. A client-sent spent is ignored.
    r = c.put(f"/api/budgets/{bid}", headers=P["h"], json={"category_budgets": [
        {"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 150, "spent_amount": 999},
        {"main_category": MAIN1, "sub_category": None, "allocated_amount": 400}]})
    lines = (r.json() if r.status_code == 200 else {}).get("category_budgets") or []
    got = {x["sub_category"]: (x["allocated_amount"], x["spent_amount"], x["percentage_used"], x["is_exceeded"])
           for x in lines}
    want = {SUB1: (150, 120, 80.0, False), None: (400, 150, 37.5, False)}
    check(r.status_code == 200 and got == want,
          "PUT returns each line's spent: the main line (150 of 400) and its sub line (120 of 150) each carry their own "
          "spent / percentage / exceeded, worked out for the changed allocations", (r.status_code, got, want))


# ---------------------------------------------------------------------------------------------------------- parity
def _line_spent(c, P, budget_id):
    """{(main, sub): spent} of a budget's lines, as read through the API (worked out from the entries)."""
    lines = c.get(f"/api/budgets/{budget_id}", headers=P["h"]).json().get("category_budgets") or []
    return {(x["main_category"], x["sub_category"]): x["spent_amount"] for x in lines}


def section_parity():
    import httpx

    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made = []
    other1, other2 = "Restaurants", "Taxi"  # another seeded sub of MAIN1 / MAIN2
    lines = [{"main_category": MAIN1, "sub_category": None, "allocated_amount": 300},
             {"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 100},
             {"main_category": MAIN2, "sub_category": SUB2, "allocated_amount": 50}]
    _ai_answer_split()  # in-process, no account needed
    _rollover_context_labels()
    try:
        P = _register(c, tag, made, "Parity")
        if P is None:
            return
        som = _som(P["book"])

        def tx(main, sub, amount):
            r = c.post("/api/transactions", headers=P["h"], json={
                "type": "outflow", "main_category": main, "sub_category": sub, "amount": amount, "currency": "usd",
                "date": som.replace(hour=12, tzinfo=None).isoformat(),  # the budget's month: the book's, not UTC's
                "description": "bc parity"})
            check(r.status_code == 200, f"parity: outflow {main}/{sub} {amount} is added", (r.status_code, r.text[:200]))

        name = "BC parity"
        r = c.post("/api/budgets", headers=P["h"], json={
            "name": name, "period": "monthly", "start_date": som.isoformat(), "currency": "usd",
            "total_budget": 1000, "category_budgets": lines})
        bid = (r.json() if r.status_code == 200 else {}).get("id")
        check(bool(bid), "parity: the budget with a main line, its own sub line and another main's sub line is created",
              (r.status_code, r.text[:200]))
        if not bid:
            return

        # ---- spent per line
        for main, sub, amount in ((MAIN1, SUB1, 40), (MAIN1, other1, 20), (MAIN2, SUB2, 10), (MAIN2, other2, 5)):
            tx(main, sub, amount)
        r = c.post(f"/api/budgets/{bid}/refresh", headers=P["h"])
        check(r.status_code == 200, "spent per line: refresh answers 200", (r.status_code, r.text[:200]))
        got = _line_spent(c, P, bid)
        want = {(MAIN1, None): 60.0, (MAIN1, SUB1): 40.0, (MAIN2, SUB2): 10.0}
        check(got == want, "spent per line: a main line counts every sub of its main, a sub line only its own sub",
              (got, want))
        b = c.get(f"/api/budgets/{bid}", headers=P["h"]).json()
        check(abs((b.get("total_spent") or 0) - 70) < 1e-9,
              "spent per line: total_spent is 70 (a purchase in a main line and its sub line counts once; an "
              "untracked sub of a sub-only main counts nothing)", b.get("total_spent"))

        # ---- default total
        import budget_service as bs
        with_ids = [{**x, **_line_ids(K_MAIN1 if x["main_category"] == MAIN1 else K_MAIN2,
                                      {SUB1: K_SUB1, SUB2: K_SUB2}.get(x["sub_category"]))} for x in lines]
        total = bs.calculate_total_budget_excluding_subcategories(with_ids)
        check(total == 350, "default total: a sub line counts only when its main has no line of its own (300 + 50)",
              total)
        r = c.put(f"/api/budgets/{bid}", headers=P["h"], json={"category_budgets": lines})
        stored = db.sql("SELECT total_budget FROM budgets WHERE id = %s", bid)
        check(r.status_code == 200 and stored and float(stored[0]["total_budget"]) == 350,
              "default total: a PUT of the lines without total_budget stores total_budget 350",
              (r.status_code, r.text[:200], stored))

        # ---- sub alert text
        tx(MAIN1, SUB1, 70)  # Main1 > Sub1: 110 of 100
        c.post(f"/api/budgets/{bid}/refresh", headers=P["h"])
        label = f"'{MAIN1} - {SUB1}'"
        from notification_service import translate
        want_msg = translate("budget_exceeded_msg", "en", label=label, budget_name=name)
        # The entry POST queues a background check and /refresh runs one too: whichever claims the alert first sends,
        # and the other returns at once, so the notice can land a moment after /refresh answers. Poll, bounded.
        msg = None
        for _ in range(100):  # up to 10 s; a notice that never arrives still fails the check below
            notes = db.sql("SELECT message FROM notifications WHERE budget_id = %s AND type = 'budget_exceeded' "
                           "ORDER BY created_at DESC", bid)
            msg = notes[0]["message"] if notes else None
            if msg is not None:
                break
            time.sleep(0.1)
        check(msg is not None and label in msg and msg == want_msg,
              "sub alert text: the sub line's exceeded notice names it 'Main - Sub', in today's exact text",
              (msg, want_msg))

        # ---- rollover keeps sub
        _rollover_keeps_sub(c, P)
    finally:
        if made:
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


def _ai_answer_split():
    import json
    import budget_service as bs
    from ai_providers.types import Completion

    ids = (_line_ids(K_MAIN1, K_SUB1), _line_ids(K_MAIN1))

    async def parse(answer):
        from sql.categories import load_index
        return bs._parse_budget_answer(await load_index())(Completion(answer, 1, 1, "stop"))

    def item(text):
        return {"main_category": text, "allocated_amount": 10, "spent_amount": 0, "percentage_used": 0,
                "is_exceeded": False}
    answer = json.dumps({"categories": [item(f"{MAIN1} - {SUB1}"), item("food & daily living"), item("Nope"),
                                        item(f"{MAIN1} - Nope")], "reasoning": "r"})
    try:
        res = _backend_async(lambda: parse(answer))
        got = [(x.main_category, x.sub_category, x.category_id) for x in res["categories"]]
    except Exception as e:  # noqa: BLE001
        got = repr(e)[:300]
    want = [(MAIN1, SUB1, ids[0]["category_id"]), (MAIN1, None, ids[1]["category_id"])]
    check(got == want, "AI answer split: 'Main - Sub' becomes (main, sub) with its category id, a main matches "
                       "case-insensitively, an unknown main or sub is dropped", (got, want))

    # A repeated line (same main and sub, however it is spelled) is kept once, the first one.
    def item_amount(text, amount):
        return {**item(text), "allocated_amount": amount}
    answer = json.dumps({"categories": [item_amount(MAIN1, 300), item_amount(f"{MAIN1} - {SUB1}", 100),
                                        item_amount("food & daily living", 999), item_amount(MAIN1, 5),
                                        item_amount(f"{MAIN1} - {SUB1}", 7)], "reasoning": "r"})
    try:
        res = _backend_async(lambda: parse(answer))
        got = [(x.main_category, x.sub_category, x.allocated_amount) for x in res["categories"]]
    except Exception as e:  # noqa: BLE001
        got = repr(e)[:300]
    want = [(MAIN1, None, 300), (MAIN1, SUB1, 100)]
    check(got == want, "AI answer split: a repeated line is dropped and the first one kept", (got, want))


def _rollover_context_labels():
    """The parent lines the AI sees in the rollover prompt carry one "Main" / "Main - Sub" text in main_category and no
    sub_category key (in-process; the AI call is replaced by a capture)."""
    import json
    import budget_service as bs

    parent = {
        "start_date": datetime(2026, 1, 1, tzinfo=UTC), "end_date": datetime(2026, 1, 31, tzinfo=UTC),
        "currency": "usd", "total_budget": 350.0, "total_spent": 100.0, "percentage_used": 28.0,
        "category_budgets": [
            {"main_category": MAIN1, "sub_category": None, "allocated_amount": 300.0, "spent_amount": 60.0,
             **_line_ids(K_MAIN1)},
            {"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 100.0, "spent_amount": 40.0,
             **_line_ids(K_MAIN1, K_SUB1)},
            {"main_category": MAIN2, "allocated_amount": 50.0, "spent_amount": 10.0, **_line_ids(K_MAIN2)}]}
    captured = {}

    async def run():
        from budget_models import BudgetPeriod
        stubenv.patch_loaded_modules()

        async def some_transactions(*a, **k):
            return [{"amount": 1}]

        async def owner_ok(*a, **k):
            return True

        async def book_row(*a, **k):
            return {}

        def capture_call(feature, system, user):
            captured["user"] = user
            return None

        async def fail_run(*a, **k):
            raise RuntimeError("no AI in this test")
        saved = (bs.transactions_db.find_transactions, bs._owner_gets_ai_budgets, bs.books_db.get_book_row,
                 bs.books_db.spend_owner, bs._budget_call, bs._runner.run)
        bs.transactions_db.find_transactions, bs._owner_gets_ai_budgets = some_transactions, owner_ok
        bs.books_db.get_book_row, bs.books_db.spend_owner = book_row, lambda row: {}
        bs._budget_call, bs._runner.run = capture_call, fail_run
        try:
            return await bs._ai_category_budgets(
                "bc-no-book", BudgetPeriod.MONTHLY, datetime(2026, 2, 1, tzinfo=UTC), datetime(2026, 2, 28, tzinfo=UTC),
                parent)
        finally:
            (bs.transactions_db.find_transactions, bs._owner_gets_ai_budgets, bs.books_db.get_book_row,
             bs.books_db.spend_owner, bs._budget_call, bs._runner.run) = saved
    try:
        _backend_async(run)
        text = captured["user"]
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        got = [(x["main_category"], "sub_category" in x) for x in data["parent_budget_categories"]]
    except Exception as e:  # noqa: BLE001
        got = repr(e)[:300]
    want = [(MAIN1, False), (f"{MAIN1} - {SUB1}", False), (MAIN2, False)]
    check(got == want, "rollover context: each parent line is sent as its 'Main' / 'Main - Sub' text with no "
                       "sub_category key", (got, want))


def _rollover_keeps_sub(c, P):
    """The non-AI copies of a parent's lines keep each line's sub_category: the adjusted budgets (in-process) and a
    real auto-create without AI (in-process, on a completed parent made through the API)."""
    import budget_service as bs

    parent = {"category_budgets": [
        {"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 100.0, "spent_amount": 90.0,
         **_line_ids(K_MAIN1, K_SUB1)},
        {"main_category": MAIN1, "allocated_amount": 300.0, "spent_amount": 0.0, **_line_ids(K_MAIN1)},  # no sub key
        {"main_category": MAIN2, "sub_category": SUB2, "allocated_amount": 50.0, "spent_amount": 10.0,
         **_line_ids(K_MAIN2, K_SUB2)}]}
    try:
        got = [(x.main_category, x.sub_category) for x in bs._generate_adjusted_budgets(parent, 31)]
    except Exception as e:  # noqa: BLE001
        got = repr(e)[:300]
    want = [(MAIN1, SUB1), (MAIN1, None), (MAIN2, SUB2)]
    check(got == want, "rollover keeps sub: the adjusted (non-AI) budgets keep each line's sub_category", (got, want))

    # A last-month parent, created with auto-create off (so the server never rolls it over itself), then switched on
    # and completed in the database; the auto-create runs in-process.
    last = (_som(P["book"]) - timedelta(days=1)).replace(day=1)
    lines = [{"main_category": MAIN1, "sub_category": SUB1, "allocated_amount": 100},
             {"main_category": MAIN1, "sub_category": None, "allocated_amount": 300},
             {"main_category": MAIN2, "sub_category": SUB2, "allocated_amount": 50}]
    r = c.post("/api/budgets", headers=P["h"], json={
        "name": "BC rollover", "period": "monthly", "start_date": last.isoformat(), "currency": "usd",
        "total_budget": 350, "category_budgets": lines})
    pid = (r.json() if r.status_code == 200 else {}).get("id")
    check(bool(pid), "rollover keeps sub: the last-month parent is created", (r.status_code, r.text[:200]))
    if not pid:
        return
    db.sql("UPDATE budgets SET auto_create_enabled = true, auto_create_with_ai = false "
           "WHERE id = %s", pid)

    async def roll():
        from sql import budgets as budgets_db
        stubenv.patch_loaded_modules()
        book = db.sql("SELECT book_id FROM budgets WHERE id = %s", pid)[0]["book_id"]
        return await bs.auto_create_next_budget(await budgets_db.get_budget(pid, book))
    try:
        child = _backend_async(roll)
    except Exception as e:  # noqa: BLE001
        check(False, "rollover keeps sub: the in-process auto-create runs", repr(e)[:300])
        return
    rows = _stored_lines(child) if child else []
    got = [(r["main_category"], r["sub_category"], float(r["allocated_amount"])) for r in rows]
    want = [(MAIN1, SUB1, 100.0), (MAIN1, None, 300.0), (MAIN2, SUB2, 50.0)]
    check(got == want, "rollover keeps sub: a non-AI auto-create copies each line with its sub_category", (child, got))


# -------------------------------------------------------------------------------------------------- the next one's name
def section_names():
    """What a renewed budget is called: the rule by itself, then real renewals."""
    from datetime import date
    import budget_service as bs
    from budget_names import next_name
    D, J, MAY, JUNE = date(2026, 12, 1), date(2027, 1, 1), date(2027, 5, 1), date(2027, 6, 1)
    for name, start, new, want in (
            ("December spending", D, J, "January spending"), ("Monthly Budget - Dec 2026", D, J, "Monthly Budget - Jan 2027"),
            ("DECEMBER 2026", D, J, "JANUARY 2027"), ("dec food", D, J, "jan food"), ("Food 2026", D, J, "Food 2027"),
            ("Yearly Budget - Jan 2027", J, date(2028, 1, 1), "Yearly Budget - Jan 2028"), ("May budget", MAY, JUNE, "June budget"),
            ("Sept bills", date(2027, 9, 1), date(2027, 10, 1), "Oct bills"),
            ("ဒီဇင်ဘာလ အသုံးစရိတ်", D, J, "ဇန်နဝါရီလ အသုံးစရိတ်"), ("၂၀၂၆ ဒီဇင်ဘာ", D, J, "၂၀၂၇ ဇန်နဝါရီ"),
            ("မေလ စရိတ်", MAY, JUNE, "ဇွန်လ စရိတ်"), ("ဩဂုတ်လ", date(2027, 8, 1), date(2027, 9, 1), "စက်တင်ဘာလ"),
            ("December trip to Bagan", D, J, "January trip to Bagan"), ("may food", MAY, JUNE, "june food"),
            ("School - May 2027", MAY, JUNE, "School - Jun 2027"), ("မေ ၂၀၂၇ စရိတ်", MAY, JUNE, "ဇွန် ၂၀၂၇ စရိတ်"),
            ("အမေ့ ဒီဇင်ဘာလ စရိတ်", D, J, "အမေ့ ဇန်နဝါရီလ စရိတ်"), ("မေမေ့ ဒီဇင်ဘာလ", D, J, "မေမေ့ ဇန်နဝါရီလ"),
            ("ဖေဖော်၀ါရီ", date(2027, 2, 1), date(2027, 3, 1), "မတ်"),
            ("December week", date(2026, 12, 7), date(2026, 12, 14), None)):
        got = next_name(name, {start}, new)
        check(got == want, f"names: {name!r} is followed by {want or 'the same name'!r}", got)
    for name, start, new in (
            ("Groceries", D, J), ("Decor", D, J), ("December spending", J, date(2027, 2, 1)), ("December 2025", D, J),
            ("2026-2027", D, J), ("Dec-Jan trip", D, J), ("Save 2,026 Ks", D, J), ("things we may need", MAY, JUNE),
            ("May's allowance", MAY, JUNE), ("မေမေ့စရိတ်", MAY, JUNE), ("မေမေလစာ", MAY, JUNE),
            ("ဇွန်းဝယ်ရန်", JUNE, date(2027, 7, 1)),
            # another number: a day, a short year, a month as a number, a week
            ("Budget 12/2026", D, J), ("2026-12 budget", D, J), ("၁၂/၂၀၂၆", D, J), ("၂၀၂၆ ၁၂ လပိုင်း", D, J),
            ("Q4 2026", D, J), ("Week 52 2026", D, J), ("Dec 26", D, J), ("Dec '26", D, J), ("Dec 25 party", D, J),
            ("Christmas 2026", D, J),
            # people
            ("May Thu allowance", MAY, JUNE), ("Daw May", MAY, JUNE), ("Mar Mar food", date(2027, 3, 1), date(2027, 4, 1)),
            ("မေလင်း စရိတ်", MAY, JUNE), ("မေလမင်း", MAY, JUNE), ("မေ သူ", MAY, JUNE), ("မေမေစရိတ်", MAY, JUNE),
            ("မဧပြီ စရိတ်", date(2027, 4, 1), MAY), ("မေ အတွက်", MAY, JUNE), ("မေ ကျောင်းစရိတ်", MAY, JUNE),
            ("For May", MAY, JUNE), ("May school", MAY, JUNE), ("ဇန်နဝါရီမှမတ်လ", date(2027, 3, 1), date(2027, 4, 1)),
            ("ဇန်နဝါရီမှမတ်လ", J, date(2027, 2, 1))):
        got = next_name(name, {start}, new)
        check(got is None, f"names: {name!r} is kept", got)
    long = "December " + "x" * 391
    check(next_name(long, {D}, date(2027, 9, 1)) is None, "names: a name that would grow past 400 letters is kept")
    check(next_name("Christmas 2026", {D}, date(2027, 12, 1), yearly=True) == "Christmas 2027",
          "names: a yearly budget's year moves on whatever its other words")
    months = [date(2027, m, 1) for m in range(1, 13)]
    wrong = [(kind, got) for kind in ("Weekly", "Monthly", "Yearly", "Custom") for m, n in zip(months, months[1:] + [date(2028, 1, 1)])
             if (got := next_name(f"{kind} Budget - {m:%b %Y}", {m}, n)) != f"{kind} Budget - {n:%b %Y}"]
    check(not wrong, "names: the app's own suggested names move on in every month", wrong)
    # A whole year and more, one renewal after the other, with words the rule doesn't know: no name gets stuck.
    for first in ("December clinic", "December's bills", "dec clinic", "Clinic - Dec 2026", "ဆေးခန်း ဒီဇင်ဘာလ",
                  "ဒီဇင်ဘာဆေးခန်း"):
        name, start, before, wrong = first, D, None, []
        for _ in range(18):
            new = (start + timedelta(days=32)).replace(day=1)
            after = next_name(name, {start}, new, before=before)
            if after is None:
                wrong.append((name, str(new)))
                break
            before, name, start = (name, start), after, new
        if first == "Clinic - Dec 2026" and name != "Clinic - Jun 2028":
            wrong.append(name)
        check(not wrong, f"names: {first!r} moves on every month for a year and a half", wrong)
    check(next_name("May", {MAY, date(2027, 4, 1)}, JUNE) is None,
          "names: a name used in several months isn't the month's (May may be a person)")
    check(next_name("Food 2026", {D, date(2026, 11, 1)}, J) == "Food 2027",
          "names: a year moves on though the name was used all year")

    import httpx
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    try:
        P = _register(c, uuid.uuid4().hex[:6], made, "Names")
        last = (_som(P["book"]) - timedelta(days=1)).replace(day=1)

        def finished(name, start):
            """A finished auto-create budget -> its id. Made without auto-create, so that the server leaves it alone."""
            r = c.post("/api/budgets", headers=P["h"], json={
                "name": name, "period": "monthly", "start_date": start.isoformat(), "currency": "usd", "total_budget": 50,
                "category_budgets": [{"main_category": MAIN1, "allocated_amount": 50}]})
            return r.json().get("id") if r.status_code == 200 else None

        def renewed(pid):
            async def roll():
                from sql import budgets as budgets_db
                stubenv.patch_loaded_modules()
                db.sql("UPDATE budgets SET auto_create_enabled = true, auto_create_with_ai = false WHERE id = %s", pid)
                return await bs.auto_create_next_budget(await budgets_db.get_budget(pid, P["book"]))
            kid = _backend_async(roll)
            row = db.sql("SELECT name FROM budgets WHERE id = %s", kid) if kid else []
            return row[0]["name"] if row else None
        now = _som(P["book"])
        got = renewed(finished(f"{last:%B} spending", last))
        check(got == f"{now:%B} spending", "names: a renewed budget is called after its own month", got)
        note = db.sql("SELECT message FROM notifications WHERE user_id = %s AND type = 'budget_auto_created'", P["id"])
        check(len(note) == 1 and f"{last:%B} spending" in note[0]["message"],
              "names: the notice names the budget that ended", note)
        got = renewed(finished(f"{last:%B} spending", last))
        check(got is None, "names: a budget already made under the new name isn't made again", got)
        before = (last - timedelta(days=1)).replace(day=1)
        finished(f"Fund {last:%B}", before)
        got = renewed(finished(f"Fund {last:%B}", last))
        check(got == f"Fund {last:%B}", "names: a name used the month before too is kept", got)
        got = renewed(finished("Groceries", last))
        check(got == "Groceries", "names: a name without a month is kept", got)
        # One budget finished two months ago, the next month's made by hand: that one carries the series on.
        old = finished(f"{before:%B} food", before)
        by_hand = finished(f"{last:%B} food", last)
        check(renewed(old) is None,
              "names: a budget whose next one was made by hand doesn't come back a month later to take the series over")
        check(not db.sql("SELECT 1 FROM budgets WHERE book_id = %s AND name = %s", P["book"], f"{now:%B} food"),
              "names: ... and makes nothing")
        # The same with a budget still there two periods later, the one between deleted.
        oldest = (before - timedelta(days=1)).replace(day=1)
        first = finished(f"{oldest:%B} food", oldest)
        db.sql("DELETE FROM budgets WHERE id = %s", old)
        check(by_hand and renewed(first) is None, "names: nor does one whose following budget was deleted", by_hand)
        # Weekly: the name stays for the month's weeks, then moves on though "clinic" isn't a word the rule knows.
        week = [date(2027, 1, 25), date(2027, 2, 1), date(2027, 2, 8), date(2027, 2, 22), date(2027, 3, 1)]
        ids = [str(uuid.uuid4()) for _ in week]
        for i, (bid, start) in enumerate(zip(ids, week)):
            db.sql("INSERT INTO budgets (id, book_id, name, period, start_date, end_date, currency, total_budget, "
                   "parent_budget_id, created_at, updated_at) VALUES (%s, %s, %s, 'weekly', %s, %s, 'usd', 1, %s, now(), now())",
                   bid, P["book"], f"{start:%B} clinic", start, start + timedelta(days=6), ids[i - 1] if i else None)

        async def above():
            from sql import budgets as budgets_db
            return (await budgets_db.named_before(P["book"], "March clinic", ids[3]),
                    await budgets_db.named_before(P["book"], "February clinic", ids[2]),
                    await budgets_db.named_before(P["book"], "January clinic", None))
        got = _backend_async(above)
        check(got == (("February clinic", week[3]), ("January clinic", week[0]), None),
              "names: a weekly series is read back to the last other name", got)
        check(next_name("February clinic", {week[1], week[2], week[3]}, week[4], before=got[1]) == "March clinic"
              and next_name("March clinic", {week[4]}, date(2027, 4, 5), before=got[0]) == "April clinic",
              "names: ... and so it moves on into March and April")
    finally:
        if made:
            db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


SECTIONS = {"migration": section_migration, "api": section_api, "parity": section_parity, "names": section_names}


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
