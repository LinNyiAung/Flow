"""Budget figures worked out on read (docs/superpowers/specs/2026-12-13-budget-figures-design.md). One function per
section, called from main() (or only the sections named on the command line).

Sections:
  read_figures -- Task 1: GET /api/budgets/{id} and the summary carry spent, remaining, percentages and status worked
    out from the entries when read, not the stored columns. Entries are inserted with SQL so that no recount runs (the
    stored figures stay stale): a main line counts its subs, the total counts each entry once, an inflow, another
    currency, an entry outside the window and a move leg count for nothing, a K0 line with spending is exceeded at 0%,
    a deleted entry lowers the next read, and a family budget's status follows the owner's day, not the member's.
  alerts -- Task 2: budget_alerts.check_book sends each 80% / 100% notice once per (budget, line, level), however the
    entries change later; only a changed limit (the update route) re-arms it. Entries are inserted with SQL so that the
    old recount sends nothing: the only sender here is check_book. Includes two checks at the same moment, budgets that
    are finished or upcoming, a K0 line, and the migration that seeds the table from the stored percentages.
"""
import asyncio
import os
import sys
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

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
    db.sql("UPDATE users SET is_verified = true, subscription_type = 'plus', "
           "subscription_expires_at = now() + interval '30 days', trial_ends_at = NULL WHERE lower(email) = %s", email)
    uid = db.sql("SELECT id FROM users WHERE lower(email) = %s", email)[0]["id"]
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
    """An entry straight in the database (so no recount runs); its id."""
    eid = str(uuid.uuid4())
    db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id, move_id) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", eid, book, type_, _cat(key)["id"], Decimal(str(amount)),
           currency, when, account, move)
    return eid


def _line(resp, category_key):
    cid = _cat(category_key)["id"]
    return next((x for x in resp["category_budgets"] if x["category_id"] == cid), None)


def _create(c, u, lines, total, name="Figures", currency="usd"):
    som = datetime.now().replace(day=1).date()
    body = {"name": name, "period": "monthly", "start_date": som.isoformat(), "currency": currency,
            "total_budget": total, "category_budgets": lines}
    return c.post("/api/budgets", headers=u["h"], json=body)


# ----------------------------------------------------------------------------------------------------- read_figures
def section_read_figures():
    c, made = httpx.Client(base_url=BASE, timeout=60), []
    try:
        u = _person(c, made, "Figures")
        _hold_jobs(u["id"], u["book"])
        usd1, usd2, mmk = _account(c, u, "usd", "U1"), _account(c, u, "usd", "U2"), _account(c, u, "mmk", "M1")
        food, groc, transport = _cat(FOOD)["id"], _cat(GROC)["id"], _cat(TRANSPORT)["id"]
        # the move first: saving a move recounts the budgets of its days, and the figures below must not be recounted
        som = datetime.now().replace(day=1).date()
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


def _window_budget(book, bid, name, start, end, lines, total, stored_pct=0, stored_line_pct=0):
    """A budget straight in the database (lines: [(category_id, allocated)]), its stored percentages as given."""
    now = datetime.now(UTC)
    db.budgets.insert_one({
        "_id": bid, "book_id": book, "name": name, "period": "custom", "currency": "usd", "start_date": start,
        "end_date": end, "total_budget": total, "total_spent": 0, "remaining_budget": total,
        "percentage_used": stored_pct, "status": "active", "is_active": True, "auto_create_enabled": False,
        "created_at": now, "updated_at": now,
        "category_budgets": [{"category_id": cid, "main_category": "x", "allocated_amount": amount, "spent_amount": 0,
                              "percentage_used": stored_line_pct, "is_exceeded": False} for cid, amount in lines]})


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
        print(f"[INFO] reset PUT (limit 100 -> 200): notices before {before}, after {after_put} (the old recount may send)",
              flush=True)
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
        r = c.put(f"/api/budgets/{bid}", headers=u["h"], json={"total_budget": 50})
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

        # ---- the migration seeds the table from the stored percentages
        await _alerts_migration(c, made, budget_alerts)
    finally:
        _cleanup(made)
        await dispose_engine()


async def _alerts_migration(c, made, budget_alerts):
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402
    head = head_revision()
    check(head == REV_ALERTS, f"alerts: migration: head is the budget_alerts migration {REV_ALERTS}", head)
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
        _window_budget(u["book"], bid, "Seeded", today - timedelta(days=3), today + timedelta(days=3), [(groc, 100)],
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


SECTIONS = {"read_figures": section_read_figures, "alerts": section_alerts}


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
