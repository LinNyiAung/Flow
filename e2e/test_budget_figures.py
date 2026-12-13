"""Budget figures worked out on read (docs/superpowers/specs/2026-12-13-budget-figures-design.md). One function per
section, called from main() (or only the sections named on the command line).

Sections:
  read_figures -- Task 1: GET /api/budgets/{id} and the summary carry spent, remaining, percentages and status worked
    out from the entries when read, not the stored columns. Entries are inserted with SQL so that no recount runs (the
    stored figures stay stale): a main line counts its subs, the total counts each entry once, an inflow, another
    currency, an entry outside the window and a move leg count for nothing, a K0 line with spending is exceeded at 0%,
    a deleted entry lowers the next read, and a family budget's status follows the owner's day, not the member's.
"""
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


SECTIONS = {"read_figures": section_read_figures}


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
