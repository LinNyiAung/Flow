"""Repeats move off their first entry into their own table (docs/superpowers/specs/2026-12-13-repeats-design.md). One
function per section, called from main() (or only the sections named on the command line).

Sections:
  migration -- Task 1: the repeats tables and the data copy. Downgrades the SHARED e2e database (the one the stub server
    runs on) to the revision before the repeats migration, seeds the old shape with SQL (a monthly parent with copies, one
    made today, a disabled parent, one whose end date passed, a family bill paid from a member's account and tagged for
    two members, a copy with its own schedule, an orphan copy), upgrades and checks the repeats, who they are for, who
    pays and which entries link to which repeat; then the downgrade puts the schedules back on the entries, and the
    sql.repeats data module and the notices' repeat_id link are exercised on what is left. It leaves the database at
    head: run nothing else against the stub at the same time.

The ids it seeds are run-unique and kept in SEED, for the sections later tasks add to this file (the migrated repeat P is
an active repeat with a copy made today, in a personal book).
"""
import asyncio
import os
import sys
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

db = __import__("pgcompat").get_db()
failures = 0

REV_BEFORE = "b5d8f1a3c7e2"  # the revision the repeats migration revises
GROC, SALARY = "outflow:food_daily_living/groceries", "inflow:employment_income/salary"
SEED = {}  # ids of the migration section's fixtures (P, its book, ...), for later sections


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _cat(key):
    rows = db.sql("SELECT * FROM categories WHERE key = %s", key)
    return rows[0] if rows else None


def _tables():
    return {r["table_name"] for r in db.sql(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def _columns(table):
    return {r["column_name"] for r in db.sql(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s", table)}


def _insert(table, **cols):
    names = list(cols)
    db.sql(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))})",
           *[cols[n] for n in names])


def _entry(book, account, key, when, amount=10, parent=None, pointer=None, move=None, paid_by=None, member=None,
           type_="outflow", tx_id=None, **recurrence):
    """An entry in the old shape (a schedule and a parent link on the entry itself); its id. recurrence: the schedule
    columns without their `recurrence_` prefix (frequency, enabled, day_of_month, ..., end_date)."""
    tx_id = tx_id or str(uuid.uuid4())
    cols = {"id": tx_id, "book_id": book, "type": type_, "category_id": _cat(key)["id"], "amount": Decimal(amount),
            "currency": "usd", "date": when, "account_id": account, "parent_transaction_id": parent, "move_id": move,
            "paid_by_move_id": paid_by, "added_by_member_id": member, "description": f"seed {tx_id[-6:]}"}
    cols.update({f"recurrence_{k}": v for k, v in recurrence.items()})
    if pointer is not None:
        cols["recurrence_last_created_date"] = pointer
    _insert("transactions", **cols)
    return tx_id


def _noon(day, hour=10, minute=30):
    return datetime.combine(day, time(hour, minute))


def _cleanup(users, families, moves):
    if families:
        db.sql("DELETE FROM families WHERE id = ANY(%s)", families)
    if users:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", users)
    if moves:
        db.sql("DELETE FROM money_moves WHERE id = ANY(%s)", moves)


def _repeat_row(repeat_id):
    rows = db.sql("SELECT * FROM repeats WHERE id = %s", repeat_id)
    return rows[0] if rows else None


def _repeat_of(entry_id):
    rows = db.sql("SELECT repeat_id FROM transactions WHERE id = %s", entry_id)
    return rows[0]["repeat_id"] if rows else "missing"


def _old(entry_id):
    """The old schedule and parent columns of an entry."""
    return db.sql("SELECT recurrence_enabled, recurrence_frequency, recurrence_day_of_week, recurrence_day_of_month, "
                  "recurrence_end_date, recurrence_last_created_date, parent_transaction_id FROM transactions "
                  "WHERE id = %s", entry_id)[0]


# ------------------------------------------------------------------------------------------------------- migration
def section_migration():
    import test_plans as t  # noqa: E402  (alembic helper)
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from plans_subscription_checks import head_revision  # noqa: E402

    head = head_revision()
    tag = uuid.uuid4().hex[:8]
    users, families, moves = [], [], []
    with t.connect() as conn:
        check(t.current_revision(conn) == head, "migration: the e2e database starts at head", t.current_revision(conn))
    chain = [r.revision for r in ScriptDirectory.from_config(
        Config(os.path.join(stubenv.BACKEND, "alembic.ini"))).walk_revisions()]  # newest first
    check(REV_BEFORE in chain and chain.index(REV_BEFORE) >= 1,
          f"migration: the chain has a migration after {REV_BEFORE} (the repeats one)", chain[:3])
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok, f"migration: downgrade to {REV_BEFORE} runs", out)
        if not ok:
            return
        check("repeats" not in _tables() and "repeat_beneficiaries" not in _tables()
              and "repeat_id" not in _columns("transactions") and "repeat_id" not in _columns("notifications"),
              "migration: after the downgrade there are no repeats tables and no repeat_id columns")
        today = db.sql("SELECT CURRENT_DATE AS d")[0]["d"]

        # ---- the old shape: people, a family, accounts, and the entries
        owner, payer = f"rp-{tag}-owner", f"rp-{tag}-payer"
        books = {owner: str(uuid.uuid4()), payer: str(uuid.uuid4())}
        for uid in (owner, payer):
            _insert("users", id=uid, name="Rp", email=f"{uid}@example.com", password="x", default_currency="usd")
            _insert("books", id=books[uid], kind="personal", person_id=uid)
            users.append(uid)
        book, payer_book = books[owner], books[payer]
        fam, fbook = f"rp-{tag}-fam", str(uuid.uuid4())
        families.append(fam)
        _insert("families", id=fam, name="Rp family")
        _insert("books", id=fbook, kind="family", family_id=fam)
        fm1, fm2 = f"rp-{tag}-m1", f"rp-{tag}-m2"
        _insert("family_members", id=fm1, family_id=fam, user_id=payer, display_name="Payer", kind="account", role="owner")
        _insert("family_members", id=fm2, family_id=fam, display_name="Kid", kind="placeholder")
        acc, pay_acc, wallet = f"rp-{tag}-acc", f"rp-{tag}-pay", f"rp-{tag}-wallet"
        _insert("accounts", id=acc, book_id=book, kind="cash", name="Cash", currency="usd")
        _insert("accounts", id=pay_acc, book_id=payer_book, kind="mobile_wallet", name="KBZPay", currency="usd")
        _insert("accounts", id=wallet, book_id=fbook, kind="family_wallet", name="Family wallet", currency="usd")

        P, D, E, F, C2, G = (f"rp-{tag}-{n}" for n in ("P", "D", "E", "F", "C2", "G"))
        H = f"rp-{tag}-H"
        p_date = _noon(today - timedelta(days=60))
        # P: monthly parent P with last month's copy, an old uuid copy and a copy dated today (made before the deploy)
        _entry(book, acc, GROC, p_date, tx_id=P, enabled=True, frequency="monthly", day_of_month=15, pointer=today)
        copy_old = _entry(book, acc, GROC, _noon(today - timedelta(days=30)), parent=P,
                          tx_id=f"{P}:{today - timedelta(days=30):%Y%m%d}")
        copy_uuid = _entry(book, acc, GROC, _noon(today - timedelta(days=45)), parent=P)
        copy_today = _entry(book, acc, GROC, _noon(today), parent=P, tx_id=f"{P}:{today:%Y%m%d}")
        # D: a disabled parent; E: a parent whose end date has passed (still enabled: the end date wins)
        _entry(book, acc, GROC, _noon(today - timedelta(days=50)), tx_id=D, enabled=False, frequency="weekly",
               day_of_week=2, pointer=today - timedelta(days=10))
        end = today - timedelta(days=20)
        _entry(book, acc, GROC, _noon(today - timedelta(days=80)), tx_id=E, enabled=True, frequency="monthly",
               day_of_month=5, end_date=end, pointer=end)
        # F: a family bill paid from the payer's own account (a family_payment move), tagged for two members
        move = f"rp-{tag}-move"
        moves.append(move)
        _insert("money_moves", id=move, kind="family_payment", created_by=payer)
        _entry(payer_book, pay_acc, GROC, _noon(today - timedelta(days=35)), move=move, tx_id=f"{F}:out")
        _entry(fbook, wallet, SALARY, _noon(today - timedelta(days=35)), move=move, type_="inflow", tx_id=f"{F}:in")
        _entry(fbook, wallet, GROC, _noon(today - timedelta(days=35)), amount=25, tx_id=F, paid_by=move, member=fm1,
               enabled=True, frequency="monthly", day_of_month=10, pointer=today - timedelta(days=5))
        for m in (fm1, fm2):
            _insert("transaction_beneficiaries", transaction_id=F, member_id=m)
        # C2: a copy of P with its own weekly schedule; an orphan copy (its parent was deleted)
        c2_date = today - timedelta(days=20)
        _entry(book, acc, GROC, _noon(c2_date), parent=P, tx_id=C2, enabled=True, frequency="weekly", day_of_week=4,
               pointer=today - timedelta(days=2))
        orphan = _entry(book, acc, GROC, _noon(today - timedelta(days=10)))
        # G: first entry deleted later (its oldest copy takes the schedule back); H: no copy at all
        _entry(book, acc, GROC, _noon(today - timedelta(days=100)), tx_id=G, enabled=True, frequency="monthly",
               day_of_month=1, pointer=today - timedelta(days=5))
        g1 = _entry(book, acc, GROC, _noon(today - timedelta(days=70)), parent=G)
        g2 = _entry(book, acc, GROC, _noon(today - timedelta(days=40)), parent=G)
        _entry(book, acc, GROC, _noon(today - timedelta(days=90)), tx_id=H, enabled=True, frequency="daily",
               pointer=today - timedelta(days=5))
        # a notice about E's end, written before the deploy: it links the entry
        notice_old = str(uuid.uuid4())
        _insert("notifications", id=notice_old, user_id=owner, type="recurring_transaction_ended", transaction_id=E,
                book_id=book)
        seeded_p = _old(P)

        # ---- up
        ok, out = t.alembic("upgrade", "head")
        check(ok, "migration: upgrade head runs on the seeded old shape", out)
        if not ok:
            return
        check(REV_BEFORE not in {r["version_num"] for r in db.sql("SELECT version_num FROM alembic_version")},
              "migration: the database is past the old revision")
        ids = {r["id"] for r in db.sql("SELECT id FROM repeats WHERE id = ANY(%s)", [P, D, E, F, C2, G, H])}
        check(ids == {P, D, E, F, C2, G, H}, "migration: repeats has an id for each of P, D, E, F, C2, G and H",
              ids ^ {P, D, E, F, C2, G, H})
        check(not db.sql("SELECT id FROM repeats WHERE id = ANY(%s)", [copy_old, copy_uuid, copy_today, orphan, g1, g2]),
              "migration: no copy and no orphan became a repeat")
        rp = _repeat_row(P)
        check(rp and rp["status"] == "active" and rp["stopped_on"] is None and rp["last_created_date"] == today
              and rp["last_created_date"] == seeded_p["recurrence_last_created_date"] and rp["starts_at"] == p_date
              and (rp["frequency"], rp["day_of_month"], rp["end_date"]) == ("monthly", 15, None)
              and (rp["book_id"], rp["account_id"], rp["amount"], rp["currency"], rp["type"]) == (book, acc, Decimal(10), "usd", "outflow")
              and rp["payer_user_id"] is None and rp["pay_from_account_id"] is None and rp["added_by_member_id"] is None,
              "migration: P is active, starts at P's date, its pointer is P's stored pointer, with P's template", rp)
        rd = _repeat_row(D)
        check(rd and rd["status"] == "stopped" and rd["stopped_on"] is None and rd["frequency"] == "weekly"
              and rd["day_of_week"] == 2 and rd["last_created_date"] == today - timedelta(days=10),
              "migration: D (disabled) is stopped, with no stopped_on", rd)
        re_ = _repeat_row(E)
        check(re_ and re_["status"] == "ended" and re_["stopped_on"] == end and re_["end_date"] == end,
              "migration: E (end date passed) is ended, stopped_on = its end date", re_)
        rf = _repeat_row(F)
        check(rf and rf["status"] == "active" and rf["payer_user_id"] == payer and rf["pay_from_account_id"] == pay_acc
              and rf["account_id"] == wallet and rf["added_by_member_id"] == fm1 and rf["book_id"] == fbook
              and rf["amount"] == Decimal(25),
              "migration: F's payer is the move's created_by and its pay-from account the out-leg's account", rf)
        tagged = {r["member_id"] for r in db.sql("SELECT member_id FROM repeat_beneficiaries WHERE repeat_id = %s", F)}
        check(tagged == {fm1, fm2}, "migration: F's two members are in repeat_beneficiaries", tagged)
        check({r["repeat_id"] for r in db.sql("SELECT repeat_id FROM repeat_beneficiaries WHERE repeat_id = ANY(%s)",
                                              [P, D, E, F, C2, G, H])} == {F},
              "migration: only F has repeat_beneficiaries rows (the others are for the whole book)")
        check(all(_repeat_of(x) == P for x in (P, copy_old, copy_uuid, copy_today)),
              "migration: P, its copy made last month, the old uuid copy and the copy made today link to P",
              [_repeat_of(x) for x in (P, copy_old, copy_uuid, copy_today)])
        check(_repeat_of(C2) == C2, "migration: C2 (a copy with its own schedule) links to its own repeat", _repeat_of(C2))
        check(_repeat_of(orphan) is None, "migration: the orphan copy has no repeat")
        check(_repeat_of(F) == F and _repeat_of(D) == D and _repeat_of(E) == E
              and _repeat_of(g1) == G and _repeat_of(g2) == G and _repeat_of(G) == G,
              "migration: D, E, F, G and G's copies link to their repeats")
        check(db.sql("SELECT transaction_id, repeat_id FROM notifications WHERE id = %s", notice_old)[0]
              == {"transaction_id": E, "repeat_id": None},
              "migration: an old notice keeps linking the entry")

        # ---- notifications: one subject
        def notice(**links):
            _insert("notifications", id=str(uuid.uuid4()), user_id=owner, type="recurring_transaction_ended", **links)
        try:
            notice(repeat_id=P, book_id=book)
            only_repeat = True
        except Exception as e:  # noqa: BLE001
            only_repeat = repr(e)
        try:
            notice(repeat_id=P, transaction_id=P)
            both = False
        except Exception:  # noqa: BLE001
            both = True
        check(only_repeat is True, "migration: a notice with only repeat_id passes one_subject", only_repeat)
        check(both, "migration: a notice with repeat_id and transaction_id fails one_subject")
        db.sql("DELETE FROM notifications WHERE repeat_id = %s", P)

        # ---- the data module, at head
        problems = asyncio.run(_data_module(P, book, fbook, fm1, today, p_date))
        for name, ok_, detail in problems:
            check(ok_, name, detail)

        # ---- downgrade puts the schedules back. The old columns are cleared first, as a later migration will leave
        # them, so what comes back is what the downgrade wrote.
        db.sql("DELETE FROM transactions WHERE id IN (%s, %s)", G, H)  # G's first entry and H's only entry are gone
        n_repeat_notice = str(uuid.uuid4())
        _insert("notifications", id=n_repeat_notice, user_id=owner, type="recurring_transaction_disabled", repeat_id=E,
                book_id=book)
        n_gone = str(uuid.uuid4())
        _insert("notifications", id=n_gone, user_id=owner, type="recurring_transaction_disabled", repeat_id=G,
                book_id=book)
        db.sql("UPDATE transactions SET recurrence_enabled = false, recurrence_frequency = NULL, recurrence_day_of_week = NULL, "
               "recurrence_day_of_month = NULL, recurrence_month = NULL, recurrence_day_of_year = NULL, "
               "recurrence_end_date = NULL, recurrence_last_created_date = NULL, parent_transaction_id = NULL "
               "WHERE book_id = ANY(%s)", [book, fbook])
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok, f"migration: downgrade to {REV_BEFORE} runs again with the repeats in place", out)
        if not ok:
            return
        back = _old(P)
        check(back == seeded_p, "migration: P's schedule, end date and pointer are back as seeded", (back, seeded_p))
        check(all(_old(x)["parent_transaction_id"] == P for x in (copy_old, copy_uuid, copy_today)),
              "migration: P's copies have parent_transaction_id = P again")
        check(_old(D)["recurrence_enabled"] is False and _old(D)["recurrence_frequency"] == "weekly"
              and _old(E)["recurrence_enabled"] is False and _old(E)["recurrence_end_date"] == end
              and _old(F)["recurrence_enabled"] is True and _old(F)["recurrence_day_of_month"] == 10,
              "migration: enabled is back as status = active (D stopped, E ended: off; F active: on)")
        check(_old(C2)["recurrence_frequency"] == "weekly" and _old(C2)["recurrence_enabled"] is True,
              "migration: C2 keeps its own schedule")
        check(_old(g1)["recurrence_frequency"] == "monthly" and _old(g1)["recurrence_enabled"] is True
              and _old(g1)["recurrence_last_created_date"] == today - timedelta(days=5)
              and _old(g2)["parent_transaction_id"] == g1 and _old(g2)["recurrence_frequency"] is None,
              "migration: G's first entry was deleted: its oldest copy takes the schedule and the other copy points to it")
        notices = {r["id"]: r["transaction_id"] for r in db.sql(
            "SELECT id, transaction_id FROM notifications WHERE id = ANY(%s)", [n_repeat_notice, n_gone])}
        check(notices == {n_repeat_notice: E, n_gone: None},
              "migration: a notice's repeat_id becomes its transaction_id when that entry exists, else NULL", notices)
        check("repeats" not in _tables() and "repeat_beneficiaries" not in _tables()
              and "repeat_id" not in _columns("transactions") and "repeat_id" not in _columns("notifications"),
              "migration: the downgrade drops the tables and the repeat_id columns")
        rule = db.sql("SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname = 'ck_notifications_one_subject'")
        check(len(rule) == 1 and "transaction_id" in rule[0]["d"] and "repeat_id" not in rule[0]["d"],
              "migration: the downgrade restores one_subject without repeat_id", rule)
        ok, out = t.alembic("upgrade", "head")
        check(ok, "migration: upgrade head runs again after the round trip", out)
        if ok:
            ids = {r["id"] for r in db.sql("SELECT id FROM repeats WHERE book_id = ANY(%s)", [book, fbook])}
            check(ids == {P, D, E, F, C2, g1}, "migration: the second upgrade makes P, D, E, F, C2 and G's oldest copy "
                  "repeats (H was dropped)", ids)
        SEED.update(P=P, book=book, owner=owner, today=today, copy_today=copy_today, p_date=p_date)
    finally:
        ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "migration: the e2e database is left at head", out)
        SEED["users"], SEED["families"], SEED["moves"] = users, families, moves


async def _data_module(P, book, fbook, fm1, today, p_date):
    """sql.repeats on the migrated P: [(check name, ok, detail)]."""
    from sql import repeats as repeats_db
    from sql.db import dispose_engine, transaction
    out = []
    try:
        doc = await repeats_db.get_repeat(P, book)
        out.append(("migration: get_repeat(P) has the doc shape: monthly config, no one tagged, names, naive start",
                    bool(doc) and doc["_id"] == P and doc["config"]["frequency"] == "monthly"
                    and doc["config"]["day_of_month"] == 15 and doc["for_whom"] == [] and doc["status"] == "active"
                    and doc["amount"] == 10.0 and isinstance(doc["amount"], float) and doc["starts_at"] == p_date
                    and doc["last_created_date"] == today and doc["stopped_on"] is None
                    and doc["main_category"] and doc["sub_category"] == "Groceries" and "main_category_my" in doc
                    and "sub_category_my" in doc, doc))
        out.append(("migration: get_repeat(P, another book) is None", await repeats_db.get_repeat(P, fbook) is None, ""))
        lst = await repeats_db.list_repeats(book)
        act = await repeats_db.active_for_book(book)
        out.append(("migration: list_repeats and active_for_book (by id) in the book",
                    {d["_id"] for d in lst} >= {P} and [d["_id"] for d in act] == sorted(d["_id"] for d in act)
                    and all(d["status"] == "active" for d in act) and P in {d["_id"] for d in act}
                    and all(d["book_id"] == book for d in lst), [d["_id"] for d in lst]))
        day = datetime.combine(today, time(0, 0))
        day_end = datetime.combine(today, time(23, 59, 59, 999999))
        p_day = datetime.combine(p_date.date(), time(0, 0))
        out.append(("migration: entry_exists_on is True on the day of the copy made today",
                    await repeats_db.entry_exists_on(book, P, day, day_end) is True, ""))
        out.append(("migration: entry_exists_on is False on P's own day (the first entry is no copy)",
                    await repeats_db.entry_exists_on(book, P, p_day, p_day + timedelta(days=1) - timedelta(microseconds=1)) is False, ""))
        out.append(("migration: entry_exists_on is False in another book",
                    await repeats_db.entry_exists_on(fbook, P, day, day_end) is False, ""))

        # update_repeat: doc-shaped keys, config and for_whom, updated_at moves, the doc comes back
        before = db.sql("SELECT updated_at FROM repeats WHERE id = %s", P)[0]["updated_at"]
        upd = await repeats_db.update_repeat(P, book, {"amount": 12.5, "description": "Rent",
                                                       "config": {"frequency": "weekly", "day_of_week": 3,
                                                                  "day_of_month": None, "month": None,
                                                                  "day_of_year": None, "end_date": today + timedelta(days=90)}})
        out.append(("migration: update_repeat takes doc-shaped keys (amount, description, config) and returns the doc",
                    bool(upd) and upd["amount"] == 12.5 and upd["description"] == "Rent"
                    and upd["config"]["frequency"] == "weekly" and upd["config"]["day_of_week"] == 3
                    and upd["config"]["end_date"] == today + timedelta(days=90) and upd["config"]["day_of_month"] is None
                    and upd["updated_at"] > before, upd))
        out.append(("migration: update_repeat on another book changes nothing and returns None",
                    await repeats_db.update_repeat(P, fbook, {"amount": 99}) is None
                    and db.sql("SELECT amount FROM repeats WHERE id = %s", P)[0]["amount"] == Decimal("12.50"), ""))
        await repeats_db.update_repeat(P, book, {"amount": 10, "description": None, "config": {
            "frequency": "monthly", "day_of_week": None, "day_of_month": 15, "month": None, "day_of_year": None,
            "end_date": None}})

        # a repeat of this check's own: make, tag, change who it is for, status, pointer
        rid = f"{P}-check-{uuid.uuid4().hex[:6]}"
        family = db.sql("SELECT family_id FROM books WHERE id = %s", fbook)[0]["family_id"]
        extra = f"{family}-m3"
        _insert("family_members", id=extra, family_id=family, display_name="Extra", kind="placeholder")
        fm = [{"id": fm1}, {"id": extra}]
        mine = {"_id": rid, "book_id": fbook, "added_by_member_id": fm[0]["id"], "type": "outflow",
                "category_id": _cat(GROC)["id"], "amount": 7.25, "currency": "usd",
                "account_id": db.sql("SELECT id FROM accounts WHERE book_id = %s", fbook)[0]["id"], "description": None,
                "payer_user_id": None, "pay_from_account_id": None,
                "config": {"frequency": "daily", "day_of_week": None, "day_of_month": None, "month": None,
                           "day_of_year": None, "end_date": None},
                "starts_at": datetime(2026, 12, 1, 9, 0), "last_created_date": date(2026, 12, 1), "status": "active",
                "stopped_on": None, "for_whom": [fm[0]["id"], fm[1]["id"]]}
        async with transaction():
            await repeats_db.insert_repeat(mine)
        got = await repeats_db.get_repeat(rid, fbook)
        out.append(("migration: insert_repeat writes the row and its for-whom rows",
                    bool(got) and got["amount"] == 7.25 and sorted(got["for_whom"]) == sorted(m["id"] for m in fm)
                    and got["created_at"] and got["updated_at"], got))
        out.append(("migration: has_member_tags counts repeat_beneficiaries",
                    await repeats_db.has_member_tags(fm[1]["id"]) is True, ""))
        got = await repeats_db.update_repeat(rid, fbook, {"for_whom": [fm[0]["id"]]})
        out.append(("migration: update_repeat replaces for_whom", got["for_whom"] == [fm[0]["id"]]
                    and await repeats_db.has_member_tags(fm[1]["id"]) is False, got))
        await repeats_db.set_pointer(rid, date(2026, 12, 5))
        out.append(("migration: set_pointer moves last_created_date",
                    (await repeats_db.get_repeat(rid, fbook))["last_created_date"] == date(2026, 12, 5), ""))
        first = await repeats_db.set_status(rid, fbook, "stopped", today)
        second = await repeats_db.set_status(rid, fbook, "stopped", today)
        got = await repeats_db.get_repeat(rid, fbook)
        out.append(("migration: set_status('stopped') is True once, then False; the repeat is stopped on that date",
                    first is True and second is False and got["status"] == "stopped" and got["stopped_on"] == today, (first, second)))
        out.append(("migration: set_status with only_if_active=False changes a stopped repeat",
                    await repeats_db.set_status(rid, fbook, "ended", today, only_if_active=False) is True
                    and (await repeats_db.get_repeat(rid, fbook))["status"] == "ended", ""))
        out.append(("migration: set_status in another book is False",
                    await repeats_db.set_status(rid, book, "active", None, only_if_active=False) is False, ""))
        db.sql("DELETE FROM repeats WHERE id = %s", rid)
    finally:
        await dispose_engine()
    return out


SECTIONS = {"migration": section_migration}


def main():
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    try:
        for name in wanted:
            try:
                SECTIONS[name]()
            except Exception as e:  # noqa: BLE001  (one broken section must not hide the others)
                import traceback
                traceback.print_exc()
                check(False, f"{name}: the section ran to the end", repr(e))
    finally:
        _cleanup(SEED.get("users"), SEED.get("families"), SEED.get("moves"))
    print(f"\n{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
