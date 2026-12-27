"""Budget figures worked out on read (docs/superpowers/specs/2026-12-13-budget-figures-design.md). One function per
section, called from main() (or only the sections named on the command line).

Sections:
  read_figures -- Task 1: GET /api/budgets/{id} and the summary carry spent, remaining, percentages and status worked
    out from the entries when read, not the stored columns. Entries are inserted with SQL, so nothing is written to the
    stored figures: a main line counts its subs, the total counts each entry once, an inflow, another
    currency, an entry outside the window and a move leg count for nothing, a K0 line with spending is exceeded at 0%,
    a deleted entry lowers the next read, and a family budget's status follows the owner's day, not the member's.
  alerts -- Task 2: budget_alerts.check_book sends each 80% / 100% notice once per (budget, line, level), however the
    entries change later; only a changed limit (the update route) re-arms it. Entries are inserted with SQL so that no
    check runs after an entry write: the only sender here is check_book (and the budget routes' own check). Includes
    two checks at the same moment, budgets that are finished or upcoming, a K0 line, and the migration that seeds the
    table from the stored percentages.
  no_recount -- Task 3: the recount is gone. An entry created, edited or deleted through the API, and a recurring repeat,
    send the alert they make due (once); a move between own accounts sends nothing and changes no figure; POST
    /refresh sends a pending alert. Reading a budget neither announces it nor rolls it over: only the daily jobs do
    (budget_now_active, which also runs the daily alert check, and budget_rollovers).
  migration_drop -- Task 4: the stored figures are gone. After the upgrade none of the eight columns exists and the API
    answers with the same figures as before; a stale stored total shows in the migration's printed difference list
    (which never fails it); downgrade then upgrade round-trips with the same API figures.
"""
import asyncio
import os
import sys
import time as clock  # `time` is datetime.time here
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import set_plan_sql, in_days  # noqa: E402

import httpx  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
FAMILY = {"X-Book": "family"}

REV_ALERTS, REV_BEFORE_ALERTS = "a4e7c2d9b1f6", "f2b8d4a6c1e3"
FOOD, GROC, REST = "outflow:food_daily_living", "outflow:food_daily_living/groceries", "outflow:food_daily_living/restaurants"
TRANSPORT, FUEL = "outflow:transportation", "outflow:transportation/fuel"
SALARY = "inflow:employment_income/salary"
KIRITIMATI, PAGO_PAGO = "Pacific/Kiritimati", "Pacific/Pago_Pago"  # UTC+14 and UTC-11


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _cat(key):
    rows = db.sql("SELECT * FROM categories WHERE key = %s", key)
    return rows[0] if rows else None


def _person(c, made, label, zone=None):
    """A verified Plus account (id, email, h: the auth header, book: its personal book)."""
    tag = uuid.uuid4().hex[:8]
    email = f"bf-{label.lower()}-{tag}@example.com"
    c.post("/api/auth/register", json={"name": label, "email": email, "password": "secret123"})
    db.sql("UPDATE users SET is_verified = true WHERE lower(email) = %s", email)
    uid = db.sql("SELECT id FROM users WHERE lower(email) = %s", email)[0]["id"]
    set_plan_sql(uid, "plus", in_days(30))
    made.append(uid)
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
    if zone:
        db.sql("UPDATE users SET timezone = %s WHERE id = %s", zone, uid)
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    return {"id": uid, "email": email, "h": {"Authorization": f"Bearer {token}"}, "book": book}


def _hold_jobs(person, book):
    """Hold the stub's 15-minute local-jobs tick for this person and book for the days around today."""
    import local_jobs
    today = datetime.now(UTC).date()
    for job in local_jobs.LOCAL_JOBS:
        for offset in (-1, 0, 1):
            db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, done_at) VALUES (%s, %s, %s, now()) "
                   "ON CONFLICT DO NOTHING", job.id, person if job.subject == "person" else book,
                   today + timedelta(days=offset))


def _cleanup(made):
    made = [m for m in made if m]
    if made:
        db.sql("DELETE FROM families WHERE id IN (SELECT family_id FROM family_members WHERE user_id = ANY(%s))", made)
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made)


def _account(c, u, currency, name):
    r = c.post("/api/accounts", headers=u["h"], json={"name": name, "kind": "cash", "currency": currency,
                                                      "opening_balance": 0})
    return r.json()["id"]


def _entry(book, account, key, amount, when, currency="usd", type_="outflow", move=None):
    """An entry straight in the database (so no alert check runs after it); its id."""
    eid = str(uuid.uuid4())
    db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id, move_id) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", eid, book, type_, _cat(key)["id"], Decimal(str(amount)),
           currency, when, account, move)
    return eid


def _line(resp, category_key):
    cid = _cat(category_key)["id"]
    return next((x for x in resp["category_budgets"] if x["category_id"] == cid), None)


def _som(book):
    """The first of the month on the book's own calendar (the server decides active/upcoming on the book's day, which
    near a month boundary is not the test machine's day)."""
    return _today(book).replace(day=1)


def _today(book):
    """Today on the book's own calendar (see _som)."""
    from tz_utils import local_today, zone_for
    rows = db.sql("SELECT u.timezone FROM books b JOIN users u ON u.id = b.person_id WHERE b.id = %s", book)
    return local_today(zone_for(rows[0]["timezone"] if rows else None))


def _create(c, u, lines, total, name="Figures", currency="usd"):
    som = _som(u["book"])
    body = {"name": name, "period": "monthly", "start_date": som.isoformat(), "currency": currency,
            "total_budget": total, "category_budgets": lines}
    return c.post("/api/budgets", headers=u["h"], json=body)


def _create_repeating(c, u, category_id, amounts, total, name):
    """A budget with one category on several lines. The API refuses that now (test_input_limits); one saved before it
    did is still in the database, so the further lines are written there."""
    r = _create(c, u, [{"category_id": category_id, "allocated_amount": amounts[0]}], total, name=name)
    if r.status_code == 200:
        for position, amount in enumerate(amounts[1:], 1):
            db.sql("INSERT INTO budget_allocations (budget_id, position, category_id, allocated_amount) "
                   "VALUES (%s, %s, %s, %s)", r.json()["id"], position, category_id, Decimal(str(amount)))
    return r


# ----------------------------------------------------------------------------------------------------- read_figures
def section_read_figures():
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    try:
        u = _person(c, made, "Figures")
        _hold_jobs(u["id"], u["book"])
        usd1, usd2, mmk = _account(c, u, "usd", "U1"), _account(c, u, "usd", "U2"), _account(c, u, "mmk", "M1")
        food, groc, transport = _cat(FOOD)["id"], _cat(GROC)["id"], _cat(TRANSPORT)["id"]
        # a move between own accounts, whose out leg (an outflow with move_id) must count for nothing
        som = _som(u["book"])
        mid = datetime.combine(som + timedelta(days=1), time(12, 0))
        mv = c.post("/api/moves", headers=u["h"], json={"from_account_id": usd1, "to_account_id": usd2, "amount": 9,
                                                        "date": mid.isoformat()})
        move_id = mv.json().get("move_id")
        r = _create(c, u, [{"category_id": food, "allocated_amount": 100},
                           {"category_id": groc, "allocated_amount": 70},
                           {"category_id": transport, "allocated_amount": 40}], 200)
        check(r.status_code == 200, "read_figures: the budget is created", f"{r.status_code} {r.text[:200]}")
        bid = r.json()["id"]
        start = date.fromisoformat(r.json()["start_date"][:10])
        end = date.fromisoformat(r.json()["end_date"][:10])

        # inside the window: Groceries 30 at its very first moment, Restaurants 20 at its very last
        _entry(u["book"], usd1, GROC, 30, datetime.combine(start, time.min))
        rest_id = _entry(u["book"], usd1, REST, 20, datetime.combine(end, time.max))
        # outside, or not spending: none of these counts
        _entry(u["book"], usd1, GROC, 11, datetime.combine(start, time.min) - timedelta(microseconds=1))
        _entry(u["book"], usd1, GROC, 77, datetime.combine(end, time.max) + timedelta(seconds=1))
        _entry(u["book"], usd1, GROC, 100, mid, type_="inflow")
        _entry(u["book"], mmk, GROC, 999, mid, currency="mmk")
        _entry(u["book"], usd1, GROC, 66, mid, move=move_id)
        check(mv.status_code == 200 and move_id, "read_figures: a move between two own accounts is made",
              f"{mv.status_code} {mv.text[:200]}")

        r = c.get(f"/api/budgets/{bid}", headers=u["h"])
        g = r.json() if r.status_code == 200 else {}
        fl, gl, tl = (_line(g, FOOD) or {}), (_line(g, GROC) or {}), (_line(g, TRANSPORT) or {})
        check(fl.get("spent_amount") == 50 and gl.get("spent_amount") == 30 and tl.get("spent_amount") == 0,
              "read_figures: Food (a main line) counts Groceries 30 and Restaurants 20 (50), the Groceries line only "
              "its own 30, Transport 0", (fl.get("spent_amount"), gl.get("spent_amount"), tl.get("spent_amount")))
        check(g.get("total_spent") == 50,
              "read_figures: the total counts each entry once (50, not 80) though Food and Groceries both match "
              "Groceries", g.get("total_spent"))
        check(g.get("remaining_budget") == 150 and g.get("percentage_used") == 25.0,
              "read_figures: remaining 150, percentage used 25.0", (g.get("remaining_budget"), g.get("percentage_used")))
        check((fl.get("percentage_used"), gl.get("percentage_used"), tl.get("percentage_used"))
              == (50.0, 42.86, 0), "read_figures: the lines' percentages are rounded to 2 places (50.0, 42.86, 0)",
              (fl.get("percentage_used"), gl.get("percentage_used"), tl.get("percentage_used")))
        check(g.get("status") == "active" and g.get("is_active") is True
              and not any(x["is_exceeded"] for x in g.get("category_budgets", [])),
              "read_figures: status active, is_active true, no line exceeded", (g.get("status"), g.get("is_active")))

        # a deleted entry shows in the next read
        db.sql("DELETE FROM transactions WHERE id = %s", rest_id)
        g = c.get(f"/api/budgets/{bid}", headers=u["h"]).json()
        check(_line(g, FOOD)["spent_amount"] == 30 and g["total_spent"] == 30 and g["remaining_budget"] == 170
              and g["percentage_used"] == 15.0,
              "read_figures: after the Restaurants entry is deleted the next read shows Food 30, total 30, remaining "
              "170, 15.0", (_line(g, FOOD)["spent_amount"], g["total_spent"], g["remaining_budget"]))

        lst = c.get("/api/budgets", headers=u["h"]).json()
        one = next((x for x in lst if x["id"] == bid), {})
        check(one.get("total_spent") == 30 and one.get("status") == "active",
              "read_figures: the budget list carries the same figures", (one.get("total_spent"), one.get("status")))
        s = c.get("/api/budgets/summary", params={"currency": "usd"}, headers=u["h"]).json()
        check(s.get("total_spent") == 30 and s.get("total_allocated") == 200 and s.get("overall_remaining") == 170,
              "read_figures: /api/budgets/summary total_spent 30 matches", s)
        s = c.get("/api/budgets/summary/all-currencies", headers=u["h"]).json()
        usd = next((x for x in s.get("currency_summaries", []) if x["currency"] == "usd"), {})
        check(usd.get("total_spent") == 30, "read_figures: the all-currencies summary's usd total_spent is 30", usd)

        # ---- budgets that cover the same spending: the summary's spent counts each entry once, the limits add up
        o = _person(c, made, "Overlap")
        _hold_jobs(o["id"], o["book"])
        o_usd, o_mmk = _account(c, o, "usd", "O1"), _account(c, o, "mmk", "O2")
        for name, lines, total, currency in (("All food", [food], 200, "usd"), ("Groceries", [groc, transport], 100, "usd"),
                                             ("Kyat food", [food], 5000, "mmk")):
            r = _create(c, o, [{"category_id": k, "allocated_amount": 50} for k in lines], total, name=name,
                        currency=currency)
            check(r.status_code == 200, f"overlap: the budget {name} is created", f"{r.status_code} {r.text[:200]}")
        _entry(o["book"], o_usd, GROC, 30, mid)   # in both dollar budgets
        _entry(o["book"], o_usd, REST, 20, mid)   # only in All food
        _entry(o["book"], o_usd, FUEL, 7.5, mid)  # only in Groceries (its Transport line)
        _entry(o["book"], o_mmk, GROC, 900, mid, currency="mmk")
        own = {x["name"]: x["total_spent"] for x in c.get("/api/budgets", headers=o["h"]).json()}
        check(own == {"All food": 50, "Groceries": 37.5, "Kyat food": 900},
              "overlap: each budget's own total still counts all it covers", own)
        s = c.get("/api/budgets/summary", params={"currency": "usd"}, headers=o["h"]).json()
        check((s.get("total_spent"), s.get("total_allocated"), s.get("overall_remaining")) == (57.5, 300, 242.5),
              "overlap: the summary's spent is 57.5 (not 87.5), of 300, 242.5 left", s)
        s = c.get("/api/budgets/summary/all-currencies", headers=o["h"]).json()
        got = {x["currency"]: (x["total_spent"], x["total_budgets"]) for x in s.get("currency_summaries", [])}
        # the kyat budget's one line (50) is exceeded: it still counts
        check(got == {"usd": (57.5, 2), "mmk": (900, 1)}
              and (s.get("total_budgets"), s.get("active_budgets"), s.get("exceeded_budgets")) == (3, 2, 1),
              "overlap: the all-currencies summary counts once too, each currency on its own", s)
        s = c.get("/api/budgets/summary", params={"currency": "thb"}, headers=o["h"])
        check(s.status_code == 200 and s.json()["total_budgets"] == 0 and s.json()["total_spent"] == 0,
              "overlap: a currency without budgets answers zeros", f"{s.status_code} {s.text[:200]}")

        # ---- a K0 line with K5 spent
        z = _person(c, made, "Zero")
        _hold_jobs(z["id"], z["book"])
        zacc = _account(c, z, "usd", "Z1")
        r = _create(c, z, [{"category_id": transport, "allocated_amount": 0}], 100, name="Zero line")
        zid = r.json()["id"]
        _entry(z["book"], zacc, FUEL, 5, mid)
        g = c.get(f"/api/budgets/{zid}", headers=z["h"]).json()
        zl = _line(g, TRANSPORT) or {}
        check(zl.get("spent_amount") == 5 and zl.get("is_exceeded") is True and zl.get("percentage_used") == 0,
              "read_figures: a K0 line with K5 spent is exceeded at 0%", zl)
        check(g.get("status") == "exceeded" and g.get("total_spent") == 5 and g.get("remaining_budget") == 95,
              "read_figures: and the budget's status is exceeded (total 5 of 100)",
              (g.get("status"), g.get("total_spent"), g.get("remaining_budget")))

        # ---- two Groceries lines in one budget (and a second budget in the same list read): each line shows the real
        # spend of its category, not a doubled one
        d = _person(c, made, "Dup")
        _hold_jobs(d["id"], d["book"])
        dacc = _account(c, d, "usd", "D1")
        r = _create_repeating(c, d, groc, [100, 50], 500, name="Dup lines")
        check(r.status_code == 200, "read_figures: a budget with two Groceries lines is created", f"{r.status_code} {r.text[:200]}")
        did = r.json()["id"]
        r2 = _create(c, d, [{"category_id": food, "allocated_amount": 40}], 80, name="Other budget")
        did2 = r2.json()["id"]
        _entry(d["book"], dacc, GROC, 30, mid)
        g = c.get(f"/api/budgets/{did}", headers=d["h"]).json()
        dl = [(x["spent_amount"], x["percentage_used"], x["is_exceeded"]) for x in g.get("category_budgets", [])]
        check(sorted(dl) == [(30, 30.0, False), (30, 60.0, False)] and g.get("total_spent") == 30
              and g.get("percentage_used") == 6.0 and g.get("status") == "active",
              "read_figures: two Groceries lines plus a K30 Groceries entry: 30 on each line (30% of 100, 60% of 50), 30 "
              "in total, status active", (dl, g.get("total_spent"), g.get("status")))
        lst = {x["id"]: x for x in c.get("/api/budgets", headers=d["h"]).json()}
        check(set(lst) == {did, did2} and lst[did]["total_spent"] == 30 and lst[did2]["total_spent"] == 30
              and lst[did2]["category_budgets"][0]["spent_amount"] == 30,
              "read_figures: one list read of two budgets gives each its own figures (30 and Food line 30)",
              {k: v["total_spent"] for k, v in lst.items()})

        # ---- a family: the owner in Kiritimati (UTC+14), a member in Pago Pago (UTC-11)
        owner = _person(c, made, "Owner", zone=KIRITIMATI)
        member = _person(c, made, "Member", zone=PAGO_PAGO)
        r = c.post("/api/family", headers=owner["h"], json={"name": f"Figures {uuid.uuid4().hex[:6]}"})
        fid = ((r.json() if r.status_code == 200 else {}).get("family") or {}).get("id")
        check(fid is not None, "read_figures: the owner creates a family", f"{r.status_code} {r.text[:200]}")
        if not fid:
            return
        fbook = db.sql("SELECT id FROM books WHERE family_id = %s", fid)[0]["id"]
        c.post("/api/family/invites", headers=owner["h"], json={"email": member["email"]})
        invites = c.get("/api/family/invites/mine", headers=member["h"]).json().get("invites", [])
        inv = next((i for i in invites if i.get("family_id", fid) == fid), None)
        r = c.post(f"/api/family/invites/{inv['id']}/accept", headers=member["h"]) if inv else r
        check(inv is not None and r.status_code == 200, "read_figures: the member joins", f"{r.status_code} {r.text[:200]}")
        _hold_jobs(owner["id"], fbook)

        kiri_today = datetime.now(UTC).astimezone(ZoneInfo(KIRITIMATI)).date()
        pago_today = datetime.now(UTC).astimezone(ZoneInfo(PAGO_PAGO)).date()
        last = kiri_today - timedelta(days=1)  # the owner's yesterday
        fb = f"bf-fam-{uuid.uuid4().hex[:6]}"
        now = datetime.now(UTC)
        db.budgets.insert_one({
            "_id": fb, "book_id": fbook, "name": "Owner's yesterday", "period": "custom", "currency": "usd",
            "start_date": last - timedelta(days=6), "end_date": last,
            "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 50, "spent_amount": 0,
                                  "percentage_used": 0, "is_exceeded": False}],
            "total_budget": 50, "total_spent": 0, "remaining_budget": 50, "percentage_used": 0,
            "status": "active", "is_active": True, "auto_create_enabled": False, "created_at": now, "updated_at": now})
        r = c.get(f"/api/budgets/{fb}", headers={**member["h"], **FAMILY})
        g = r.json() if r.status_code == 200 else {}
        check(g.get("status") == "completed" and g.get("is_active") is False,
              f"read_figures: the member's day is {pago_today}, the owner's {kiri_today}: a family budget ending on "
              f"{last} reads completed and not active for the member too (the owner's clock)",
              (r.status_code, g.get("status"), g.get("is_active")))
        lst = c.get("/api/budgets", headers={**member["h"], **FAMILY}).json()
        one = next((x for x in lst if x["id"] == fb), {})
        check(one.get("status") == "completed" and one.get("is_active") is False,
              "read_figures: ... and in the member's list", (one.get("status"), one.get("is_active")))
        fb2 = f"bf-fam2-{uuid.uuid4().hex[:6]}"
        db.budgets.insert_one({
            "_id": fb2, "book_id": fbook, "name": "Owner's today", "period": "custom", "currency": "usd",
            "start_date": kiri_today - timedelta(days=2), "end_date": kiri_today + timedelta(days=2),
            "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 50, "spent_amount": 0,
                                  "percentage_used": 0, "is_exceeded": False}],
            "total_budget": 50, "total_spent": 0, "remaining_budget": 50, "percentage_used": 0,
            "status": "active", "is_active": True, "auto_create_enabled": False, "created_at": now, "updated_at": now})
        lst = {x["id"]: x for x in c.get("/api/budgets", headers={**member["h"], **FAMILY}).json()}
        check(lst.get(fb, {}).get("status") == "completed" and lst.get(fb2, {}).get("status") == "active"
              and lst.get(fb2, {}).get("is_active") is True,
              "read_figures: one family list read of two budgets reads both on the owner's day (one completed, one active)",
              {k: (v.get("status"), v.get("is_active")) for k, v in lst.items()})
    finally:
        _cleanup(made)


# --------------------------------------------------------------------------------------------------------- alerts
def _notices(uid, bid, type_, label=None):
    """Notices of this type for the budget; label: those about that line (None: any; "": the whole budget)."""
    sql = "SELECT count(*) AS n FROM notifications WHERE user_id = %s AND budget_id = %s AND type = %s"
    args = [uid, bid, type_]
    if label:
        sql += " AND message LIKE %s"
        args.append(f"%your '{label}' budget%")
    elif label == "":
        sql += " AND message LIKE %s"
        args.append("%your overall budget%")
    return db.sql(sql, *args)[0]["n"]


def _alert_rows(bid):
    return {(r["line"], r["level"]) for r in db.sql("SELECT line, level FROM budget_alerts WHERE budget_id = %s", bid)}


def _noon(day):
    return datetime.combine(day, time(12, 0))


def _window_budget(book, bid, name, start, end, lines, total, stored_pct=0, stored_line_pct=0, **fields):
    """A budget straight in the database (lines: [(category_id, allocated)]), its stored percentages as given; `fields`
    override the other columns (a stored status, auto_create_enabled...)."""
    now = datetime.now(UTC)
    db.budgets.insert_one({
        "_id": bid, "book_id": book, "name": name, "period": "custom", "currency": "usd", "start_date": start,
        "end_date": end, "total_budget": total, "total_spent": 0, "remaining_budget": total,
        "percentage_used": stored_pct, "status": "active", "is_active": True, "auto_create_enabled": False,
        "created_at": now, "updated_at": now,
        "category_budgets": [{"category_id": cid, "main_category": "x", "allocated_amount": amount, "spent_amount": 0,
                              "percentage_used": stored_line_pct, "is_exceeded": False} for cid, amount in lines],
        **fields})


def _legacy_budget(book, bid, name, start, end, lines, total, stored_pct=0, stored_line_pct=0):
    """A budget in the schema from before the figures were dropped (the database is downgraded): raw SQL with the stored
    percentages as given."""
    db.sql("INSERT INTO budgets (id, book_id, name, period, currency, start_date, end_date, total_budget, "
           "percentage_used, status, is_active) VALUES (%s, %s, %s, 'custom', 'usd', %s, %s, %s, %s, 'active', true)",
           bid, book, name, start, end, Decimal(str(total)), Decimal(str(stored_pct)))
    for position, (cid, amount) in enumerate(lines):
        db.sql("INSERT INTO budget_allocations (budget_id, position, category_id, allocated_amount, percentage_used) "
               "VALUES (%s, %s, %s, %s, %s)", bid, position, cid, Decimal(str(amount)), Decimal(str(stored_line_pct)))


def _alert_person(c, made, label):
    u = _person(c, made, label)
    _hold_jobs(u["id"], u["book"])
    u["acc"] = _account(c, u, "usd", "A1")
    return u


async def _alerts_async():
    import budget_alerts
    from sql.db import dispose_engine
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    try:
        groc, transport = _cat(GROC)["id"], _cat(TRANSPORT)["id"]
        label_groc = "Food & Daily Living - Groceries"

        # ---- once per (budget, line, level): 85 -> deleted, 82 -> 102
        u = _alert_person(c, made, "Once")
        r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Once")
        check(r.status_code == 200, "alerts: the budget is created", f"{r.status_code} {r.text[:200]}")
        bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
        e1 = _entry(u["book"], u["acc"], GROC, 85, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_threshold", label_groc) == 1
              and _notices(u["id"], bid, "budget_threshold") == 1 and _notices(u["id"], bid, "budget_exceeded") == 0,
              "alerts: K85 on a K100 line sends one budget_threshold for that line", (n, _alert_rows(bid)))
        check(_alert_rows(bid) == {(groc, 80)}, "alerts: and records (line, 80) only", _alert_rows(bid))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0 and _notices(u["id"], bid, "budget_threshold") == 1, "alerts: a second check sends 0", n)
        db.sql("DELETE FROM transactions WHERE id = %s", e1)
        _entry(u["book"], u["acc"], GROC, 82, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0 and _notices(u["id"], bid, "budget_threshold") == 1,
              "alerts: after the entry is deleted and K82 added, 0 are sent (once only)", n)
        _entry(u["book"], u["acc"], GROC, 20, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_exceeded", label_groc) == 1
              and _notices(u["id"], bid, "budget_threshold") == 1,
              "alerts: K20 more (102) sends one budget_exceeded and no new threshold", (n, _alert_rows(bid)))
        check(_alert_rows(bid) == {(groc, 80), (groc, 100)}, "alerts: and records (line, 100)", _alert_rows(bid))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0, "alerts: and then nothing more", n)

        # ---- a new line from 0 straight to 150: only exceeded
        u = _alert_person(c, made, "Jump")
        r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Jump")
        bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
        big = _entry(u["book"], u["acc"], GROC, 150, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_exceeded", label_groc) == 1
              and _notices(u["id"], bid, "budget_threshold") == 0 and _alert_rows(bid) == {(groc, 80), (groc, 100)},
              "alerts: 0 -> 150 on a K100 line sends only budget_exceeded (and records both levels)",
              (n, _alert_rows(bid)))
        db.sql("DELETE FROM transactions WHERE id = %s", big)
        _entry(u["book"], u["acc"], GROC, 85, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0 and _notices(u["id"], bid, "budget_threshold") == 0,
              "alerts: after it drops to 85 a check sends nothing", n)

        # ---- two K100 Groceries lines, K85 spent: each is at 85%, they share one alert key, so one threshold notice
        u = _alert_person(c, made, "Dup")
        r = _create_repeating(c, u, groc, [100, 100], 1000, name="Dup")
        bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
        _entry(u["book"], u["acc"], GROC, 85, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_threshold", label_groc) == 1
              and _notices(u["id"], bid, "budget_exceeded") == 0 and _alert_rows(bid) == {(groc, 80)},
              "alerts: K85 against two K100 Groceries lines sends one threshold notice and no exceeded one",
              (n, _alert_rows(bid)))

        # ---- two checks at the same moment send one
        u = _alert_person(c, made, "Race")
        r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Race")
        bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
        _entry(u["book"], u["acc"], GROC, 85, _noon(start))
        sent = await asyncio.gather(*(budget_alerts.check_book(u["book"]) for _ in range(4)))
        check(sum(sent) == 1 and _notices(u["id"], bid, "budget_threshold") == 1,
              "alerts: four check_book calls at once on a budget at 85% send exactly one notice", (sent, _alert_rows(bid)))

        # ---- the whole budget: its own key, '' (80 at 85 of 100, then exceeded)
        u = _alert_person(c, made, "Total")
        r = _create(c, u, [{"category_id": groc, "allocated_amount": 500}], 100, name="Total")
        bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
        _entry(u["book"], u["acc"], GROC, 85, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_threshold", "") == 1 and _alert_rows(bid) == {("", 80)},
              "alerts: 85 of a K100 total sends one overall budget_threshold, recorded under ''", (n, _alert_rows(bid)))
        _entry(u["book"], u["acc"], GROC, 20, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_exceeded", "") == 1 and _notices(u["id"], bid, "budget_threshold") == 1,
              "alerts: and 105 sends one overall budget_exceeded", (n, _alert_rows(bid)))

        # ---- reset: a changed limit re-arms its alerts, a rename and entry edits do not, a removed line forgets
        u = _alert_person(c, made, "Reset")
        r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}, {"category_id": transport, "allocated_amount": 100}],
                    1000, name="Reset")
        bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
        _entry(u["book"], u["acc"], GROC, 85, _noon(start))
        _entry(u["book"], u["acc"], TRANSPORT, 90, _noon(start))
        n = await budget_alerts.check_book(u["book"])
        check(n == 2 and _alert_rows(bid) == {(groc, 80), (transport, 80)}, "alerts: reset: two lines alerted first", (n, _alert_rows(bid)))
        before = _notices(u["id"], bid, "budget_threshold")
        r = c.put(f"/api/budgets/{bid}", headers=u["h"], json={"category_budgets": [
            {"category_id": groc, "allocated_amount": 200}, {"category_id": transport, "allocated_amount": 100}],
            "total_budget": 1000})
        check(r.status_code == 200, "alerts: reset: the PUT raising the Groceries limit to 200 works", f"{r.status_code} {r.text[:200]}")
        check(_alert_rows(bid) == {(transport, 80)},
              "alerts: reset: the changed line's rows are cleared, the other line's stay", _alert_rows(bid))
        after_put = _notices(u["id"], bid, "budget_threshold")
        check(after_put == before, "alerts: reset: the PUT's own check sends nothing (Groceries is at 42.5% of 200)",
              (before, after_put))
        _entry(u["book"], u["acc"], GROC, 80, _noon(start))  # 165 of 200 = 82.5%
        n = await budget_alerts.check_book(u["book"])
        check(n == 1 and _notices(u["id"], bid, "budget_threshold", label_groc) == 2 and _alert_rows(bid) == {(groc, 80), (transport, 80)},
              "alerts: reset: 82.5% of the new limit sends a new threshold notice for Groceries", (n, _alert_rows(bid)))
        r = c.put(f"/api/budgets/{bid}", headers=u["h"], json={"name": "Reset renamed"})
        check(r.status_code == 200 and _alert_rows(bid) == {(groc, 80), (transport, 80)},
              "alerts: reset: a PUT of only the name clears nothing", (r.status_code, _alert_rows(bid)))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0, "alerts: reset: and nothing is sent after it", n)
        r = c.put(f"/api/budgets/{bid}", headers=u["h"], json={"category_budgets": [
            {"category_id": transport, "allocated_amount": 100}], "total_budget": 1000})
        check(r.status_code == 200 and _alert_rows(bid) == {(transport, 80)},
              "alerts: reset: a PUT that removes the Groceries line forgets its rows, Transport's stay", (r.status_code, _alert_rows(bid)))
        db.sql("INSERT INTO budget_alerts (budget_id, line, level) VALUES (%s, '', 80)", bid)
        r = c.put(f"/api/budgets/{bid}", headers=u["h"], json={"total_budget": 500})  # 90 of 500: no new alert
        check(r.status_code == 200 and _alert_rows(bid) == {(transport, 80)},
              "alerts: reset: a changed total clears the '' rows only", (r.status_code, _alert_rows(bid)))

        # ---- a finished budget at 90%, an upcoming one, and a K0 line with spending: nothing
        u = _alert_person(c, made, "Quiet")
        today = datetime.now(UTC).date()
        old_id, soon_id = f"bf-old-{uuid.uuid4().hex[:6]}", f"bf-soon-{uuid.uuid4().hex[:6]}"
        _window_budget(u["book"], old_id, "Finished", today - timedelta(days=20), today - timedelta(days=5),
                       [(groc, 100)], 100)
        _entry(u["book"], u["acc"], GROC, 90, _noon(today - timedelta(days=10)))
        _window_budget(u["book"], soon_id, "Upcoming", today + timedelta(days=5), today + timedelta(days=12),
                       [(groc, 100)], 100)
        _entry(u["book"], u["acc"], GROC, 90, _noon(today + timedelta(days=6)))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0 and not _alert_rows(old_id) and not _alert_rows(soon_id),
              "alerts: a finished budget at 90% and an upcoming budget send nothing", n)
        zero = f"bf-zero-{uuid.uuid4().hex[:6]}"
        _window_budget(u["book"], zero, "Zero line", today - timedelta(days=3), today + timedelta(days=3),
                       [(transport, 0)], 1000)
        _entry(u["book"], u["acc"], TRANSPORT, 5, _noon(today - timedelta(days=1)))
        n = await budget_alerts.check_book(u["book"])
        check(n == 0 and not _alert_rows(zero), "alerts: a K0 line with spending sends no percentage alert", n)

        # ---- robustness: the edit lock, a failed send, one failing check not stopping the others
        await _alerts_robustness(c, made, budget_alerts)

        # ---- the migration seeds the table from the stored percentages
        await _alerts_migration(c, made, budget_alerts)
    finally:
        _cleanup(made)
        await dispose_engine()


async def _alerts_robustness(c, made, budget_alerts):
    """BF-1 (a limit edit and the alert check share the budget's row lock), BF-2 (a send that fails releases its
    claim), BF-6 (a failing budget or currency does not stop the rest)."""
    from sqlalchemy import text
    from sql import budgets as budgets_db
    from sql.db import execute, transaction
    groc = _cat(GROC)["id"]
    label_groc = "Food & Daily Living - Groceries"

    # ---- BF-1: an edit in flight (limit raised, not yet committed) holds the row; a check at that moment waits for it
    # and then reads the new limit, so it sends nothing. Without the lock it would read the old limit and send.
    u = _alert_person(c, made, "Lock")
    r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Lock")
    bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
    _entry(u["book"], u["acc"], GROC, 85, _noon(start))
    locked, release = asyncio.Event(), asyncio.Event()

    async def edit_in_flight():
        async with transaction():
            await budgets_db.lock_budget(bid)
            await execute(text("UPDATE budget_allocations SET allocated_amount = 1000 WHERE budget_id = :b").bindparams(b=bid))
            locked.set()
            await release.wait()

    editing = asyncio.create_task(edit_in_flight())
    await asyncio.wait_for(locked.wait(), 10)
    checking = asyncio.create_task(budget_alerts.check_book(u["book"]))
    await asyncio.sleep(1.0)
    waiting = not checking.done()
    release.set()
    await editing
    n = await checking
    check(waiting, "alerts: lock: a check waits while a limit edit holds the budget's row")
    check(n == 0 and _notices(u["id"], bid, "budget_threshold") == 0 and not _alert_rows(bid),
          "alerts: lock: and then reads the new limit (8.5%) and sends nothing", (n, _alert_rows(bid)))
    # the real route, at the same moment as a check: each limit change re-arms the alert and the notice goes out
    # exactly once per change (85 spent stays at 80% or more of every limit used: 85/101 .. 85/103)
    u = _alert_person(c, made, "Lock2")
    r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Lock2")
    bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
    _entry(u["book"], u["acc"], GROC, 85, _noon(start))
    await budget_alerts.check_book(u["book"])
    for round_, limit in enumerate((101, 102, 103), start=2):
        put, n = await asyncio.gather(
            asyncio.to_thread(c.put, f"/api/budgets/{bid}", headers=u["h"], json={
                "category_budgets": [{"category_id": groc, "allocated_amount": limit}], "total_budget": 1000}),
            budget_alerts.check_book(u["book"]))
        await budget_alerts.check_book(u["book"])  # whatever the race left due
        check(put.status_code == 200 and _notices(u["id"], bid, "budget_threshold") == round_,
              f"alerts: lock: a PUT changing the limit to {limit} at the same moment as a check gives exactly one new "
              f"notice (total {round_})", (put.status_code, n, _notices(u["id"], bid, "budget_threshold")))

    # ---- BF-2: a send that fails leaves no claim; the next check sends the notice
    u = _alert_person(c, made, "Fail")
    r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Fail")
    bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
    _entry(u["book"], u["acc"], GROC, 85, _noon(start))
    real_send = budget_alerts.send_budget_alert

    async def boom(*a, **k):
        raise RuntimeError("boom")
    budget_alerts.send_budget_alert = boom
    try:
        n = await budget_alerts.check_book(u["book"])
    finally:
        budget_alerts.send_budget_alert = real_send
    check(n == 0 and not _alert_rows(bid) and _notices(u["id"], bid, "budget_threshold") == 0,
          "alerts: failed send: a send that raises sends nothing and leaves no claimed row", (n, _alert_rows(bid)))
    n = await budget_alerts.check_book(u["book"])
    check(n == 1 and _notices(u["id"], bid, "budget_threshold", label_groc) == 1 and _alert_rows(bid) == {(groc, 80)},
          "alerts: failed send: the next check sends the notice, once", (n, _alert_rows(bid)))

    # ---- BF-2 (once per level): 80 sent, then the 100 send fails: the 80 claim stays, 80 never sends again, 100 retries
    u = _alert_person(c, made, "Levels")
    r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Levels")
    bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
    e85 = _entry(u["book"], u["acc"], GROC, 85, _noon(start))
    n = await budget_alerts.check_book(u["book"])
    check(n == 1 and _alert_rows(bid) == {(groc, 80)}, "alerts: levels: 85% sends the 80 notice", (n, _alert_rows(bid)))
    _entry(u["book"], u["acc"], GROC, 20, _noon(start))  # 105%
    budget_alerts.send_budget_alert = boom
    try:
        n = await budget_alerts.check_book(u["book"])
    finally:
        budget_alerts.send_budget_alert = real_send
    check(n == 0 and _alert_rows(bid) == {(groc, 80)},
          "alerts: levels: the 100 send fails: only the 100 claim is released, the 80 row sent earlier stays",
          (n, _alert_rows(bid)))
    db.sql("DELETE FROM transactions WHERE id = %s", e85)  # drops to 20%... back up to 85 below
    _entry(u["book"], u["acc"], GROC, 65, _noon(start))  # 85% again
    n = await budget_alerts.check_book(u["book"])
    check(n == 0 and _notices(u["id"], bid, "budget_threshold") == 1,
          "alerts: levels: back at 85% the 80 notice does not go out a second time", (n, _alert_rows(bid)))
    _entry(u["book"], u["acc"], GROC, 20, _noon(start))  # 105% again
    n = await budget_alerts.check_book(u["book"])
    check(n == 1 and _notices(u["id"], bid, "budget_exceeded") == 1 and _alert_rows(bid) == {(groc, 80), (groc, 100)},
          "alerts: levels: the 100 notice retries and is sent once", (n, _alert_rows(bid)))

    # ---- both levels claimed at once and the send fails: a release that fails for one level doesn't keep the other claimed
    u = _alert_person(c, made, "Release")
    r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Release")
    bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
    _entry(u["book"], u["acc"], GROC, 105, _noon(start))
    real_release, released = budget_alerts.alerts_db.release, []

    async def release_fails_first(budget_id, line, level):
        released.append(level)
        if len(released) == 1:
            raise RuntimeError("boom")
        await real_release(budget_id, line, level)
    budget_alerts.send_budget_alert = boom
    budget_alerts.alerts_db.release = release_fails_first
    try:
        n = await budget_alerts.check_book(u["book"])
    finally:
        budget_alerts.send_budget_alert = real_send
        budget_alerts.alerts_db.release = real_release
    check(n == 0 and _alert_rows(bid) == {(groc, 80)},
          "alerts: release: the 80 release fails, the 100 claim is still released", (n, released, _alert_rows(bid)))
    n = await budget_alerts.check_book(u["book"])
    check(n == 1 and _notices(u["id"], bid, "budget_exceeded") == 1 and _notices(u["id"], bid, "budget_threshold") == 0,
          "alerts: release: the next check sends the 100 notice, once", (n, _alert_rows(bid)))

    # ---- one failing background check cannot skip the one queued after it (transaction_routes._isolated)
    import transaction_routes
    ran = []

    async def failing():
        raise RuntimeError("boom")

    async def after():
        ran.append("after")
    await transaction_routes._isolated(failing)
    await transaction_routes._isolated(after)
    check(ran == ["after"], "alerts: a failing background task is logged and swallowed (the next one still runs)", ran)

    # ---- BF-6: one budget that fails to send does not stop the other budget of the book
    u = _alert_person(c, made, "Two")
    first = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Two A").json()["id"]
    second = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Two B").json()["id"]
    start = _som(u["book"])
    _entry(u["book"], u["acc"], GROC, 85, _noon(start))

    # the newest budget is checked first: that is the one that fails, so the older one shows it goes on
    newest = db.sql("SELECT id FROM budgets WHERE book_id = %s ORDER BY created_at DESC, id LIMIT 1", u["book"])[0]["id"]
    first, second = (second, first) if newest == second else (first, second)  # first: the failing (newest) one

    async def boom_first(book_id, budget, level, label):
        if budget["_id"] == first:
            raise RuntimeError("boom")
        return await real_send(book_id, budget, level, label)
    budget_alerts.send_budget_alert = boom_first
    try:
        n = await budget_alerts.check_book(u["book"])
    finally:
        budget_alerts.send_budget_alert = real_send
    check(n == 1 and _notices(u["id"], second, "budget_threshold") == 1 and not _alert_rows(first),
          "alerts: one budget failing to send does not stop the next budget's notice (and its claim is released)",
          (n, _alert_rows(first), _alert_rows(second)))

    # ---- BF-6: check_currencies: the first currency's check raises, the second is still checked
    u = _alert_person(c, made, "Cur")
    r = _create(c, u, [{"category_id": groc, "allocated_amount": 100}], 1000, name="Cur mmk", currency="mmk")
    bid, start = r.json()["id"], date.fromisoformat(r.json()["start_date"][:10])
    _entry(u["book"], _account(c, u, "mmk", "Kyat"), GROC, 85, _noon(start), currency="mmk")
    real_check, seen = budget_alerts.check_book, []

    async def flaky(book_id, currency=None):
        seen.append(currency)
        if currency == "usd":
            raise RuntimeError("boom")
        return await real_check(book_id, currency)
    budget_alerts.check_book = flaky
    try:
        await budget_alerts.check_currencies(u["book"], ("usd", "mmk", "usd"))
    finally:
        budget_alerts.check_book = real_check
    check(seen == ["usd", "mmk"] and _notices(u["id"], bid, "budget_threshold") == 1,
          "alerts: check_currencies: the first currency raising does not skip the second (each once), whose notice is sent",
          (seen, _notices(u["id"], bid, "budget_threshold")))


async def _alerts_migration(c, made, budget_alerts):
    """The budget_alerts migration's seed and round trip. It downgrades and upgrades the SHARED e2e database (the one
    the stub server is running on) while the stub runs, and leaves it at head at the end: run nothing else against the
    stub at the same time."""
    import test_plans as t  # noqa: E402  (alembic helper)
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from plans_subscription_checks import head_revision  # noqa: E402
    head = head_revision()
    chain = {r.revision for r in ScriptDirectory.from_config(
        Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).walk_revisions()}
    with t.connect() as conn:
        at = t.current_revision(conn)
    check(REV_ALERTS in chain and at == head,
          f"alerts: migration: the budget_alerts migration {REV_ALERTS} is in the chain and the database is at head",
          (at, head))
    groc = _cat(GROC)["id"]
    u = _alert_person(c, made, "Seed")
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE_ALERTS)
        check(ok, f"alerts: migration: downgrade to {REV_BEFORE_ALERTS} runs", out)
        if not ok:
            return
        check("budget_alerts" not in _alerts_tables(), "alerts: migration: the downgrade drops budget_alerts")
        today = datetime.now(UTC).date()
        bid = f"bf-seed-{uuid.uuid4().hex[:6]}"
        _legacy_budget(u["book"], bid, "Seeded", today - timedelta(days=3), today + timedelta(days=3), [(groc, 100)],
                       100, stored_pct=90, stored_line_pct=85)
        db.sql("INSERT INTO notifications (id, user_id, type, title, message, budget_id, book_id) VALUES "
               "(%s, %s, 'budget_threshold', 't', %s, %s, %s)", str(uuid.uuid4()), u["id"],
               "You've spent 80% of your 'Food & Daily Living - Groceries' budget in 'Seeded'. 85%", bid, u["book"])
        for round_ in ("upgrade", "again"):
            ok, out = t.alembic("upgrade", "head")
            check(ok, f"alerts: migration: upgrade head runs ({round_})", out)
            if not ok:
                return
            check(_alert_rows(bid) == {(groc, 80), ("", 80)},
                  f"alerts: migration ({round_}): the stored 85% line and 90% total are seeded as (line,80) and ('',80)",
                  _alert_rows(bid))
            if round_ == "upgrade":
                _entry(u["book"], u["acc"], GROC, 86, _noon(today - timedelta(days=1)))
                n = await budget_alerts.check_book(u["book"])
                check(n == 0 and _notices(u["id"], bid, "budget_threshold") == 1,
                      "alerts: migration: an entry after the deploy (line 86, total 86) sends no new 80% notice", n)
                ok, out = t.alembic("downgrade", REV_BEFORE_ALERTS)
                check(ok and "budget_alerts" not in _alerts_tables(),
                      "alerts: migration: downgrade, upgrade and downgrade again: the round trip runs", out)
                if not ok:
                    return
    finally:
        ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "alerts: migration: the e2e database is left at head", out)


def _alerts_tables():
    return {r["table_name"] for r in db.sql("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def section_alerts():
    asyncio.run(_alerts_async())


# ----------------------------------------------------------------------------------------------------- no_recount
def _wait_for(fn, timeout=8.0):
    end = clock.time() + timeout
    while True:
        v = fn()
        if v or clock.time() > end:
            return v
        clock.sleep(0.25)


def _settled(count):
    """count() once the first notice is there (the check after an entry write is a background task) and a moment more
    has passed, in which a second one would show."""
    _wait_for(lambda: count() >= 1)
    clock.sleep(1)
    return count()


def _tx(c, u, key, amount, when, **fields):
    return c.post("/api/transactions", headers=u["h"], json={
        "type": "outflow", "category_id": _cat(key)["id"], "amount": amount, "currency": "usd",
        "date": when.isoformat(), "account_id": u["acc"], **fields})


def _running(c, u, today, name):
    """A budget with one K100 Groceries line (total K1000) from 3 days before the book's today to 3 days after; its id."""
    r = c.post("/api/budgets", headers=u["h"], json={
        "name": name, "period": "custom", "currency": "usd", "total_budget": 1000,
        "start_date": (today - timedelta(days=3)).isoformat(), "end_date": (today + timedelta(days=3)).isoformat(),
        "category_budgets": [{"category_id": _cat(GROC)["id"], "allocated_amount": 100}]})
    check(r.status_code == 200, f"no_recount: the {name} budget is created", f"{r.status_code} {r.text[:200]}")
    return r.json()["id"]


def _figures(g):
    return (g.get("total_spent"), g.get("remaining_budget"), g.get("percentage_used"), g.get("status"),
            [(x["spent_amount"], x["percentage_used"], x["is_exceeded"]) for x in g.get("category_budgets", [])])


async def _no_recount_async():
    import inspect
    import budget_service as bs
    import notification_service as ns
    from sql import budgets as budgets_db
    from sql.db import dispose_engine
    from tz_utils import local_today
    from user_zones import book_zone
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    label = "Food & Daily Living - Groceries"
    try:
        gone = [n for n in ("update_budget_spent_amounts", "refresh_budget_state_if_stale", "update_relevant_budgets",
                            "update_budgets_in_range", "update_all_book_budgets") if hasattr(bs, n)]
        check(not gone, "no_recount: budget_service has no recount function left", gone)
        check(not hasattr(ns, "check_budget_notifications") and not hasattr(budgets_db, "stored_state"),
              "no_recount: notification_service.check_budget_notifications and sql.budgets.stored_state are gone")
        check("recompute" not in inspect.signature(bs.get_running_budgets).parameters,
              "no_recount: get_running_budgets(book_id, currency=None) has no recompute")

        # ---- an entry created through the API: one notice, from the check after the write
        u = _alert_person(c, made, "Create")
        tz = await book_zone(u["book"])
        today = local_today(tz)
        bid = _running(c, u, today, "Create")
        r = _tx(c, u, GROC, 85, _noon(today))
        check(r.status_code == 200, "no_recount: create: the K85 Groceries entry is saved", f"{r.status_code} {r.text[:200]}")
        n = _settled(lambda: _notices(u["id"], bid, "budget_threshold", label))
        check(n == 1 and _notices(u["id"], bid, "budget_exceeded") == 0,
              "no_recount: create: K85 on a K100 line sends exactly one budget_threshold", n)

        # ---- an entry edited from 50% to 85%
        u = _alert_person(c, made, "Edit")
        bid = _running(c, u, today, "Edit")
        r = _tx(c, u, GROC, 50, _noon(today))
        eid = r.json().get("id") if r.status_code == 200 else None
        clock.sleep(1.5)
        check(eid and _notices(u["id"], bid, "budget_threshold") == 0, "no_recount: edit: K50 (50%) sends nothing",
              f"{r.status_code} {r.text[:200]}")
        r = c.put(f"/api/transactions/{eid}", headers=u["h"], json={"amount": 85})
        n = _settled(lambda: _notices(u["id"], bid, "budget_threshold", label))
        check(r.status_code == 200 and n == 1, "no_recount: edit: changing it to K85 sends exactly one budget_threshold",
              (r.status_code, n))

        # ---- a delete runs the check too: an alert made due by an entry no check saw is sent then
        u = _alert_person(c, made, "Delete")
        bid = _running(c, u, today, "Delete")
        r = _tx(c, u, FUEL, 10, _noon(today))
        fid = r.json().get("id") if r.status_code == 200 else None
        clock.sleep(1.5)
        _entry(u["book"], u["acc"], GROC, 85, _noon(today))  # in the database: no check runs
        check(fid and _notices(u["id"], bid, "budget_threshold") == 0,
              "no_recount: delete: an 85% Groceries line nobody checked has sent nothing yet")
        r = c.delete(f"/api/transactions/{fid}", headers=u["h"])
        n = _settled(lambda: _notices(u["id"], bid, "budget_threshold", label))
        check(r.status_code == 200 and n == 1,
              "no_recount: delete: deleting an entry sends the due budget_threshold, exactly once", (r.status_code, n))

        # ---- a recurring repeat: 45 yesterday, the recurring job adds today's 45 (90%)
        u = _alert_person(c, made, "Repeat")
        bid = _running(c, u, today, "Repeat")
        r = _tx(c, u, GROC, 45, _noon(today - timedelta(days=1)),
                recurrence={"enabled": True, "config": {"frequency": "daily"}})
        clock.sleep(1.5)
        check(r.status_code == 200 and _notices(u["id"], bid, "budget_threshold") == 0,
              "no_recount: recurring: the K45 daily entry from yesterday sends nothing", f"{r.status_code} {r.text[:200]}")
        created = await stubenv.run_local_job("recurring_transactions", u["book"])
        g = c.get(f"/api/budgets/{bid}", headers=u["h"]).json()
        n = _notices(u["id"], bid, "budget_threshold", label)
        check(created == 1 and g["total_spent"] == 90 and n == 1,
              "no_recount: recurring: the job's repeat (90%) sends exactly one budget_threshold",
              (created, g["total_spent"], n))

        # ---- a move between own accounts: no notice (not even a due one), no figure changes
        u = _alert_person(c, made, "Move")
        other = _account(c, u, "usd", "A2")
        bid = _running(c, u, today, "Move")
        _entry(u["book"], u["acc"], GROC, 85, _noon(today))  # due, but no check has run
        before = c.get(f"/api/budgets/{bid}", headers=u["h"]).json()
        mv = c.post("/api/moves", headers=u["h"], json={"from_account_id": u["acc"], "to_account_id": other,
                                                       "amount": 40, "date": _noon(today).isoformat()})
        clock.sleep(2)
        after = c.get(f"/api/budgets/{bid}", headers=u["h"]).json()
        check(mv.status_code == 200 and _notices(u["id"], bid, "budget_threshold") == 0
              and _notices(u["id"], bid, "budget_exceeded") == 0,
              "no_recount: move: a move between own accounts sends no notice (a move is never spending)",
              f"{mv.status_code} {mv.text[:200]}")
        check(_figures(before) == _figures(after) and after.get("total_spent") == 85,
              "no_recount: move: and changes no figure", (_figures(before), _figures(after)))

        # ---- POST /refresh sends that due alert, before it answers
        r = c.post(f"/api/budgets/{bid}/refresh", headers=u["h"])
        check(r.status_code == 200 and r.json() == {"message": "Budget refreshed successfully"}
              and _notices(u["id"], bid, "budget_threshold", label) == 1,
              "no_recount: refresh: POST /refresh answers 200 with its message and has sent the due budget_threshold",
              (r.status_code, r.text[:200], _notices(u["id"], bid, "budget_threshold")))

        # ---- reading a budget that started today announces nothing; the budget_now_active job does, once
        u = _alert_person(c, made, "Starts")
        sid = f"bf-start-{uuid.uuid4().hex[:6]}"
        _window_budget(u["book"], sid, "Starts today", today, today + timedelta(days=6), [(_cat(GROC)["id"], 100)],
                       1000, status="upcoming", is_active=False, started_notified=False)
        _entry(u["book"], u["acc"], GROC, 85, _noon(today))  # due, but no check has run
        g = c.get(f"/api/budgets/{sid}", headers=u["h"])
        c.get("/api/budgets", headers=u["h"])
        clock.sleep(1.5)
        check(g.status_code == 200 and g.json()["status"] == "active"
              and _notices(u["id"], sid, "budget_now_active") == 0 and _notices(u["id"], sid, "budget_threshold") == 0,
              "no_recount: started: reading a budget that started today (it reads active) sends no budget_now_active "
              "and no alert", (g.status_code, _notices(u["id"], sid, "budget_now_active")))
        await ns.budget_now_active_for_book(u["book"], today, tz)
        check(_notices(u["id"], sid, "budget_now_active") == 1,
              "no_recount: started: the budget_now_active job sends exactly one budget_now_active",
              _notices(u["id"], sid, "budget_now_active"))
        check(_notices(u["id"], sid, "budget_threshold", label) == 1,
              "no_recount: started: and its daily alert check sends the due budget_threshold",
              _notices(u["id"], sid, "budget_threshold"))
        await ns.budget_now_active_for_book(u["book"], today, tz)
        check(_notices(u["id"], sid, "budget_now_active") == 1 and _notices(u["id"], sid, "budget_threshold") == 1,
              "no_recount: started: a second run sends nothing more",
              (_notices(u["id"], sid, "budget_now_active"), _notices(u["id"], sid, "budget_threshold")))

        # ---- the daily job carries on when its alert check fails (BF-10)
        u = _alert_person(c, made, "Guard")
        gid = f"bf-guard-{uuid.uuid4().hex[:6]}"
        _window_budget(u["book"], gid, "Guard starts", today, today + timedelta(days=6), [(_cat(GROC)["id"], 100)],
                       1000, status="upcoming", is_active=False, started_notified=False)
        _entry(u["book"], u["acc"], GROC, 85, _noon(today))
        import budget_alerts
        real_check = budget_alerts.check_book

        async def boom(*a, **k):
            raise RuntimeError("boom")
        budget_alerts.check_book = boom
        try:
            await ns.budget_now_active_for_book(u["book"], today, tz)
            returned = True
        except Exception as e:
            returned = repr(e)
        finally:
            budget_alerts.check_book = real_check
        check(returned is True and _notices(u["id"], gid, "budget_now_active") == 1
              and _notices(u["id"], gid, "budget_threshold") == 0,
              "no_recount: guard: a failing daily alert check is swallowed; the job returns and the budget_now_active "
              "notice is still sent", (returned, _notices(u["id"], gid, "budget_now_active")))
        n = await real_check(u["book"])
        check(n == 1 and _notices(u["id"], gid, "budget_threshold", label) == 1,
              "no_recount: guard: and the next check sends the alert the failed one left", n)

        # ---- a finished auto-create budget: a read does not roll it over, the budget_rollovers job does
        u = _alert_person(c, made, "Roll")
        rid = f"bf-roll-{uuid.uuid4().hex[:6]}"
        _window_budget(u["book"], rid, "Rolls", today - timedelta(days=7), today - timedelta(days=1),
                       [(_cat(GROC)["id"], 100)], 1000, auto_create_enabled=True, auto_create_with_ai=False)
        g = c.get(f"/api/budgets/{rid}", headers=u["h"])
        c.get("/api/budgets", headers=u["h"])
        clock.sleep(1.5)

        def children():
            return db.sql("SELECT id, start_date FROM budgets WHERE parent_budget_id = %s", rid)
        check(g.status_code == 200 and g.json()["status"] == "completed" and not children(),
              "no_recount: rollover: reading a finished auto-create budget does not roll it over",
              (g.status_code, children()))
        stats = await bs.budget_rollovers_for_book(u["book"], today, tz)
        kids = children()
        check(stats["created"] == 1 and len(kids) == 1 and kids[0]["start_date"] == today,
              "no_recount: rollover: the budget_rollovers job creates the next budget, from today", (stats, kids))
    finally:
        _cleanup(made)
        await dispose_engine()


def section_no_recount():
    asyncio.run(_no_recount_async())


# ------------------------------------------------------------------------------------------------- migration_drop
REV_DROP = "b5d8f1a3c7e2"
DERIVED_BUDGET_COLUMNS = {"total_spent", "remaining_budget", "percentage_used", "status", "is_active"}
DERIVED_LINE_COLUMNS = {"spent_amount", "percentage_used", "is_exceeded"}
RESPONSE_KEYS = {"id", "book_id", "name", "period", "start_date", "end_date", "category_budgets", "total_budget",
                 "total_spent", "remaining_budget", "percentage_used", "status", "description", "is_active", "created_at",
                 "updated_at", "auto_create_enabled", "auto_create_with_ai", "parent_budget_id", "currency"}


def _alembic_output(*args):
    """Run an Alembic command against the e2e database -> (ok, its whole output: the migration's printed list too)."""
    from alembic_fixture import run_alembic
    return run_alembic(*args)


def _columns_of(table):
    return {r["column_name"] for r in db.sql(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s", table)}


def _constraint_def(name):
    rows = db.sql("SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname = %s", name)
    return rows[0]["d"] if rows else None


def section_migration_drop():
    """Downgrades and upgrades the SHARED e2e database (the one the stub server runs on) and leaves it at head: run
    nothing else against the stub at the same time."""
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    head = head_revision()
    try:
        with t.connect() as conn:
            at = t.current_revision(conn)
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        chain = [r.revision for r in ScriptDirectory.from_config(
            Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).walk_revisions()]
        in_chain = REV_DROP in chain and REV_ALERTS in chain[chain.index(REV_DROP):]
        check(in_chain and at == head,
              f"migration_drop: the chain has the figures-drop migration {REV_DROP} (after {REV_ALERTS}) and the database "
              f"is at the head", (at, head, chain[:4]))
        check(not (DERIVED_BUDGET_COLUMNS & _columns_of("budgets")) and not (DERIVED_LINE_COLUMNS & _columns_of("budget_allocations")),
              "migration_drop: at head budgets and budget_allocations have none of the eight stored figure columns",
              (DERIVED_BUDGET_COLUMNS & _columns_of("budgets"), DERIVED_LINE_COLUMNS & _columns_of("budget_allocations")))
        if not in_chain or at != head:
            return
        check(_constraint_def("ck_budgets_status") is None and _constraint_def("ck_budgets_totals_finite") is None
              and "spent_amount" not in (_constraint_def("ck_budget_allocations_amounts_finite") or "spent_amount")
              and "allocated_amount" in (_constraint_def("ck_budget_allocations_amounts_finite") or ""),
              "migration_drop: the status and totals checks are gone; the line check keeps its bounds on allocated_amount",
              (_constraint_def("ck_budgets_status"), _constraint_def("ck_budget_allocations_amounts_finite")))

        u = _person(c, made, "Drop")
        _hold_jobs(u["id"], u["book"])
        acc = _account(c, u, "usd", "D1")
        food, groc, transport = _cat(FOOD)["id"], _cat(GROC)["id"], _cat(TRANSPORT)["id"]
        som = _som(u["book"])
        mid = datetime.combine(som + timedelta(days=1), time(12, 0))
        lines = [{"category_id": food, "allocated_amount": 100}, {"category_id": groc, "allocated_amount": 70}]
        fresh = _create(c, u, lines, 200, name="Fresh").json()["id"]
        stale = _create(c, u, lines, 200, name="Stale").json()["id"]
        over = _create(c, u, [{"category_id": transport, "allocated_amount": 10}], 10, name="Over").json()["id"]
        _entry(u["book"], acc, GROC, 30, mid)
        _entry(u["book"], acc, REST, 20, mid)
        _entry(u["book"], acc, FUEL, 15, mid)  # over: Transport 15 of 10
        before = {k: c.get(f"/api/budgets/{k}", headers=u["h"]).json() for k in (fresh, stale, over)}
        check(all(set(v) == RESPONSE_KEYS for v in before.values())
              and (before[fresh]["total_spent"], before[fresh]["status"]) == (50, "active")
              and before[over]["status"] == "exceeded",
              "migration_drop: before, every budget answers with all BudgetResponse keys (Fresh spent 50 active, Over "
              "exceeded)", {k: (set(RESPONSE_KEYS) ^ set(v), v.get("total_spent"), v.get("status")) for k, v in before.items()})

        # ---- downgrade: the columns are back, filled from the entries
        ok, out = _alembic_output("downgrade", REV_ALERTS)
        check(ok, f"migration_drop: downgrade to {REV_ALERTS} runs", out[-500:])
        if not ok:
            return
        check(DERIVED_BUDGET_COLUMNS <= _columns_of("budgets") and DERIVED_LINE_COLUMNS <= _columns_of("budget_allocations"),
              "migration_drop: the downgrade adds the eight columns back")
        row = lambda k: db.sql("SELECT total_spent, remaining_budget, percentage_used, status, is_active FROM budgets "
                               "WHERE id = %s", k)[0]
        r1, r3 = row(fresh), row(over)
        check((r1["total_spent"], r1["remaining_budget"], r1["percentage_used"], r1["status"], r1["is_active"])
              == (Decimal("50"), Decimal("150"), Decimal("25"), "active", True)
              and (r3["total_spent"], r3["status"]) == (Decimal("15"), "exceeded"),
              "migration_drop: the downgrade fills total 50, remaining 150, 25% and active for Fresh, and exceeded for "
              "Over (a line is over)", (r1, r3))
        lines_stored = {r["category_id"]: (r["spent_amount"], r["percentage_used"], r["is_exceeded"]) for r in db.sql(
            "SELECT category_id, spent_amount, percentage_used, is_exceeded FROM budget_allocations WHERE budget_id = %s",
            fresh)}
        check(lines_stored == {food: (Decimal("50"), Decimal("50"), False), groc: (Decimal("30"), Decimal("42.86"), False)},
              "migration_drop: ... and each line's spent and percentage (Food 50 / 50%, Groceries 30 / 42.86%)",
              lines_stored)
        check(_constraint_def("ck_budgets_status") is not None and _constraint_def("ck_budgets_totals_finite") is not None
              and "spent_amount" in (_constraint_def("ck_budget_allocations_amounts_finite") or ""),
              "migration_drop: ... and the two budget checks and the three-column line check are back")

        # ---- upgrade: a stale stored total is in the printed difference list, a fresh one is not
        db.sql("UPDATE budgets SET total_spent = 999 WHERE id = %s", stale)
        ok, out = _alembic_output("upgrade", "head")
        check(ok, "migration_drop: upgrade head runs although a stored figure is stale", out[-500:])
        if not ok:
            return
        diffs = [ln for ln in out.splitlines() if ln.strip().startswith("budget ")]
        check(any(stale in ln and "total_spent" in ln and "stored 999" in ln and "computed 50" in ln for ln in diffs)
              and not any(fresh in ln or over in ln for ln in diffs),
              "migration_drop: the printed difference list names the stale budget's total_spent (stored 999, computed "
              "50) and no fresh budget", diffs[:5])
        check(not (DERIVED_BUDGET_COLUMNS & _columns_of("budgets")) and not (DERIVED_LINE_COLUMNS & _columns_of("budget_allocations")),
              "migration_drop: after the upgrade the eight columns are gone")
        after = {k: c.get(f"/api/budgets/{k}", headers=u["h"]).json() for k in before}
        check(after == before, "migration_drop: the API answers the same for every budget as before (the stale stored "
              "total plays no part)", {k: [f for f in after[k] if after[k][f] != before[k][f]] for k in before})

        # ---- round trip through the older revision too
        ok, out = _alembic_output("downgrade", REV_BEFORE_ALERTS)
        check(ok, f"migration_drop: downgrade to {REV_BEFORE_ALERTS} (through the alerts migration) runs", out[-500:])
        ok2, out2 = _alembic_output("upgrade", "head")
        check(ok and ok2, "migration_drop: and upgrading again runs", out2[-500:])
        after = {k: c.get(f"/api/budgets/{k}", headers=u["h"]).json() for k in before}
        check(after == before, "migration_drop: after the round trip the API figures are the same",
              {k: [f for f in after[k] if after[k][f] != before[k][f]] for k in before})
    finally:
        ok, out = _alembic_output("upgrade", "head")  # whatever happened above, leave the database at head
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "migration_drop: the e2e database is left at head", out[-300:])
        _cleanup(made)


# ------------------------------------------------------------------------------------------------- started_notice
def section_started_notice():
    """Creating a running budget says what kind it is, as a sentence, in the person's language."""
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    MY = {"weekly": "အပတ်စဉ်ဘတ်ဂျက်", "monthly": "လစဉ်ဘတ်ဂျက်", "yearly": "နှစ်စဉ်ဘတ်ဂျက်", "custom": "ဘတ်ဂျက်"}
    try:
        u = _person(c, made, "Started")
        som = _som(u["book"])
        today = _today(u["book"])
        for lang in ("en", "my"):
            db.sql("UPDATE users SET language = %s WHERE id = %s", lang, u["id"])
            for period in MY:
                name = f"B-{lang}-{period}"
                body = {"name": name, "period": period, "currency": "usd", "total_budget": 200,
                        "start_date": (som if period in ("monthly", "yearly") else today).isoformat(),
                        "category_budgets": [{"category_id": _cat(FOOD)["id"], "allocated_amount": 200}]}
                if period == "custom":
                    body["end_date"] = (today + timedelta(days=3)).isoformat()
                r = c.post("/api/budgets", headers=u["h"], json=body)
                got = [x["message"] for x in db.sql(
                    "SELECT message FROM notifications WHERE user_id = %s AND type = 'budget_started' AND budget_id = %s",
                    u["id"], r.json().get("id"))] if r.status_code == 200 else [r.text[:200]]
                kind = "" if period == "custom" else f" {period}"
                want = (f"Your '{name}'{kind} budget has started. Total budget: $200.00" if lang == "en"
                        else f"'{name}' {MY[period]} စတင်ပါပြီ။ စုစုပေါင်းဘတ်ဂျက်- $200.00")
                check(got == [want], f"started_notice: a {period} budget in {lang}", got)
    finally:
        _cleanup(made)


SECTIONS = {"read_figures": section_read_figures, "started_notice": section_started_notice, "alerts": section_alerts, "no_recount": section_no_recount,
            "migration_drop": section_migration_drop}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        try:
            SECTIONS[name]()
        except Exception as e:  # noqa: BLE001  (one broken section must not hide the others)
            import traceback
            traceback.print_exc()
            check(False, f"{name}: the section ran to the end", repr(e))
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
