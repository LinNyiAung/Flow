"""Accounts with balances e2e (docs/superpowers/specs/2026-12-11-accounts-design.md). One function per section, called
from main() (or only the sections named on the command line).

Sections:
  migration -- the accounts migration on a database in the old shape (entries with no account, family transfers as
    transfer_id pairs): every personal book gets a "Cash" account per currency used plus its default currency, every
    family book a wallet per currency used, every entry its account, every old transfer a money_moves row with the same
    id; the balance per book and currency is unchanged; the new categories exist and Cash Withdrawal is hidden;
    downgrade restores the old shape and upgrade again passes every check (Task 1).
  default_account -- an entry created without an account goes on the book's default account: a new "Cash" account
    for a person with none in that currency, the same one again next time, the family wallet in a family book; a family
    transfer writes its money_moves row and undo removes it (Task 1).
"""
import os
import sys
import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

import httpx  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"

REV_BEFORE = "e7c1a9d3b5f8"  # the revision the accounts migration revises
REV_ACCOUNTS = "f2b8d4a6c1e3"

OWN_MOVE = {"outflow": "outflow:transfer/own_accounts", "inflow": "inflow:transfer/own_accounts"}
FAMILY_WALLET = {"outflow": "outflow:transfer/family_wallet", "inflow": "inflow:transfer/family_wallet"}
CORRECTION_IN = "inflow:other_income/correction_adjustment"
OTHER_INCOME = "inflow:other_income/other_income"
CASH_WITHDRAWAL = "outflow:other_adjustments/cash_withdrawal"
GROC, SALARY = "outflow:food_daily_living/groceries", "inflow:employment_income/salary"


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _columns(table):
    rows = db.sql("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                  table)
    return {r["column_name"] for r in rows}


def _tables():
    return {r["table_name"] for r in db.sql(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def _cat(key):
    rows = db.sql("SELECT * FROM categories WHERE key = %s", key)
    return rows[0] if rows else None


# ------------------------------------------------------------------------------------------------------- migration
def _seed_person(tag, default_currency):
    uid, book = f"acc-{tag}", str(uuid.uuid4())
    db.sql("INSERT INTO users (id, name, email, password, default_currency) VALUES (%s, 'Acc', %s, 'x', %s)",
           uid, f"acc-{tag}@example.com", default_currency)
    db.sql("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s)", book, uid)
    return uid, book


def _old_entry(book, type_, key, amount, currency, transfer_id=None, member=None):
    """An entry in the old shape (no account, a transfer leg by its transfer_id)."""
    tid = str(uuid.uuid4())
    db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, transfer_id, "
           "added_by_member_id) VALUES (%s, %s, %s, %s, %s, %s, '2026-11-20 10:00:00', %s, %s)",
           tid, book, type_, _cat(key)["id"], Decimal(str(amount)), currency, transfer_id, member)
    return tid


def _book_balances(books):
    """{(book, currency): money in - money out} over every entry, legs included."""
    rows = db.sql("SELECT book_id, currency, SUM(CASE WHEN type = 'inflow' THEN amount ELSE -amount END) AS b "
                  "FROM transactions WHERE book_id = ANY(%s) GROUP BY 1, 2", books)
    return {(r["book_id"], r["currency"]): r["b"] for r in rows}


def _account_balances(books):
    """{(book, currency): the sum of the book's accounts in that currency} (opening balance + entries on it)."""
    rows = db.sql("SELECT a.book_id, a.currency, SUM(a.opening_balance + COALESCE((SELECT SUM(CASE WHEN t.type = "
                  "'inflow' THEN t.amount ELSE -t.amount END) FROM transactions t WHERE t.account_id = a.id), 0)) AS b "
                  "FROM accounts a WHERE a.book_id = ANY(%s) GROUP BY 1, 2", books)
    return {(r["book_id"], r["currency"]): r["b"] for r in rows}


def _accounts(book):
    return db.sql("SELECT * FROM accounts WHERE book_id = %s ORDER BY position", book)


def _migrated_checks(label, f, expected, transfers):
    """Every check of the migrated shape. `f` holds the fixture ids, `expected` the balance per (book, currency),
    `transfers` {transfer id: the person whose personal leg it is}."""
    books = [f["book1"], f["book2"], f["fbook"]]
    check({"account_id", "move_id", "paid_by_move_id"} <= _columns("transactions")
          and "transfer_id" not in _columns("transactions") and {"accounts", "money_moves"} <= _tables(),
          f"{label}: the accounts and money_moves tables exist, transfer_id is now move_id")

    a1, a2 = _accounts(f["book1"]), _accounts(f["book2"])
    shape = lambda accs: sorted((a["kind"], a["name"], a["currency"], float(a["opening_balance"])) for a in accs)  # noqa
    check(shape(a1) == [("cash", "Cash", c, 0.0) for c in ("mmk", "thb", "usd")]
          and shape(a2) == [("cash", "Cash", c, 0.0) for c in ("thb", "usd")]
          and a1[0]["currency"] == "mmk" and a2[0]["currency"] == "thb",
          f"mig_cash_per_currency ({label}): each personal book has exactly one Cash account per currency used, plus "
          "one in the default currency (first)", (shape(a1), shape(a2)))

    fa = _accounts(f["fbook"])
    check(sorted((a["kind"], a["name"], a["currency"]) for a in fa)
          == [("family_wallet", "Family wallet", "mmk"), ("family_wallet", "Family wallet", "usd")],
          f"mig_wallet_per_currency ({label}): the family book has one family_wallet per currency used", fa)

    bad = db.sql("SELECT t.id FROM transactions t LEFT JOIN accounts a ON a.id = t.account_id "
                 "WHERE t.book_id = ANY(%s) AND (a.id IS NULL OR a.book_id <> t.book_id OR a.currency <> t.currency)",
                 books)
    nullable = db.sql("SELECT is_nullable FROM information_schema.columns WHERE table_schema = 'public' "
                      "AND table_name = 'transactions' AND column_name = 'account_id'")
    check(not bad and nullable and nullable[0]["is_nullable"] == "NO",
          f"mig_every_row_has_account ({label}): every entry is on an account of its book and currency, and "
          "account_id is NOT NULL", (bad, nullable))

    got = _account_balances(books)
    check(all(got.get(k) == v for k, v in expected.items())
          and all(v == 0 for k, v in got.items() if k not in expected),
          f"mig_balances_identical ({label}): the per-account sums equal the recorded balance for every (book, "
          "currency)", (got, expected))

    moves = {r["id"]: r for r in db.sql("SELECT * FROM money_moves WHERE id = ANY(%s)", list(transfers))}
    legs = db.sql("SELECT id, move_id FROM transactions WHERE move_id = ANY(%s)", list(transfers))
    check(len(moves) == len(transfers)
          and all(moves[t]["kind"] == "family_wallet" and moves[t]["created_by"] == p for t, p in transfers.items())
          and len(legs) == 2 * len(transfers),
          f"mig_moves_rows ({label}): one family_wallet money_moves row per old transfer id, with that id, made by the "
          "personal leg's person; both legs point at it", (moves, legs))

    own = {t: _cat(k) for t, k in OWN_MOVE.items()}
    corr, cw = _cat(CORRECTION_IN), _cat(CASH_WITHDRAWAL)
    mains = {t: _cat(f"{t}:transfer") for t in OWN_MOVE}
    other_income = _cat("inflow:other_income")
    check(all(own[t] and own[t]["name"] == "Between my accounts" and own[t]["name_my"] == "ကိုယ်ပိုင်အကောင့်များအကြား"
              and own[t]["parent_id"] == mains[t]["id"] and not own[t]["hidden"] for t in own)
          and corr and corr["name"] == "Correction / Adjustment" and corr["name_my"] == "ပြင်ဆင်မှု / ချိန်ညှိမှု"
          and corr["parent_id"] == other_income["id"] and not corr["hidden"]
          and cw and cw["hidden"],
          f"mig_categories ({label}): the own-move subs exist with their keys under Transfer, the inflow correction sub "
          "exists under Other Income, Cash Withdrawal is hidden", (own, corr, cw))
    subs = db.sql("SELECT key FROM categories WHERE parent_id = %s ORDER BY position", other_income["id"])
    check([s["key"] for s in subs][-2:] == [CORRECTION_IN, OTHER_INCOME],
          f"mig_categories ({label}): the inflow correction sits just before the Other Income catch-all", subs)


def section_migration():
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402

    head = head_revision()
    tag = uuid.uuid4().hex[:8]
    uids, families, moves = [], [], []
    with t.connect() as conn:
        check(t.current_revision(conn) == head, "migration: the e2e database starts at head", t.current_revision(conn))
    check(head == REV_ACCOUNTS, f"migration: head is the accounts migration {REV_ACCOUNTS}", head)
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok, f"migration: downgrade to {REV_BEFORE} runs", out)
        if not ok:
            return
        check("transfer_id" in _columns("transactions") and "account_id" not in _columns("transactions")
              and not {"accounts", "money_moves"} & _tables(),
              "migration: after the downgrade entries have transfer_id and no account, and there are no accounts")
        if _cat(CASH_WITHDRAWAL) is None:  # a database seeded by the app has none: an old one has it, visible
            other = _cat("outflow:other_adjustments")
            db.sql("INSERT INTO categories (id, type, parent_id, name, name_my, position, hidden, key) VALUES "
                   "(%s, 'outflow', %s, 'Cash Withdrawal', 'ငွေသား ထုတ်ယူမှု', -1, false, %s)",
                   str(uuid.uuid4()), other["id"], CASH_WITHDRAWAL)
        check(_cat(CASH_WITHDRAWAL) and not _cat(CASH_WITHDRAWAL)["hidden"] and _cat(OWN_MOVE["inflow"]) is None
              and _cat(CORRECTION_IN) is None,
              "migration: after the downgrade Cash Withdrawal is visible and the new categories are gone")

        # ---- fixtures in the old shape
        uid1, book1 = _seed_person(tag + "a", "mmk")  # MMK, USD and THB entries
        uid2, book2 = _seed_person(tag + "b", "thb")  # default currency THB, entries only in USD
        uids += [uid1, uid2]
        fam, fbook, m1, m2 = (str(uuid.uuid4()) for _ in range(4))
        families.append(fam)
        db.sql("INSERT INTO families (id, name) VALUES (%s, 'Acc fam')", fam)
        db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", fbook, fam)
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'A', 'account', 'owner'), (%s, %s, %s, 'B', 'account', 'member')",
               m1, fam, uid1, m2, fam, uid2)
        _old_entry(book1, "inflow", SALARY, 500000, "mmk")
        _old_entry(book1, "outflow", GROC, "12345.50", "mmk")
        _old_entry(book1, "inflow", SALARY, 300, "usd")
        _old_entry(book1, "outflow", GROC, "45.25", "usd")
        _old_entry(book1, "outflow", GROC, 200, "thb")  # a currency with only spending: a negative balance
        _old_entry(book2, "inflow", SALARY, 1000, "usd")
        _old_entry(book2, "outflow", GROC, "9.99", "usd")
        _old_entry(fbook, "outflow", GROC, 7000, "mmk", member=m1)
        _old_entry(fbook, "inflow", SALARY, 20, "usd", member=m2)
        t1, t2 = str(uuid.uuid4()), str(uuid.uuid4())
        moves += [t1, t2]
        _old_entry(book1, "outflow", FAMILY_WALLET["outflow"], 50000, "mmk", transfer_id=t1)  # A -> family
        _old_entry(fbook, "inflow", FAMILY_WALLET["inflow"], 50000, "mmk", transfer_id=t1, member=m1)
        _old_entry(fbook, "outflow", FAMILY_WALLET["outflow"], 15, "usd", transfer_id=t2, member=m2)  # family -> B
        _old_entry(book2, "inflow", FAMILY_WALLET["inflow"], 15, "usd", transfer_id=t2)
        books = [book1, book2, fbook]
        expected = _book_balances(books)
        check(len(expected) == 6 and expected[(book1, "thb")] == Decimal("-200.00"),
              "migration: the seed recorded a balance per (book, currency), a negative one too", expected)
        f = {"book1": book1, "book2": book2, "fbook": fbook}
        transfers = {t1: uid1, t2: uid2}

        # ---- up
        ok, out = t.alembic("upgrade", "head")
        check(ok, "migration: upgrade head runs on the seeded old shape", out)
        if not ok:
            return
        _migrated_checks("upgrade", f, expected, transfers)

        # ---- rows only the new shape has: an own-account move and an inflow correction
        cash_mmk = next(a["id"] for a in _accounts(book1) if a["currency"] == "mmk")
        own_move = str(uuid.uuid4())
        moves.append(own_move)
        db.sql("INSERT INTO money_moves (id, kind, created_by) VALUES (%s, 'own_accounts', %s)", own_move, uid1)
        own_legs = {}
        for type_ in ("outflow", "inflow"):
            own_legs[type_] = str(uuid.uuid4())
            db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id, "
                   "move_id) VALUES (%s, %s, %s, %s, 30, 'mmk', now(), %s, %s)",
                   own_legs[type_], book1, type_, _cat(OWN_MOVE[type_])["id"], cash_mmk, own_move)
        corr_entry = str(uuid.uuid4())
        db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id) "
               "VALUES (%s, %s, 'inflow', %s, 7, 'mmk', now(), %s)", corr_entry, book1, _cat(CORRECTION_IN)["id"],
               cash_mmk)
        expected = _book_balances(books)

        # ---- down: the old shape comes back
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok, "mig_roundtrip: downgrade runs on the migrated data", out)
        if not ok:
            return
        legs = {r["id"]: r for r in db.sql("SELECT id, transfer_id, category_id FROM transactions "
                                           "WHERE transfer_id = ANY(%s)", moves)}
        check("transfer_id" in _columns("transactions") and not ({"account_id", "move_id", "paid_by_move_id"}
                                                                 & _columns("transactions"))
              and not {"accounts", "money_moves"} & _tables() and len(legs) == 6,
              "mig_roundtrip: downgrade restores transfer_id on every leg (old transfers and the own move) and drops "
              "the account columns and tables", legs)
        check(all(legs.get(own_legs[t_], {}).get("category_id") == _cat(FAMILY_WALLET[t_])["id"] for t_ in own_legs)
              and db.sql("SELECT category_id FROM transactions WHERE id = %s", corr_entry)[0]["category_id"]
              == _cat(OTHER_INCOME)["id"],
              "mig_roundtrip: own-move legs move to the family-wallet transfer category of their type, the inflow "
              "correction to Other Income")
        check(all(_cat(k) is None for k in (*OWN_MOVE.values(), CORRECTION_IN)) and not _cat(CASH_WITHDRAWAL)["hidden"],
              "mig_roundtrip: downgrade removes the new categories and shows Cash Withdrawal again")
        check(_book_balances(books) == expected, "mig_roundtrip: the balance per (book, currency) is unchanged by the "
              "downgrade", (_book_balances(books), expected))

        # ---- up again: every check passes (the own move is now one more family_wallet move of its person)
        ok, out = t.alembic("upgrade", "head")
        check(ok, "mig_roundtrip: upgrade head runs again", out)
        if ok:
            _migrated_checks("upgrade again", f, expected, {**transfers, own_move: uid1})
    finally:
        ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "migration: the e2e database is left at head", out)
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)  # its book, entries and wallet
        for uid in uids:
            db.sql("DELETE FROM users WHERE id = %s", uid)  # cascades to the book, its entries and accounts
        if "money_moves" in _tables():
            db.sql("DELETE FROM money_moves WHERE id = ANY(%s)", moves)


# ------------------------------------------------------------------------------------------------- default account
def _person(c, tag, made, name="Acc"):
    email = f"acc-{name.lower()}-{tag}@example.com"
    c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
    db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
    uid = db.users.find_one({"email": email})["_id"]
    made.append(uid)
    # Plus: a family can be created
    db.sql("UPDATE users SET subscription_type = 'plus', subscription_expires_at = now() + interval '30 days', "
           "trial_ends_at = NULL WHERE id = %s", uid)
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    return {"id": uid, "h": {"Authorization": f"Bearer {token}"}, "book": book}


def _day():
    return datetime.now().replace(microsecond=0).isoformat()


def section_default_account():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    groc, salary = _cat(GROC), _cat(SALARY)
    try:
        u = _person(c, tag, made)
        check(not _accounts(u["book"]), "default_account: a new person has no account yet", _accounts(u["book"]))
        r = c.post("/api/transactions", headers=u["h"], json={"type": "outflow", "category_id": groc["id"],
                                                              "date": _day(), "amount": 120, "currency": "thb"})
        accs = _accounts(u["book"])
        row = db.sql("SELECT account_id FROM transactions WHERE id = %s", r.json().get("id")) if r.status_code == 200 \
            else []
        check(r.status_code == 200 and len(accs) == 1 and accs[0]["kind"] == "cash" and accs[0]["name"] == "Cash"
              and accs[0]["currency"] == "thb" and row and row[0]["account_id"] == accs[0]["id"],
              "default_account: POST /api/transactions without account_id, in THB, creates a Cash THB account and "
              "uses it", (r.status_code, r.text[:200], accs, row))
        r2 = c.post("/api/transactions", headers=u["h"], json={"type": "inflow", "category_id": salary["id"],
                                                               "date": _day(), "amount": 900, "currency": "thb"})
        row2 = db.sql("SELECT account_id FROM transactions WHERE id = %s", r2.json().get("id")) \
            if r2.status_code == 200 else []
        check(r2.status_code == 200 and len(_accounts(u["book"])) == 1 and row2
              and row2[0]["account_id"] == accs[0]["id"],
              "default_account: a second post reuses it", (r2.status_code, _accounts(u["book"]), row2))

        r = c.post("/api/family", headers=u["h"], json={"name": f"Acc fam {tag}"})
        check(r.status_code == 200, "default_account: setup, a family", f"{r.status_code} {r.text[:200]}")
        fam = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
        if not fam:
            return
        families.append(fam[0]["id"])
        fbook = fam[0]["book"]
        r = c.post("/api/transactions", headers={**u["h"], "X-Book": "family"},
                   json={"type": "outflow", "category_id": groc["id"], "date": _day(), "amount": 5000, "currency": "mmk"})
        frow = db.sql("SELECT t.account_id, a.kind, a.name, a.currency, a.book_id FROM transactions t "
                      "JOIN accounts a ON a.id = t.account_id WHERE t.id = %s", r.json().get("id")) \
            if r.status_code == 200 else []
        check(r.status_code == 200 and frow and frow[0]["kind"] == "family_wallet" and frow[0]["currency"] == "mmk"
              and frow[0]["book_id"] == fbook and frow[0]["name"] == "Family wallet"
              and [a["id"] for a in _accounts(fbook)] == [frow[0]["account_id"]],
              "default_account: a family-book post lands on that family's wallet (created on demand)",
              (r.status_code, r.text[:200], frow))
        check(len(_accounts(u["book"])) == 1, "default_account: a family post creates no personal account")

        # ---- a family transfer writes its move, undo removes it
        r = c.post("/api/transfers", headers=u["h"],
                   json={"direction": "to_family", "amount": 100, "currency": "thb", "date": _day()})
        tid = r.json().get("transfer_id") if r.status_code == 200 else None
        mv = db.sql("SELECT * FROM money_moves WHERE id = %s", tid) if tid else []
        legs = db.sql("SELECT t.book_id, t.type, t.account_id, a.kind, a.book_id AS account_book FROM transactions t "
                      "JOIN accounts a ON a.id = t.account_id WHERE t.move_id = %s ORDER BY t.type", tid) if tid else []
        check(r.status_code == 200 and mv and mv[0]["kind"] == "family_wallet" and mv[0]["created_by"] == u["id"]
              and [(x["type"], x["book_id"]) for x in legs] == [("inflow", fbook), ("outflow", u["book"])]
              and legs[0]["kind"] == "family_wallet" and legs[1]["account_id"] == accs[0]["id"],
              "default_account: a family transfer writes a family_wallet money_moves row made by the caller; the "
              "personal leg is on their Cash THB, the family leg on the THB wallet", (r.status_code, r.text[:200], mv,
                                                                                         legs))
        listed = c.get("/api/transactions", headers=u["h"]).json()
        check(any(x.get("transfer_id") == tid for x in listed),
              "default_account: the list still answers a leg's move as transfer_id")
        r = c.delete(f"/api/transfers/{tid}", headers=u["h"])
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", tid)
              and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", tid),
              "default_account: undo deletes the move row and both legs", f"{r.status_code} {r.text[:200]}")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


SECTIONS = {"migration": section_migration, "default_account": section_default_account}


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
