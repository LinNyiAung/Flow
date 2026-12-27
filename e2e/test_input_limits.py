"""What the server refuses to store because it is too long, empty or repeated: notes (at most 2,000 characters), the names
of goals and budgets (1 to 400, blanks at the ends dropped), a budget with no category or the same one twice.

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.
"""
import sys
import uuid

import test_repeats as tr  # (_person, _cleanup, _cat, _code, _msg; runs stubenv)

import httpx

db, BASE = tr.db, tr.BASE
failures = 0
NOTE, NAME = 2000, 400


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _show(r):
    return r.status_code, r.text[:300]


def _field(r):
    """The field a 422 with FastAPI's list is about."""
    try:
        return r.json()["detail"][0]["loc"][-1]
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def notes(c, u, groc, rest):
    h = u["h"]
    day = "2026-12-20T10:00:00"
    # Myanmar letters: a limit counts characters, not bytes.
    fits, long = "\u1000" * NOTE, "\u1000" * (NOTE + 1)
    entry = {"type": "outflow", "category_id": groc, "date": day, "amount": 100, "currency": "usd"}
    count = lambda: db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]

    r = c.post("/api/transactions", headers=h, json={**entry, "description": fits})
    check(r.status_code == 200 and r.json()["description"] == fits, "notes: an entry's note of 2,000 characters is saved", _show(r))
    eid, n = r.json().get("id"), count()
    r = c.post("/api/transactions", headers=h, json={**entry, "description": long})
    check(r.status_code == 422 and _field(r) == "description" and count() == n,
          "notes: one more character is a 422 about the note and nothing is saved", _show(r))
    r = c.put(f"/api/transactions/{eid}", headers=h, json={"description": long})
    check(r.status_code == 422 and _field(r) == "description", "notes: ... also when an entry is changed", _show(r))
    r = c.post("/api/transactions/batch-create", headers=h, json={"transactions": [entry, {**entry, "description": long}]})
    check(r.status_code == 422 and count() == n, "notes: ... and in several entries at once, of which none is saved", _show(r))
    parts = [{"amount": 40, "category_id": groc}, {"amount": 60, "category_id": rest, "description": long}]
    r = c.post(f"/api/transactions/{eid}/split", headers=h, json={"parts": parts})
    check(r.status_code == 422 and _field(r) == "description" and count() == n, "notes: ... and in a part of a split", _show(r))

    a, b = [c.post("/api/accounts", headers=h, json={"name": x, "kind": "cash", "currency": "usd", "opening_balance": 100}).json()["id"]
            for x in ("One", "Two")]
    r = c.post("/api/moves", headers=h, json={"from_account_id": a, "to_account_id": b, "amount": 5, "date": day, "description": long})
    check(r.status_code == 422 and _field(r) == "description" and count() == n, "notes: ... and on a move", _show(r))

    r = c.post("/api/transactions", headers=h, json={**entry, "recurrence": {"enabled": True, "config": {"frequency": "daily"}}})
    rid = r.json().get("id")
    r = c.patch(f"/api/repeats/{rid}", headers=h, json={"description": long})
    check(r.status_code == 422 and _field(r) == "description", "notes: ... and on a repeat", _show(r))
    r = c.patch(f"/api/repeats/{rid}", headers=h, json={"description": None})
    check(r.status_code == 200, "notes: a note can still be taken away", _show(r))

    from models import TransactionExtraction
    got = TransactionExtraction(type="outflow", main_category="x", sub_category="y", date=day, amount=1, confidence=1, description=long)
    check(got.description == fits, "notes: a longer note the AI reads from a photo or a voice entry is cut, so it can be saved")


def goals(c, u):
    h = u["h"]
    goal = {"target_amount": 100, "goal_type": "savings", "currency": "usd"}
    count = lambda: db.sql("SELECT count(*) AS n FROM goals WHERE book_id = %s", u["book"])[0]["n"]
    for name, what in (("", "no name"), ("   \n", "only blanks"), ("n" * (NAME + 1), "401 characters")):
        r = c.post("/api/goals", headers=h, json={**goal, "name": name})
        check(r.status_code == 422 and _field(r) == "name" and count() == 0, f"goals: {what} is a 422 about the name", _show(r))
    r = c.post("/api/goals", headers=h, json={**goal, "name": "  New phone "})
    check(r.status_code == 200 and r.json()["name"] == "New phone", "goals: the blanks round a name are dropped", _show(r))
    gid = r.json().get("id")
    r = c.put(f"/api/goals/{gid}", headers=h, json={"name": " "})
    check(r.status_code == 422 and _field(r) == "name", "goals: a name can't be emptied later", _show(r))
    r = c.put(f"/api/goals/{gid}", headers=h, json={"target_amount": 200})
    check(r.status_code == 200 and r.json()["name"] == "New phone", "goals: a change without a name keeps it", _show(r))
    r = c.put(f"/api/goals/{gid}", headers=h, json={"name": "n" * NAME})
    check(r.status_code == 200 and len(r.json()["name"]) == NAME, "goals: 400 characters are allowed", _show(r))


def budgets(c, u, groc, rest):
    h = u["h"]
    main = db.sql("SELECT c.parent_id, m.name AS main, c.name AS sub FROM categories c JOIN categories m ON m.id = c.parent_id "
                  "WHERE c.id = %s", groc)[0]
    line = lambda cid, amount=50: {"category_id": cid, "allocated_amount": amount}
    base = {"name": "Food", "period": "monthly", "start_date": "2026-12-01", "total_budget": 100, "currency": "usd"}
    make = lambda lines, headers=h, **kw: c.post("/api/budgets", headers=headers, json={**base, "category_budgets": lines, **kw})
    count = lambda: db.sql("SELECT count(*) AS n FROM budgets WHERE book_id = %s", u["book"])[0]["n"]

    r = make([])
    check(r.status_code == 422 and tr._code(r) == "budget_no_category" and tr._msg(r) and count() == 0,
          "budgets: with no category: 422 budget_no_category, nothing saved", _show(r))
    r = make([line(groc), line(rest), line(groc, 20)])
    check(r.status_code == 422 and tr._code(r) == "budget_category_repeated" and main["sub"] in tr._msg(r) and count() == 0,
          "budgets: the same category twice: 422 budget_category_repeated, which names it", _show(r))
    r = make([line(groc), {"main_category": main["main"], "sub_category": main["sub"], "allocated_amount": 5}])
    check(r.status_code == 422 and tr._code(r) == "budget_category_repeated", "budgets: ... also once by id and once by name", _show(r))
    r = make([{"category_id": main["parent_id"], "allocated_amount": 80}, line(groc)])
    check(r.status_code == 200, "budgets: a main category and one of its own sub categories is still allowed", _show(r))
    r = make([line(groc)], name="  ")
    check(r.status_code == 422 and _field(r) == "name", "budgets: a name of only blanks is a 422 about the name", _show(r))
    r = make([line(groc)], name="n" * (NAME + 1))
    check(r.status_code == 422 and _field(r) == "name", "budgets: a name of 401 characters is a 422", _show(r))
    r = make([line(groc)], description="d" * (NOTE + 1))
    check(r.status_code == 422 and _field(r) == "description", "budgets: a note of 2,001 characters is a 422", _show(r))

    r = make([line(groc), line(rest)], name=" Food ")
    check(r.status_code == 200 and r.json()["name"] == "Food", "budgets: the blanks round a name are dropped", _show(r))
    bid = r.json().get("id")
    put = lambda body: c.put(f"/api/budgets/{bid}", headers=h, json=body)
    for body, code in (({"category_budgets": []}, "budget_no_category"),
                       ({"category_budgets": [line(groc), line(groc)]}, "budget_category_repeated")):
        r = put(body)
        check(r.status_code == 422 and tr._code(r) == code and len(c.get(f"/api/budgets/{bid}", headers=h).json()["category_budgets"]) == 2,
              f"budgets: a change is refused the same way ({code}) and leaves the budget as it was", _show(r))
    r = put({"name": ""})
    check(r.status_code == 422 and _field(r) == "name", "budgets: a name can't be emptied later", _show(r))
    r = put({"total_budget": 90})
    check(r.status_code == 200 and r.json()["name"] == "Food" and len(r.json()["category_budgets"]) == 2,
          "budgets: a change of only the total keeps the name and the categories", _show(r))
    c.put("/api/auth/language", headers=h, json={"language": "my"})
    r = make([])
    c.put("/api/auth/language", headers=h, json={"language": "en"})
    check(any("\u1000" <= ch <= "\u109f" for ch in tr._msg(r) or ""), "budgets: the refusal is in the person's language", _show(r))
    r = c.post("/api/budgets/ai-suggest", headers=h, json={"period": "monthly", "start_date": "2026-12-01", "currency": "usd",
                                                           "user_context": "x" * (NOTE + 1)})
    check(r.status_code == 422 and _field(r) == "user_context", "budgets: what is told to the AI has the notes' limit too", _show(r))


def main():
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    try:
        u = tr._person(c, uuid.uuid4().hex[:8], made, "Limits")
        groc = tr._cat(tr.GROC)["id"]
        rest = tr._cat("outflow:food_daily_living/restaurants")["id"]
        notes(c, u, groc, rest)
        goals(c, u)
        budgets(c, u, groc, rest)
    finally:
        tr._cleanup(made, [], [])
        c.close()
    print(f"\n{failures} problem(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
