"""Family book deletions e2e (docs/superpowers/specs/2026-12-15-family-deletions-design.md). One function per section,
called from main(); name sections on the command line to run only those (all by default). `migration` always runs last.

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  schema -- Task 1: the book_deletions table (columns, constraints, indexes, cascades) and families.deletions.record_deletion
    (refuses to run outside a transaction, refuses an unknown item type, adds the snapshot version, rounds the amount) and
    entry_title.
  entries -- Task 2: deleting a family entry records it (snapshot, titles, paid bills, the race).
  moves -- Task 2: undoing a family-wallet move records it; nothing for own-accounts moves.
  goals_budgets -- Task 3: deleting a family goal or budget records it, with its history; the races.
  list -- Task 4: GET /api/family/deletions paging and GET /api/family's deletions_recent.
  lifecycle -- Task 4: the records go with their book and their member; a forced failure rolls back both.
  migration -- Task 1: the d4f8b2a6c9e1 revision, downgrade and upgrade. Downgrades the SHARED e2e database, leaves it at
    head: run nothing else against the stub at the same time. Always runs last.
"""
import os
import sys
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plans as t  # noqa: E402  (its alembic / connect helpers; it also runs stubenv)
import test_family as tf  # noqa: E402  (_registrar, _cleanup_people, _code, _backend_async, FAM, BASE)

db = tf.db
failures = 0

BEFORE = "c3e7a1f5b9d2"


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""))


def _snapshot_of(deletion_id):
    rows = db.sql("SELECT * FROM book_deletions WHERE id = %s", deletion_id)
    return rows[0] if rows else None


def section_schema():
    cols = tf._columns("book_deletions")
    check(bool(cols), "schema: the book_deletions table exists")
    if not cols:
        return
    tf._expect_cols("book_deletions", {
        "id": "NO", "book_id": "NO", "item_type": "NO", "item_id": "NO", "deleted_by_member_id": "NO", "deleted_at": "NO",
        "title": "NO", "amount": "YES", "currency": "YES", "snapshot": "NO"})
    check(cols["snapshot"]["data_type"] == "jsonb", "schema: book_deletions.snapshot is jsonb", cols["snapshot"]["data_type"])

    defs = {r["indexname"]: r["indexdef"] for r in db.sql(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' AND tablename = 'book_deletions'")}
    check("book_id, deleted_at DESC, id DESC" in defs.get("ix_book_deletions_book_deleted", ""),
          "schema: ix_book_deletions_book_deleted is on (book_id, deleted_at DESC, id DESC)", defs.get("ix_book_deletions_book_deleted"))
    check("ix_book_deletions_deleted_by_member_id" in defs, "schema: ix_book_deletions_deleted_by_member_id exists")

    tag = uuid.uuid4().hex[:8]
    ids = {k: f"t-{tag}-{k}" for k in ("u1", "f", "b", "m1", "m2", "d1", "d2", "d3", "d4")}
    insert = ("INSERT INTO book_deletions (id, book_id, item_type, item_id, deleted_by_member_id, title, amount, currency, "
              "snapshot) VALUES (%s, %s, %s, 'item-1', %s, 'T', %s, %s, %s)")
    try:
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'x', %s, 'x')", ids["u1"], f"{ids['u1']}@famdel.test")
        db.sql("INSERT INTO families (id, name) VALUES (%s, 'F')", ids["f"])
        db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", ids["b"], ids["f"])
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role) VALUES (%s, %s, 'A', 'placeholder', 'owner')",
               ids["m1"], ids["f"])
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role) VALUES (%s, %s, 'B', 'placeholder', NULL)",
               ids["m2"], ids["f"])
        ok = '{"version": 1}'
        check(tf._violates(insert, ids["d1"], ids["b"], "note", ids["m1"], 5, "usd", ok) is not None,
              "schema: an item_type outside entry, move, goal, budget is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 1e16, "usd", ok) is not None,
              "schema: an amount of 1e16 is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 5, "zzz", ok) is not None,
              "schema: an unknown currency is refused")
        check(tf._violates(insert, ids["d1"], "no-such-book", "entry", ids["m1"], 5, "usd", ok) is not None,
              "schema: an unknown book is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", "no-such-member", 5, "usd", ok) is not None,
              "schema: an unknown member is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 5, "usd", None) is not None,
              "schema: a NULL snapshot is refused")
        check(tf._violates(insert, ids["d1"], ids["b"], "entry", ids["m1"], 5, "usd", ok) is None,
              "schema: a valid row is accepted")
        row = _snapshot_of(ids["d1"])
        check(row is not None and row["deleted_at"] is not None, "schema: deleted_at defaults to now()")
        check(tf._violates(insert, ids["d2"], ids["b"], "goal", ids["m2"], None, None, ok) is None,
              "schema: amount and currency may be NULL")
        db.sql(insert, ids["d3"], ids["b"], "budget", ids["m2"], 7, "usd", ok)

        db.sql("DELETE FROM family_members WHERE id = %s", ids["m2"])
        left = {r["id"] for r in db.sql("SELECT id FROM book_deletions WHERE book_id = %s", ids["b"])}
        check(left == {ids["d1"]}, "schema: deleting a member removes only that member's records", sorted(left))
        db.sql("DELETE FROM families WHERE id = %s", ids["f"])
        check(not db.sql("SELECT 1 FROM book_deletions WHERE book_id = %s", ids["b"]),
              "schema: deleting the family (its book) removes the rest")

        _record_deletion_checks()
    finally:
        db.sql("DELETE FROM families WHERE id = %s", ids["f"])
        db.sql("DELETE FROM users WHERE id = %s", ids["u1"])


def _record_deletion_checks():
    """families.deletions.record_deletion and entry_title, run through the backend's own engine."""
    tag = uuid.uuid4().hex[:8]
    ids = {k: f"t-{tag}-{k}" for k in ("f", "b", "m")}
    try:
        db.sql("INSERT INTO families (id, name) VALUES (%s, 'F')", ids["f"])
        db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", ids["b"], ids["f"])
        db.sql("INSERT INTO family_members (id, family_id, display_name, kind, role) VALUES (%s, %s, 'A', 'placeholder', 'owner')",
               ids["m"], ids["f"])

        async def outside():
            from families import deletions
            try:
                await deletions.record_deletion(ids["b"], ids["m"], "entry", "i1", "T", 1.0, "usd", {})
            except RuntimeError:
                return "RuntimeError"
            except Exception as e:  # noqa: BLE001
                return type(e).__name__
            return "no error"
        got = tf._backend_async(outside)
        check(got == "RuntimeError", "record_deletion: outside a transaction it raises RuntimeError", got)
        check(not db.sql("SELECT 1 FROM book_deletions WHERE book_id = %s", ids["b"]),
              "record_deletion: outside a transaction it writes no row")

        async def inside():
            from families import deletions
            from sql.db import transaction
            async with transaction():
                return await deletions.record_deletion(ids["b"], ids["m"], "entry", "i2", "Rice", 12.345, "usd",
                                                       {"item": {"x": 1}})
        new_id = tf._backend_async(inside)
        row = _snapshot_of(new_id) if new_id else None
        check(row is not None and row["snapshot"] == {"version": 1, "item": {"x": 1}},
              "record_deletion: inside a transaction it stores {version: 1, ...snapshot}", row and row["snapshot"])
        check(row is not None and row["amount"] == Decimal("12.35") and row["title"] == "Rice"
              and row["item_type"] == "entry" and row["item_id"] == "i2" and row["currency"] == "usd",
              "record_deletion: the row holds the title, type, item id, currency and the amount in cents", row)

        async def bad_type():
            from families import deletions
            from sql.db import transaction
            try:
                async with transaction():
                    await deletions.record_deletion(ids["b"], ids["m"], "note", "i3", "T", None, None, {})
            except ValueError:
                return "ValueError"
            return "no error"
        got = tf._backend_async(bad_type)
        check(got == "ValueError", "record_deletion: an unknown item type raises ValueError", got)
        check(len(db.sql("SELECT 1 FROM book_deletions WHERE book_id = %s", ids["b"])) == 1,
              "record_deletion: an unknown item type writes no row")

        async def titles():
            from families.deletions import entry_title
            return [entry_title("  Rice ", "Groceries"), entry_title("   ", "Groceries"), entry_title(None, "Groceries")]
        got = tf._backend_async(titles)
        check(got == ["Rice", "Groceries", "Groceries"], "entry_title: the stripped description, else the category", got)
    finally:
        db.sql("DELETE FROM families WHERE id = %s", ids["f"])


# ---------------------------------------------------------------------------------------------- shared setup
FAIL_SETUP = [
    "CREATE TABLE IF NOT EXISTS e2e_fail_deletion (item_id text PRIMARY KEY)",
    "CREATE OR REPLACE FUNCTION e2e_fail_deletion_fn() RETURNS trigger AS $$ BEGIN "
    "IF EXISTS (SELECT 1 FROM e2e_fail_deletion WHERE item_id = NEW.item_id) THEN "
    "RAISE EXCEPTION 'forced book_deletions failure'; END IF; RETURN NEW; END $$ LANGUAGE plpgsql",
    "DROP TRIGGER IF EXISTS e2e_fail_deletion_trg ON book_deletions",
    "CREATE TRIGGER e2e_fail_deletion_trg BEFORE INSERT ON book_deletions FOR EACH ROW EXECUTE FUNCTION e2e_fail_deletion_fn()",
]
FAIL_TEARDOWN = [
    "DROP TRIGGER IF EXISTS e2e_fail_deletion_trg ON book_deletions",
    "DROP FUNCTION IF EXISTS e2e_fail_deletion_fn()",
    "DROP TABLE IF EXISTS e2e_fail_deletion",
]


def _setup(c, tag, made):
    """Mum (owner, Plus), Aunt (admin), Dad (member), Kid (placeholder), Loner (Plus, no family) and Oscar (Plus, owner of
    a second family): {"mum", "aunt", "dad", "loner", "oscar": user dicts, "mid": {name: member id}, "fbook", "obook"}."""
    register = tf._registrar(c, tag, made)
    mum, aunt, dad = register("Mum", "plus"), register("Aunt", "free"), register("Dad", "free")
    loner, oscar = register("Loner", "plus"), register("Oscar", "plus")
    c.post("/api/family", headers=mum["h"], json={"name": f"Deletions family {tag}"})
    c.post("/api/family", headers=oscar["h"], json={"name": f"Oscar family {tag}"})
    mid = {"mum": (c.get("/api/family", headers=mum["h"]).json().get("me") or {}).get("member_id")}
    for who in (aunt, dad):
        c.post("/api/family/invites", headers=mum["h"], json={"email": who["email"]})
        inv = next(iter(c.get("/api/family/invites/mine", headers=who["h"]).json().get("invites", [])), None)
        if inv:
            c.post(f"/api/family/invites/{inv['id']}/accept", headers=who["h"])
    mid["aunt"] = (c.get("/api/family", headers=aunt["h"]).json().get("me") or {}).get("member_id")
    mid["dad"] = (c.get("/api/family", headers=dad["h"]).json().get("me") or {}).get("member_id")
    c.patch(f"/api/family/members/{mid['aunt']}", headers=mum["h"], json={"role": "admin"})
    view = c.post("/api/family/placeholders", headers=mum["h"], json={"display_name": "Kid"}).json()
    mid["kid"] = next((m["id"] for m in view.get("members", []) if m["display_name"] == "Kid"), None)
    fam = db.sql("SELECT family_id FROM family_members WHERE id = %s", mid["mum"])
    ofam = db.sql("SELECT family_id FROM family_members WHERE user_id = %s", oscar["id"])
    return {"mum": mum, "aunt": aunt, "dad": dad, "loner": loner, "oscar": oscar, "mid": mid,
            "fbook": tf._family_book(fam[0]["family_id"]) if fam else None,
            "obook": tf._family_book(ofam[0]["family_id"]) if ofam else None}


def _records(book_id, item_id=None):
    if item_id is None:
        return db.sql("SELECT * FROM book_deletions WHERE book_id = %s ORDER BY deleted_at, id", book_id)
    return db.sql("SELECT * FROM book_deletions WHERE book_id = %s AND item_id = %s ORDER BY deleted_at, id", book_id, item_id)


def _all_rows():
    return db.sql("SELECT count(*) n FROM book_deletions")[0]["n"]


def _day():
    return datetime.now(UTC).replace(microsecond=0, tzinfo=None).isoformat()


def _fam(u):
    return {**u["h"], **tf.FAM}


def _account(c, u, name, currency="mmk", opening=0, kind="cash"):
    r = c.post("/api/accounts", headers=u["h"], json={"name": name, "kind": kind, "currency": currency,
                                                       "opening_balance": opening})
    return r.json() if r.status_code == 201 else {}


def _wallet(c, u, currency="mmk"):
    wallets = c.get("/api/accounts", headers=u["h"]).json().get("family_wallet") or []
    wid = next((w["id"] for w in wallets if w["currency"] == currency), None)  # the list has no names: read it from the table
    row = db.sql("SELECT name FROM accounts WHERE id = %s", wid) if wid else []
    return (wid, row[0]["name"]) if row else (None, None)


def _entry(c, u, family=True, **kw):
    body = {"type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "date": _day(),
            "amount": 100, "currency": "mmk"} | kw
    return c.post("/api/transactions", headers=_fam(u) if family else u["h"], json=body)


def _race(*calls):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    gate = threading.Barrier(len(calls))

    def go(call):
        method, path, headers, *body = call  # an optional fourth item is the JSON body
        with httpx.Client(base_url=tf.BASE, timeout=60) as cc:
            gate.wait()
            return cc.request(method, path, headers=headers, json=body[0] if body else None)
    with ThreadPoolExecutor(len(calls)) as ex:
        return list(ex.map(go, calls))


def section_entries():
    import json
    from datetime import timedelta
    from plan_fixture import set_plan_sql, in_days
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    failed_setup = False
    try:
        s = _setup(c, tag, made)
        mum, aunt, dad = s["mum"], s["aunt"], s["dad"]
        mid, fbook = s["mid"], s["fbook"]
        check(all((fbook, s["obook"], *mid.values())), "entries: setup, Mum's family with Aunt, Dad and Kid", (fbook, mid))
        if not (fbook and all(mid.values())):
            return
        wallet_id, wallet_name = _wallet(c, mum)

        # ---- a plain entry
        r = _entry(c, dad, amount=25000, description=" Rice ", for_whom=[mid["kid"]])
        e1 = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200, "entries: Dad adds a family entry for Kid", f"{r.status_code} {r.text[:200]}")
        wallet_id, wallet_name = _wallet(c, mum)
        saved = c.get(f"/api/transactions/{e1.get('id')}", headers=_fam(mum)).json()
        r = c.delete(f"/api/transactions/{e1.get('id')}", headers=_fam(dad))
        check(r.status_code == 200, "entries: Dad deletes it (200)", f"{r.status_code} {r.text[:200]}")
        rows = _records(fbook, e1.get("id"))
        row = rows[0] if rows else {}
        check(len(rows) == 1, "entries: exactly one record for the deleted entry", len(rows))
        check(row.get("book_id") == fbook and row.get("item_type") == "entry" and row.get("title") == "Rice"
              and float(row.get("amount") or 0) == 25000 and row.get("currency") == "mmk"
              and row.get("deleted_by_member_id") == mid["dad"],
              "entries: the record holds the book, type, title, amount, currency and who deleted it", row)
        age = abs((datetime.now(UTC) - row["deleted_at"]).total_seconds()) if row else 999
        check(age < 10, "entries: deleted_at is now", age)
        snap = row.get("snapshot") or {}
        want_item = {k: v for k, v in saved.items() if k != "paid_from_account_id"}
        check(snap.get("version") == 1, "entries: snapshot version is 1", snap.get("version"))
        check(snap.get("item") == want_item and "paid_from_account_id" not in (snap.get("item") or {}),
              "entries: snapshot.item is the entry as listed, without paid_from_account_id", (snap.get("item"), want_item))
        check(snap.get("for_whom_names") == [{"member_id": mid["kid"], "display_name": "Kid"}],
              "entries: for_whom_names holds Kid", snap.get("for_whom_names"))
        check(wallet_name is not None and snap.get("account_name") == wallet_name,
              "entries: account_name is the family wallet's name", (snap.get("account_name"), wallet_name))
        check(snap.get("paid_by") is None and snap.get("payment_removed") is False,
              "entries: a wallet-paid entry has paid_by null and payment_removed false", snap)

        # ---- no description
        r = _entry(c, dad, amount=700)
        e2 = r.json() if r.status_code == 200 else {}
        c.delete(f"/api/transactions/{e2.get('id')}", headers=_fam(dad))
        rows = _records(fbook, e2.get("id"))
        check(len(rows) == 1 and rows[0]["title"] == "Groceries",
              "entries: an entry without a description is titled by its sub_category", rows and rows[0]["title"])

        # ---- the personal book adds nothing
        before = _all_rows()
        r = _entry(c, mum, family=False, amount=50, description="mine")
        pid = r.json().get("id") if r.status_code == 200 else None
        r1 = c.delete(f"/api/transactions/{pid}", headers=mum["h"])
        a1, a2 = _account(c, mum, f"Own A {tag}"), _account(c, mum, f"Own B {tag}")
        r = c.post("/api/moves", headers=mum["h"], json={"from_account_id": a1.get("id"), "to_account_id": a2.get("id"),
                                                          "amount": 10, "date": _day()})
        r2 = c.delete(f"/api/moves/{r.json().get('move_id') if r.status_code == 200 else 'x'}", headers=mum["h"])
        window = {"start_date": (datetime.now(UTC).date() - timedelta(days=1)).isoformat(),
                  "end_date": (datetime.now(UTC).date() + timedelta(days=1)).isoformat()}
        g = c.post("/api/goals", headers=mum["h"], json={"name": f"G {tag}", "target_amount": 500, "goal_type": "savings",
                                                          "currency": "mmk"})
        r3 = c.delete(f"/api/goals/{g.json().get('id') if g.status_code == 200 else 'x'}", headers=mum["h"])
        b = c.post("/api/budgets", headers=mum["h"], json={
            "name": f"B {tag}", "period": "custom", "currency": "mmk", "total_budget": 1000, **window,
            "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 1000}]})
        r4 = c.delete(f"/api/budgets/{b.json().get('id') if b.status_code == 200 else 'x'}", headers=mum["h"])
        check((r1.status_code, r2.status_code, r3.status_code, r4.status_code) == (200, 200, 200, 200),
              "entries: the personal deletes themselves are 200",
              (r1.status_code, r2.status_code, r3.status_code, r4.status_code))
        check(_all_rows() == before, "entries: personal entry, own-accounts move, goal and budget deletes add no record",
              (before, _all_rows()))

        # ---- paid from a personal account
        secret = _account(c, dad, f"Secret {tag}", opening=123456.78)
        r = _entry(c, dad, amount=300, description="Bill 1", account_id=secret.get("id"))
        b1 = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and b1.get("paid_by_move_id"), "entries: Dad records a bill paid from his own account",
              f"{r.status_code} {r.text[:200]}")
        r = _entry(c, dad, amount=300, description="Bill 2", account_id=secret.get("id"))
        b2 = r.json() if r.status_code == 200 else {}
        pay1, pay2 = b1.get("paid_by_move_id"), b2.get("paid_by_move_id")
        r = c.delete(f"/api/transactions/{b1.get('id')}", headers=_fam(dad))
        rows = _records(fbook, b1.get("id"))
        snap1 = rows[0]["snapshot"] if rows else {}
        check(r.status_code == 200 and len(rows) == 1 and snap1.get("paid_by") == {"member_id": mid["dad"]}
              and snap1.get("payment_removed") is True,
              "entries: the payer deletes the bill: paid_by is Dad and payment_removed is true", (r.status_code, snap1))
        check(not db.sql("SELECT 1 FROM money_moves WHERE id = %s", pay1), "entries: the payer's delete removes the payment move")
        # Family entry rights: an admin can't delete a bill an active member paid, so there is nothing to leave behind.
        for who, label in ((mum, "the owner"), (aunt, "an admin")):
            r = c.delete(f"/api/transactions/{b2.get('id')}", headers=_fam(who))
            check(tf._code(r, 403, "not_allowed") and not _records(fbook, b2.get("id")),
                  f"entries: {label} deleting the bill an active member paid is 403 not_allowed and records nothing",
                  f"{r.status_code} {r.text[:200]}")
        check(bool(db.sql("SELECT 1 FROM transactions WHERE id = %s", b2.get("id")))
              and bool(db.sql("SELECT 1 FROM money_moves WHERE id = %s", pay2))
              and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", pay2)) == 2,
              "entries: the refused delete leaves the bill, the payment move and both legs")
        text = json.dumps(snap1)
        check(bool(snap1) and secret.get("id") and secret["id"] not in text and f"Secret {tag}" not in text and "123456.78" not in text,
              "entries: the payer-delete snapshot has no personal account id, name or balance")

        # ---- a failed record rolls the delete back
        try:
            for stmt in FAIL_SETUP:
                db.sql(stmt)
            r = _entry(c, dad, amount=55, description="Doomed")
            doomed = r.json().get("id") if r.status_code == 200 else None
            db.sql("INSERT INTO e2e_fail_deletion (item_id) VALUES (%s)", doomed)
            r = c.delete(f"/api/transactions/{doomed}", headers=_fam(dad))
            listed = c.get("/api/transactions", headers=_fam(mum), params={"limit": 200}).json()
            listed = listed if isinstance(listed, list) else listed.get("transactions", listed.get("items", []))
            check(r.status_code == 500, "entries: a failing record makes the delete 500", f"{r.status_code} {r.text[:200]}")
            check(any(x.get("id") == doomed for x in listed) and not _records(fbook, doomed),
                  "entries: after the failure the entry is still there and there is no record")
        finally:
            for stmt in FAIL_TEARDOWN:
                db.sql(stmt)

        # ---- Review Focus 1: two deletes at once (by the one who added it: nobody else may delete an active member's entry)
        for n in range(3):
            r = _entry(c, dad, amount=11, description=f"Race {n}")
            rid = r.json().get("id") if r.status_code == 200 else None
            got = _race(("DELETE", f"/api/transactions/{rid}", _fam(dad)), ("DELETE", f"/api/transactions/{rid}", _fam(dad)))
            codes = sorted(x.status_code for x in got)
            check(codes[0] == 200 and codes[1] in (404, 500) and len(_records(fbook, rid)) == 1,
                  f"entries: two deletes at once (run {n + 1}): one 200, the other 404/500, one record",
                  (codes, len(_records(fbook, rid))))

        # ---- Review Focus 4: no adder, a former member
        r = _entry(c, mum, amount=21, description="Old entry")
        old = r.json().get("id") if r.status_code == 200 else None
        db.sql("UPDATE transactions SET added_by_member_id = NULL WHERE id = %s", old)
        r = c.delete(f"/api/transactions/{old}", headers=_fam(aunt))
        rows = _records(fbook, old)
        check(r.status_code == 200 and len(rows) == 1 and (rows[0]["snapshot"].get("item") or {}).get("added_by") is None
              and rows[0]["deleted_by_member_id"] == mid["aunt"],
              "entries: an entry with no adder deleted by Aunt is recorded with added_by null", (r.status_code, rows and rows[0]["snapshot"]))

        # ---- read-only
        r = _entry(c, dad, amount=31, description="Frozen")
        frozen = r.json().get("id") if r.status_code == 200 else None
        set_plan_sql(mum["id"], "free")
        try:
            r = c.delete(f"/api/transactions/{frozen}", headers=_fam(dad))
            check(tf._code(r, 403, "family_read_only") and not _records(fbook, frozen),
                  "entries: a read-only family's delete is 403 family_read_only and adds no record", f"{r.status_code} {r.text[:200]}")
        finally:
            set_plan_sql(mum["id"], "plus", in_days(30))

        # ---- a former member keeps their name
        r = _entry(c, mum, amount=41, description="For Dad", for_whom=[mid["dad"]])
        fd = r.json().get("id") if r.status_code == 200 else None
        r = _entry(c, dad, amount=301, description="Bill 3", account_id=secret.get("id"))
        b3 = r.json() if r.status_code == 200 else {}
        pay3 = b3.get("paid_by_move_id")
        r = c.post("/api/family/leave", headers=dad["h"])
        check(r.status_code == 200, "entries: Dad leaves the family", f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/transactions/{b3.get('id')}", headers=_fam(aunt))
        rows = _records(fbook, b3.get("id"))
        snap3 = rows[0]["snapshot"] if rows else {}
        check(bool(pay3) and r.status_code == 200 and len(rows) == 1 and snap3.get("paid_by") == {"member_id": mid["dad"]}
              and snap3.get("payment_removed") is False,
              "entries: an admin deletes the bill Dad paid after he left: 200, paid_by is Dad, payment_removed is false",
              (r.status_code, snap3))
        check(bool(db.sql("SELECT 1 FROM money_moves WHERE id = %s", pay3))
              and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", pay3)) == 2,
              "entries: the former payer's payment move and both legs stay")
        text = json.dumps(snap3)
        check(bool(snap3) and secret.get("id") and secret["id"] not in text and f"Secret {tag}" not in text and "123456.78" not in text,
              "entries: the admin-delete snapshot has no personal account id, name or balance")
        r = c.delete(f"/api/transactions/{fd}", headers=_fam(mum))
        rows = _records(fbook, fd)
        check(r.status_code == 200 and len(rows) == 1
              and rows[0]["snapshot"].get("for_whom_names") == [{"member_id": mid["dad"], "display_name": "Dad"}],
              "entries: a former member in for_whom keeps their name", (r.status_code, rows and rows[0]["snapshot"].get("for_whom_names")))
    finally:
        tf._cleanup_people(made)


def section_moves():
    import json
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = _setup(c, tag, made)
        dad, mum, mid, fbook = s["dad"], s["mum"], s["mid"], s["fbook"]
        check(bool(fbook and mid.get("dad")), "moves: setup, Mum's family with Dad", (fbook, mid))
        if not fbook:
            return
        mine = _account(c, dad, f"Dad Secret {tag}", opening=50000)
        _entry(c, mum, amount=1, description="makes the wallet")  # the family wallet is made by the first entry or move
        wallet = _wallet(c, dad)[0]
        check(bool(wallet), "moves: Dad's family wallet is found", wallet)
        if not wallet:
            return

        def move(direction, amount):
            src, dst = (mine["id"], wallet) if direction == "in" else (wallet, mine["id"])
            r = c.post("/api/moves", headers=dad["h"], json={"from_account_id": src, "to_account_id": dst,
                                                              "amount": amount, "date": _day()})
            j = r.json() if r.status_code == 200 else {}
            fam_leg = j.get("in_transaction_id") if direction == "in" else j.get("out_transaction_id")
            return j.get("move_id"), fam_leg

        for direction, amount, headers, title, d in (
                ("in", 5000, dad["h"], "Moved to family wallet", "into_family"),
                ("out", 3000, _fam(dad), "Moved from family wallet", "out_of_family"),
                ("in", 1500, _fam(dad), "Moved to family wallet", "into_family"),
                ("out", 800, dad["h"], "Moved from family wallet", "out_of_family")):
            label = f"{d}, X-Book {'family' if 'X-Book' in headers else 'personal'}"
            move_id, fam_leg = move(direction, amount)
            check(bool(move_id), f"moves: Dad makes a move ({label})", move_id)
            r = c.delete(f"/api/moves/{move_id}", headers=headers)
            rows = _records(fbook, move_id)
            row = rows[0] if rows else {}
            snap = row.get("snapshot") or {}
            item = snap.get("item") or {}
            check(r.status_code == 200 and len(rows) == 1, f"moves: the undo is 200 and leaves one record ({label})",
                  (r.status_code, len(rows)))
            check(row.get("item_type") == "move" and row.get("title") == title and float(row.get("amount") or 0) == amount
                  and row.get("currency") == "mmk" and row.get("deleted_by_member_id") == mid["dad"],
                  f"moves: the record's type, title, amount, currency and deleter ({label})", row)
            check(snap.get("version") == 1 and item.get("direction") == d and item.get("kind") == "family_wallet"
                  and item.get("member_id") == mid["dad"] and item.get("member_name") == "Dad"
                  and item.get("move_id") == move_id and item.get("family_transaction_id") == fam_leg
                  and item.get("wallet_account_id") == wallet
                  and item.get("amount") == amount and item.get("currency") == "mmk",
                  f"moves: the snapshot item names the direction, mover and family leg ({label})", item)
            text = json.dumps(snap)
            check(bool(snap) and mine["id"] not in text and f"Dad Secret {tag}" not in text,
                  f"moves: the snapshot holds no personal account id or name ({label})")
        check(len(_records(fbook)) == 4, "moves: four undos, four records", len(_records(fbook)))

        # ---- a failed record rolls the undo back
        try:
            for stmt in FAIL_SETUP:
                db.sql(stmt)
            move_id, _ = move("in", 700)
            db.sql("INSERT INTO e2e_fail_deletion (item_id) VALUES (%s)", move_id)
            r = c.delete(f"/api/moves/{move_id}", headers=dad["h"])
            check(r.status_code == 500, "moves: a failing record makes the undo 500", f"{r.status_code} {r.text[:200]}")
            check(len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", move_id)) == 2
                  and bool(db.sql("SELECT 1 FROM money_moves WHERE id = %s", move_id)) and not _records(fbook, move_id),
                  "moves: after the failure both legs and the move stay and there is no record")
        finally:
            for stmt in FAIL_TEARDOWN:
                db.sql(stmt)
    finally:
        tf._cleanup_people(made)

def _goal(c, u, name, target=500000, initial=0, family=True):
    r = c.post("/api/goals", headers=_fam(u) if family else u["h"],
               json={"name": name, "target_amount": target, "goal_type": "savings", "currency": "mmk",
                     "initial_contribution": initial})
    return r.json() if r.status_code == 200 else {}


def _contribute(c, u, goal_id, amount, family=True):
    return c.post(f"/api/goals/{goal_id}/contribute", headers=_fam(u) if family else u["h"], json={"amount": amount})


def _budget(c, u, name, family=True):
    r = c.post("/api/budgets", headers=_fam(u) if family else u["h"], json={
        "name": name, "period": "monthly", "start_date": _day(), "currency": "mmk", "total_budget": 300000,
        "category_budgets": [{"main_category": "Food & Daily Living", "allocated_amount": 200000}]})
    return r.json() if r.status_code == 200 else {}


def section_goals_budgets():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = _setup(c, tag, made)
        mum, aunt, dad = s["mum"], s["aunt"], s["dad"]
        mid, fbook = s["mid"], s["fbook"]
        check(bool(fbook and all(mid.values())), "goals_budgets: setup, Mum's family with Aunt, Dad and Kid", (fbook, mid))
        if not fbook:
            return
        r = c.post("/api/transactions", headers=_fam(mum), json={
            "type": "inflow", "main_category": "Employment Income", "sub_category": "Salary", "date": _day(),
            "amount": 1000000, "currency": "mmk"})
        check(r.status_code == 200, "goals_budgets: Mum records the family income", f"{r.status_code} {r.text[:200]}")

        # ---- a goal with history
        g = _goal(c, mum, "Bike", 500000, 10000)
        gid = g.get("id")
        check(bool(gid), "goals_budgets: Mum creates the Bike goal", g)
        r1 = _contribute(c, dad, gid, 2000)
        r2 = _contribute(c, mum, gid, -1000)
        check(r1.status_code == 200 and r2.status_code == 200, "goals_budgets: Dad adds 2,000 and Mum withdraws 1,000",
              (r1.status_code, r2.status_code))
        saved = c.get(f"/api/goals/{gid}", headers=_fam(mum)).json()
        hist = c.get(f"/api/goals/{gid}/history", headers=_fam(mum), params={"limit": 50}).json()
        r = c.delete(f"/api/goals/{gid}", headers=_fam(dad))
        check(tf._code(r, 403, "not_allowed") and not _records(fbook, gid),
              "goals_budgets: Dad's goal delete is 403 not_allowed and leaves no record", f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/goals/{gid}", headers=_fam(mum))
        check(r.status_code == 200 and r.json() == {"message": "Goal deleted successfully", "returned_amount": 11000},
              "goals_budgets: Mum's goal delete answers as before", f"{r.status_code} {r.text[:200]}")
        rows = _records(fbook, gid)
        row = rows[0] if rows else {}
        snap = row.get("snapshot") or {}
        check(len(rows) == 1 and row.get("item_type") == "goal" and row.get("title") == "Bike"
              and float(row.get("amount") or 0) == 11000 and row.get("currency") == "mmk"
              and row.get("deleted_by_member_id") == mid["mum"],
              "goals_budgets: one goal record with its title, amount 11000, currency and deleter", rows)
        check(snap.get("version") == 1 and snap.get("item") == saved,
              "goals_budgets: snapshot.item is the goal as read before the delete", (snap.get("item"), saved))
        sh = snap.get("history") or {}
        check(len(hist.get("entries", [])) == 3 and sh.get("entries") == hist.get("entries") and sh.get("total") == 3
              and all(e.get("added_by") for e in sh.get("entries", [])),
              "goals_budgets: snapshot.history holds the 3 entries, newest first, each with added_by", sh)

        # ---- Review Focus 3: more history than one page
        g = _goal(c, mum, "Many", 500000, 0)
        mid_g = g.get("id")
        bad = [n for n in range(60) if _contribute(c, mum, mid_g, 1).status_code != 200]
        check(not bad, "goals_budgets: 60 Adds of 1 all succeed", bad)
        r = c.delete(f"/api/goals/{mid_g}", headers=_fam(mum))
        rows = _records(fbook, mid_g)
        sh = (rows[0]["snapshot"].get("history") or {}) if rows else {}
        check(r.status_code == 200 and len(rows) == 1 and len(sh.get("entries", [])) == 60 == sh.get("total")
              and float(rows[0]["amount"]) == 60,
              "goals_budgets: a goal with 60 entries keeps all 60 in its record, total 60, amount 60",
              (r.status_code, len(sh.get("entries", [])), sh.get("total")))

        # ---- Review Focus 2: an Add racing the delete
        for n in range(2):
            g = _goal(c, mum, f"Race goal {n}", 500000, 5000)
            rid = g.get("id")
            got = _race(("DELETE", f"/api/goals/{rid}", _fam(mum)),
                        ("POST", f"/api/goals/{rid}/contribute", _fam(dad), {"amount": 500}))
            rows = _records(fbook, rid)
            snap = rows[0]["snapshot"] if rows else {}
            total = sum(e["amount"] for e in (snap.get("history") or {}).get("entries", []))
            cur = (snap.get("item") or {}).get("current_amount")
            check(got[0].status_code == 200 and len(rows) == 1 and float(rows[0]["amount"]) == cur == total
                  and (snap.get("history") or {}).get("total") == len((snap.get("history") or {}).get("entries", [])),
                  f"goals_budgets: Add racing the delete (run {n + 1}): one record, amount == current_amount == history sum",
                  ([x.status_code for x in got], len(rows), rows and rows[0]["amount"], cur, total))

        # ---- Review Focus 1: two deletes at once
        for n in range(2):
            g = _goal(c, mum, f"Twice goal {n}", 1000, 100)
            rid = g.get("id")
            got = _race(("DELETE", f"/api/goals/{rid}", _fam(mum)), ("DELETE", f"/api/goals/{rid}", _fam(aunt)))
            codes = sorted(x.status_code for x in got)
            check(codes == [200, 404] and len(_records(fbook, rid)) == 1,
                  f"goals_budgets: two goal deletes at once (run {n + 1}): 200 and 404, one record",
                  (codes, len(_records(fbook, rid))))
        for n in range(2):
            b = _budget(c, mum, f"Twice budget {n}")
            rid = b.get("id")
            got = _race(("DELETE", f"/api/budgets/{rid}", _fam(mum)), ("DELETE", f"/api/budgets/{rid}", _fam(aunt)))
            codes = sorted(x.status_code for x in got)
            check(codes[0] == 200 and codes[1] in (404, 500) and len(_records(fbook, rid)) == 1,
                  f"goals_budgets: two budget deletes at once (run {n + 1}): one 200, the other 404/500, one record",
                  (codes, len(_records(fbook, rid))))

        # ---- a budget
        b = _budget(c, mum, "Food")
        bid = b.get("id")
        check(bool(bid), "goals_budgets: Mum creates the Food budget", b)
        saved = c.get(f"/api/budgets/{bid}", headers=_fam(mum)).json()
        r = c.delete(f"/api/budgets/{bid}", headers=_fam(dad))
        check(r.status_code == 403 and not _records(fbook, bid),
              "goals_budgets: Dad's budget delete is refused with no record", f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/budgets/{bid}", headers=_fam(mum))
        rows = _records(fbook, bid)
        row = rows[0] if rows else {}
        snap = row.get("snapshot") or {}
        check(r.status_code == 200 and r.json() == {"message": "Budget deleted successfully"},
              "goals_budgets: Mum's budget delete answers as before", f"{r.status_code} {r.text[:200]}")
        check(len(rows) == 1 and row.get("item_type") == "budget" and row.get("title") == "Food"
              and float(row.get("amount") or 0) == 300000 and row.get("currency") == "mmk",
              "goals_budgets: one budget record with its title, amount 300000 and currency", rows)
        check(snap.get("version") == 1 and snap.get("item") == saved and len(saved.get("category_budgets", [])) == 1,
              "goals_budgets: snapshot.item is the budget as read, lines included", (snap.get("item"), saved))

        # ---- a failed record rolls the delete back
        try:
            for stmt in FAIL_SETUP:
                db.sql(stmt)
            g = _goal(c, mum, "Doomed goal", 1000, 100)
            gid = g.get("id")
            b = _budget(c, mum, "Doomed budget")
            bid = b.get("id")
            db.sql("INSERT INTO e2e_fail_deletion (item_id) VALUES (%s)", gid)
            db.sql("INSERT INTO e2e_fail_deletion (item_id) VALUES (%s)", bid)
            r = c.delete(f"/api/goals/{gid}", headers=_fam(mum))
            check(r.status_code == 500, "goals_budgets: a failing record makes the goal delete 500", f"{r.status_code} {r.text[:200]}")
            rg = c.get(f"/api/goals/{gid}", headers=_fam(mum))
            rh = c.get(f"/api/goals/{gid}/history", headers=_fam(mum))
            check(rg.status_code == 200 and rh.status_code == 200 and rh.json().get("total") == 1 and not _records(fbook, gid),
                  "goals_budgets: after the failure the goal and its history are there and there is no record",
                  (rg.status_code, rh.status_code))
            r = c.delete(f"/api/budgets/{bid}", headers=_fam(mum))
            check(r.status_code == 500, "goals_budgets: a failing record makes the budget delete 500", f"{r.status_code} {r.text[:200]}")
            rb = c.get(f"/api/budgets/{bid}", headers=_fam(mum))
            check(rb.status_code == 200 and not _records(fbook, bid),
                  "goals_budgets: after the failure the budget is there and there is no record", rb.status_code)
        finally:
            for stmt in FAIL_TEARDOWN:
                db.sql(stmt)

        # ---- personal books add nothing
        before = _all_rows()
        pg = _goal(c, mum, "Mine", 1000, 0, family=False)  # a personal book has no money yet
        r1 = c.delete(f"/api/goals/{pg.get('id')}", headers=mum["h"])
        pb = _budget(c, mum, "Mine too", family=False)
        r2 = c.delete(f"/api/budgets/{pb.get('id')}", headers=mum["h"])
        check(r1.status_code == 200 and r1.json() == {"message": "Goal deleted successfully", "returned_amount": 0}
              and r2.status_code == 200 and r2.json() == {"message": "Budget deleted successfully"},
              "goals_budgets: personal goal and budget deletes answer as before", (r1.status_code, r1.text[:100], r2.status_code))
        check(_all_rows() == before, "goals_budgets: personal goal and budget deletes add no record", (before, _all_rows()))
    finally:
        tf._cleanup_people(made)


ITEM_KEYS = {"id", "item_type", "title", "amount", "currency", "deleted_at", "deleted_by", "snapshot"}


def _make_records(c, s, who=None):
    """Five family records made through the routes: Dad's entry, Mum's entry, Dad's move undo, Mum's goal and budget.
    Returns {"entry_dad", "entry_mum", "move", "goal", "budget"} item ids."""
    mum, dad = s["mum"], s["dad"]
    ids = {}
    ids["entry_dad"] = _entry(c, dad, description="Dad rice", amount=111).json().get("id")
    c.delete(f"/api/transactions/{ids['entry_dad']}", headers=_fam(dad))
    ids["entry_mum"] = _entry(c, mum, description="Mum soap", amount=222).json().get("id")
    c.delete(f"/api/transactions/{ids['entry_mum']}", headers=_fam(mum))
    mine = _account(c, dad, "Dad purse", opening=50000)
    wallet = _wallet(c, dad)[0]
    r = c.post("/api/moves", headers=dad["h"], json={"from_account_id": mine.get("id"), "to_account_id": wallet,
                                                      "amount": 333, "date": _day()})
    ids["move"] = r.json().get("move_id") if r.status_code == 200 else None
    c.delete(f"/api/moves/{ids['move']}", headers=dad["h"])
    c.post("/api/transactions", headers=_fam(mum), json={"type": "inflow", "main_category": "Employment Income",
                                                           "sub_category": "Salary", "date": _day(), "amount": 1000000, "currency": "mmk"})
    ids["goal"] = _goal(c, mum, "Trip", 100000, 4000).get("id")
    c.delete(f"/api/goals/{ids['goal']}", headers=_fam(mum))
    ids["budget"] = _budget(c, mum, "Food plan").get("id")
    c.delete(f"/api/budgets/{ids['budget']}", headers=_fam(mum))
    return ids


def _deletions(c, u, headers=None, **params):
    return c.get("/api/family/deletions", headers=headers or u["h"], params=params)


def section_list():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = _setup(c, tag, made)
        mum, aunt, dad, loner, oscar = s["mum"], s["aunt"], s["dad"], s["loner"], s["oscar"]
        mid, fbook, obook = s["mid"], s["fbook"], s["obook"]
        check(bool(fbook and obook and all(mid.values())), "list: setup, two families", (fbook, obook, mid))
        if not (fbook and obook):
            return
        ids = _make_records(c, s)
        check(all(ids.values()) and len(_records(fbook)) == 5, "list: five records made through the routes",
              (ids, len(_records(fbook))))
        orows = _entry(c, oscar, description="Oscar secret", amount=987654)
        oid = orows.json().get("id")
        c.delete(f"/api/transactions/{oid}", headers=_fam(oscar))
        orec = _records(obook, oid)
        orec_id = orec[0]["id"] if orec else "none"
        check(len(orec) == 1, "list: Oscar's family has its own record", len(orec))

        want = [r["id"] for r in sorted(_records(fbook), key=lambda r: (r["deleted_at"], r["id"]), reverse=True)]
        names = {ids["entry_dad"]: "Dad", ids["entry_mum"]: "Mum", ids["move"]: "Dad", ids["goal"]: "Mum",
                 ids["budget"]: "Mum"}
        # ---- who can read
        for who, label in ((mum, "Mum"), (aunt, "Aunt"), (dad, "Dad")):
            for tagname, headers in (("family", _fam(who)), ("personal", {**who["h"], "X-Book": "personal"}),
                                     ("no header", who["h"])):
                r = _deletions(c, who, headers)
                j = r.json() if r.status_code == 200 else {}
                items = j.get("items", [])
                check(r.status_code == 200 and [i["id"] for i in items] == want and j.get("next_before") is None,
                      f"list: {label} reads the 5 records newest first (X-Book {tagname})",
                      f"{r.status_code} {r.text[:200]}")
        r = _deletions(c, mum)
        items = r.json().get("items", [])
        check(all(set(i) == ITEM_KEYS and set(i["deleted_by"]) == {"member_id", "display_name"} for i in items)
              and len(items) == 5, "list: each item has exactly the documented keys", [sorted(i) for i in items[:1]])
        by_item = {}
        for row in _records(fbook):
            by_item[row["item_id"]] = row["id"]
        ok = True
        for item_id, name in names.items():
            it = next((i for i in items if i["id"] == by_item.get(item_id)), None)
            ok = ok and bool(it) and it["deleted_by"]["display_name"] == name
        check(ok, "list: deleted_by.display_name is the deleter's name")
        goal_it = next((i for i in items if i["id"] == by_item.get(ids["goal"])), {})
        check(goal_it.get("item_type") == "goal" and goal_it.get("title") == "Trip" and goal_it.get("amount") == 4000.0
              and goal_it.get("currency") == "mmk" and isinstance(goal_it.get("snapshot"), dict)
              and goal_it["snapshot"].get("version") == 1 and "T" in str(goal_it.get("deleted_at")),
              "list: a goal item's type, title, amount, currency, snapshot and ISO date", goal_it.get("title"))
        r = _deletions(c, loner)
        check(tf._code(r, 409, "no_family"), "list: Loner gets 409 no_family", f"{r.status_code} {r.text[:200]}")
        r = _deletions(c, loner, _fam(loner))
        check(tf._code(r, 409, "no_family"), "list: Loner with X-Book family gets 409 no_family too",
              f"{r.status_code} {r.text[:200]}")
        r = _deletions(c, oscar)
        oj = r.json() if r.status_code == 200 else {}
        check([i["id"] for i in oj.get("items", [])] == [orec_id], "list: Oscar sees only his family's record",
              r.text[:200])
        mum_ids = list(ids.values()) + want
        check(all(mum_ids), "list: every id to check Oscar's answer against exists", mum_ids)
        check(not any(i in r.text for i in mum_ids if i) and "Mum soap" not in r.text,
              "list: Oscar's answer holds no id or title of Mum's family")
        r = _deletions(c, mum)
        check(orec_id not in r.text and oid not in r.text and "Oscar secret" not in r.text,
              "list: Mum's answer holds nothing of Oscar's family")

        # ---- read-only
        from plan_fixture import set_plan_sql, in_days
        try:
            set_plan_sql(mum["id"], "free")
            r = _deletions(c, dad)
            check(r.status_code == 200 and len(r.json().get("items", [])) == 5,
                  "list: with the owner on Free, Dad still reads the 5 records", f"{r.status_code} {r.text[:200]}")
        finally:
            set_plan_sql(mum["id"], "plus", in_days(30))

        # ---- paging
        r = _deletions(c, mum, limit=2)
        j = r.json() if r.status_code == 200 else {}
        got = [i["id"] for i in j.get("items", [])]
        check(got == want[:2] and j.get("next_before") == want[1], "list: limit=2 gives 2 items and next_before = item 2",
              (got, j.get("next_before")))
        r2 = _deletions(c, mum, limit=2, before=j.get("next_before"))
        j2 = r2.json() if r2.status_code == 200 else {}
        got2 = [i["id"] for i in j2.get("items", [])]
        check(got2 == want[2:4] and j2.get("next_before") == want[3], "list: before= gives the next 2", (got2, j2))
        r3 = _deletions(c, mum, limit=2, before=j2.get("next_before"))
        j3 = r3.json() if r3.status_code == 200 else {}
        got3 = [i["id"] for i in j3.get("items", [])]
        check(got3 == want[4:] and j3.get("next_before") is None, "list: the last page has 1 item and next_before null",
              (got3, j3.get("next_before")))
        check(sorted(got + got2 + got3) == sorted(want), "list: the union of the pages is the 5 ids, each once")
        for bad in (0, 101):
            r = _deletions(c, mum, limit=bad)
            check(r.status_code == 422, f"list: limit={bad} is 422", r.status_code)
        r = _deletions(c, mum, limit=5)
        check(r.status_code == 200 and r.json().get("next_before") == want[-1],
              "list: a full page of exactly the remaining items gives next_before = the last id", r.text[:200])

        # ---- paging edges: equal deleted_at
        db.sql("UPDATE book_deletions SET deleted_at = (SELECT deleted_at FROM book_deletions WHERE id = %s) WHERE id = %s",
               want[1], want[2])
        want_t = [r["id"] for r in sorted(_records(fbook), key=lambda r: (r["deleted_at"], r["id"]), reverse=True)]
        seen, before, pages = [], None, 0
        while pages < 10:
            params = {"limit": 1} | ({"before": before} if before else {})
            j = _deletions(c, mum, **params).json()
            seen += [i["id"] for i in j.get("items", [])]
            before = j.get("next_before")
            pages += 1
            if not before:
                break
        check(seen == want_t and len(set(seen)) == 5,
              "list: two records with the same deleted_at are neither skipped nor repeated, in (deleted_at, id) order",
              (seen, want_t))
        for bad, label in ((orec_id, "another family's record id"), (str(uuid.uuid4()), "an unknown id")):
            r = _deletions(c, mum, before=bad)
            check(tf._code(r, 404, "not_found") and "Oscar secret" not in r.text and "987654" not in r.text
                  and "Mum soap" not in r.text, f"list: before = {label} is 404 not_found and leaks nothing",
                  f"{r.status_code} {r.text[:200]}")

        # ---- the overview count
        r = c.get("/api/family", headers=mum["h"])
        check(r.status_code == 200 and r.json().get("deletions_recent") == 5,
              "list: GET /api/family deletions_recent equals the record count", r.text[:200])
        db.sql("UPDATE book_deletions SET deleted_at = now() - interval '31 days' WHERE id = %s", want_t[0])
        r = c.get("/api/family", headers=dad["h"])
        check(r.json().get("deletions_recent") == 4, "list: a record older than 30 days is not counted",
              r.json().get("deletions_recent"))
        r = c.get("/api/family", headers=loner["h"])
        check(r.status_code == 200 and r.json() == {"family": None}, "list: Loner's overview is unchanged",
              r.text[:200])
    finally:
        tf._cleanup_people(made)


def section_lifecycle():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = _setup(c, tag, made)
        mum, dad = s["mum"], s["dad"]
        mid, fbook = s["mid"], s["fbook"]
        check(bool(fbook and mid.get("dad")), "lifecycle: setup, Mum's family with Dad", (fbook, mid))
        if not fbook:
            return
        eid = _entry(c, dad, description="Dad bread", amount=150).json().get("id")
        r = c.delete(f"/api/transactions/{eid}", headers=_fam(dad))
        check(r.status_code == 200 and len(_records(fbook, eid)) == 1, "lifecycle: Dad deletes an entry and it is recorded",
              r.status_code)
        r = c.post("/api/family/leave", headers=dad["h"])
        check(r.status_code == 200, "lifecycle: Dad leaves the family", f"{r.status_code} {r.text[:200]}")

        def names():
            items = _deletions(c, mum).json().get("items", [])
            return [(i["title"], i["deleted_by"]["display_name"]) for i in items]
        check(names() == [("Dad bread", "Dad")], "lifecycle: Mum's list still has the record, by Dad", names())
        r = _deletions(c, dad)
        check(tf._code(r, 409, "no_family"), "lifecycle: Dad now gets 409 no_family", f"{r.status_code} {r.text[:200]}")
        r = c.patch(f"/api/family/members/{mid['dad']}", headers=mum["h"], json={"display_name": "Dad (old)"})
        check(r.status_code == 200, "lifecycle: Mum renames Dad's former row", f"{r.status_code} {r.text[:200]}")
        check(names() == [("Dad bread", "Dad (old)")], "lifecycle: the record shows Dad (old)", names())
        r = c.request("DELETE", "/api/auth/delete-account", headers=dad["h"], json={"password": "secret123"})
        check(r.status_code == 200, "lifecycle: Dad deletes his account", f"{r.status_code} {r.text[:200]}")
        check(names() == [("Dad bread", "Dad (old)")], "lifecycle: the record is still listed after Dad's account goes",
              names())
        r = c.request("DELETE", "/api/family", headers=mum["h"], json={"confirm_name": f"Deletions family {tag}"})
        check(r.status_code == 200, "lifecycle: Mum deletes the family", f"{r.status_code} {r.text[:200]}")
        n = db.sql("SELECT count(*) n FROM book_deletions WHERE book_id = %s", fbook)[0]["n"]
        check(n == 0, "lifecycle: the family's records go with its book", n)
    finally:
        tf._cleanup_people(made)


def section_migration():
    with t.connect() as conn:
        at_head = t.current_revision(conn)
        check(at_head not in (None, BEFORE), "migration: the e2e database is at or past the book_deletions revision",
              at_head)
        try:
            ok, out = t.alembic("downgrade", BEFORE)
            check(ok and t.current_revision(conn) == BEFORE and "book_deletions" not in t.table_names(conn),
                  "migration: downgrade to the plan-history revision drops book_deletions", out)
            ok, out = t.alembic("upgrade", "head")
            ix = {r[0] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'book_deletions'")}
            check(ok and "book_deletions" in t.table_names(conn)
                  and {"ix_book_deletions_book_deleted", "ix_book_deletions_deleted_by_member_id"} <= ix,
                  "migration: upgrade to head brings back the table and both indexes", out)
        finally:
            ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
            check(ok and t.current_revision(conn) == at_head, "migration: the e2e database is left at head", out)


SECTIONS = {
    "schema": section_schema,
    "entries": section_entries,
    "moves": section_moves,
    "goals_budgets": section_goals_budgets,
    "list": section_list,
    "lifecycle": section_lifecycle,
    "migration": section_migration,
}


def main():
    """Runs every section, or only the ones named on the command line; `migration` always runs last."""
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in [w for w in wanted if w != "migration"] + [w for w in wanted if w == "migration"]:
        SECTIONS[name]()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
