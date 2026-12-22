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
    move writes its money_moves row and undo removes it (Task 1, ported to /api/moves in Task 4).
  crud, balance, correction, history, default_pick -- the accounts API (Task 2): create, edit, order, archive, restore,
    delete and their refusals; balances with openings; set-balance corrections (a family wallet too); the history with
    running balances and paging; the default account now that accounts can be archived and reordered.
  entries -- entries carry their account (Task 3): create, edit (move between accounts, currency), delete and batch
    with an account and their refusals, archived accounts, last_used per currency, the family wallet, and the
    recurring job's occurrences.
  moves -- /api/moves (Task 4): between own accounts and to and from the family wallet, the legs and their categories,
    last_used, refusals (currency, archived, another person's account, wallet to wallet), balances below zero, undo
    (maker, someone else, family deleted, payment move), the legs' refusals in /api/transactions, /api/transfers gone.
  family_payment -- a family entry paid from a member's own account (Task 5): the move and legs, the balances, lists and
    privacy (no personal account id for anyone else), the payer's edits mirrored onto the legs, an admin's edits and
    deletes leaving them (only once the payer is no longer an active member: until then only the payer changes it),
    undo refused for a payment, repeating payments (paid only while the payer is an active
    member and the account usable), and the family deleted after a payment.
  wallet_literal -- an entry's account_id 'family_wallet' (Ruling F-C1): the family wallet in the entry's currency
    (made when missing) on create, batch-create and update; the payer's PUT naming it drops the payment, with a change
    to income or currency too; a personal book refuses it.
  capture -- Ko Toe Pwar's extraction with accounts and moves (Task 6): the accounts listed in a personal book's prompt
    (never a family's), a move and an entry matched to their accounts, an unknown name is a null id, a family book
    never gets a move, and the matching rules of accounts.matching.match_account.
  batch -- POST /api/transactions/batch-create with {"transactions", "moves"}: entries and a move saved together, and a
    bad move, a family wallet side, a family book or an old list body writing nothing.
  chat -- the chat context: a balance line per account in a personal book, a currency with only an account listed, the
    family book's wallet only (no personal account name, id or balance), and the moves-are-not-spending rule.
"""
import os
import sys
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import set_plan_sql, in_days  # noqa: E402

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
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    chain = [r.revision for r in ScriptDirectory.from_config(
        Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).walk_revisions()]
    check(REV_ACCOUNTS in chain and REV_BEFORE in chain[chain.index(REV_ACCOUNTS):],
          f"migration: the chain has the accounts migration {REV_ACCOUNTS} (after {REV_BEFORE})", chain[:4])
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
    set_plan_sql(uid, "plus", in_days(30))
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

        # ---- a family move writes its money_moves row, undo removes it
        wallet = next(w["id"] for w in _listed(c, u)["family_wallet"] if w["currency"] == "mmk")
        r = c.post("/api/accounts", headers=u["h"], json={"name": "Pocket", "kind": "cash", "currency": "mmk"})
        mine = r.json()["id"]
        r = _move(c, u, mine, wallet, 100)
        tid = r.json().get("move_id") if r.status_code == 200 else None
        mv = db.sql("SELECT * FROM money_moves WHERE id = %s", tid) if tid else []
        legs = db.sql("SELECT t.book_id, t.type, t.account_id, a.kind, a.book_id AS account_book FROM transactions t "
                      "JOIN accounts a ON a.id = t.account_id WHERE t.move_id = %s ORDER BY t.type", tid) if tid else []
        check(r.status_code == 200 and mv and mv[0]["kind"] == "family_wallet" and mv[0]["created_by"] == u["id"]
              and [(x["type"], x["book_id"]) for x in legs] == [("inflow", fbook), ("outflow", u["book"])]
              and legs[0]["kind"] == "family_wallet" and legs[1]["account_id"] == mine,
              "default_account: a family move writes a family_wallet money_moves row made by the caller; the "
              "personal leg is on their account, the family leg on the MMK wallet", (r.status_code, r.text[:200], mv,
                                                                                         legs))
        r = c.delete(f"/api/moves/{tid}", headers=u["h"])
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", tid)
              and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", tid),
              "default_account: undo deletes the move row and both legs", f"{r.status_code} {r.text[:200]}")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ------------------------------------------------------------------------------------------------ accounts API
def _acct(c, u, name, kind="cash", currency="mmk", opening=0, **extra):
    return c.post("/api/accounts", headers=u["h"], json={"name": name, "kind": kind, "currency": currency,
                                                         "opening_balance": opening, **extra})


def _code(r):
    try:
        return r.json()["detail"]["code"]
    except Exception:  # noqa: BLE001
        return None


def _entry(book, account, type_, amount, currency="mmk", when=None, key=GROC, move=None):
    """An entry straight in the database, on `account`."""
    eid = str(uuid.uuid4())
    db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, account_id, move_id) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", eid, book, type_, _cat(key)["id"], Decimal(str(amount)),
           currency, when or datetime.now(), account, move)
    return eid


def _listed(c, u):
    return c.get("/api/accounts", headers=u["h"]).json()


def _bal(c, u, account_id):
    return next(a["balance"] for a in _listed(c, u)["accounts"] if a["id"] == account_id)


def _stale(book):
    """Ko Toe Pwar's cached view of the book is marked out of date."""
    return db.sql("SELECT ai_data_stale FROM books WHERE id = %s", book)[0]["ai_data_stale"]


def _clear_stale(book):
    db.sql("UPDATE books SET ai_data_stale = false WHERE id = %s", book)


def section_crud():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        u, other = _person(c, tag, made), _person(c, tag, made, name="Other")
        r = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 50000)
        kbz = r.json()
        check(r.status_code == 201 and set(kbz) == {"id", "name", "kind", "currency", "opening_balance", "balance",
                                                    "position", "archived", "last_used_at"}
              and kbz["name"] == "KBZPay" and kbz["opening_balance"] == 50000 and kbz["balance"] == 50000
              and kbz["archived"] is False and kbz["last_used_at"] is None,
              "crud: create an account answers 201 with the account doc", (r.status_code, r.text[:300]))
        cash = _acct(c, u, "  Wallet cash ", "cash", "mmk").json()
        check(cash.get("name") == "Wallet cash" and cash["position"] == kbz["position"] + 1,
              "crud: the name is trimmed, a new account goes last", cash)

        r = _acct(c, u, "kbzPAY", "bank", "mmk")
        check(r.status_code == 409 and _code(r) == "account_name_taken",
              "crud: a duplicate name (any case) in the same currency is 409 account_name_taken", (r.status_code, r.text))
        r = _acct(c, u, "KBZPay", "mobile_wallet", "usd")
        check(r.status_code == 201, "crud: the same name in another currency is allowed", (r.status_code, r.text))
        usd = r.json()
        for label, name in (("blank", "   "), ("41 characters", "x" * 41)):
            r = _acct(c, u, name)
            check(r.status_code == 422 and _code(r) == "account_name_invalid",
                  f"crud: a {label} name is 422 account_name_invalid", (r.status_code, r.text))
        check(_acct(c, u, "x" * 40, currency="thb").status_code == 201, "crud: a 40-character name is fine")
        for kind in ("family_wallet", "piggy"):
            r = _acct(c, u, "Kind test", kind)
            check(r.status_code == 422 and _code(r) == "account_kind_invalid",
                  f"crud: kind {kind} is 422 account_kind_invalid", (r.status_code, r.text))
        r = _acct(c, u, "Bad currency", currency="eur")
        check(r.status_code == 422, "crud: an unknown currency is 422", r.status_code)
        r = c.patch(f"/api/accounts/{cash['id']}", headers=u["h"], json={"name": "Pocket", "kind": "other",
                                                                          "opening_balance": 100})
        check(r.status_code == 200 and r.json()["name"] == "Pocket" and r.json()["kind"] == "other"
              and r.json()["opening_balance"] == 100 and r.json()["balance"] == 100,
              "crud: PATCH renames, changes kind and opening balance", (r.status_code, r.text))
        r = c.patch(f"/api/accounts/{cash['id']}", headers=u["h"], json={"name": "kbzpay"})
        check(r.status_code == 409 and _code(r) == "account_name_taken", "crud: renaming into a taken name is 409")

        mmk = [kbz["id"], cash["id"]]
        r = c.put("/api/accounts/order", headers=u["h"], json={"ids": [cash["id"], kbz["id"], usd["id"]] + []})
        check(r.status_code == 422 and _code(r) == "account_order_mismatch",
              "crud: an order missing an account (the THB one) is 422 account_order_mismatch", (r.status_code, r.text))
        everyone = [a["id"] for a in _listed(c, u)["accounts"]]
        check(len(everyone) == 4, "crud: four accounts listed", everyone)
        wanted = list(reversed(everyone))
        r = c.put("/api/accounts/order", headers=u["h"], json={"ids": wanted})
        check(r.status_code == 200 and [a["id"] for a in _listed(c, u)["accounts"]] == wanted,
              "crud: PUT /order reorders the list", (r.status_code, r.text[:200]))
        r = c.put("/api/accounts/order", headers=u["h"], json={"ids": wanted + wanted[:1]})
        check(r.status_code == 422, "crud: a repeated id in the order is 422")
        r = c.put("/api/accounts/order", headers=u["h"], json={"ids": wanted[:-1] + [str(uuid.uuid4())]})
        check(r.status_code == 422 and _code(r) == "account_order_mismatch", "crud: a foreign id in the order is 422")

        # archive, same name allowed for a new one, restore clashes
        r = c.post(f"/api/accounts/{kbz['id']}/archive", headers=u["h"])
        check(r.status_code == 200 and r.json()["archived"] is True, "crud: archive", (r.status_code, r.text))
        r = _acct(c, u, "KBZPay", "mobile_wallet", "mmk")
        check(r.status_code == 201, "crud: a new account may take an archived account's name", (r.status_code, r.text))
        newer = r.json()
        check([a["id"] for a in _listed(c, u)["accounts"] if a["archived"]] == [kbz["id"]],
              "crud: the archived account is still listed (flagged)")
        r = c.post(f"/api/accounts/{kbz['id']}/restore", headers=u["h"])
        check(r.status_code == 409 and _code(r) == "account_name_taken",
              "crud: restoring into a taken name is 409 account_name_taken", (r.status_code, r.text))
        r = c.delete(f"/api/accounts/{newer['id']}", headers=u["h"])
        check(r.status_code == 200, "crud: delete an unused account", (r.status_code, r.text))
        r = c.post(f"/api/accounts/{kbz['id']}/restore", headers=u["h"])
        check(r.status_code == 200 and r.json()["archived"] is False, "crud: restore once the name is free",
              (r.status_code, r.text))

        # used accounts
        _entry(u["book"], kbz["id"], "outflow", 10, "mmk")
        r = c.delete(f"/api/accounts/{kbz['id']}", headers=u["h"])
        check(r.status_code == 409 and _code(r) == "account_has_entries",
              "crud: deleting a used account is 409 account_has_entries", (r.status_code, r.text))
        r = c.patch(f"/api/accounts/{kbz['id']}", headers=u["h"], json={"currency": "thb"})
        check(r.status_code == 409 and _code(r) == "account_has_entries",
              "crud: a currency change on a used account is 409 account_has_entries", (r.status_code, r.text))
        r = c.patch(f"/api/accounts/{kbz['id']}", headers=u["h"], json={"currency": "mmk", "name": "KBZ"})
        check(r.status_code == 200, "crud: an unchanged currency is not a change", (r.status_code, r.text))
        r = c.patch(f"/api/accounts/{usd['id']}", headers=u["h"], json={"currency": "thb"})
        check(r.status_code == 200 and r.json()["currency"] == "thb",
              "crud: an unused account may change currency", (r.status_code, r.text))

        # T2-W-stale: every change to an account marks Ko Toe Pwar's view of the book out of date
        steps = []
        _clear_stale(u["book"])
        spare = _acct(c, u, "Spare", "cash", "thb", 0).json()
        steps.append(("create", _stale(u["book"])))
        for label, call in (
                ("edit", lambda: c.patch(f"/api/accounts/{spare['id']}", headers=u["h"], json={"name": "Spare 2"})),
                ("reorder", lambda: c.put("/api/accounts/order", headers=u["h"],
                                          json={"ids": [a["id"] for a in _listed(c, u)["accounts"]]})),
                ("archive", lambda: c.post(f"/api/accounts/{spare['id']}/archive", headers=u["h"])),
                ("restore", lambda: c.post(f"/api/accounts/{spare['id']}/restore", headers=u["h"])),
                ("delete", lambda: c.delete(f"/api/accounts/{spare['id']}", headers=u["h"]))):
            _clear_stale(u["book"])
            r = call()
            steps.append((label, r.status_code == 200 and _stale(u["book"])))
        check(all(ok for _, ok in steps), "crud: create, edit, reorder, archive, restore and delete each mark the "
              "book's AI data stale", steps)

        # someone else's account, an unknown id, and the family wallet id
        routes = [("patch", "", {"name": "Mine"}), ("post", "/archive", None), ("post", "/restore", None),
                  ("delete", "", None), ("post", "/set-balance", {"balance": 5}), ("get", "/history", None)]
        for aid, label in ((kbz["id"], "another person's"), (str(uuid.uuid4()), "an unknown")):
            bad = []
            for verb, tail, body in routes:
                r = getattr(c, verb)(f"/api/accounts/{aid}{tail}", headers=other["h"], **({"json": body} if body
                                                                                           else {}))
                if r.status_code != 404 or _code(r) != "account_not_found":
                    bad.append((verb, tail, r.status_code, r.text[:80]))
            check(not bad, f"crud: {label} account id is 404 account_not_found on every route", bad)
        check(len(_listed(c, other)["accounts"]) == 0, "crud: the other person sees none of the accounts")
        r = c.get("/api/accounts", headers={**u["h"], "X-Book": "family"})
        check(r.status_code == 200 and len(r.json()["accounts"]) == 4 and r.json()["family_wallet"] is None,
              "crud: GET ignores X-Book and has no family_wallet outside a family", (r.status_code, r.text[:200]))
        r = c.get("/api/accounts")
        check(r.status_code in (401, 403), "crud: signed-out is refused", r.status_code)
    finally:
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


def section_balance():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        u = _person(c, tag, made)
        kbz = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 50000).json()
        _entry(u["book"], kbz["id"], "outflow", 10000)
        check(_bal(c, u, kbz["id"]) == 40000, "balance: opening 50,000 and a 10,000 spend make 40,000",
              _listed(c, u)["accounts"])
        _entry(u["book"], kbz["id"], "inflow", "250.50", key=SALARY)
        check(_bal(c, u, kbz["id"]) == 40250.5, "balance: an inflow adds, cents are exact", _bal(c, u, kbz["id"]))
        r = c.get("/api/dashboard/balance?currency=mmk", headers=u["h"])
        check(r.status_code == 200 and r.json()["balance"] == 40250.5 and r.json()["available_balance"] == 40250.5
              and r.json()["total_outflow"] == 10000 and r.json()["total_inflow"] == 250.5,
              "balance: /api/dashboard/balance includes the opening balance (inflow and outflow stay entries only)",
              (r.status_code, r.text))
        two = _acct(c, u, "Bank", "bank", "mmk", 1000).json()
        r = c.get("/api/dashboard/balance?currency=mmk", headers=u["h"])
        check(r.json()["balance"] == 41250.5, "balance: the book's balance is the sum of its accounts", r.text)
        c.post(f"/api/accounts/{two['id']}/archive", headers=u["h"])
        r = c.get("/api/dashboard/balance?currency=mmk", headers=u["h"])
        check(r.json()["balance"] == 41250.5, "balance: an archived account's money still counts", r.text)
        _acct(c, u, "Baht jar", "cash", "thb", 700)
        r = c.get("/api/dashboard/balance", headers=u["h"])
        got = r.json().get("balances", {})
        check(r.status_code == 200 and got.get("thb", {}).get("balance") == 700 and "mmk" in got,
              "balance: a currency with only an account (no rows) is listed", r.text)
        r = c.get("/api/dashboard/balance?currency=usd", headers=u["h"])
        check(r.json()["balance"] == 0, "balance: a currency with nothing is 0")
        ids = [a["id"] for a in _listed(c, u)["accounts"]]
        check(ids[:2] == [kbz["id"], two["id"]], "balance: the list keeps creation order")
    finally:
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


def _month_spend(c, u, currency):
    r = c.get("/api/dashboard/balance", headers=u["h"], params={"currency": currency})
    return r.json()["total_outflow"], r.json()["total_inflow"]


def section_correction():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        u = _person(c, tag, made)
        kbz = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 50000).json()
        path = f"/api/accounts/{kbz['id']}/set-balance"
        r = c.post(path, headers=u["h"], json={"balance": 30000})
        j = r.json() if r.status_code == 200 else {}
        corr = j.get("correction") or {}
        check(r.status_code == 200 and j["account"]["balance"] == 30000 and corr.get("type") == "outflow"
              and corr.get("amount") == 20000 and corr.get("sub_category") == "Correction / Adjustment"
              and corr.get("description") == "Balance correction",
              "correction: a lower balance writes an outflow of the difference on the correction sub",
              (r.status_code, r.text[:400]))
        row = db.sql("SELECT t.account_id, t.move_id, c.key, t.added_by_member_id FROM transactions t JOIN categories c "
                     "ON c.id = t.category_id WHERE t.id = %s", corr.get("id"))
        check(row and row[0]["account_id"] == kbz["id"] and row[0]["key"] == "outflow:other_adjustments/correction_adjustment"
              and row[0]["move_id"] is None and row[0]["added_by_member_id"] is None,
              "correction: it is on the account, in the outflow correction category, not a move", row)
        from tz_utils import zone_for
        zone = zone_for(db.sql("SELECT timezone FROM users WHERE id = %s", u["id"])[0]["timezone"])
        local_now = datetime.now(zone).replace(tzinfo=None)  # the person's wall clock, as the date column stores it
        check(abs((datetime.fromisoformat(corr["date"]).replace(tzinfo=None) - local_now).total_seconds()) < 300,
              "correction: its date is now on the person's own clock (within five minutes)",
              (corr.get("date"), local_now))
        r = c.post(path, headers=u["h"], json={"balance": 35000.25})
        corr = r.json().get("correction") or {} if r.status_code == 200 else {}
        row = db.sql("SELECT c.key FROM transactions t JOIN categories c ON c.id = t.category_id WHERE t.id = %s",
                     corr.get("id"))
        check(r.status_code == 200 and corr.get("type") == "inflow" and corr.get("amount") == 5000.25
              and row and row[0]["key"] == "inflow:other_income/correction_adjustment"
              and r.json()["account"]["balance"] == 35000.25,
              "correction: a higher balance writes an inflow on the inflow correction sub", (r.status_code, r.text[:300]))
        n = db.sql("SELECT count(*) AS n FROM transactions WHERE account_id = %s", kbz["id"])[0]["n"]
        r = c.post(path, headers=u["h"], json={"balance": 35000.254})
        check(r.status_code == 200 and r.json()["correction"] is None and r.json()["account"]["balance"] == 35000.25
              and db.sql("SELECT count(*) AS n FROM transactions WHERE account_id = %s", kbz["id"])[0]["n"] == n,
              "correction: an equal balance (to the cent) writes nothing", (r.status_code, r.text[:300]))
        r = c.post(path, headers=u["h"], json={"balance": -250})
        check(r.status_code == 200 and r.json()["account"]["balance"] == -250,
              "correction: a negative balance can be set", (r.status_code, r.text[:300]))
        r = c.post(path, headers=u["h"], json={"balance": "abc"})
        check(r.status_code == 422, "correction: a non-number balance is 422")

        out, inn = _month_spend(c, u, "mmk")
        check(out == 20000 + 35250.25 and inn == 5000.25,
              "correction: corrections count in the month's spending totals (outflows 20,000 + 35,250.25)", (out, inn))
        c.post(f"/api/accounts/{kbz['id']}/archive", headers=u["h"])
        _clear_stale(u["book"])
        r = c.post(path, headers=u["h"], json={"balance": 0})
        check(r.status_code == 200 and r.json()["account"]["balance"] == 0,
              "correction: an archived account can be corrected", (r.status_code, r.text[:200]))
        check(_stale(u["book"]), "correction: a correction marks the book's AI data stale (T2-W-stale)")

        # ---- the family wallet
        r = c.post("/api/family", headers=u["h"], json={"name": f"Corr fam {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book, m.id AS member FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
        if r.status_code != 200 or not fam:
            check(False, "correction: setup, a family", (r.status_code, r.text[:200]))
            return
        families.append(fam[0]["id"])
        fbook = fam[0]["book"]
        member = _person(c, tag, made, name="Member")
        mid = str(uuid.uuid4())
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Member', 'account', 'member')", mid, fam[0]["id"], member["id"])
        wallet = db.sql("SELECT id FROM accounts WHERE book_id = %s", fbook)
        if not wallet:
            r = c.post("/api/transactions", headers={**u["h"], "X-Book": "family"},
                       json={"type": "inflow", "category_id": _cat(SALARY)["id"], "date": _day(), "amount": 8000,
                             "currency": "mmk"})
        wallet = db.sql("SELECT id FROM accounts WHERE book_id = %s AND kind = 'family_wallet'", fbook)[0]["id"]
        listed = _listed(c, member)
        check(listed["accounts"] == [] and listed["family_wallet"] == [{"id": wallet, "currency": "mmk",
                                                                        "balance": 8000}],
              "correction: a member's list carries the family wallet (id, currency, balance), none of the owner's "
              "accounts", listed)
        r = c.post(f"/api/accounts/{wallet}/set-balance", headers=member["h"], json={"balance": 7500})
        j = r.json() if r.status_code == 200 else {}
        row = db.sql("SELECT book_id, added_by_member_id, account_id FROM transactions WHERE id = %s",
                     (j.get("correction") or {}).get("id"))
        check(r.status_code == 200 and j["account"]["balance"] == 7500 and j["correction"]["type"] == "outflow"
              and row and row[0]["book_id"] == fbook and row[0]["added_by_member_id"] == mid
              and row[0]["account_id"] == wallet,
              "correction: a family member can correct the wallet; the entry is in the family book, added by them",
              (r.status_code, r.text[:300], row))
        r = c.post(f"/api/accounts/{wallet}/set-balance", headers=_person_h(c, tag, made, "Stranger"),
                   json={"balance": 1})
        check(r.status_code == 404 and _code(r) == "account_not_found",
              "correction: someone outside the family gets 404 on the wallet", (r.status_code, r.text[:200]))
        # read-only family: the owner's plan ends
        set_plan_sql(u["id"], "free")
        r = c.post(f"/api/accounts/{wallet}/set-balance", headers=member["h"], json={"balance": 100})
        check(r.status_code == 403 and _code(r) == "family_read_only",
              "correction: a read-only family's wallet can't be corrected (403 family_read_only)",
              (r.status_code, r.text[:200]))
        r = c.get(f"/api/accounts/{wallet}/history", headers=member["h"])
        check(r.status_code == 200, "correction: its history can still be read", (r.status_code, r.text[:200]))
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


def _person_h(c, tag, made, name):
    return _person(c, tag, made, name=name)["h"]


def section_history():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        u = _person(c, tag, made)
        acc = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 1000).json()
        b = u["book"]
        # rows in a known order; two share a date (created_at then id break the tie)
        e1 = _entry(b, acc["id"], "inflow", 500, when=datetime(2026, 11, 1, 9), key=SALARY)
        e2 = _entry(b, acc["id"], "outflow", 200, when=datetime(2026, 11, 2, 9))
        e3 = _entry(b, acc["id"], "outflow", 50, when=datetime(2026, 11, 2, 9))
        e4 = _entry(b, acc["id"], "inflow", 25, when=datetime(2026, 11, 3, 9), key=SALARY)
        e5 = _entry(b, acc["id"], "outflow", 5, when=datetime(2026, 11, 4, 9))
        usd = _acct(c, u, "Dollar jar", "cash", "usd", 0).json()
        _entry(b, usd["id"], "inflow", 99, "usd", key=SALARY)  # another account's entry stays out
        r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"])
        j = r.json() if r.status_code == 200 else {}
        ids = [i["id"] for i in j.get("items", [])]
        check(r.status_code == 200 and ids[0] == e5 and ids[1] == e4 and set(ids[2:4]) == {e2, e3} and ids[4] == e1
              and len(ids) == 5 and j["next"] is None,
              "history: newest first (date, created_at, id), only this account, no next cursor", (r.status_code, ids))
        by = {i["id"]: i["running_balance"] for i in j.get("items", [])}
        order = [i["id"] for i in reversed(j.get("items", []))]
        expected, run = {}, 1000.0
        amounts = {e1: 500, e2: -200, e3: -50, e4: 25, e5: -5}
        for eid in order:
            run += amounts[eid]
            expected[eid] = run
        check(by == expected and by.get(e5) == 1270 and "main_category" in j["items"][0]
              and j["items"][0]["amount"] == 5,
              "history: running_balance is the account's balance just after each row (opening included); items are "
              "transaction responses", (by, expected))

        r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"], params={"limit": 2})
        p1 = r.json()
        r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"], params={"limit": 2, "before": p1["next"]})
        p2 = r.json()
        r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"], params={"limit": 2, "before": p2["next"]})
        p3 = r.json()
        paged = [i["id"] for p in (p1, p2, p3) for i in p["items"]]
        check(paged == ids and len(p1["items"]) == 2 and len(p2["items"]) == 2 and len(p3["items"]) == 1
              and p1["next"] and p2["next"] and p3["next"] is None,
              "history: paging by cursor walks every row once, in order, and the last page has next null",
              (paged, ids, p1["next"], p3["next"]))
        pb = {i["id"]: i["running_balance"] for p in (p1, p2, p3) for i in p["items"]}
        check(pb == by, "history: running_balance is the same on every page")
        r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"], params={"before": "garbage!"})
        check(r.status_code == 422 and _code(r) == "account_cursor_invalid", "history: a bad cursor is 422",
              (r.status_code, r.text[:200]))
        # T2-N4: a cursor that is well formed but has the wrong timezone shape is 422, not a driver error (500)
        import base64
        import json as _json

        def cursor(day, created):
            return base64.urlsafe_b64encode(_json.dumps([day, created, str(uuid.uuid4())]).encode()).decode()
        stamp = "2026-11-02T09:00:00"
        for label, bad in (("an aware date", cursor(stamp + "+06:30", stamp + "+00:00")),
                           ("a naive created_at", cursor(stamp, stamp)),
                           ("not a list", base64.urlsafe_b64encode(b'"x"').decode()),
                           ("a short list", base64.urlsafe_b64encode(b'["a"]').decode())):
            r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"], params={"before": bad})
            check(r.status_code == 422 and _code(r) == "account_cursor_invalid",
                  f"history: a cursor with {label} is 422 account_cursor_invalid", (r.status_code, r.text[:200]))
        r = c.get(f"/api/accounts/{acc['id']}/history", headers=u["h"], params={"limit": 0})
        check(r.status_code == 422, "history: limit 0 is 422")
        r = c.get(f"/api/accounts/{usd['id']}/history", headers=u["h"])
        check(r.status_code == 200 and [i["running_balance"] for i in r.json()["items"]] == [99],
              "history: another account's history is its own")

        # the family wallet: payment legs stay out of items but count in running_balance
        c.post("/api/family", headers=u["h"], json={"name": f"Hist fam {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
        if not fam:
            check(False, "history: setup, a family")
            return
        families.append(fam[0]["id"])
        fb = fam[0]["book"]
        r = c.post("/api/transactions", headers={**u["h"], "X-Book": "family"},
                   json={"type": "inflow", "category_id": _cat(SALARY)["id"], "date": "2026-11-01T09:00:00",
                         "amount": 1000, "currency": "mmk"})
        wallet = db.sql("SELECT id FROM accounts WHERE book_id = %s", fb)[0]["id"]
        pay = str(uuid.uuid4())
        db.sql("INSERT INTO money_moves (id, kind, created_by) VALUES (%s, 'family_payment', %s)", pay, u["id"])
        leg = _entry(fb, wallet, "inflow", 300, when=datetime(2026, 11, 2, 9), move=pay,
                     key="inflow:transfer/family_wallet")
        spend = _entry(fb, wallet, "outflow", 300, when=datetime(2026, 11, 2, 10))
        own = str(uuid.uuid4())
        db.sql("INSERT INTO money_moves (id, kind, created_by) VALUES (%s, 'family_wallet', %s)", own, u["id"])
        dep = _entry(fb, wallet, "inflow", 40, when=datetime(2026, 11, 3, 9), move=own,
                     key="inflow:transfer/family_wallet")
        r = c.get(f"/api/accounts/{wallet}/history", headers=u["h"])
        items = r.json()["items"] if r.status_code == 200 else []
        first = db.sql("SELECT id FROM transactions WHERE account_id = %s AND move_id IS NULL AND type = 'inflow'",
                       wallet)
        check([i["id"] for i in items] == [dep, spend] + [x["id"] for x in first],
              "history: the wallet's history leaves out family_payment legs, keeps other moves", items)
        rb = {i["id"]: i["running_balance"] for i in items}
        check(rb.get(spend) == 1000 and rb.get(dep) == 1040,
              "history: legs left out are still counted in running_balance (1000 + 300 - 300, then +40)", rb)
        check(leg not in rb, "history: the payment leg is not in items")
        r = c.get(f"/api/accounts/{acc['id']}/history", headers={**u["h"], "X-Book": "family"})
        check(r.status_code == 200 and len(r.json()["items"]) == 5,
              "history: a personal account's history ignores X-Book")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


def section_default_pick():
    """default_account now that accounts can be archived and reordered (Task 1 review, M6), and the wallet is
    never touched by the personal-account routes."""
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        u = _person(c, tag, made)
        a1 = _acct(c, u, "First", "cash", "usd").json()
        a2 = _acct(c, u, "Second", "bank", "usd").json()
        a3 = _acct(c, u, "Third", "other", "usd").json()

        def post():
            # An entry marks its account as last used (Task 3), which wins over position: clear it so each pick below
            # is by position.
            db.sql("UPDATE accounts SET last_used_at = NULL WHERE book_id = %s", u["book"])
            r = c.post("/api/transactions", headers=u["h"], json={"type": "outflow", "category_id": _cat(GROC)["id"],
                                                                  "date": _day(), "amount": 1, "currency": "usd"})
            return db.sql("SELECT account_id FROM transactions WHERE id = %s", r.json()["id"])[0]["account_id"] \
                if r.status_code == 200 else r.text[:100]

        check(post() == a1["id"], "default_pick: with no last-used account the first by position is picked")
        c.put("/api/accounts/order", headers=u["h"], json={"ids": [a3["id"], a1["id"], a2["id"]]})
        check(post() == a3["id"], "default_pick: after reordering the new first by position is picked")
        c.post(f"/api/accounts/{a3['id']}/archive", headers=u["h"])
        check(post() == a1["id"], "default_pick: an archived account is skipped")
        c.post(f"/api/accounts/{a1['id']}/archive", headers=u["h"])
        c.post(f"/api/accounts/{a2['id']}/archive", headers=u["h"])
        got = post()
        names = [a["name"] for a in _accounts(u["book"]) if a["id"] == got]
        check(names == ["Cash"], "default_pick: with every account archived a new Cash account is made", names)

        # the family wallet through the personal-account routes
        c.post("/api/family", headers=u["h"], json={"name": f"Pick fam {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
        if not fam:
            check(False, "default_pick: setup, a family")
            return
        families.append(fam[0]["id"])
        c.post("/api/transactions", headers={**u["h"], "X-Book": "family"},
               json={"type": "inflow", "category_id": _cat(SALARY)["id"], "date": _day(), "amount": 10,
                     "currency": "mmk"})
        wallet = db.sql("SELECT id FROM accounts WHERE book_id = %s", fam[0]["book"])[0]["id"]
        bad = []
        for verb, tail, body in (("post", "/archive", None), ("post", "/restore", None), ("patch", "", {"name": "x"}),
                                 ("delete", "", None)):
            r = getattr(c, verb)(f"/api/accounts/{wallet}{tail}", headers=u["h"], **({"json": body} if body else {}))
            if r.status_code != 404 or _code(r) != "account_not_found":
                bad.append((verb, tail, r.status_code, r.text[:80]))
        r = c.put("/api/accounts/order", headers=u["h"], json={"ids": [wallet]})
        check(not bad and r.status_code == 422,
              "default_pick: archive, restore, rename and delete on the family wallet id are 404 account_not_found "
              "(and it is no part of the order)", (bad, r.status_code))
        check(db.sql("SELECT archived_at, name FROM accounts WHERE id = %s", wallet)[0]
              == {"archived_at": None, "name": "Family wallet"}, "default_pick: the wallet is untouched")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ------------------------------------------------------------------------------------------------------------ entries
def _post(c, u, account=None, type_="outflow", amount=100, currency="mmk", key=GROC, **extra):
    body = {"type": type_, "category_id": _cat(key)["id"], "date": _day(), "amount": amount, "currency": currency,
            **extra}
    if account:
        body["account_id"] = account
    return c.post("/api/transactions", headers=u["h"], json=body)


def _on(entry_id):
    rows = db.sql("SELECT account_id FROM transactions WHERE id = %s", entry_id)
    return rows[0]["account_id"] if rows else None


_LOOP = None


def _shared_loop():
    """One event loop for every section that runs the job in-process: the database engine keeps its connections on the
    loop that first used them, so a loop closed after one section would break the next section's job run."""
    import asyncio
    global _LOOP
    if _LOOP is None:
        _LOOP = asyncio.new_event_loop()
    return _LOOP


def _hold_jobs(person, book):
    """Hold the stub's 15-minute local-jobs tick for this person and book for the days around today, so it leaves the
    fixtures alone. Do it before creating a repeating entry: a tick in between would make the repeats first."""
    import local_jobs
    from datetime import timedelta
    today = datetime.now(UTC).date()
    for job in local_jobs.LOCAL_JOBS:
        for offset in (-1, 0, 1):
            db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, done_at) VALUES (%s, %s, %s, now()) "
                   "ON CONFLICT DO NOTHING", job.id, person if job.subject == "person" else book,
                   today + timedelta(days=offset))


def _copies(repeat_id, columns="id"):
    """The entries the repeat made (not its first entry, which has the repeat's id), oldest first."""
    return db.sql(f"SELECT {columns} FROM transactions WHERE repeat_id = %s AND id <> %s ORDER BY date, id",
                  repeat_id, repeat_id)


def _run_recurring(loop, person, book):
    """The recurring job for `book` now, in-process (as test_jobs.py does), with the tick held first."""
    _hold_jobs(person, book)
    loop.run_until_complete(stubenv.run_local_job("recurring_transactions", book))


def section_entries():
    import asyncio
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    cwd, loop = os.getcwd(), _shared_loop()
    try:
        u, other = _person(c, tag, made), _person(c, tag, made, name="Other")
        kbz = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 1000).json()
        wave = _acct(c, u, "Wave", "mobile_wallet", "mmk", 0).json()
        usd = _acct(c, u, "Dollars", "cash", "usd", 0).json()
        theirs = _acct(c, other, "Theirs", "cash", "mmk", 0).json()

        # ---- an explicit account: the balance moves, the response names it
        r = _post(c, u, kbz["id"], amount=300)
        e1 = r.json().get("id")
        check(r.status_code == 200 and r.json().get("account_id") == kbz["id"] and _on(e1) == kbz["id"]
              and _bal(c, u, kbz["id"]) == 700,
              "entries: a create on KBZPay moves its balance (1000 - 300) and the response carries account_id",
              (r.status_code, r.text[:200]))
        got = c.get(f"/api/transactions/{e1}", headers=u["h"]).json()
        check(got.get("account_id") == kbz["id"] and got.get("move_id") is None and got.get("move_kind") is None
              and got.get("paid_by_move_id") is None and got.get("paid_from_account_id") is None,
              "entries: the single get carries account_id, and null move_id, move_kind, paid_by_move_id and "
              "paid_from_account_id", got)

        # ---- refusals
        r = _post(c, u, theirs["id"])
        check(r.status_code == 422 and _code(r) == "account_invalid",
              "entries: another person's account is 422 account_invalid", (r.status_code, r.text[:200]))
        r = _post(c, u, str(uuid.uuid4()))
        check(r.status_code == 422 and _code(r) == "account_invalid",
              "entries: an unknown account is 422 account_invalid", (r.status_code, r.text[:200]))
        r = _post(c, u, usd["id"], currency="mmk")
        check(r.status_code == 422 and _code(r) == "account_currency_mismatch",
              "entries: a MMK entry on a USD account is 422 account_currency_mismatch", (r.status_code, r.text[:200]))
        check(_bal(c, u, kbz["id"]) == 700 and _bal(c, u, usd["id"]) == 0, "entries: the refusals wrote nothing")
        r = c.put(f"/api/transactions/{e1}", headers=u["h"], json={"currency": "usd"})
        check(r.status_code == 422 and _code(r) == "account_currency_mismatch" and _on(e1) == kbz["id"],
              "entries: a currency edit of a personal entry without an account change is 422 "
              "account_currency_mismatch", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1}", headers=u["h"], json={"currency": "usd", "account_id": usd["id"]})
        check(r.status_code == 200 and _on(e1) == usd["id"] and _bal(c, u, usd["id"]) == -300
              and _bal(c, u, kbz["id"]) == 1000,
              "entries: a currency edit together with an account in the new currency moves the entry",
              (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1}", headers=u["h"], json={"currency": "mmk", "account_id": kbz["id"]})
        check(r.status_code == 200 and _on(e1) == kbz["id"], "entries: ... and back", (r.status_code, r.text[:200]))

        # ---- moving an entry between accounts, and deleting it
        r = c.put(f"/api/transactions/{e1}", headers=u["h"], json={"account_id": wave["id"]})
        check(r.status_code == 200 and r.json().get("account_id") == wave["id"] and _on(e1) == wave["id"]
              and _bal(c, u, kbz["id"]) == 1000 and _bal(c, u, wave["id"]) == -300,
              "entries: an edit moving an entry to another account updates both balances (KBZPay 1000, Wave -300)",
              (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1}", headers=u["h"], json={"account_id": theirs["id"]})
        check(r.status_code == 422 and _code(r) == "account_invalid" and _on(e1) == wave["id"],
              "entries: an edit onto another person's account is 422 account_invalid", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1}", headers=u["h"], json={"amount": 50})
        check(r.status_code == 200 and _on(e1) == wave["id"] and _bal(c, u, wave["id"]) == -50,
              "entries: an edit without account_id keeps the account", (r.status_code, r.text[:200]))
        r = c.delete(f"/api/transactions/{e1}", headers=u["h"])
        check(r.status_code == 200 and _bal(c, u, wave["id"]) == 0, "entries: delete restores the balance",
              (r.status_code, r.text[:200]))

        # ---- an archived account: new entries refused, an existing entry still edits
        old = _post(c, u, wave["id"], amount=40).json()["id"]
        c.post(f"/api/accounts/{wave['id']}/archive", headers=u["h"])
        r = _post(c, u, wave["id"])
        check(r.status_code == 422 and _code(r) == "account_archived",
              "entries: a create on an archived account is 422 account_archived", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{old}", headers=u["h"], json={"amount": 60})
        check(r.status_code == 200 and _bal(c, u, wave["id"]) == -60,
              "entries: an amount-only edit of an entry on an archived account saves", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{old}", headers=u["h"], json={"amount": 70, "account_id": wave["id"]})
        check(r.status_code == 200 and _bal(c, u, wave["id"]) == -70,
              "entries: an edit that names the entry's own archived account is no account change",
              (r.status_code, r.text[:200]))
        r = _post(c, u, kbz["id"], amount=10)
        e2 = r.json()["id"]
        r = c.put(f"/api/transactions/{e2}", headers=u["h"], json={"account_id": wave["id"]})
        check(r.status_code == 422 and _code(r) == "account_archived" and _on(e2) == kbz["id"],
              "entries: moving an entry onto an archived account is 422 account_archived",
              (r.status_code, r.text[:200]))
        c.post(f"/api/accounts/{wave['id']}/restore", headers=u["h"])

        # ---- batch: all or nothing, each item checked
        before = db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
        item = lambda acct, **kw: {"type": "outflow", "category_id": _cat(GROC)["id"], "date": _day(), "amount": 5,
                                   "currency": "mmk", "account_id": acct, **kw}
        for label, items, code in (("another person's account", [item(kbz["id"]), item(theirs["id"])],
                                    "account_invalid"),
                                   ("a currency mismatch", [item(kbz["id"]), item(usd["id"])],
                                    "account_currency_mismatch")):
            r = c.post("/api/transactions/batch-create", headers=u["h"], json={"transactions": items})
            after = db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
            check(r.status_code == 422 and _code(r) == code and after == before,
                  f"entries: a batch with {label} in its second item is 422 {code} and writes nothing",
                  (r.status_code, r.text[:200], before, after))
        kbz_before, wave_before = _bal(c, u, kbz["id"]), _bal(c, u, wave["id"])
        r = c.post("/api/transactions/batch-create", headers=u["h"],
                   json={"transactions": [item(kbz["id"]), item(wave["id"], amount=7), item(None, amount=1)]})
        out = r.json()["transactions"] if r.status_code == 200 else []
        # the default is the account last used in MMK before the batch: KBZPay (the entry e2)
        check(r.status_code == 200 and [x["account_id"] for x in out] == [kbz["id"], wave["id"], kbz["id"]],
              "entries: a valid batch lands each item on its account; an item without one gets the default",
              (r.status_code, r.text[:200]))
        check(_bal(c, u, kbz["id"]) == kbz_before - 6 and _bal(c, u, wave["id"]) == wave_before - 7,
              "entries: ... and the balances moved", (_bal(c, u, kbz["id"]), _bal(c, u, wave["id"])))

        # ---- last_used follows the latest create, per currency
        _post(c, u, kbz["id"], amount=1)
        used = _listed(c, u)["last_used"]
        check(used.get("mmk") == kbz["id"], "entries: last_used[mmk] is the account of the latest create (KBZPay)", used)
        _post(c, u, wave["id"], amount=1)
        _post(c, u, usd["id"], currency="usd", amount=1)
        used = _listed(c, u)["last_used"]
        check(used.get("mmk") == wave["id"] and used.get("usd") == usd["id"],
              "entries: ... then Wave, and the USD one is tracked on its own", used)
        # an edit does not count as use
        r = c.put(f"/api/transactions/{e2}", headers=u["h"], json={"amount": 11})
        check(_listed(c, u)["last_used"].get("mmk") == wave["id"], "entries: an edit does not change last_used")

        # ---- a family book: the wallet only, and its activity never touches last_used
        r = c.post("/api/family", headers=u["h"], json={"name": f"Entry fam {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
        if not fam:
            check(False, "entries: setup, a family", f"{r.status_code} {r.text[:200]}")
        else:
            families.append(fam[0]["id"])
            fh = {**u["h"], "X-Book": "family"}
            fu = {"id": u["id"], "h": fh, "book": fam[0]["book"]}
            r = _post(c, fu, amount=500)
            wallet = _on(r.json().get("id"))
            kind = db.sql("SELECT kind FROM accounts WHERE id = %s", wallet)[0]["kind"] if wallet else None
            check(r.status_code == 200 and kind == "family_wallet", "entries: a family entry without account_id lands "
                  "on the wallet", (r.status_code, r.text[:200], kind))
            r = _post(c, fu, wallet, amount=1)
            check(r.status_code == 200 and _on(r.json()["id"]) == wallet,
                  "entries: a family entry may name the wallet in its currency", (r.status_code, r.text[:200]))
            r = _post(c, fu, theirs["id"], amount=1)
            check(r.status_code == 422 and _code(r) == "account_invalid",
                  "entries: a family entry on another person's account is 422 account_invalid (the caller's own "
                  "accounts pay the bill: family_payment)", (r.status_code, r.text[:200]))
            r = _post(c, fu, wallet, amount=1, currency="usd")
            check(r.status_code == 422 and _code(r) == "account_invalid",
                  "entries: a family entry in USD naming the MMK wallet is 422 account_invalid",
                  (r.status_code, r.text[:200]))
            check(_listed(c, u)["last_used"].get("mmk") == wave["id"],
                  "entries: family-book entries never change last_used")
            fe = _post(c, fu, amount=20).json()["id"]
            r = c.put(f"/api/transactions/{fe}", headers=fh, json={"currency": "usd"})
            usd_wallet = _on(fe)
            row = db.sql("SELECT kind, currency, book_id FROM accounts WHERE id = %s", usd_wallet)[0] \
                if r.status_code == 200 and usd_wallet else {}
            check(r.status_code == 200 and usd_wallet != wallet and row.get("kind") == "family_wallet"
                  and row.get("currency") == "usd" and row.get("book_id") == fam[0]["book"],
                  "entries: a currency edit of a family entry moves it to the wallet in the new currency",
                  (r.status_code, r.text[:200], row))
            r = c.put(f"/api/transactions/{fe}", headers=fh, json={"account_id": theirs["id"]})
            check(r.status_code == 422 and _code(r) == "account_invalid" and _on(fe) == usd_wallet,
                  "entries: the recorder of a family entry naming another person's account is 422 account_invalid",
                  (r.status_code, r.text[:200]))
            r = c.put(f"/api/transactions/{fe}", headers=fh, json={"account_id": kbz["id"]})
            check(r.status_code == 422 and _code(r) == "account_currency_mismatch" and _on(fe) == usd_wallet,
                  "entries: ... and a MMK account for a USD family entry is 422 account_currency_mismatch",
                  (r.status_code, r.text[:200]))
            # T3-R3a: naming the entry's current wallet while changing the currency lands on the new currency's wallet
            r = c.put(f"/api/transactions/{fe}", headers=fh, json={"account_id": usd_wallet, "currency": "mmk"})
            back = _on(fe)
            check(r.status_code == 200 and back == wallet and back != usd_wallet,
                  "entries: an edit naming the current (USD) wallet and the currency MMK puts the entry on the MMK "
                  "wallet", (r.status_code, r.text[:200], back))
            # T3-R3b: another family's wallet is never usable, on create or on edit
            r = c.post("/api/family", headers=other["h"], json={"name": f"Other fam {tag}"})
            fam2 = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                          "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'",
                          other["id"])
            if not fam2:
                check(False, "entries: setup, another person's family", f"{r.status_code} {r.text[:200]}")
            else:
                families.append(fam2[0]["id"])
                ofu = {"id": other["id"], "h": {**other["h"], "X-Book": "family"}, "book": fam2[0]["book"]}
                other_wallet = _on(_post(c, ofu, amount=5).json()["id"])
                count = lambda: db.sql("SELECT count(*) AS n FROM transactions WHERE account_id = %s", other_wallet)[0]["n"]
                total = db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", fam[0]["book"])[0]["n"]
                r = _post(c, fu, other_wallet, amount=1)
                check(r.status_code == 422 and _code(r) == "account_invalid",
                      "entries: a family entry naming another family's wallet is 422 account_invalid",
                      (r.status_code, r.text[:200]))
                r = c.put(f"/api/transactions/{fe}", headers=fh, json={"account_id": other_wallet})
                check(r.status_code == 422 and _code(r) == "account_invalid" and _on(fe) == wallet,
                      "entries: ... and so is an edit naming it", (r.status_code, r.text[:200]))
                check(count() == 1 and db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s",
                                              fam[0]["book"])[0]["n"] == total,
                      "entries: ... and nothing was written to either family")

        # ---- repeating entries: the occurrences carry the parent's account
        from datetime import timedelta
        three_days_ago = (datetime.now() - timedelta(days=3)).replace(microsecond=0).isoformat()
        rec = {"enabled": True, "config": {"frequency": "daily"}}
        os.chdir(stubenv.BACKEND)
        _hold_jobs(u["id"], u["book"])
        p1 = _post(c, u, kbz["id"], amount=2, date=three_days_ago, recurrence=rec).json()["id"]
        _run_recurring(loop, u["id"], u["book"])
        kids = _copies(p1, "account_id")
        check(len(kids) >= 2 and {k["account_id"] for k in kids} == {kbz["id"]},
              "entries: a repeat's copies are on its account (the first entry's)", (len(kids), kids[:3]))
        # T3-R1: the parent's account archived since -> the default account of the book in the currency
        p2 = _post(c, u, kbz["id"], amount=3, date=three_days_ago, recurrence=rec).json()["id"]
        c.post(f"/api/accounts/{kbz['id']}/archive", headers=u["h"])
        _run_recurring(loop, u["id"], u["book"])
        kids = db.sql("SELECT t.account_id, a.archived_at, a.currency FROM transactions t "
                      "JOIN accounts a ON a.id = t.account_id WHERE t.repeat_id = %s AND t.id <> %s", p2, p2)
        check(len(kids) >= 2 and all(k["account_id"] != kbz["id"] and k["archived_at"] is None
                                     and k["currency"] == "mmk" for k in kids),
              "entries: when the repeat's account is archived, new copies go on the default account instead",
              (len(kids), kids[:3]))
    finally:
        os.chdir(cwd)
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ------------------------------------------------------------------------------------------------------------ moves
def _move(c, u, src, dst, amount=100, **extra):
    return c.post("/api/moves", headers=u["h"], json={"from_account_id": src, "to_account_id": dst, "amount": amount,
                                                      "date": _day(), **extra})


def _family_of(c, u, tag, families, currencies=("mmk",)):
    """A family made by `u`; its wallet in each of `currencies` (made by a family entry). Returns (book, {cur: wallet})."""
    r = c.post("/api/family", headers=u["h"], json={"name": f"Moves fam {tag}"})
    fam = db.sql("SELECT f.id, b.id AS book FROM families f JOIN books b ON b.family_id = f.id "
                 "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
    if r.status_code != 200 or not fam:
        return None, {}
    families.append(fam[0]["id"])
    for cur in currencies:
        c.post("/api/transactions", headers={**u["h"], "X-Book": "family"},
               json={"type": "inflow", "category_id": _cat(SALARY)["id"], "date": _day(), "amount": 1000,
                     "currency": cur})
    wallets = {w["currency"]: w["id"] for w in _listed(c, u)["family_wallet"] or []}
    return fam[0]["book"], wallets


def section_moves():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        u, other = _person(c, tag, made), _person(c, tag, made, name="Other")
        cash = _acct(c, u, "Cash", "cash", "mmk", 10000).json()
        kbz = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 0).json()
        dollars = _acct(c, u, "Dollars", "cash", "usd", 50).json()
        theirs = _acct(c, other, "Theirs", "cash", "mmk", 500).json()
        _post(c, u, cash["id"], "outflow", 300)
        _post(c, u, cash["id"], "inflow", 700, key=SALARY)

        # ---- own accounts
        spend0 = _month_spend(c, u, "mmk")
        r = _move(c, u, cash["id"], kbz["id"], 4000, description="  top up  ")
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and set(j) == {"move_id", "kind", "out_transaction_id", "in_transaction_id"}
              and j["kind"] == "own_accounts" and all(j.values()),
              "moves: cash to KBZPay is 200 with the brief's four fields and kind own_accounts",
              f"{r.status_code} {r.text[:200]}")
        check(_bal(c, u, cash["id"]) == 10000 - 300 + 700 - 4000 and _bal(c, u, kbz["id"]) == 4000,
              "moves: both balances change", (_bal(c, u, cash["id"]), _bal(c, u, kbz["id"])))
        check(_month_spend(c, u, "mmk") == spend0, "moves: month income and spending are unchanged",
              (spend0, _month_spend(c, u, "mmk")))
        legs = db.sql("SELECT t.type, t.book_id, t.account_id, t.added_by_member_id, t.description, c.key FROM "
                      "transactions t JOIN categories c ON c.id = t.category_id WHERE t.move_id = %s ORDER BY t.type",
                      j.get("move_id"))
        check([(x["type"], x["book_id"], x["account_id"], x["key"]) for x in legs]
              == [("inflow", u["book"], kbz["id"], OWN_MOVE["inflow"]),
                  ("outflow", u["book"], cash["id"], OWN_MOVE["outflow"])]
              and all(x["added_by_member_id"] is None and x["description"] == "top up" for x in legs)
              and legs and j["out_transaction_id"] != j["in_transaction_id"],
              "moves: both legs are in the personal book on their accounts, in the own-accounts categories",
              legs)
        used = {a["id"]: a["last_used_at"] for a in _listed(c, u)["accounts"]}
        check(used[kbz["id"]] and used[cash["id"]], "moves: each personal account's last_used is set", used)
        listed = c.get("/api/transactions", headers=u["h"]).json()
        check({x["id"]: x.get("move_id") for x in listed}.get(j.get("out_transaction_id")) == j.get("move_id")
              and all("transfer_id" not in x for x in listed),
              "moves: the list answers move_id and no transfer_id")

        # ---- refusals between personal accounts
        before = db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"]
        r = _move(c, u, cash["id"], dollars["id"])
        check(r.status_code == 422 and _code(r) == "move_currency_mismatch", "moves: a currency mismatch is 422",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, u, cash["id"], cash["id"])
        check(r.status_code == 422 and _code(r) == "move_invalid", "moves: the same account twice is 422 move_invalid",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, u, cash["id"], theirs["id"])
        check(r.status_code == 404 and _code(r) == "account_not_found",
              "moves: another person's account is 404 account_not_found", f"{r.status_code} {r.text[:200]}")
        r = _move(c, u, theirs["id"], cash["id"])
        check(r.status_code == 404 and _code(r) == "account_not_found", "moves: ... on the from side too",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, u, cash["id"], str(uuid.uuid4()))
        check(r.status_code == 404 and _code(r) == "account_not_found", "moves: an unknown account is 404",
              f"{r.status_code} {r.text[:200]}")
        for label, amount, extra in (("zero", 0, {}), ("negative", -5, {}), ("extra field", 5, {"x": 1})):
            r = _move(c, u, cash["id"], kbz["id"], amount, **extra)
            check(r.status_code == 422, f"moves: {label} is 422", f"{r.status_code} {r.text[:200]}")
        check(db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", u["book"])[0]["n"] == before,
              "moves: refused moves write nothing")

        # ---- more than the balance, archived accounts
        r = _move(c, u, kbz["id"], cash["id"], 999999)
        check(r.status_code == 200 and _bal(c, u, kbz["id"]) == 4000 - 999999,
              "moves: a move bigger than the balance saves, the balance goes negative",
              f"{r.status_code} {r.text[:200]} {_bal(c, u, kbz['id'])}")
        wave = _acct(c, u, "Wave", "mobile_wallet", "mmk", 0).json()
        c.post(f"/api/accounts/{wave['id']}/archive", headers=u["h"])
        r = _move(c, u, cash["id"], wave["id"], 10)
        check(r.status_code == 422 and _code(r) == "account_archived", "moves: into an archived account is 422",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, u, wave["id"], cash["id"], 10)
        check(r.status_code == 200, "moves: out of an archived account is 200", f"{r.status_code} {r.text[:200]}")

        # ---- the family wallet
        fbook, wallets = _family_of(c, u, tag, families, ("mmk",))
        mmk_w = wallets.get("mmk")
        check(fbook and mmk_w and set(wallets) == {"mmk"}, "moves: setup, a family with an MMK wallet only", wallets)
        if not (fbook and mmk_w):
            return

        # ---- a wallet that doesn't exist yet is made by the move (into it, and out of it)
        thb = _acct(c, u, "Baht", "cash", "thb", 100).json()
        r = _move(c, u, thb["id"], "family_wallet", 30)
        w = {x["currency"]: x for x in _listed(c, u)["family_wallet"]}
        check(r.status_code == 200 and r.json()["kind"] == "family_wallet" and "thb" in w
              and w["thb"]["balance"] == 30 and _bal(c, u, thb["id"]) == 70,
              "moves: a move into the family wallet in a currency it has none in makes the wallet",
              f"{r.status_code} {r.text[:200]} {w}")
        thb_w = w.get("thb", {}).get("id")
        check(len(db.sql("SELECT 1 FROM accounts WHERE book_id = %s AND kind = 'family_wallet' AND currency = 'thb'",
                         fbook)) == 1, "moves: ... exactly one wallet")
        r = _move(c, u, "family_wallet", thb["id"], 10)
        check(r.status_code == 200 and _bal(c, u, thb["id"]) == 80, "moves: the wallet's name works out of it too",
              f"{r.status_code} {r.text[:200]}")
        usd_acct = dollars["id"]
        r = _move(c, u, "family_wallet", usd_acct, 20)
        w = {x["currency"]: x for x in _listed(c, u)["family_wallet"]}
        check(r.status_code == 200 and w.get("usd", {}).get("balance") == -20 and _bal(c, u, usd_acct) == 70,
              "moves: out of a wallet that doesn't exist yet makes it, its balance goes below zero",
              f"{r.status_code} {r.text[:200]} {w}")
        r = _move(c, u, "family_wallet", "family_wallet", 1)
        check(r.status_code == 422 and _code(r) == "move_invalid", "moves: wallet to wallet by name is 422",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, other, theirs["id"], "family_wallet", 1)
        check(r.status_code == 404 and _code(r) == "account_not_found" and len(w) == 3,
              "moves: outside a family the wallet's name is 404", f"{r.status_code} {r.text[:200]}")
        kbz0 = _bal(c, u, kbz["id"])
        r = _move(c, u, kbz["id"], mmk_w, 2500)
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("kind") == "family_wallet", "moves: KBZPay to the family wallet is 200",
              f"{r.status_code} {r.text[:200]}")
        legs = db.sql("SELECT t.type, t.book_id, t.account_id, t.added_by_member_id, c.key FROM transactions t "
                      "JOIN categories c ON c.id = t.category_id WHERE t.move_id = %s ORDER BY t.type", j.get("move_id"))
        member = db.sql("SELECT id FROM family_members WHERE user_id = %s AND status = 'active'", u["id"])[0]["id"]
        check([(x["type"], x["book_id"], x["account_id"], x["key"], x["added_by_member_id"]) for x in legs]
              == [("inflow", fbook, mmk_w, FAMILY_WALLET["inflow"], member),
                  ("outflow", u["book"], kbz["id"], FAMILY_WALLET["outflow"], None)],
              "moves: the legs are one in each book, on the account and the wallet, in the transfer categories; the "
              "family leg records the mover", legs)
        check(_bal(c, u, kbz["id"]) == kbz0 - 2500
              and next(w["balance"] for w in _listed(c, u)["family_wallet"] if w["id"] == mmk_w) == 1000 + 2500,
              "moves: KBZPay -2,500 and the wallet +2,500")
        r2 = _move(c, u, mmk_w, kbz["id"], 1000)
        check(r2.status_code == 200 and r2.json()["kind"] == "family_wallet"
              and _bal(c, u, kbz["id"]) == kbz0 - 1500, "moves: and back, wallet to KBZPay",
              f"{r2.status_code} {r2.text[:200]}")
        back = db.sql("SELECT type, account_id FROM transactions WHERE move_id = %s ORDER BY type", r2.json()["move_id"])
        check([(x["type"], x["account_id"]) for x in back] == [("inflow", kbz["id"]), ("outflow", mmk_w)],
              "moves: ... the wallet leg is the outflow", back)
        r = _move(c, u, mmk_w, thb_w)
        check(r.status_code == 422 and _code(r) == "move_invalid", "moves: wallet to wallet is 422 move_invalid",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, u, kbz["id"], thb_w)
        check(r.status_code == 422 and _code(r) == "move_currency_mismatch", "moves: a wallet in another currency is 422",
              f"{r.status_code} {r.text[:200]}")
        r = _move(c, other, theirs["id"], mmk_w)
        check(r.status_code == 404 and _code(r) == "account_not_found",
              "moves: someone outside the family can't use its wallet (404)", f"{r.status_code} {r.text[:200]}")

        # ---- undo
        mv = r2.json()["move_id"]
        r = c.delete(f"/api/moves/{mv}", headers=other["h"])
        check(r.status_code == 403 and _code(r) == "not_allowed", "moves: undo by someone else is 403 not_allowed",
              f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/moves/{mv}", headers=u["h"])
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", mv)
              and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mv)
              and _bal(c, u, kbz["id"]) == kbz0 - 2500, "moves: undo by the maker removes the move and both legs",
              f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/moves/{mv}", headers=u["h"])
        check(r.status_code == 404 and _code(r) == "move_not_found", "moves: undoing it again is 404 move_not_found",
              f"{r.status_code} {r.text[:200]}")
        own = _move(c, u, cash["id"], kbz["id"], 7).json()["move_id"]
        r = c.delete(f"/api/moves/{own}", headers=u["h"])
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", own),
              "moves: an own-accounts move can be undone", f"{r.status_code} {r.text[:200]}")
        pay = str(uuid.uuid4())
        db.sql("INSERT INTO money_moves (id, kind, created_by) VALUES (%s, 'family_payment', %s)", pay, u["id"])
        r = c.delete(f"/api/moves/{pay}", headers=u["h"])
        check(r.status_code == 409 and _code(r) == "move_is_payment", "moves: undo of a payment move is 409",
              f"{r.status_code} {r.text[:200]}")
        db.sql("DELETE FROM money_moves WHERE id = %s", pay)

        # ---- legs through /api/transactions
        mv = _move(c, u, cash["id"], kbz["id"], 11).json()
        body = {"type": "outflow", "category_id": _cat(GROC)["id"], "date": _day(), "amount": 5, "currency": "mmk"}
        for label, extra in (("amount", {}), ("currency", {"currency": "usd"}), ("account", {"account_id": wave["id"]})):
            r = c.put(f"/api/transactions/{mv['out_transaction_id']}", headers=u["h"], json={**body, **extra})
            check(r.status_code == 409 and _code(r) == "move_not_editable",
                  f"moves: editing a leg ({label}) is 409 move_not_editable", f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/transactions/{mv['in_transaction_id']}", headers=u["h"])
        check(r.status_code == 409 and _code(r) == "use_move_undo", "moves: deleting a leg is 409 use_move_undo",
              f"{r.status_code} {r.text[:200]}")
        check(len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mv["move_id"])) == 2,
              "moves: both legs are still there")
        r = c.delete(f"/api/moves/{mv['move_id']}", headers=u["h"])
        check(r.status_code == 200, "moves: ... and the move itself undoes", f"{r.status_code}")

        # ---- undo by a member who has left the family, and in a read-only family (T4-S6)
        mem = _person(c, tag, made, name="Mover")
        mem_member = str(uuid.uuid4())
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Mover', 'account', 'member')", mem_member, families[-1], mem["id"])
        mem_acct = _acct(c, mem, "MoverCash", "cash", "mmk", 5000).json()
        mine = _move(c, mem, mem_acct["id"], "family_wallet", 100).json().get("move_id")
        db.sql("UPDATE family_members SET status = 'former', left_at = now() WHERE id = %s", mem_member)
        r = c.delete(f"/api/moves/{mine}", headers=mem["h"])
        check(r.status_code == 403 and _code(r) == "not_allowed"
              and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mine)) == 2,
              "moves: undo by a member who has left the family is 403 not_allowed; both legs stay",
              f"{r.status_code} {r.text[:200]}")
        db.sql("UPDATE family_members SET status = 'active', left_at = NULL WHERE id = %s", mem_member)
        set_plan_sql(u["id"], "free")  # the owner's plan ends: the family is read-only
        r = c.delete(f"/api/moves/{mine}", headers=mem["h"])
        check(r.status_code == 403 and _code(r) == "family_read_only"
              and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mine)) == 2,
              "moves: undo in a read-only family is 403 family_read_only; both legs stay",
              f"{r.status_code} {r.text[:200]}")
        set_plan_sql(u["id"], "plus", in_days(30))

        # ---- T4-S4: the removal (or the plan ending) lands while the undo waits for the locks: refused there too
        import moves
        from contextlib import asynccontextmanager
        person = {"_id": mem["id"], "personal_book_id": mem["book"], "language": "en", "name": "Mover"}
        real_locks = moves.get_books_money_locks

        def undo_racing(change):
            @asynccontextmanager
            async def locks(book_ids):
                change()  # lands after the checks before the locks, before the ones under them
                async with real_locks(book_ids):
                    yield

            async def run():
                moves.get_books_money_locks = locks
                try:
                    await moves.undo_move(person, mine)
                    return None
                except moves.HTTPException as e:
                    return e.status_code, (e.detail or {}).get("code")
                finally:
                    moves.get_books_money_locks = real_locks
            return _backend_async(run)

        got = undo_racing(lambda: db.sql("UPDATE family_members SET status = 'former', left_at = now() WHERE id = %s",
                                         mem_member))
        check(got == (403, "not_allowed") and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mine)) == 2
              and not db.sql("SELECT 1 FROM book_deletions WHERE item_id = %s", mine),
              "moves: a member removed while their undo waits for the locks is refused (403 not_allowed): both legs "
              "stay, no deletion is recorded", got)
        db.sql("UPDATE family_members SET status = 'active', left_at = NULL WHERE id = %s", mem_member)
        got = undo_racing(lambda: set_plan_sql(u["id"], "free"))
        check(got == (403, "family_read_only") and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mine)) == 2
              and not db.sql("SELECT 1 FROM book_deletions WHERE item_id = %s", mine),
              "moves: a family turned read-only while an undo waits for the locks is refused (403 family_read_only)",
              got)
        set_plan_sql(u["id"], "plus", in_days(30))
        got = undo_racing(lambda: None)
        check(got is None and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", mine)
              and len(db.sql("SELECT 1 FROM book_deletions WHERE item_id = %s", mine)) == 1,
              "moves: with nothing changed the same undo goes through and records the deletion", got)

        # ---- the family is deleted after the move
        gone = _move(c, u, kbz["id"], mmk_w, 50).json()["move_id"]
        r = c.request("DELETE", "/api/family", headers=u["h"], json={"confirm_name": f"Moves fam {tag}"})
        check(r.status_code == 200, "moves: setup, the family is deleted", f"{r.status_code} {r.text[:200]}")
        r = c.delete(f"/api/moves/{gone}", headers=u["h"])
        check(r.status_code == 409 and _code(r) == "move_gone"
              and len(db.sql("SELECT 1 FROM transactions WHERE move_id = %s", gone)) == 1,
              "moves: undo after the family was deleted is 409 move_gone; the personal leg stays",
              f"{r.status_code} {r.text[:200]}")

        # ---- /api/transfers is gone
        r = c.post("/api/transfers", headers=u["h"], json={"direction": "to_family", "amount": 1, "currency": "mmk",
                                                           "date": _day()})
        r2 = c.delete(f"/api/transfers/{uuid.uuid4()}", headers=u["h"])
        check(r.status_code == 404 and r2.status_code == 404, "moves: /api/transfers answers 404",
              (r.status_code, r2.status_code))
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ------------------------------------------------------------------------------------------------- family_payment
def _fpost(h, c, account=None, type_="outflow", amount=100, currency="mmk", **extra):
    body = {"type": type_, "category_id": _cat(GROC if type_ == "outflow" else SALARY)["id"], "date": _day(),
            "amount": amount, "currency": currency, **extra}
    if account:
        body["account_id"] = account
    return c.post("/api/transactions", headers=h, json=body)


def _wallet_bal(c, u, wallet):
    return next(w["balance"] for w in _listed(c, u)["family_wallet"] if w["id"] == wallet)


def _legs_of(move_id):
    return {x["type"]: x for x in db.sql("SELECT t.id, t.type, t.book_id, t.account_id, t.amount, t.currency, t.date, "
                                         "t.description, t.added_by_member_id FROM transactions t "
                                         "WHERE t.move_id = %s", move_id)}


def section_family_payment():
    import asyncio
    from datetime import timedelta
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    cwd, loop = os.getcwd(), _shared_loop()
    try:
        owner, payer = _person(c, tag, made, "Owner"), _person(c, tag, made, "Payer")
        fbook, wallets = _family_of(c, owner, tag, families)
        wallet = wallets.get("mmk")
        if not (fbook and wallet):
            check(False, "family_payment: setup, a family with an MMK wallet", wallets)
            return
        fam_id = families[-1]
        pm = str(uuid.uuid4())
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Payer', 'account', 'member')", pm, fam_id, payer["id"])
        fh, oh = {**payer["h"], "X-Book": "family"}, {**owner["h"], "X-Book": "family"}
        kbz = _acct(c, payer, "KBZPay", "mobile_wallet", "mmk", 10000).json()
        wave = _acct(c, payer, "Wave", "mobile_wallet", "mmk", 0).json()
        pusd = _acct(c, payer, "Dollars", "cash", "usd", 0).json()
        ocash = _acct(c, owner, "OwnerCash", "cash", "mmk", 0).json()
        gone = _acct(c, payer, "Old", "cash", "mmk", 0).json()
        c.post(f"/api/accounts/{gone['id']}/archive", headers=payer["h"])
        wallet0 = _wallet_bal(c, owner, wallet)
        fam_out0, _ = _month_spend(c, {"h": fh}, "mmk")
        own_out0, own_in0 = _month_spend(c, payer, "mmk")

        # ---- create
        r = _fpost(fh, c, kbz["id"], amount=300, description=" Electricity ")
        e1 = r.json() if r.status_code == 200 else {}
        mv = db.sql("SELECT * FROM money_moves WHERE id = %s", e1.get("paid_by_move_id")) if e1 else []
        legs = _legs_of(e1.get("paid_by_move_id")) if e1 else {}
        check(r.status_code == 200 and e1["account_id"] == wallet and e1["paid_by_move_id"] and e1["paid_from_account_id"]
              == kbz["id"] and e1["move_id"] is None and e1["added_by"]["member_id"] == pm,
              "family_payment: a family entry on KBZPay is 200: on the wallet, paid_by_move_id, paid_from_account_id "
              "for the payer", (r.status_code, r.text[:300]))
        check(mv and mv[0]["kind"] == "family_payment" and mv[0]["created_by"] == payer["id"]
              and set(legs) == {"outflow", "inflow"}
              and (legs["outflow"]["book_id"], legs["outflow"]["account_id"]) == (payer["book"], kbz["id"])
              and (legs["inflow"]["book_id"], legs["inflow"]["account_id"]) == (fbook, wallet)
              and legs["inflow"]["added_by_member_id"] == pm and legs["outflow"]["added_by_member_id"] is None
              and all(x["amount"] == 300 and x["description"] == "Electricity" for x in legs.values()),
              "family_payment: a family_payment move by the payer, the out-leg on KBZPay in the personal book, the "
              "in-leg on the wallet; both with the entry's amount and note", (mv, legs))
        keys = {x["type"]: db.sql("SELECT key FROM categories WHERE id = (SELECT category_id FROM transactions "
                                  "WHERE id = %s)", x["id"])[0]["key"] for x in legs.values()}
        check(keys == FAMILY_WALLET, "family_payment: the legs are in the family wallet transfer categories", keys)
        check(_bal(c, payer, kbz["id"]) == 9700 and _wallet_bal(c, owner, wallet) == wallet0,
              "family_payment: KBZPay goes down (10,000 to 9,700) and the wallet balance is unchanged",
              (_bal(c, payer, kbz["id"]), _wallet_bal(c, owner, wallet), wallet0))
        check(_month_spend(c, {"h": fh}, "mmk")[0] == fam_out0 + 300,
              "family_payment: the family month spending includes the bill", _month_spend(c, {"h": fh}, "mmk"))
        check(_month_spend(c, payer, "mmk") == (own_out0, own_in0),
              "family_payment: the payer's personal income and spending are unchanged", _month_spend(c, payer, "mmk"))
        check(_listed(c, payer)["last_used"].get("mmk") != kbz["id"],
              "family_payment: the personal account's last_used is not touched")

        # ---- lists
        fl = c.get("/api/transactions", headers=fh, params={"limit": 100}).json()
        ids = {x["id"] for x in fl}
        check(e1.get("id") in ids and legs["inflow"]["id"] not in ids,
              "family_payment: the family list shows the bill and not the in-leg", ids)
        pl = {x["id"]: x for x in c.get("/api/transactions", headers=payer["h"], params={"limit": 100}).json()}
        out = pl.get(legs["outflow"]["id"], {})
        check(out.get("move_kind") == "family_payment" and out.get("account_id") == kbz["id"],
              "family_payment: the payer's personal list shows the out-leg", out)

        # ---- privacy
        mine = next((x for x in fl if x["id"] == e1.get("id")), {})
        check(mine.get("paid_from_account_id") == kbz["id"], "family_payment: the payer's own family list carries "
              "paid_from_account_id", mine)
        seen = {"list": c.get("/api/transactions", headers=oh, params={"limit": 100}),
                "get": c.get(f"/api/transactions/{e1['id']}", headers=oh),
                "history": c.get(f"/api/accounts/{wallet}/history", headers=owner["h"]),
                "accounts": c.get("/api/accounts", headers=owner["h"])}
        text = " ".join(x.text for x in seen.values())
        check(all(x.status_code == 200 for x in seen.values()) and kbz["id"] not in text and "KBZPay" not in text
              and "paid_from_account_id\":\"" not in text.replace(" ", ""),
              "family_payment: another member's list, single get, wallet history and accounts carry no personal account "
              "id or name", {k: (v.status_code, v.text[:100]) for k, v in seen.items()})
        got = seen["get"].json()
        check(got["paid_from_account_id"] is None and got["account_id"] == wallet and got["paid_by_move_id"]
              and any(x["id"] == e1["id"] and x["paid_from_account_id"] is None and x["account_id"] == wallet
                      for x in seen["list"].json()),
              "family_payment: for another member paid_from_account_id is null and account_id is the wallet", got)
        check(c.get(f"/api/transactions/{e1['id']}", headers=fh).json()["paid_from_account_id"] == kbz["id"],
              "family_payment: the payer's single get names the account")

        # ---- create refusals
        before = db.sql("SELECT count(*) AS n FROM transactions")[0]["n"]
        for label, account, extra, code in (
                ("another person's account", ocash["id"], {}, "account_invalid"),
                ("an archived account", gone["id"], {}, "account_archived"),
                ("an account in another currency", pusd["id"], {}, "account_currency_mismatch"),
                ("an inflow", kbz["id"], {"type_": "inflow"}, "account_invalid")):
            r = _fpost(fh, c, account, **extra)
            check(r.status_code == 422 and _code(r) == code, f"family_payment: {label} is 422 {code}",
                  (r.status_code, r.text[:200]))
        r = c.post("/api/transactions/batch-create", headers=fh, json={"transactions": [{
            "type": "outflow", "category_id": _cat(GROC)["id"], "date": _day(), "amount": 5, "currency": "mmk",
            "account_id": kbz["id"]}]})
        check(r.status_code == 422 and _code(r) == "account_invalid",
              "family_payment: a batch-create item on a personal account is 422 account_invalid",
              (r.status_code, r.text[:200]))
        check(db.sql("SELECT count(*) AS n FROM transactions")[0]["n"] == before and _bal(c, payer, kbz["id"]) == 9700,
              "family_payment: the refusals wrote nothing")

        # ---- the payer edits
        day = (datetime.now() - timedelta(days=2)).replace(microsecond=0).isoformat()
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"amount": 450, "date": day,
                                                                      "description": "Power bill"})
        legs = _legs_of(e1["paid_by_move_id"])
        check(r.status_code == 200 and r.json()["amount"] == 450 and r.json()["paid_from_account_id"] == kbz["id"]
              and all(x["amount"] == 450 and x["description"] == "Power bill" and x["date"].isoformat()[:10] == day[:10]
                      for x in legs.values()),
              "family_payment: the payer's amount, date and description edits are mirrored onto both legs",
              (r.status_code, r.text[:200], legs))
        check(_bal(c, payer, kbz["id"]) == 9550 and _wallet_bal(c, owner, wallet) == wallet0,
              "family_payment: ... KBZPay follows (9,550) and the wallet is still unchanged",
              (_bal(c, payer, kbz["id"]), _wallet_bal(c, owner, wallet)))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": None, "description": "Power bill"})
        check(r.status_code == 200 and r.json()["paid_by_move_id"] == e1["paid_by_move_id"]
              and r.json()["paid_from_account_id"] == kbz["id"] and len(_legs_of(e1["paid_by_move_id"])) == 2,
              "family_payment: a payer's PUT with account_id null keeps the payment (only naming the wallet drops it)",
              (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": wave["id"]})
        legs = _legs_of(e1["paid_by_move_id"])
        check(r.status_code == 200 and r.json()["paid_from_account_id"] == wave["id"]
              and legs["outflow"]["account_id"] == wave["id"] and legs["inflow"]["account_id"] == wallet
              and _bal(c, payer, kbz["id"]) == 10000 and _bal(c, payer, wave["id"]) == -450,
              "family_payment: another own account moves the out-leg there", (r.status_code, r.text[:200], legs))
        for label, account, code in (("another person's account", ocash["id"], "account_invalid"),
                                     ("an archived account", gone["id"], "account_archived"),
                                     ("an account in another currency", pusd["id"], "account_currency_mismatch")):
            r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": account})
            check(r.status_code == 422 and _code(r) == code, f"family_payment: moving the payment to {label} is 422 "
                  f"{code}", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"currency": "usd"})
        check(r.status_code == 422 and _code(r) == "account_currency_mismatch"
              and _legs_of(e1["paid_by_move_id"])["outflow"]["currency"] == "mmk",
              "family_payment: a currency edit while the out account is MMK is 422 account_currency_mismatch, the "
              "legs stay", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"currency": "usd", "account_id": pusd["id"]})
        legs = _legs_of(e1["paid_by_move_id"])
        usd_wallet = legs["inflow"]["account_id"]
        urow = db.sql("SELECT kind, currency, book_id FROM accounts WHERE id = %s", usd_wallet)[0]
        check(r.status_code == 200 and legs["outflow"]["account_id"] == pusd["id"] and usd_wallet != wallet
              and (urow["kind"], urow["currency"], urow["book_id"]) == ("family_wallet", "usd", fbook)
              and all(x["currency"] == "usd" for x in legs.values()) and _on(e1["id"]) == usd_wallet
              and _bal(c, payer, wave["id"]) == 0,
              "family_payment: a currency edit with an account in the new currency moves the entry and both legs to "
              "USD (the wallet there is made)", (r.status_code, r.text[:200], legs))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"currency": "mmk", "account_id": kbz["id"]})
        check(r.status_code == 200 and _on(e1["id"]) == wallet, "family_payment: ... and back to MMK on KBZPay",
              (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": wallet})
        check(r.status_code == 200 and r.json()["paid_by_move_id"] is None and r.json()["paid_from_account_id"] is None
              and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", e1["paid_by_move_id"])
              and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", e1["paid_by_move_id"])
              and _bal(c, payer, kbz["id"]) == 10000 and _wallet_bal(c, owner, wallet) == wallet0 - 450
              and _on(e1["id"]) == wallet,
              "family_payment: the payer switching to the wallet deletes the move: KBZPay restored, the wallet now "
              "pays the bill", (r.status_code, r.text[:200], _wallet_bal(c, owner, wallet)))
        # T5-Q1: the recorder of a wallet-paid bill may switch it to their own account later; nobody else may
        r = c.put(f"/api/transactions/{e1['id']}", headers=oh, json={"account_id": kbz["id"]})
        check(r.status_code == 403 and _code(r) == "not_allowed" and not db.sql(
            "SELECT 1 FROM money_moves WHERE created_by = %s AND kind = 'family_payment' AND id IN "
            "(SELECT paid_by_move_id FROM transactions WHERE id = %s)", payer["id"], e1["id"]),
              "family_payment: an admin sending a personal account for a wallet-paid bill is 403 not_allowed",
              (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": ocash["id"]})
        check(r.status_code == 422 and _code(r) == "account_invalid",
              "family_payment: the recorder naming another person's account is 422 account_invalid",
              (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": kbz["id"]})
        legs = _legs_of(r.json().get("paid_by_move_id")) if r.status_code == 200 and r.json().get("paid_by_move_id") \
            else {}
        mv = db.sql("SELECT kind, created_by FROM money_moves WHERE id = %s", r.json().get("paid_by_move_id")) \
            if legs else []
        check(r.status_code == 200 and r.json()["paid_from_account_id"] == kbz["id"] and mv
              and (mv[0]["kind"], mv[0]["created_by"]) == ("family_payment", payer["id"])
              and legs["outflow"]["account_id"] == kbz["id"] and legs["inflow"]["account_id"] == wallet
              and all(x["amount"] == 450 for x in legs.values())
              and _bal(c, payer, kbz["id"]) == 9550 and _wallet_bal(c, owner, wallet) == wallet0
              and c.get(f"/api/transactions/{e1['id']}", headers=oh).json()["paid_from_account_id"] is None,
              "family_payment: the recorder switching a wallet-paid bill to KBZPay makes the payment: KBZPay goes "
              "down, the wallet is back to unchanged, paid_from_account_id is the recorder's only",
              (r.status_code, r.text[:200], legs, _bal(c, payer, kbz["id"]), _wallet_bal(c, owner, wallet)))
        c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": wallet})  # back to the wallet

        # ---- someone else edits or deletes
        wallet0 = _wallet_bal(c, owner, wallet)
        e2 = _fpost(fh, c, kbz["id"], amount=200).json()
        legs2 = _legs_of(e2["paid_by_move_id"])
        # Family entry rights: while the payer (who added the bill) is an active member, nobody else changes it.
        for label, body in (("an amount edit", {"amount": 500}),
                            ("sending a personal account", {"account_id": kbz["id"]}),
                            ("sending their own account", {"account_id": ocash["id"]}),
                            ("sending the wallet", {"account_id": wallet, "amount": 250})):
            r = c.put(f"/api/transactions/{e2['id']}", headers=oh, json=body)
            check(r.status_code == 403 and _code(r) == "not_allowed"
                  and db.sql("SELECT amount FROM transactions WHERE id = %s", e2["id"])[0]["amount"] == 200
                  and all(x["amount"] == 200 for x in _legs_of(e2["paid_by_move_id"]).values())
                  and _bal(c, payer, kbz["id"]) == 9800 and _wallet_bal(c, owner, wallet) == wallet0,
                  f"family_payment: an admin's {label} on a bill an active member paid is 403 not_allowed and "
                  "changes nothing", (r.status_code, r.text[:200], _wallet_bal(c, owner, wallet)))
        r = c.delete(f"/api/moves/{e2['paid_by_move_id']}", headers=payer["h"])
        check(r.status_code == 409 and _code(r) == "move_is_payment"
              and len(_legs_of(e2["paid_by_move_id"])) == 2 and _bal(c, payer, kbz["id"]) == 9800,
              "family_payment: DELETE /api/moves of a payment is 409 move_is_payment and changes nothing",
              (r.status_code, r.text[:200]))
        r = c.delete(f"/api/transactions/{e2['id']}", headers=oh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and db.sql("SELECT 1 FROM transactions WHERE id = %s", e2["id"])
              and len(_legs_of(e2["paid_by_move_id"])) == 2 and _bal(c, payer, kbz["id"]) == 9800
              and db.sql("SELECT 1 FROM money_moves WHERE id = %s", e2["paid_by_move_id"]),
              "family_payment: an admin deleting a bill an active member paid is 403 not_allowed: bill, move and KBZPay stay",
              (r.status_code, r.text[:200]))
        # Once the payer has left, admins may change it (design D4): the former member's payment stays as history.
        db.sql("UPDATE family_members SET status = 'former', left_at = now() WHERE id = %s", pm)
        r = c.put(f"/api/transactions/{e2['id']}", headers=oh, json={"amount": 500})
        check(r.status_code == 200 and r.json()["paid_from_account_id"] is None
              and all(x["amount"] == 200 for x in _legs_of(e2["paid_by_move_id"]).values())
              and _bal(c, payer, kbz["id"]) == 9800 and _wallet_bal(c, owner, wallet) == wallet0 - 300,
              "family_payment: after the payer left, an admin's amount edit leaves the legs: KBZPay unchanged, the "
              "wallet shifts by the difference", (r.status_code, r.text[:200], _wallet_bal(c, owner, wallet)))
        r = c.delete(f"/api/transactions/{e2['id']}", headers=oh)
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM transactions WHERE id = %s", e2["id"])
              and len(_legs_of(e2["paid_by_move_id"])) == 2 and _bal(c, payer, kbz["id"]) == 9800
              and db.sql("SELECT 1 FROM money_moves WHERE id = %s", e2["paid_by_move_id"]),
              "family_payment: after the payer left, an admin deleting the bill removes only the entry: the move and "
              "KBZPay stay", (r.status_code, r.text[:200]))
        db.sql("UPDATE family_members SET status = 'active', left_at = NULL WHERE id = %s", pm)
        # The payer has left, so the rights check passes for an admin: the paid-bill guards (transaction_routes) are
        # what refuse them naming their own account and changing the type of a bill whose payer isn't the caller.
        e4 = _fpost(fh, c, kbz["id"], amount=30).json()
        db.sql("UPDATE family_members SET status = 'former', left_at = now() WHERE id = %s", pm)
        wallet4 = _wallet_bal(c, owner, wallet)
        for label, body in (("naming their own account", {"account_id": ocash["id"]}),
                            ("changing its type", {"type": "inflow", "category_id": _cat(SALARY)["id"]})):
            r = c.put(f"/api/transactions/{e4['id']}", headers=oh, json=body)
            row4 = db.sql("SELECT amount, type, account_id FROM transactions WHERE id = %s", e4["id"])[0]
            check(r.status_code == 403 and _code(r) == "not_allowed" and row4["amount"] == 30
                  and row4["type"] == "outflow" and row4["account_id"] == wallet
                  and all(x["amount"] == 30 for x in _legs_of(e4["paid_by_move_id"]).values())
                  and _bal(c, payer, kbz["id"]) == 9770 and _wallet_bal(c, owner, wallet) == wallet4,
                  f"family_payment: after the payer left, an admin {label} on their paid bill is 403 not_allowed "
                  "(the paid-bill guard) and changes nothing", (r.status_code, r.text[:200], row4))
        db.sql("UPDATE family_members SET status = 'active', left_at = NULL WHERE id = %s", pm)
        c.delete(f"/api/transactions/{e4['id']}", headers=fh)  # back to KBZPay 9,800 for what follows
        # T5-minor-7: after the payer left, an admin's currency edit of their paid bill moves only the entry (to the
        # USD wallet); the payment's two legs stay in MMK, and KBZPay is unchanged.
        e5 = _fpost(fh, c, kbz["id"], amount=40).json()
        db.sql("UPDATE family_members SET status = 'former', left_at = now() WHERE id = %s", pm)
        r = c.put(f"/api/transactions/{e5['id']}", headers=oh, json={"currency": "usd"})
        legs5 = _legs_of(e5["paid_by_move_id"])
        check(r.status_code == 200 and _on(e5["id"]) == usd_wallet and r.json()["currency"] == "usd"
              and legs5["outflow"]["account_id"] == kbz["id"] and legs5["inflow"]["account_id"] == wallet
              and all(x["currency"] == "mmk" and x["amount"] == 40 for x in legs5.values())
              and _bal(c, payer, kbz["id"]) == 9760,
              "family_payment: after the payer left, an admin's currency edit moves the bill to the USD wallet; both "
              "legs stay MMK and unchanged, KBZPay unchanged", (r.status_code, r.text[:200], legs5))
        db.sql("UPDATE family_members SET status = 'active', left_at = NULL WHERE id = %s", pm)
        c.delete(f"/api/transactions/{e5['id']}", headers=fh)
        check(_bal(c, payer, kbz["id"]) == 9800, "family_payment: ... and the payer deleting that bill restores KBZPay",
              _bal(c, payer, kbz["id"]))
        e3 = _fpost(fh, c, kbz["id"], amount=120).json()
        r = c.delete(f"/api/transactions/{e3['id']}", headers=fh)
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM transactions WHERE id = %s", e3["id"])
              and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", e3["paid_by_move_id"])
              and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", e3["paid_by_move_id"])
              and _bal(c, payer, kbz["id"]) == 9800,
              "family_payment: the payer deleting the bill removes the entry and the move, KBZPay is restored",
              (r.status_code, r.text[:200], _bal(c, payer, kbz["id"])))

        # ---- Review Focus 2: a repeating payment, the payer leaves
        os.chdir(stubenv.BACKEND)
        rec = {"enabled": True, "config": {"frequency": "daily"}}
        started = (datetime.now() - timedelta(days=3)).replace(microsecond=0).isoformat()
        _hold_jobs(owner["id"], fbook)  # before the repeating bills: no tick may make repeats first
        pa = _fpost(fh, c, kbz["id"], amount=10, date=started, recurrence=rec).json()
        pb = _fpost(fh, c, wave["id"], amount=20, date=started, recurrence=rec).json()
        c.post(f"/api/accounts/{wave['id']}/archive", headers=payer["h"])
        kbz1, wave1 = _bal(c, payer, kbz["id"]), _bal(c, payer, wave["id"])
        _run_recurring(loop, owner["id"], fbook)
        kids = _copies(pa["id"], "id, account_id, paid_by_move_id")
        ok = bool(kids)
        for k in kids:
            legs = _legs_of(f"{k['id']}:move")
            ok = ok and k["paid_by_move_id"] == f"{k['id']}:move" and k["account_id"] == wallet \
                and set(legs) == {"outflow", "inflow"} and legs["outflow"]["account_id"] == kbz["id"] \
                and legs["inflow"]["account_id"] == wallet and legs["outflow"]["id"] == f"{k['id']}:out" \
                and legs["inflow"]["id"] == f"{k['id']}:in" and legs["inflow"]["added_by_member_id"] == pm
        mvk = db.sql("SELECT kind, created_by FROM money_moves WHERE id = %s", f"{kids[0]['id']}:move") if kids else []
        check(ok and mvk and mvk[0]["kind"] == "family_payment" and mvk[0]["created_by"] == payer["id"]
              and _bal(c, payer, kbz["id"]) == kbz1 - 10 * len(kids),
              "family_payment: a repeat of a payment is paid from KBZPay with its own move and deterministic ids",
              (kids, _bal(c, payer, kbz["id"]), kbz1))
        kids_b = _copies(pb["id"], "account_id, paid_by_move_id")
        check(kids_b and all(k["account_id"] == wallet and k["paid_by_move_id"] is None for k in kids_b)
              and _bal(c, payer, wave["id"]) == wave1,
              "family_payment: when the account is archived the repeat is paid from the wallet alone, the account "
              "is not charged", (kids_b, _bal(c, payer, wave["id"]), wave1))
        _run_recurring(loop, owner["id"], fbook)
        check(len(_copies(pa["id"])) == len(kids) and _bal(c, payer, kbz["id"]) == kbz1 - 10 * len(kids),
              "family_payment: running the job again creates no second repeat and no second move")
        # ---- an edit of a paid repeating bill's entry changes that entry only: the copies are the repeat's
        pc = _fpost(fh, c, kbz["id"], amount=40, date=started, recurrence=rec).json()
        pd = _fpost(fh, c, kbz["id"], amount=5, date=started, recurrence=rec).json()
        r = c.put(f"/api/transactions/{pc['id']}", headers=oh, json={"amount": 60})
        check(r.status_code == 403 and _code(r) == "not_allowed",
              "family_payment: an admin changing the amount of an active member's paid repeating bill's entry is 403 "
              "not_allowed", (r.status_code, r.text[:200]))
        r = c.put(f"/api/transactions/{pd['id']}", headers=fh, json={"amount": 7})
        check(r.status_code == 200 and all(x["amount"] == 7 for x in _legs_of(pd["paid_by_move_id"]).values()),
              "family_payment: the payer changes the amount of their repeating bill's entry, the legs follow",
              (r.status_code, r.text[:200]))
        kbz_s = _bal(c, payer, kbz["id"])
        _run_recurring(loop, owner["id"], fbook)
        kc = _copies(pc["id"], "id, account_id, paid_by_move_id, amount")
        kd = _copies(pd["id"], "id, paid_by_move_id, amount")
        check(kc and all(k["paid_by_move_id"] == f"{k['id']}:move" and k["amount"] == 40 for k in kc)
              and kd and all(k["paid_by_move_id"] == f"{k['id']}:move" and k["amount"] == 5 for k in kd)
              and _legs_of(f"{kc[0]['id']}:move")["outflow"]["amount"] == 40
              and _legs_of(f"{kd[0]['id']}:move")["outflow"]["amount"] == 5
              and _bal(c, payer, kbz["id"]) == kbz_s - 40 * len(kc) - 5 * len(kd),
              "family_payment: after the payer changed the first entry's amount (and an admin was refused), the copies are still "
              "paid from KBZPay at the repeat's amount (40 and 5)", (kc, kd, _bal(c, payer, kbz["id"]), kbz_s))
        r = c.put(f"/api/transactions/{pc['id']}", headers=oh, json={"type": "inflow", "category_id": _cat(SALARY)["id"]})
        check(r.status_code == 403 and _code(r) == "not_allowed"
              and db.sql("SELECT type FROM transactions WHERE id = %s", pc["id"])[0]["type"] == "outflow",
              "family_payment: an admin changing the type of a paid bill is 403 not_allowed and nothing changes",
              (r.status_code, r.text[:200]))
        db.sql("UPDATE repeats SET status = 'stopped' WHERE id = ANY(%s)", [pc["id"], pd["id"]])
        # the job itself refuses a repeat that is no longer spending (repeat_payer), whatever changed it
        pe = _fpost(fh, c, kbz["id"], amount=8, date=started, recurrence=rec).json()
        db.sql("UPDATE repeats SET type = 'inflow' WHERE id = %s", pe["id"])
        kbz_e = _bal(c, payer, kbz["id"])
        _run_recurring(loop, owner["id"], fbook)
        ke = _copies(pe["id"], "account_id, paid_by_move_id")
        check(ke and all(k["account_id"] == wallet and k["paid_by_move_id"] is None for k in ke)
              and _bal(c, payer, kbz["id"]) == kbz_e,
              "family_payment: a paid repeat that is no longer spending repeats on the wallet alone, KBZPay "
              "is unchanged", (ke, _bal(c, payer, kbz["id"]), kbz_e))
        db.sql("UPDATE repeats SET status = 'stopped' WHERE id = %s", pe["id"])
        kbz1 = _bal(c, payer, kbz["id"]) + 10 * len(kids)
        db.sql("UPDATE family_members SET status = 'former', left_at = now() WHERE id = %s", pm)
        db.sql("UPDATE repeats SET last_created_date = current_date - 6 WHERE id = %s", pa["id"])
        known = {k["id"] for k in kids}
        _run_recurring(loop, owner["id"], fbook)
        later = [k for k in _copies(pa["id"], "id, account_id, paid_by_move_id") if k["id"] not in known]
        check(later and all(k["account_id"] == wallet and k["paid_by_move_id"] is None for k in later)
              and not any(db.sql("SELECT 1 FROM money_moves WHERE id = %s", f"{k['id']}:move") for k in later)
              and _bal(c, payer, kbz["id"]) == kbz1 - 10 * len(kids),
              "family_payment: after the payer left, the next repeat is wallet-only and KBZPay is unchanged",
              (later, _bal(c, payer, kbz["id"]), kbz1))
        db.sql("UPDATE family_members SET status = 'active', left_at = NULL WHERE id = %s", pm)

        # ---- Review Focus 1: the family is deleted after a payment
        e4 = _fpost(fh, c, kbz["id"], amount=100).json()
        kbz2 = _bal(c, payer, kbz["id"])
        r = c.request("DELETE", "/api/family", headers=owner["h"], json={"confirm_name": f"Moves fam {tag}"})
        hist = c.get(f"/api/accounts/{kbz['id']}/history", headers=payer["h"])
        rows = hist.json()["items"] if hist.status_code == 200 else []
        check(r.status_code == 200 and _bal(c, payer, kbz["id"]) == kbz2
              and any(x["id"] == _legs_of(e4["paid_by_move_id"])["outflow"]["id"] for x in rows),
              "family_payment: deleting the family leaves the payer's KBZPay balance and its history with the leg",
              (r.status_code, r.text[:200], hist.status_code, str(rows)[:300]))
    finally:
        os.chdir(cwd)
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ------------------------------------------------------------------------------------------------ the wallet literal
def section_wallet_literal():
    """Ruling F-C1: an entry's account_id may be the literal 'family_wallet' in a family book (create, batch-create,
    update): the family wallet in the entry's currency, made when missing. On the payer's PUT it drops the payment, also
    with a change to income or to another currency. A personal book refuses it (422 account_invalid)."""
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        owner, payer = _person(c, tag, made, "Owner"), _person(c, tag, made, "Payer")
        fbook, wallets = _family_of(c, owner, tag, families)
        wallet = wallets.get("mmk")
        if not (fbook and wallet):
            check(False, "wallet_literal: setup, a family with an MMK wallet", wallets)
            return
        for u, b in ((owner, owner["book"]), (owner, fbook), (payer, payer["book"]), (payer, fbook)):
            _hold_jobs(u["id"], b)
        pm = str(uuid.uuid4())
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Payer', 'account', 'member')", pm, families[-1], payer["id"])
        fh = {**payer["h"], "X-Book": "family"}
        kbz = _acct(c, payer, "KBZPay", "mobile_wallet", "mmk", 10000).json()
        lit = "family_wallet"

        # ---- create
        r = _fpost(fh, c, lit, amount=120)
        check(r.status_code == 200 and r.json()["account_id"] == wallet and r.json()["paid_by_move_id"] is None
              and _on(r.json()["id"]) == wallet,
              "wallet_literal: a family POST naming 'family_wallet' is 200, on the MMK wallet, no payment",
              (r.status_code, r.text[:300]))
        r = _fpost(fh, c, lit, amount=7, currency="usd")
        row = db.sql("SELECT kind, currency, book_id FROM accounts WHERE id = %s",
                     r.json()["account_id"]) if r.status_code == 200 else []
        check(r.status_code == 200 and r.json()["account_id"] != wallet and row
              and (row[0]["kind"], row[0]["currency"], row[0]["book_id"]) == ("family_wallet", "usd", fbook),
              "wallet_literal: ... in a currency with no wallet yet it is 200, on a new USD wallet",
              (r.status_code, r.text[:300], row))
        r = c.post("/api/transactions/batch-create", headers=fh, json={"transactions": [{
            "type": "outflow", "category_id": _cat(GROC)["id"], "date": _day(), "amount": 5, "currency": "mmk",
            "account_id": lit}]})
        made_ids = [x["id"] for x in r.json().get("transactions", [])] if r.status_code == 200 else []
        check(r.status_code == 200 and len(made_ids) == 1 and _on(made_ids[0]) == wallet,
              "wallet_literal: a family batch-create item naming 'family_wallet' is 200, on the wallet",
              (r.status_code, r.text[:300]))

        # ---- the payer's PUT drops the payment
        def paid(amount=300):
            e = _fpost(fh, c, kbz["id"], amount=amount).json()
            return e, e.get("paid_by_move_id")

        def dropped(r, eid, move):
            return (r.status_code == 200 and r.json()["paid_by_move_id"] is None
                    and r.json()["paid_from_account_id"] is None
                    and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", move)
                    and not db.sql("SELECT 1 FROM transactions WHERE move_id = %s", move)
                    and _bal(c, payer, kbz["id"]) == 10000)

        e1, m1 = paid()
        check(m1 and _bal(c, payer, kbz["id"]) == 9700, "wallet_literal: setup, a bill paid from KBZPay",
              (e1, _bal(c, payer, kbz["id"])))
        r = c.put(f"/api/transactions/{e1['id']}", headers=fh, json={"account_id": lit})
        check(dropped(r, e1["id"], m1) and _on(e1["id"]) == wallet,
              "wallet_literal: the payer's PUT naming 'family_wallet' drops the payment (legs gone, KBZPay restored), "
              "the bill stays on the wallet", (r.status_code, r.text[:300], _bal(c, payer, kbz["id"])))
        e2, m2 = paid()
        r = c.put(f"/api/transactions/{e2['id']}", headers=fh,
                  json={"account_id": lit, "type": "inflow", "category_id": _cat(SALARY)["id"]})
        check(dropped(r, e2["id"], m2) and r.json()["type"] == "inflow" and _on(e2["id"]) == wallet,
              "wallet_literal: ... with a change to income it is 200 and drops the payment",
              (r.status_code, r.text[:300]))
        e3, m3 = paid()
        r = c.put(f"/api/transactions/{e3['id']}", headers=fh, json={"account_id": lit, "currency": "thb"})
        row = db.sql("SELECT kind, currency, book_id FROM accounts WHERE id = %s", _on(e3["id"]))
        check(dropped(r, e3["id"], m3) and r.json()["currency"] == "thb" and row
              and (row[0]["kind"], row[0]["currency"], row[0]["book_id"]) == ("family_wallet", "thb", fbook),
              "wallet_literal: ... with a currency change it is 200, on the wallet in the new currency (made), and "
              "drops the payment", (r.status_code, r.text[:300], row))

        # ---- a personal book refuses it
        before = db.sql("SELECT count(*) AS n FROM transactions")[0]["n"]
        r = _post(c, payer, lit)
        check(r.status_code == 422 and _code(r) == "account_invalid",
              "wallet_literal: a personal POST naming 'family_wallet' is 422 account_invalid",
              (r.status_code, r.text[:200]))
        r = c.post("/api/transactions/batch-create", headers=payer["h"], json={"transactions": [{
            "type": "outflow", "category_id": _cat(GROC)["id"], "date": _day(), "amount": 5, "currency": "mmk",
            "account_id": lit}]})
        check(r.status_code == 422 and _code(r) == "account_invalid",
              "wallet_literal: a personal batch-create item naming 'family_wallet' is 422 account_invalid",
              (r.status_code, r.text[:200]))
        own = _post(c, payer, kbz["id"], amount=10).json()
        before += 1
        r = c.put(f"/api/transactions/{own['id']}", headers=payer["h"], json={"account_id": lit})
        check(r.status_code == 422 and _code(r) == "account_invalid" and _on(own["id"]) == kbz["id"],
              "wallet_literal: a personal PUT naming 'family_wallet' is 422 account_invalid, the entry stays",
              (r.status_code, r.text[:200]))
        check(db.sql("SELECT count(*) AS n FROM transactions")[0]["n"] == before
              and not db.sql("SELECT 1 FROM accounts WHERE book_id = %s AND kind = 'family_wallet'", payer["book"]),
              "wallet_literal: the personal refusals wrote nothing and made no wallet in the personal book")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ------------------------------------------------------------------------------------------------------------ capture
def _backend_async(coro_fn):
    """Run backend async code in-process, on the loop the other in-process sections use (the database engine keeps its
    connections on the loop that first used them)."""
    return _shared_loop().run_until_complete(coro_fn())


def section_capture():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        u = _person(c, tag, made)
        cash = _acct(c, u, "Cash", "cash", "mmk", 0).json()
        aya = _acct(c, u, "AYA", "bank", "mmk", 50000).json()
        kpay = _acct(c, u, "KBZPay", "mobile_wallet", "mmk", 0).json()
        wave = _acct(c, u, "WavePay", "mobile_wallet", "mmk", 0).json()
        multi, single = "/api/transactions/extract-multiple-from-text", "/api/transactions/extract-from-text"

        r = c.post(multi, headers=u["h"], json={"text": "STUB_ACCOUNTS"})
        items = r.json().get("transactions", []) if r.status_code == 200 else []
        entry_a, move, entry_b = (items + [{}, {}, {}])[:3]
        check(r.status_code == 200 and len(items) == 3, "capture: the stub's three items come back", r.text[:300])
        check(move.get("kind") == "move" and move.get("account_id") == aya["id"] and move.get("to_account_id") == cash["id"]
              and (move.get("type"), move.get("main_category"), move.get("sub_category"), move.get("category_id"))
              == ("", "", "", None),
              "capture: a move from AYA into Cash has both ids resolved and no type or category", move)
        check(entry_a.get("kind") == "entry" and entry_a.get("account_id") == kpay["id"]
              and entry_a.get("to_account_id") is None and entry_a.get("type") == "outflow",
              "capture: an entry paid with \"kpay\" is matched to the account KBZPay", entry_a)
        check(entry_b.get("kind") == "entry" and entry_b.get("account_id") is None,
              "capture: an account nobody has gives a null id (the entry still comes back)", entry_b)

        r = c.post(single, headers=u["h"], json={"text": "STUB_ACCOUNTS"})
        one = r.json() if r.status_code == 200 else {}
        check(one.get("kind") == "move" and one.get("account_id") == aya["id"] and one.get("to_account_id") == cash["id"],
              "capture: a single text extraction can be a move too", r.text[:300])

        # the prompt lists the caller's accounts (not archived ones), and a family book's lists none
        _acct(c, u, f"ZedWallet{tag}", "mobile_wallet", "mmk", 0)
        old = _acct(c, u, f"ZedArchived{tag}", "cash", "mmk", 0).json()
        c.post(f"/api/accounts/{old['id']}/archive", headers=u["h"])
        listed = lambda h: c.post(single, headers=h, json={"text": "STUB_LISTED"}).json().get("description")  # noqa: E731
        check(listed(u["h"]) == "ZedWallet", "capture: a personal book's prompt lists the accounts, an archived one left out",
              listed(u["h"]))

        fbook, wallets = _family_of(c, u, tag, families)
        fh = {**u["h"], "X-Book": "family"}
        check(bool(fbook), "capture: setup, a family", fbook)
        check(listed(fh) == "none", "capture: a family book's prompt lists no personal account", listed(fh))
        r = c.post(multi, headers=fh, json={"text": "STUB_ACCOUNTS"})
        fitems = r.json().get("transactions", []) if r.status_code == 200 else []
        check(len(fitems) == 3 and all(x["kind"] == "entry" and x["account_id"] is None and x["to_account_id"] is None
                                       for x in fitems)
              and not any(i in r.text for i in (aya["id"], cash["id"], kpay["id"])),
              "capture: in a family book every item is an entry with no account, even when the model answered move",
              r.text[:400])
        r = c.post(single, headers=fh, json={"text": "STUB_ACCOUNTS"})
        check(r.status_code == 200 and r.json()["kind"] == "entry" and r.json()["account_id"] is None
              and r.json()["to_account_id"] is None and r.json()["amount"] == 20000,
              "capture: a family book's single extraction of a move is an entry", r.text[:300])

        r = c.post(single, headers=u["h"], json={"text": "STUB_ACCOUNTS_WAVE"})
        check(r.status_code == 200 and r.json()["account_id"] == wave["id"],
              "capture: an account said as \"wave\" is matched to WavePay", r.text[:300])

        # a receipt is always an entry, even in a personal book when the model answered "move"
        async def receipt():
            import transaction_routes as tr
            from datetime import date
            item = {"kind": "move", "type": "", "main_category": "", "sub_category": "", "date": "2026-12-01",
                    "description": "shop", "amount": 900, "currency": "mmk", "confidence": 0.9, "account": "kbzpay",
                    "to_account": "Cash"}
            accts = [{"_id": kpay["id"], "name": "KBZPay", "currency": "mmk"},
                     {"_id": cash["id"], "name": "Cash", "currency": "mmk"}]
            return (await tr._build_extraction(item, "mmk", True, today=date(2026, 12, 1), accounts=accts,
                                               allow_move=False),
                    await tr._build_extraction(item, "mmk", True, today=date(2026, 12, 1), accounts=accts))
        as_entry, as_move = _backend_async(receipt)
        check(as_entry.kind == "entry" and as_entry.type == "outflow" and as_entry.category_id is not None
              and as_entry.account_id == kpay["id"] and as_entry.to_account_id is None
              and as_move.kind == "move" and as_move.type == "",
              "capture: a receipt answered as a move is an entry (a type, a category, the account it was paid with)",
              (as_entry, as_move))

        # the matching rules
        from accounts.matching import match_account
        accts = [{"_id": "1", "name": "KBZ Pay"}, {"_id": "2", "name": "AYA Bank"}, {"_id": "3", "name": "Cash"},
                 {"_id": "4", "name": "Wave Pay"}]
        same = lambda spoken: match_account(spoken, accts)  # noqa: E731
        check(same("kbzpay") == "1" and same("K.B.Z  PAY") == "1" and same("CASH") == "3",
              "match_account: an exact match ignores case, spaces and punctuation")
        check(same("aya") == "2" and same("my aya bank account") == "2",
              "match_account: else the single account whose name contains, or is contained in, the spoken one")
        check(same("pay") is None and same("") is None and same("nothing") is None and same("x") is None,
              "match_account: two accounts that fit, an empty or an unknown name is None")
        wallets = [{"_id": "1", "name": "KBZPay"}, {"_id": "2", "name": "WavePay"}, {"_id": "3", "name": "AYA Pay"},
                   {"_id": "4", "name": "CB Pay"}]
        said = lambda spoken: match_account(spoken, wallets)  # noqa: E731
        check(said("kpay") == "1" and said("K Pay") == "1" and said("wave") == "2" and said("Wave Money") == "2"
              and said("aya") == "3" and said("cb") == "4" and said("nothing") is None,
              "match_account: wallet aliases (kpay, wave, wavemoney, aya, cb) find their wallet; an unknown name is None")
        check(match_account("kpay", [{"_id": "1", "name": "KBZPay"}, {"_id": "2", "name": "K B Z Pay"}]) is None
              and match_account("kbzpay", [{"_id": "1", "name": "KPay"}, {"_id": "2", "name": "kbz pay"}]) == "2",
              "match_account: two accounts with one alias form are ambiguous, an exact match still wins")
        check(match_account("a", [{"_id": "1", "name": "A"}]) == "1"
              and match_account("b", [{"_id": "1", "name": "AB"}]) is None,
              "match_account: a one-letter name only matches exactly")
        check(match_account("ကျပ်သုံး", [{"_id": "9", "name": "ကျပ် သုံး"}]) == "9",
              "match_account: Myanmar names keep their vowel signs")
        check(match_account("cash", [{"_id": "1", "name": "Cash"}, {"_id": "2", "name": "cash"}]) is None,
              "match_account: two exact matches are ambiguous")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# --------------------------------------------------------------------------------------------------------------- batch
def section_batch():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    batch = "/api/transactions/batch-create"
    try:
        u, other = _person(c, tag, made), _person(c, tag, made, name="Other")
        cash = _acct(c, u, "Cash", "cash", "mmk", 1000).json()
        aya = _acct(c, u, "AYA", "bank", "mmk", 50000).json()
        usd = _acct(c, u, "Dollars", "cash", "usd", 0).json()
        theirs = _acct(c, other, "Theirs", "cash", "mmk", 0).json()
        item = lambda acct, **kw: {"type": "outflow", "category_id": _cat(GROC)["id"], "date": _day(), "amount": 5,  # noqa
                                   "currency": "mmk", "account_id": acct, **kw}
        mv = lambda src, dst, amount=300, **kw: {"from_account_id": src, "to_account_id": dst, "amount": amount,  # noqa
                                                 "date": _day(), **kw}
        count = lambda: db.sql("SELECT (SELECT count(*) FROM transactions WHERE book_id = %s) AS t, "
                               "(SELECT count(*) FROM money_moves WHERE created_by = %s) AS m", u["book"], u["id"])[0]

        before = count()
        r = c.post(batch, headers=u["h"], json={"transactions": [item(cash["id"]), item(aya["id"], amount=7)],
                                                "moves": [mv(aya["id"], cash["id"], 2000, description="atm")]})
        body = r.json() if r.status_code == 200 else {}
        after = count()
        check(r.status_code == 200 and len(body.get("transactions", [])) == 2 and len(body.get("moves", [])) == 1
              and after["t"] == before["t"] + 4 and after["m"] == before["m"] + 1,
              "batch: two entries and a move are saved together, and answered as {transactions, moves}",
              (r.status_code, r.text[:300]))
        legs = _legs_of(body["moves"][0]["move_id"]) if body.get("moves") else {}
        check(body.get("moves") and body["moves"][0]["kind"] == "own_accounts"
              and legs.get("outflow", {}).get("account_id") == aya["id"]
              and legs.get("inflow", {}).get("account_id") == cash["id"] and legs["inflow"]["amount"] == 2000
              and legs["inflow"]["description"] == "atm",
              "batch: the move's legs are on the two accounts", (body.get("moves"), legs))
        check(_bal(c, u, cash["id"]) == 1000 - 5 + 2000 and _bal(c, u, aya["id"]) == 50000 - 7 - 2000,
              "batch: the balances moved by the entries and the move", (_bal(c, u, cash["id"]), _bal(c, u, aya["id"])))
        check(_listed(c, u)["last_used"].get("mmk") in (cash["id"], aya["id"]),
              "batch: last_used follows the batch")
        r = c.post(batch, headers=u["h"], json={"moves": [mv(cash["id"], aya["id"], 100)]})
        check(r.status_code == 200 and r.json()["transactions"] == [] and len(r.json()["moves"]) == 1,
              "batch: moves alone are fine (transactions may be left out)", (r.status_code, r.text[:200]))
        r = c.post(batch, headers=u["h"], json={"transactions": []})
        check(r.status_code == 200 and r.json() == {"transactions": [], "moves": []},
              "batch: nothing to save is an empty answer", (r.status_code, r.text[:200]))

        # a move that is refused writes nothing: not its entries either
        before, bal = count(), (_bal(c, u, cash["id"]), _bal(c, u, aya["id"]))
        wallet = "family_wallet"
        for label, moves_, status_, code in (
                ("another person's account", [mv(aya["id"], theirs["id"])], 404, "account_not_found"),
                ("a currency mismatch", [mv(aya["id"], usd["id"])], 422, "move_currency_mismatch"),
                ("the same account", [mv(aya["id"], aya["id"])], 422, "move_invalid"),
                ("a family wallet side", [mv(aya["id"], wallet)], 422, "move_invalid"),
                ("a family wallet source", [mv(wallet, aya["id"])], 422, "move_invalid"),
                ("an unknown account", [mv(aya["id"], str(uuid.uuid4()))], 404, "account_not_found"),
                ("a second move that is bad", [mv(aya["id"], cash["id"]), mv(cash["id"], usd["id"])], 422,
                 "move_currency_mismatch")):
            r = c.post(batch, headers=u["h"], json={"transactions": [item(cash["id"])], "moves": moves_})
            check(r.status_code == status_ and _code(r) == code and count() == before
                  and (_bal(c, u, cash["id"]), _bal(c, u, aya["id"])) == bal,
                  f"batch: {label} is {status_} {code} and nothing is written", (r.status_code, r.text[:200]))
        c.post(f"/api/accounts/{cash['id']}/archive", headers=u["h"])
        r = c.post(batch, headers=u["h"], json={"transactions": [], "moves": [mv(aya["id"], cash["id"])]})
        check(r.status_code == 422 and _code(r) == "account_archived" and count() == before,
              "batch: a move into an archived account is 422 account_archived", (r.status_code, r.text[:200]))
        r = c.post(batch, headers=u["h"], json={"transactions": [], "moves": [mv(cash["id"], aya["id"])]})
        check(r.status_code == 200, "batch: a move out of an archived account is fine", (r.status_code, r.text[:200]))
        c.post(f"/api/accounts/{cash['id']}/restore", headers=u["h"])

        # an entry that is refused leaves the move out too
        before = count()
        r = c.post(batch, headers=u["h"], json={"transactions": [item(theirs["id"])],
                                                "moves": [mv(aya["id"], cash["id"])]})
        check(r.status_code == 422 and _code(r) == "account_invalid" and count() == before,
              "batch: a bad entry keeps the move from being written", (r.status_code, r.text[:200]))

        # the old body (a bare list) and unknown fields are refused
        r = c.post(batch, headers=u["h"], json=[item(cash["id"])])
        check(r.status_code == 422 and count() == before, "batch: the old bare-list body is 422", r.status_code)
        r = c.post(batch, headers=u["h"], json={"transactions": [], "moves": [], "extra": 1})
        check(r.status_code == 422, "batch: an unknown field is 422", r.status_code)
        r = c.post(batch, headers=u["h"], json={"moves": [{**mv(aya["id"], cash["id"]), "extra": 1}]})
        check(r.status_code == 422, "batch: an unknown field in a move is 422", r.status_code)

        # a family book takes no move; its entries still save, as {transactions, moves}
        fbook, wallets = _family_of(c, u, tag, families)
        fh = {**u["h"], "X-Book": "family"}
        before = count()
        fam_before = db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", fbook)[0]["n"]
        r = c.post(batch, headers=fh, json={"transactions": [{k: v for k, v in item(None).items() if k != "account_id"}],
                                            "moves": [mv(aya["id"], cash["id"])]})
        check(r.status_code == 422 and _code(r) == "move_invalid" and count() == before
              and db.sql("SELECT count(*) AS n FROM transactions WHERE book_id = %s", fbook)[0]["n"] == fam_before,
              "batch: a move in a family book is 422 move_invalid and nothing is written", (r.status_code, r.text[:200]))
        if wallets.get("mmk"):  # a real family wallet id as one side of a move in the personal book
            before = count()
            for src, dst in ((aya["id"], wallets["mmk"]), (wallets["mmk"], aya["id"])):
                r = c.post(batch, headers=u["h"], json={"transactions": [item(cash["id"])], "moves": [mv(src, dst)]})
                check(r.status_code == 422 and _code(r) == "move_invalid" and count() == before,
                      "batch: a real family wallet id as a side of a move is 422 move_invalid and nothing is written",
                      (r.status_code, r.text[:200]))
        else:
            check(False, "batch: setup, a family wallet", wallets)
        r = c.post(batch, headers=fh, json={"transactions": [{k: v for k, v in item(None).items() if k != "account_id"}]})
        check(r.status_code == 200 and len(r.json()["transactions"]) == 1 and r.json()["moves"] == [],
              "batch: a family book's entries save as before", (r.status_code, r.text[:200]))
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


# ---------------------------------------------------------------------------------------------------------------- chat
def section_chat():
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, families = [], []
    try:
        u = _person(c, tag, made)
        cash = _acct(c, u, f"Pocket{tag}", "cash", "mmk", 10000).json()
        kbz = _acct(c, u, f"KBZSecret{tag}", "mobile_wallet", "mmk", 5000).json()
        dollars = _acct(c, u, f"DollarJar{tag}", "cash", "usd", 20).json()
        old = _acct(c, u, f"OldBox{tag}", "cash", "mmk", 300).json()
        c.post(f"/api/accounts/{old['id']}/archive", headers=u["h"])
        _post(c, u, kbz["id"], amount=1000)
        r = _move(c, u, cash["id"], kbz["id"], 500)
        check(r.status_code == 200, "chat: setup, a spend and a move", r.text[:200])

        fbook, wallets = _family_of(c, u, tag, families)
        fh = {**u["h"], "X-Book": "family"}
        r = _fpost(fh, c, kbz["id"], amount=100)  # a family bill paid from the personal KBZSecret account
        check(fbook and r.status_code == 200, "chat: setup, a family bill paid from a personal account",
              (fbook, r.status_code, r.text[:200]))
        r = _move(c, u, kbz["id"], "family_wallet", 50)  # a real move into the family wallet
        check(r.status_code == 200, "chat: setup, a move into the family wallet", r.text[:200])

        async def build():
            import ai_chatbot
            from ai_chatbot import FinancialDataProcessor, financial_chatbot
            from tz_utils import default_zone
            out = {}
            for name, book in (("personal", u["book"]), ("family", fbook)):
                proc = FinancialDataProcessor(book, default_zone())
                summary = await proc.get_financial_summary()
                docs = "\n".join(d.page_content for d in await proc.create_financial_documents())
                prompt = financial_chatbot._build_user_prompt(
                    {"name": "Chat", "language": "en", "default_currency": "mmk"}, summary, None, None,
                    await proc.get_family_context(), "", "How much is in my accounts?", "today")
                out[name] = (summary, docs, prompt)
            out["system"] = (financial_chatbot._build_system_prompt("today"),
                             financial_chatbot._build_system_prompt("today", family=True))
            return out
        try:
            got = _backend_async(build)
        except Exception as e:  # noqa: BLE001
            check(False, "chat: the context builds", repr(e))
            return
        summary, docs, prompt = got["personal"]
        lines = summary.get("accounts", [])
        check(f"Pocket{tag} (MMK): Ks9,500" in lines and f"KBZSecret{tag} (MMK): Ks4,350" in lines
              and f"DollarJar{tag} (USD): $20.00" in lines and f"OldBox{tag} (MMK) (archived): Ks300" in lines,
              "chat: the personal summary has one line per account with its balance (archived ones marked)", lines)
        check(all(line in docs and line in prompt for line in lines),
              "chat: the summary text and the prompt both carry every account line")
        check("Current Balance: Ks14,150" in docs and "Total Balance: Ks14,150" in prompt,
              "chat: the MMK balance is the sum of the accounts (the opening balances count, the move doesn't)",
              docs[:700])
        check("Total Expenses (all time): Ks1,000" in docs and "Total Income (all time): Ks0" in docs,
              "chat: the move is neither income nor spending", docs[:700])
        check("USD SUMMARY" in docs and "Current Balance: $20.00" in docs,
              "chat: a currency that has an account but no entries still has its balance")

        fsummary, fdocs, fprompt = got["family"]
        secrets = (f"KBZSecret{tag}", f"Pocket{tag}", f"DollarJar{tag}", f"OldBox{tag}", kbz["id"], cash["id"],
                   dollars["id"], old["id"], "9,500", "4,350", "14,150")
        check(fsummary["accounts"] == ["Family wallet (MMK): Ks1,050"],
              "chat: the family summary lists only the family wallet's balance", fsummary["accounts"])
        check(not any(x in fdocs or x in fprompt for x in secrets) and "Family wallet (MMK): Ks1,050" in fdocs
              and "Family wallet (MMK): Ks1,050" in fprompt,
              "chat: the family context holds no personal account name, id or balance", fdocs[:600])
        fdoc = fdocs[fdocs.find("MMK SUMMARY"):][:900]
        check("Ks50 in" in fdoc and "Ks150 in" not in fdoc,
              "chat: the family summary counts only the real move as moved in (Ks50), not the payment's leg (Ks150)", fdoc)
        moved = [x for x in fprompt.splitlines() if "moved" in x and "into the family wallet" in x]
        check(len(moved) == 1 and "Ks50" in moved[0] and "Ks100" not in moved[0]
              and "total Ks100 (MMK)" in fprompt,
              "chat: the family context lists the real move into the wallet, not the payment's leg, and the bill as spending",
              fprompt[-700:])
        system, family_system = got["system"]
        check("never income or spending" in system,
              "chat: the system prompt says moves are never income or spending", system[-900:])
        check("not income or spending" in family_system, "chat: the family system prompt says it too")
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


SECTIONS = {"migration": section_migration, "default_account": section_default_account, "crud": section_crud,
            "balance": section_balance, "correction": section_correction, "history": section_history,
            "default_pick": section_default_pick, "entries": section_entries, "moves": section_moves,
            "family_payment": section_family_payment, "wallet_literal": section_wallet_literal,
            "capture": section_capture, "batch": section_batch,
            "chat": section_chat}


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
