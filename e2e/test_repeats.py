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
  job_and_writes -- Task 2: entries start repeats (plain, batch and paid family bill), the daily run makes copies from
    the repeat (not the first entry), edits and deletes of entries leave the repeat alone (Review Focus 3 and 5), an
    end date ends the repeat with a notice linking it, the entries list filters by repeat_id, and on the migrated P no
    second copy of today's is made (Review Focus 1; needs the migration section first). Runs the job in-process, with
    the stub's tick held for its people and books.

  routes -- Task 3: the repeats API (list, get, change, stop, delete) in a personal book and a family book: order, next date,
    who may change or stop (Review Focus 4), the payer rule (Review Focus 2), who is said to pay, no back-fill, ended repeats brought back,
    the deleted-account and placeholder edge cases. Runs the job in-process, like job_and_writes.

  drop -- Task 4: the old recurrence columns are gone. At head `transactions` has no recurrence_ column and no
    parent_transaction_id, no backend code names recurrence_enabled, and a round trip (downgrade to the revision before
    the repeats migration, then up to head) keeps the migrated repeat P: its status, pointer and links. Run it after
    the migration section; it too moves the SHARED e2e database down and back to head.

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
from plan_fixture import set_plan_sql, in_days  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0

REV_BEFORE = "b5d8f1a3c7e2"  # the revision the repeats migration revises
REV_REPEATS = "c6e9a2f4d8b1"  # the repeats migration (the drop migration revises it)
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
        # (its legs equal the bill: 25 usd, as the payer made it)
        _entry(payer_book, pay_acc, GROC, _noon(today - timedelta(days=35)), amount=25, move=move, tx_id=f"{F}:out")
        _entry(fbook, wallet, SALARY, _noon(today - timedelta(days=35)), amount=25, move=move, type_="inflow",
               tx_id=f"{F}:in")
        _entry(fbook, wallet, GROC, _noon(today - timedelta(days=35)), amount=25, tx_id=F, paid_by=move, member=fm1,
               enabled=True, frequency="monthly", day_of_month=10, pointer=today - timedelta(days=5))
        for m in (fm1, fm2):
            _insert("transaction_beneficiaries", transaction_id=F, member_id=m)
        # F2: a paid family bill whose amount an admin changed afterwards (25 -> 30): the leg no longer equals the bill,
        # so under the old rule the payment had stopped and copies came from the wallet
        F2 = f"rp-{tag}-F2"
        move2 = f"rp-{tag}-move2"
        moves.append(move2)
        _insert("money_moves", id=move2, kind="family_payment", created_by=payer)
        _entry(payer_book, pay_acc, GROC, _noon(today - timedelta(days=33)), amount=25, move=move2, tx_id=f"{F2}:out")
        _entry(fbook, wallet, SALARY, _noon(today - timedelta(days=33)), amount=25, move=move2, type_="inflow",
               tx_id=f"{F2}:in")
        _entry(fbook, wallet, GROC, _noon(today - timedelta(days=33)), amount=30, tx_id=F2, paid_by=move2, member=fm1,
               enabled=True, frequency="monthly", day_of_month=12, pointer=today - timedelta(days=3))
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
        rf2 = _repeat_row(F2)
        check(rf2 and rf2["status"] == "active" and rf2["payer_user_id"] is None and rf2["pay_from_account_id"] is None
              and rf2["account_id"] == wallet and rf2["amount"] == Decimal(30) and _repeat_of(F2) == F2,
              "migration: F2 (an admin changed the paid bill's amount, so its leg differs) migrates with no payer and "
              "no pay-from account: it stays stopped from paying", rf2)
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

        # ---- downgrade puts the schedules back. First one step down, to the repeats migration: the drop migration's
        # downgrade brings the old columns back empty, so what comes back below is what the repeats downgrade wrote.
        db.sql("DELETE FROM transactions WHERE id IN (%s, %s)", G, H)  # G's first entry and H's only entry are gone
        n_repeat_notice = str(uuid.uuid4())
        _insert("notifications", id=n_repeat_notice, user_id=owner, type="recurring_transaction_disabled", repeat_id=E,
                book_id=book)
        n_gone = str(uuid.uuid4())
        _insert("notifications", id=n_gone, user_id=owner, type="recurring_transaction_disabled", repeat_id=G,
                book_id=book)
        ok, out = t.alembic("downgrade", REV_REPEATS)
        check(ok, f"migration: downgrade to {REV_REPEATS} (the drop migration) runs", out)
        if not ok:
            return
        check(all(not v for v in _old(P).values() if v is not False),
              "migration: the drop migration's downgrade brings the old columns back empty", _old(P))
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
            check(ids == {P, D, E, F, F2, C2, g1}, "migration: the second upgrade makes P, D, E, F, F2, C2 and G's "
                  "oldest copy repeats (H was dropped)", ids)
            r2 = _repeat_row(F2)
            check(r2 and r2["payer_user_id"] is None and r2["pay_from_account_id"] is None
                  and _repeat_row(F)["payer_user_id"] == payer,
                  "migration: after the round trip F keeps its payer and F2 still has none", (r2, _repeat_row(F)))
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


# ------------------------------------------------------------------------------------------------ job and writes
BASE = "http://127.0.0.1:8765"


def _person(c, tag, made, name="Rep"):
    """A registered, verified Plus person (a family can be made): {id, h, book}."""
    email = f"rep-{name.lower()}-{tag}@example.com"
    c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
    db.sql("UPDATE users SET is_verified = true WHERE email = %s", email)
    set_plan_sql(db.sql("SELECT id FROM users WHERE email = %s", email)[0]["id"], "plus", in_days(30))
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
    uid = db.sql("SELECT id FROM users WHERE email = %s", email)[0]["id"]
    made.append(uid)
    book = db.sql("SELECT id FROM books WHERE person_id = %s", uid)[0]["id"]
    return {"id": uid, "h": {"Authorization": f"Bearer {token}"}, "book": book}


def _hold_jobs(person, book):
    """Hold the stub's 15-minute local-jobs tick for this person and book for the days around today (as
    test_accounts._hold_jobs), so only this section's own runs make copies."""
    import local_jobs
    today = datetime.now().date()
    for job in local_jobs.LOCAL_JOBS:
        for offset in (-2, -1, 0, 1, 2):
            db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, done_at) VALUES (%s, %s, %s, now()) "
                   "ON CONFLICT DO NOTHING", job.id, person if job.subject == "person" else book,
                   today + timedelta(days=offset))


async def _job(book_id, day):
    """The book's repeats run (local_jobs' recurring_transactions handler) as if the book's today were `day`."""
    import recurring_transaction_service as rts
    from user_zones import book_zone
    stubenv.patch_loaded_modules()
    return await rts.recurring_for_book(book_id, day, await book_zone(book_id))


async def _book_today(book_id):
    from tz_utils import local_today
    from user_zones import book_zone
    return local_today(await book_zone(book_id))


def _month_back(d):
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    import calendar
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def _entries_of(repeat_id):
    return db.sql("SELECT id, date, amount, repeat_id, account_id, paid_by_move_id FROM transactions "
                  "WHERE repeat_id = %s ORDER BY date, id", repeat_id)


def _tx(entry_id):
    rows = db.sql("SELECT id, date, amount, repeat_id, account_id, paid_by_move_id FROM transactions WHERE id = %s",
                  entry_id)
    return rows[0] if rows else None


def section_job_and_writes():
    import httpx
    import recurring_transaction_service as rts
    from recurrence_models import RecurrenceConfig
    from sql import repeats as repeats_db
    from sql.db import dispose_engine
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made, families = [], []
    loop, cwd = asyncio.new_event_loop(), os.getcwd()
    run = loop.run_until_complete
    try:
        os.chdir(stubenv.BACKEND)
        u = _person(c, tag, made)
        book = u["book"]
        _hold_jobs(u["id"], book)
        today = run(_book_today(book))
        groc = _cat(GROC)["id"]

        def post(when, amount, config, headers=None, **extra):
            return c.post("/api/transactions", headers=headers or u["h"], json={
                "type": "outflow", "category_id": groc, "date": when.isoformat(), "amount": amount, "currency": "usd",
                "recurrence": {"enabled": True, "config": config}, **extra})

        def repeat(rid, in_book=book):
            return run(repeats_db.get_repeat(rid, in_book))

        # ---- a monthly entry dated today starts a repeat with the entry's own id
        start = _noon(today)
        r = post(start, 30, {"frequency": "monthly", "day_of_month": today.day})
        e1 = r.json() if r.status_code == 200 else {}
        r1 = e1.get("id")
        check(r.status_code == 200 and r1 and e1.get("repeat_id") == r1,
              "job_and_writes: POST with recurrence answers the entry with repeat_id == its id", (r.status_code, r.text[:300]))
        check("recurrence" not in e1 and "parent_transaction_id" not in e1,
              "job_and_writes: the POST answer has no recurrence and no parent_transaction_id keys", sorted(e1))
        rep = repeat(r1) if r1 else None
        check(bool(rep) and rep["status"] == "active" and rep["amount"] == 30 and rep["starts_at"] == start
              and rep["last_created_date"] == today and rep["config"]["frequency"] == "monthly"
              and rep["config"]["day_of_month"] == today.day and rep["category_id"] == groc
              and rep["account_id"] == e1.get("account_id") and rep["description"] is None
              and rep["payer_user_id"] is None and rep["pay_from_account_id"] is None and rep["stopped_on"] is None,
              "job_and_writes: the repeat is active with the entry's amount, category and account, starts at the "
              "entry's date and time, pointer = the entry's date", rep)
        check([x["id"] for x in _entries_of(r1)] == [r1], "job_and_writes: the first entry links to its repeat")

        # ---- the pointer one month back: the run makes today's copy (the first entry, also today, is no copy)
        db.sql("UPDATE repeats SET last_created_date = %s WHERE id = %s", _month_back(today), r1)
        run(_job(book, today))
        copies = [x for x in _entries_of(r1) if x["id"] != r1]
        check(len(copies) == 1 and copies[0]["id"] == f"{r1}:{today:%Y%m%d}" and copies[0]["repeat_id"] == r1
              and copies[0]["date"] == start and copies[0]["amount"] == Decimal(30)
              and copies[0]["account_id"] == e1.get("account_id"),
              "job_and_writes: the run makes exactly one copy, id '<repeat>:<YYYYMMDD>', repeat_id = the repeat, at "
              "the repeat's time of day and amount, on its account", copies)
        check(repeat(r1)["last_created_date"] == today, "job_and_writes: the run moves the pointer to today")
        run(_job(book, today))
        check(len(_entries_of(r1)) == 2, "job_and_writes: a second run the same day makes nothing", _entries_of(r1))

        # ---- Review Focus 5: the first entry's date moved by PUT onto the next occurrence day
        nxt = rts.calculate_next_occurrence(start, RecurrenceConfig(frequency="monthly", day_of_month=today.day))
        r = c.put(f"/api/transactions/{r1}", headers=u["h"], json={"date": nxt.isoformat()})
        rep = repeat(r1)
        check(r.status_code == 200 and rep["last_created_date"] == today and rep["starts_at"] == start,
              "job_and_writes: moving the first entry's date leaves the repeat's pointer and start alone",
              (r.status_code, r.text[:200], rep))
        run(_job(book, nxt.date()))
        that_day = sorted(x["id"] for x in _entries_of(r1) if x["date"].date() == nxt.date())
        check(that_day == sorted([r1, f"{r1}:{nxt:%Y%m%d}"]),
              "job_and_writes: Review Focus 5: that day's copy is still made, so the day has two entries (the moved "
              "first entry and the copy)", that_day)

        # ---- R2 (daily): edits and deletes of its entries never change the repeat
        r = post(start, 40, {"frequency": "daily"})
        r2 = r.json().get("id") if r.status_code == 200 else None
        r = c.put(f"/api/transactions/{r2}", headers=u["h"], json={
            "amount": 999, "recurrence": {"enabled": True, "config": {"frequency": "weekly", "day_of_week": 0}}})
        rep = repeat(r2)
        check(r.status_code == 200 and r.json()["amount"] == 999 and rep["amount"] == 40
              and rep["config"]["frequency"] == "daily" and rep["last_created_date"] == today
              and rep["status"] == "active",
              "job_and_writes: PUT changes only the entry: the repeat keeps its amount, schedule and pointer (a "
              "recurrence sent on PUT is ignored)", (r.status_code, r.text[:200], rep))
        d1, d2 = today + timedelta(days=1), today + timedelta(days=2)
        run(_job(book, d1))
        c1 = _tx(f"{r2}:{d1:%Y%m%d}")
        check(bool(c1) and c1["amount"] == Decimal(40) and c1["repeat_id"] == r2,
              "job_and_writes: the next copy has the repeat's amount (40), not the edited first entry's (999)", c1)
        r = c.delete(f"/api/transactions/{r2}", headers=u["h"])
        db.sql("UPDATE repeats SET last_created_date = %s WHERE id = %s", today, r2)  # the pointer set back
        run(_job(book, d2))
        check(r.status_code == 200 and _tx(r2) is None and repeat(r2)["status"] == "active"
              and _tx(f"{r2}:{d2:%Y%m%d}") is not None
              and [x["id"] for x in _entries_of(r2)] == [f"{r2}:{d1:%Y%m%d}", f"{r2}:{d2:%Y%m%d}"],
              "job_and_writes: Review Focus 3: after the first entry is deleted the repeat stays active and the next "
              "run still makes the copy (and no second copy of a day already made)",
              (r.status_code, [x["id"] for x in _entries_of(r2)]))
        r = c.delete(f"/api/transactions/{r2}:{d2:%Y%m%d}", headers=u["h"])
        run(_job(book, d2))
        check(r.status_code == 200 and _tx(f"{r2}:{d2:%Y%m%d}") is None,
              "job_and_writes: Review Focus 3: a deleted copy is not made again", r.status_code)

        # ---- an end date today: today's copy, then the repeat is ended and its owner told, linking the repeat
        y = today - timedelta(days=1)
        r = post(_noon(y), 15, {"frequency": "daily", "end_date": today.isoformat()})
        r3 = r.json().get("id") if r.status_code == 200 else None
        run(_job(book, today))
        rep = repeat(r3)
        check(_tx(f"{r3}:{today:%Y%m%d}") is not None and rep["status"] == "ended" and rep["stopped_on"] == today,
              "job_and_writes: a repeat ending today makes today's copy and becomes ended, stopped_on = its end date",
              rep)
        ended = db.sql("SELECT transaction_id, repeat_id, book_id FROM notifications WHERE user_id = %s AND "
                       "type = 'recurring_transaction_ended'", u["id"])
        check(ended == [{"transaction_id": None, "repeat_id": r3, "book_id": book}],
              "job_and_writes: the ended notice links the repeat (repeat_id) and the book, not an entry", ended)
        made_notice = db.sql("SELECT 1 FROM notifications WHERE user_id = %s AND type = 'recurring_transaction_created' "
                             "AND transaction_id = %s", u["id"], f"{r3}:{today:%Y%m%d}")
        check(bool(made_notice), "job_and_writes: the created notice links the new copy")

        # ---- the batch path starts a repeat too
        r = c.post("/api/transactions/batch-create", headers=u["h"], json={"transactions": [
            {"type": "outflow", "category_id": groc, "date": start.isoformat(), "amount": 3, "currency": "usd",
             "recurrence": {"enabled": True, "config": {"frequency": "weekly", "day_of_week": today.weekday()}}},
            {"type": "outflow", "category_id": groc, "date": start.isoformat(), "amount": 4, "currency": "usd"}]})
        out = r.json().get("transactions", []) if r.status_code == 200 else []
        rb = repeat(out[0]["id"]) if out else None
        check(len(out) == 2 and out[0]["repeat_id"] == out[0]["id"] and out[1]["repeat_id"] is None and bool(rb)
              and rb["amount"] == 3 and rb["config"]["frequency"] == "weekly" and rb["account_id"] == out[0]["account_id"]
              and _tx(out[0]["id"])["repeat_id"] == out[0]["id"] and _tx(out[1]["id"])["repeat_id"] is None,
              "job_and_writes: a batch item with recurrence starts its repeat (same id); a plain item has none",
              (r.status_code, r.text[:300], rb))

        # ---- a schedule sent without its day (monthly) takes the entry's: the repeat goes on, and nothing is due yet
        r = post(start, 5, {"frequency": "monthly"})
        r4 = r.json().get("id") if r.status_code == 200 else None
        run(_job(book, today))
        rep = repeat(r4) if r4 else None
        notices = db.sql("SELECT 1 FROM notifications WHERE user_id = %s AND (repeat_id = %s OR transaction_id LIKE %s)",
                         u["id"], r4, f"{r4}%")
        check(r.status_code == 200 and bool(rep) and rep["status"] == "active" and rep["stopped_on"] is None
              and rep["config"]["day_of_month"] == today.day and [x["id"] for x in _entries_of(r4)] == [r4] and not notices,
              "job_and_writes: a repeat sent without its day (monthly) gets the entry's day and stays active after the run, "
              "with no copy and no notice yet", (r.status_code, rep, notices))

        # ---- the entries list: ?repeat_id= lists exactly the repeat's entries, other filters and paging still apply
        want = [x["id"] for x in _entries_of(r1)]
        listed = c.get("/api/transactions", headers=u["h"], params={"repeat_id": r1, "limit": 100})
        got = listed.json() if listed.status_code == 200 else []
        check(listed.status_code == 200 and sorted(x["id"] for x in got) == sorted(want) and len(want) == 3
              and all(x["repeat_id"] == r1 for x in got),
              "job_and_writes: GET ?repeat_id= lists exactly the repeat's entries", (listed.status_code, got, want))
        page = c.get("/api/transactions", headers=u["h"], params={"repeat_id": r1, "limit": 1, "skip": 1}).json()
        none = c.get("/api/transactions", headers=u["h"], params={"repeat_id": r1, "transaction_type": "inflow"}).json()
        check(len(page) == 1 and page[0]["id"] in want and page[0]["id"] == [x["id"] for x in got][1] and none == [],
              "job_and_writes: ... with paging and the type filter as before", (page, none))
        everything = c.get("/api/transactions", headers=u["h"], params={"limit": 100}).json()
        single = c.get(f"/api/transactions/{r1}:{today:%Y%m%d}", headers=u["h"]).json()
        check(len(everything) > len(want) and all("recurrence" not in x and "parent_transaction_id" not in x
                                                  for x in everything + [single])
              and single.get("repeat_id") == r1,
              "job_and_writes: entry answers (list and single get) have repeat_id and no recurrence or "
              "parent_transaction_id keys", sorted(single))

        # ---- a family bill paid from the caller's own account: the repeat holds the payer and the account
        fr = c.post("/api/family", headers=u["h"], json={"name": f"Rep fam {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book, m.id AS member FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'", u["id"])
        if not fam:
            check(False, "job_and_writes: setup, a family", (fr.status_code, fr.text[:200]))
            return
        families.append(fam[0]["id"])
        fbook, member = fam[0]["book"], fam[0]["member"]
        _hold_jobs(u["id"], fbook)
        acct = c.post("/api/accounts", headers=u["h"], json={"name": "KBZPay", "kind": "mobile_wallet",
                                                              "currency": "usd", "opening_balance": 100}).json()["id"]
        fh = {**u["h"], "X-Book": "family"}
        r = post(start, 12, {"frequency": "daily"}, headers=fh, account_id=acct, for_whom=[member])
        fe = r.json() if r.status_code == 200 else {}
        rf = repeat(fe.get("id"), fbook) if fe else None
        check(r.status_code == 200 and fe.get("repeat_id") == fe.get("id") and fe.get("paid_by_move_id") and bool(rf)
              and rf["payer_user_id"] == u["id"] and rf["pay_from_account_id"] == acct
              and rf["account_id"] == fe.get("account_id") and rf["added_by_member_id"] == member
              and rf["for_whom"] == [member] and rf["amount"] == 12,
              "job_and_writes: a family bill paid from the caller's own account starts a repeat with that payer, "
              "pay-from account, the wallet as its account, who added it and who it is for",
              (r.status_code, r.text[:300], rf))
        run(_job(fbook, d1))
        fc = _tx(f"{fe.get('id')}:{d1:%Y%m%d}")
        legs = db.sql("SELECT id, type, account_id, amount FROM transactions WHERE move_id = %s",
                      f"{fe.get('id')}:{d1:%Y%m%d}:move")
        out_leg = next((x for x in legs if x["type"] == "outflow"), {})
        check(bool(fc) and fc["paid_by_move_id"] == f"{fc['id']}:move" and out_leg.get("account_id") == acct
              and out_leg.get("amount") == Decimal(12) and out_leg.get("id") == f"{fc['id']}:out",
              "job_and_writes: its copy is paid from that account (move '<copy>:move', out-leg '<copy>:out')",
              (fc, legs))

        # ---- Review Focus 1: the migrated P with today's copy made before the deploy
        if not SEED.get("P"):
            print("[INFO] job_and_writes: Review Focus 1 runs on the migration section's P; run that section first",
                  flush=True)
        else:
            P, pbook, ptoday = SEED["P"], SEED["book"], SEED["today"]
            _hold_jobs(SEED["owner"], pbook)
            db.sql("UPDATE repeats SET frequency = 'daily', day_of_month = NULL, last_created_date = %s WHERE id = %s",
                   ptoday - timedelta(days=2), P)
            run(_job(pbook, ptoday))
            on_day = [x["id"] for x in _entries_of(P) if x["date"].date() == ptoday]
            check(on_day == [SEED["copy_today"]] and _tx(f"{P}:{ptoday - timedelta(days=1):%Y%m%d}") is not None,
                  "job_and_writes: Review Focus 1: on the migrated P the run makes yesterday's copy and no second copy "
                  "of today's (made before the deploy)", on_day)
            older = str(uuid.uuid4())  # the same with today's copy under an older uuid id: the day guard keeps it single
            db.sql("UPDATE transactions SET id = %s WHERE id = %s", older, SEED["copy_today"])
            db.sql("UPDATE repeats SET last_created_date = %s WHERE id = %s", ptoday - timedelta(days=1), P)
            run(_job(pbook, ptoday))
            on_day = [x["id"] for x in _entries_of(P) if x["date"].date() == ptoday]
            check(on_day == [older], "job_and_writes: ... and with that copy under an old uuid id, still one entry today",
                  on_day)
            # leave the seeded P as the migration section made it (monthly on the 15th, pointer today) and SEED true
            db.sql("UPDATE repeats SET frequency = 'monthly', day_of_month = 15, last_created_date = %s WHERE id = %s",
                   ptoday, P)
            SEED["copy_today"] = older
    finally:
        os.chdir(cwd)
        for fam_id in families:
            db.sql("DELETE FROM families WHERE id = %s", fam_id)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)
        run(dispose_engine())
        loop.close()


# ------------------------------------------------------------------------------------------------------------ routes
def _code(r):
    """The refusal code of a response (detail.code), else the detail."""
    try:
        d = r.json().get("detail")
    except Exception:  # noqa: BLE001
        return None
    return d.get("code") if isinstance(d, dict) else d


def _msg(r):
    d = r.json().get("detail") if r.status_code >= 400 else None
    return d.get("message") if isinstance(d, dict) else None


def section_routes():
    import httpx
    import recurring_transaction_service as rts
    from recurrence_models import RecurrenceConfig
    from sql import repeats as repeats_db
    from sql.db import dispose_engine
    c = httpx.Client(base_url=BASE, timeout=60)
    tag = uuid.uuid4().hex[:8]
    made, families = [], []
    loop, cwd = asyncio.new_event_loop(), os.getcwd()
    run = loop.run_until_complete
    groc = _cat(GROC)["id"]
    try:
        os.chdir(stubenv.BACKEND)
        u, other = _person(c, tag, made), _person(c, tag, made, "Other")
        book = u["book"]
        _hold_jobs(u["id"], book)
        _hold_jobs(other["id"], other["book"])
        today = run(_book_today(book))
        tomorrow = today + timedelta(days=1)

        def post(headers, when, amount, config, **extra):
            return c.post("/api/transactions", headers=headers, json={
                "type": "outflow", "category_id": groc, "date": when.isoformat(), "amount": amount, "currency": "usd",
                "recurrence": {"enabled": True, "config": config}, **extra})

        def start(config, amount=10, when=None, headers=None, **extra):
            """A repeat started by an entry dated today (or `when`); its id."""
            r = post(headers or u["h"], when or _noon(today), amount, config, **extra)
            return r.json()["id"] if r.status_code == 200 else None

        def get(rid, headers=None, **kw):
            return c.get(f"/api/repeats/{rid}", headers=headers or u["h"], **kw)

        def patch(rid, body, headers=None):
            return c.patch(f"/api/repeats/{rid}", headers=headers or u["h"], json=body)

        def stop(rid, headers=None):
            return c.post(f"/api/repeats/{rid}/stop", headers=headers or u["h"])

        def delete(rid, headers=None):
            return c.delete(f"/api/repeats/{rid}", headers=headers or u["h"])

        def row(rid):
            return _repeat_row(rid)

        # ================================================================ personal book
        # ---- list order: active by next copy, then stopped and ended by the day they stopped (no date last)
        wk = today.weekday()
        B = start({"frequency": "daily"}, 10)
        A = start({"frequency": "weekly", "day_of_week": wk}, 20)
        C = start({"frequency": "monthly", "day_of_month": today.day}, 30)
        D = start({"frequency": "daily"}, 40)
        F = start({"frequency": "daily"}, 50)
        G = start({"frequency": "daily"}, 60)
        check(all([B, A, C, D, F, G]), "routes: setup, six repeats", [B, A, C, D, F, G])
        # ---- stop: 200, stopped today, one notice linking the repeat; again 409; change 409; no more copies
        r = stop(D)
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("status") == "stopped" and j.get("stopped_on") == today.isoformat()
              and j.get("next_date") is None and j.get("can_stop") is False and j.get("can_change") is False,
              "routes: POST stop is 200: status stopped, stopped_on = today, no next date, can_stop and can_change "
              "false", (r.status_code, r.text[:300]))
        notes = db.sql("SELECT repeat_id, book_id, transaction_id FROM notifications WHERE user_id = %s AND "
                       "type = 'recurring_transaction_disabled'", u["id"])
        check(notes == [{"repeat_id": D, "book_id": book, "transaction_id": None}],
              "routes: stopping sends one 'disabled' notice linking the repeat (repeat_id) and the book", notes)
        r2 = stop(D)
        check(r2.status_code == 409 and _code(r2) == "stopped" and _msg(r2),
              "routes: stopping a stopped repeat is 409 stopped, with a message", (r2.status_code, r2.text[:200]))
        r2 = patch(D, {"amount": 41})
        check(r2.status_code == 409 and _code(r2) == "stopped" and row(D)["amount"] == Decimal(40),
              "routes: PATCH on a stopped repeat is 409 stopped and changes nothing", (r2.status_code, r2.text[:200]))
        check(len(db.sql("SELECT 1 FROM notifications WHERE user_id = %s AND type = 'recurring_transaction_disabled'",
                         u["id"])) == 1, "routes: the refused second stop sent no second notice")
        db.sql("UPDATE repeats SET status = 'stopped', stopped_on = %s WHERE id = %s", today - timedelta(days=5), F)
        db.sql("UPDATE repeats SET status = 'stopped', stopped_on = NULL WHERE id = %s", G)
        r = c.get("/api/repeats", headers=u["h"])
        items = r.json().get("items", []) if r.status_code == 200 else []
        check(r.status_code == 200 and [i["id"] for i in items] == [B, A, C, D, F, G],
              "routes: GET /api/repeats lists the active by next copy (tomorrow, +7 days, next month), then the "
              "stopped by stopped_on, latest first and none last", (r.status_code, [i["id"] for i in items]))
        nxt_c = rts.calculate_next_occurrence(_noon(today), RecurrenceConfig(frequency="monthly",
                                                                             day_of_month=today.day)).date()
        by_id = {i["id"]: i for i in items}
        check(by_id.get(B, {}).get("next_date") == tomorrow.isoformat()
              and by_id.get(A, {}).get("next_date") == (today + timedelta(days=7)).isoformat()
              and by_id.get(C, {}).get("next_date") == nxt_c.isoformat()
              and all(by_id[x]["next_date"] is None for x in (D, F, G)),
              "routes: next_date is the next occurrence after the pointer, None for stopped repeats")
        b = by_id.get(B, {})
        check(b.get("amount") == 10 and b.get("currency") == "usd" and b.get("category_id") == groc
              and b.get("sub_category") == "Groceries" and "main_category_my" in b and b.get("status") == "active"
              and b.get("stopped_on") is None and b.get("schedule", {}).get("frequency") == "daily"
              and b.get("starts_at") == _noon(today).isoformat() and b.get("added_by") is None
              and b.get("for_whom") == [] and b.get("paid_from_account_id") is None and b.get("book_id") == book
              and b.get("can_change") is True and b.get("can_stop") is True and "payer_user_id" not in b
              and by_id[F]["stopped_on"] == (today - timedelta(days=5)).isoformat()
              and by_id[F]["can_change"] is False and by_id[F]["can_stop"] is False,
              "routes: a repeat's fields: template, names, schedule, starts_at, status, can_change and can_stop", b)
        one = get(B)
        check(one.status_code == 200 and one.json() == b, "routes: GET /api/repeats/{id} is the list's item",
              (one.status_code, one.text[:200]))

        # ---- RP-3: one repeat with a stored schedule that can't be read doesn't fail the whole list
        H = start({"frequency": "daily"}, 70)
        db.sql("UPDATE repeats SET day_of_month = 40 WHERE id = %s", H)  # no table check: the schedule won't validate
        r = c.get("/api/repeats", headers=u["h"])
        listed = [i["id"] for i in r.json().get("items", [])] if r.status_code == 200 else []
        check(r.status_code == 200 and listed == [B, A, C, D, F, G],
              "routes: a repeat whose stored schedule is unreadable is left out of the list (200), the others stay",
              (r.status_code, r.text[:200], listed))
        # ... but only that: any other error (the database's, say) fails the list instead of hiding a repeat (in-process)
        import repeat_routes
        from families.book import Book
        real_response = repeat_routes._response

        async def broken(*_a, **_k):
            raise RuntimeError("boom")
        repeat_routes._response = broken
        try:
            got = run(repeat_routes.list_repeats(Book.personal({"_id": u["id"], "personal_book_id": book})))
        except RuntimeError as e:
            got = str(e)
        finally:
            repeat_routes._response = real_response
        check(got == "boom", "routes: an error that isn't an unreadable schedule fails the list instead of leaving the "
              "repeat out (in-process)", got)
        db.sql("DELETE FROM transactions WHERE repeat_id = %s", H)
        db.sql("DELETE FROM repeats WHERE id = %s", H)

        # ---- not found
        gone = get(B, headers=other["h"])
        check(gone.status_code == 404 and _code(gone) == "not_found" and _msg(gone)
              and patch(B, {"amount": 1}, other["h"]).status_code == 404
              and stop(B, other["h"]).status_code == 404 and get("no-such-id").status_code == 404
              and _code(get("no-such-id")) == "not_found",
              "routes: another person's repeat id, or an unknown one, is 404 not_found for GET, PATCH and stop",
              (gone.status_code, gone.text[:200]))
        check(c.get("/api/repeats", headers=other["h"]).json() == {"items": []},
              "routes: another person's list has none of these")

        # ---- PATCH amount: the next copy uses it, the entries already made are unchanged
        before = _entries_of(B)
        r = patch(B, {"amount": 25})
        check(r.status_code == 200 and r.json()["amount"] == 25 and r.json()["id"] == B
              and row(B)["last_created_date"] == today,
              "routes: PATCH amount is 200 with the repeat and leaves the pointer alone", (r.status_code, r.text[:200]))
        run(_job(book, tomorrow))
        copy = _tx(f"{B}:{tomorrow:%Y%m%d}")
        after = _entries_of(B)
        check(bool(copy) and copy["amount"] == Decimal(25) and [x for x in after if x["id"] != copy["id"]] == before,
              "routes: the next copy has the new amount (25) and the entries made before are unchanged", (copy, before))
        r = patch(B, {"description": "  Rent  "})
        check(r.status_code == 200 and r.json()["description"] == "Rent", "routes: PATCH description trims", r.text[:200])
        r = patch(B, {"description": None})
        check(r.status_code == 200 and r.json()["description"] is None, "routes: description null clears the note")
        r = patch(B, {"category_id": _cat(SALARY)["id"]})
        check(r.status_code == 422 and _code(r) == "unknown_category" and row(B)["category_id"] == groc,
              "routes: a category of the other type is refused (422 unknown_category)", (r.status_code, r.text[:200]))
        other_cat = _cat("outflow:food_daily_living/restaurants")
        if other_cat:
            r = patch(B, {"category_id": other_cat["id"]})
            check(r.status_code == 200 and r.json()["category_id"] == other_cat["id"]
                  and r.json()["sub_category"] != "Groceries" and _tx(B)["id"] == B,
                  "routes: PATCH category_id changes the repeat (names follow)", (r.status_code, r.text[:200]))
        check(patch(B, {"type": "inflow"}).status_code == 422 and patch(B, {"amount": 0}).status_code == 422
              and patch(B, {"for_whom": ["x"]}).status_code == 400 and row(B)["amount"] == Decimal(25),
              "routes: unknown keys, a zero amount and for_whom in a personal book are refused")
        usd_acct = c.post("/api/accounts", headers=u["h"], json={"name": "Cash usd", "kind": "cash", "currency": "usd",
                                                                 "opening_balance": 0}).json().get("id")
        mmk_acct = c.post("/api/accounts", headers=u["h"], json={"name": "Cash mmk", "kind": "cash", "currency": "mmk",
                                                                 "opening_balance": 0}).json().get("id")
        r = patch(B, {"account_id": mmk_acct})
        check(r.status_code == 422 and _code(r) == "account_currency_mismatch" and row(B)["account_id"] != mmk_acct,
              "routes: an account in another currency is refused (422 account_currency_mismatch)", (r.status_code, r.text[:200]))
        r = patch(B, {"account_id": usd_acct})
        check(r.status_code == 200 and r.json()["account_id"] == usd_acct and row(B)["pay_from_account_id"] is None,
              "routes: PATCH account_id to another of the caller's own accounts", (r.status_code, r.text[:200]))
        r = patch(B, {"currency": "mmk"})
        check(r.status_code == 422 and _code(r) == "account_currency_mismatch",
              "routes: a new currency while on an account in the old one is refused", (r.status_code, r.text[:200]))
        r = patch(B, {"currency": "mmk", "account_id": mmk_acct})
        check(r.status_code == 200 and r.json()["currency"] == "mmk" and r.json()["account_id"] == mmk_acct,
              "routes: a new currency with an account in it is 200", (r.status_code, r.text[:200]))

        # ---- PATCH schedule: monthly to weekly, no back-fill, the pointer re-armed
        S = start({"frequency": "monthly", "day_of_month": (today - timedelta(days=20)).day}, 7,
                  when=_noon(today - timedelta(days=20)))
        want_dow = (wk + 3) % 7
        r = patch(S, {"schedule": {"frequency": "weekly", "day_of_week": want_dow}})
        j = r.json() if r.status_code == 200 else {}
        next_wd = today + timedelta(days=3)
        check(r.status_code == 200 and j.get("schedule", {}).get("frequency") == "weekly"
              and j.get("next_date") == next_wd.isoformat() and row(S)["last_created_date"] == next_wd - timedelta(days=7),
              "routes: PATCH schedule monthly to weekly: next_date is the next weekday after today, the pointer is the "
              "latest such weekday on or before today", (r.status_code, r.text[:300], row(S)["last_created_date"]))
        run(_job(book, today))
        check([x["id"] for x in _entries_of(S)] == [S], "routes: the run after a schedule change makes no back-filled copy",
              [x["id"] for x in _entries_of(S)])
        pointer = row(S)["last_created_date"]
        r = patch(S, {"schedule": {"frequency": "weekly", "day_of_week": want_dow,
                                   "end_date": (today + timedelta(days=30)).isoformat()}})
        check(r.status_code == 200 and row(S)["last_created_date"] == pointer
              and row(S)["end_date"] == today + timedelta(days=30),
              "routes: a new end date alone leaves the pointer alone", (r.status_code, r.text[:200]))
        r = patch(S, {"schedule": {"frequency": "monthly"}})
        check(r.status_code == 422 and _code(r) == "schedule_incomplete" and _msg(r)
              and row(S)["frequency"] == "weekly",
              "routes: a schedule missing its day is refused (422 schedule_incomplete)", (r.status_code, r.text[:200]))

        # ---- an ended repeat with a later end date becomes active again, with no back-filled copies
        E = start({"frequency": "daily", "end_date": (today - timedelta(days=5)).isoformat()}, 9,
                  when=_noon(today - timedelta(days=10)))
        run(_job(book, today))
        n_before = len(_entries_of(E))
        check(row(E)["status"] == "ended" and row(E)["stopped_on"] == today - timedelta(days=5) and n_before == 6,
              "routes: setup, an ended repeat (its copies up to its end date made)", (row(E)["status"], n_before))
        r = patch(E, {"schedule": {"frequency": "daily", "end_date": (today + timedelta(days=3)).isoformat()}})
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("status") == "active" and j.get("stopped_on") is None
              and row(E)["last_created_date"] == today and j.get("next_date") == tomorrow.isoformat()
              and j.get("can_stop") is True,
              "routes: an ended repeat PATCHed with a later end date is active again, stopped_on cleared, pointer today",
              (r.status_code, r.text[:300]))
        run(_job(book, today))
        check(len(_entries_of(E)) == n_before, "routes: the run after that makes no back-filled copies")
        run(_job(book, tomorrow))
        check(len(_entries_of(E)) == n_before + 1 and _tx(f"{E}:{tomorrow:%Y%m%d}") is not None,
              "routes: the next run makes tomorrow's copy only")
        E2 = start({"frequency": "daily", "end_date": (today - timedelta(days=5)).isoformat()}, 9,
                   when=_noon(today - timedelta(days=10)))
        run(_job(book, today))
        r = patch(E2, {"schedule": {"frequency": "daily", "end_date": (today - timedelta(days=2)).isoformat()}})
        check(r.status_code == 200 and r.json()["status"] == "ended"
              and row(E2)["stopped_on"] == today - timedelta(days=2),
              "routes: a later end date that is still past leaves it ended, on the new end date", (r.status_code, r.text[:200]))

        # ---- an account deleted while only a repeat points at it: the repeat goes to the default account
        gone_acct = c.post("/api/accounts", headers=u["h"], json={"name": "Temp", "kind": "cash", "currency": "usd",
                                                                  "opening_balance": 0}).json().get("id")
        X = start({"frequency": "daily"}, 3, account_id=gone_acct)
        c.delete(f"/api/transactions/{X}", headers=u["h"])
        r = c.delete(f"/api/accounts/{gone_acct}", headers=u["h"])
        check(r.status_code == 200 and row(X)["account_id"] is None and "account_id" in get(X).json() and get(X).json()["account_id"] is None,
              "routes: deleting an account that only a repeat uses is 200 and the repeat's account_id is None",
              (r.status_code, r.text[:200]))
        default = c.post("/api/transactions", headers=u["h"], json={
            "type": "outflow", "category_id": groc, "date": _noon(today).isoformat(), "amount": 1, "currency": "usd"}).json()
        run(_job(book, tomorrow))
        cp = _tx(f"{X}:{tomorrow:%Y%m%d}")
        check(bool(cp) and cp["account_id"] == default["account_id"] and cp["account_id"] != gone_acct,
              "routes: its next copy goes to the default account", cp)

        # ---- update_repeat takes a re-read doc back: the category name keys and the same book_id are ignored
        doc = run(repeats_db.get_repeat(S, book))
        try:
            back = run(repeats_db.update_repeat(S, book, {**doc, "description": "again"}))
            same = bool(back) and back["description"] == "again" and back["amount"] == doc["amount"]
        except Exception as e:  # noqa: BLE001
            same = repr(e)
        try:
            run(repeats_db.update_repeat(S, book, {"book_id": other["book"]}))
            refused = False
        except ValueError:
            refused = True
        check(same is True and refused and row(S)["book_id"] == book,
              "routes: update_repeat accepts a re-read doc (name keys and its own book_id ignored) and refuses another "
              "book_id", (same, refused))

        # ---- delete: only one that makes no more copies; its entries stay as plain entries, its notice opens nothing
        r = delete(B)
        check(r.status_code == 409 and _code(r) == "still_active" and _msg(r) and row(B)["status"] == "active"
              and get(B).json().get("can_delete") is False,
              "routes: DELETE of an active repeat is 409 still_active, it stays, can_delete false", (r.status_code, r.text[:200]))
        r = delete(D, other["h"])
        check(r.status_code == 404 and _code(r) == "not_found" and row(D),
              "routes: DELETE of another person's repeat is 404 not_found", (r.status_code, r.text[:200]))
        mine, money = _entries_of(D), c.get("/api/dashboard/balance?currency=usd", headers=u["h"]).json()
        ready = get(D).json().get("can_delete")
        r = delete(D)
        after = [_tx(x["id"]) for x in mine]
        check(ready is True and r.status_code == 200 and row(D) is None and get(D).status_code == 404
              and D not in [i["id"] for i in c.get("/api/repeats", headers=u["h"]).json()["items"]],
              "routes: DELETE of a stopped repeat is 200 (can_delete was true): it is gone from the list",
              (ready, r.status_code, r.text[:200]))
        check(mine and all(x and x["repeat_id"] is None for x in after) and [x["amount"] for x in after] == [x["amount"] for x in mine]
              and c.get("/api/dashboard/balance?currency=usd", headers=u["h"]).json() == money,
              "routes: ... its entries stay, no longer part of a repeat, and the balance is the same", after)
        check(db.sql("SELECT repeat_id FROM notifications WHERE user_id = %s AND "
                     "type = 'recurring_transaction_disabled'", u["id"]) == [{"repeat_id": None}],
              "routes: ... its notice stays and links nothing")
        r = delete(D)
        check(r.status_code == 404 and _code(r) == "not_found", "routes: a second DELETE is 404 not_found", (r.status_code, r.text[:200]))
        db.sql("UPDATE repeats SET status = 'ended', stopped_on = %s WHERE id = %s", today, G)
        r = delete(G)
        check(r.status_code == 200 and row(G) is None, "routes: an ended repeat can be deleted too", (r.status_code, r.text[:200]))

        # ================================================================ family book
        owner, member = _person(c, tag, made, "Owner"), _person(c, tag, made, "Member")
        fr = c.post("/api/family", headers=owner["h"], json={"name": f"Rep routes {tag}"})
        fam = db.sql("SELECT f.id, b.id AS book, m.id AS member FROM families f JOIN books b ON b.family_id = f.id "
                     "JOIN family_members m ON m.family_id = f.id WHERE m.user_id = %s AND m.status = 'active'",
                     owner["id"])
        if not fam:
            check(False, "routes: setup, a family", (fr.status_code, fr.text[:200]))
            return
        families.append(fam[0]["id"])
        fbook, om = fam[0]["book"], fam[0]["member"]
        mm = f"rp-{tag}-mem"
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Member', 'account', 'member')", mm, fam[0]["id"], member["id"])
        for who in (owner, member):
            _hold_jobs(who["id"], fbook)
        oh, mh = {**owner["h"], "X-Book": "family"}, {**member["h"], "X-Book": "family"}
        ftoday = run(_book_today(fbook))
        ftomorrow = ftoday + timedelta(days=1)
        RA = start({"frequency": "daily"}, 11, when=_noon(ftoday), headers=oh)
        RM = start({"frequency": "daily"}, 12, when=_noon(ftoday), headers=mh)
        check(RA and RM, "routes: setup, an admin's and a member's repeat in the family book", (RA, RM))

        # ---- Review Focus 4: who can change and stop
        ga, gm = get(RA, mh).json(), get(RM, mh).json()
        check(ga.get("can_change") is False and ga.get("can_stop") is False
              and ga.get("added_by", {}).get("member_id") == om and ga.get("added_by", {}).get("display_name"),
              "routes: a member opening an admin's repeat: can_change and can_stop false, added_by shown", ga)
        r1, r2 = patch(RA, {"amount": 99}, mh), stop(RA, mh)
        check(r1.status_code == 403 and _code(r1) == "not_allowed" and r2.status_code == 403
              and _code(r2) == "not_allowed" and row(RA)["amount"] == Decimal(11) and row(RA)["status"] == "active",
              "routes: that member's PATCH and stop are 403 not_allowed", (r1.status_code, r2.status_code))
        go = get(RM, oh).json()
        check(go.get("can_change") is False and go.get("can_stop") is False and gm.get("can_change") is True
              and gm.get("can_stop") is True and gm.get("added_by", {}).get("member_id") == mm,
              "routes: the owner opening an active member's repeat: can_change and can_stop false; the member opening "
              "their own: both true", (go, gm))
        listed = {i["id"]: i for i in c.get("/api/repeats", headers=oh).json().get("items", [])}
        check(listed.get(RM, {}).get("can_change") is False and listed.get(RM, {}).get("can_stop") is False
              and listed.get(RA, {}).get("can_change") is True and listed.get(RA, {}).get("can_stop") is True,
              "routes: the owner's repeat list: the active member's repeat is locked, their own is open",
              {k: (v.get("can_change"), v.get("can_stop")) for k, v in listed.items()})
        r = patch(RM, {"for_whom": [om, mm]}, oh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and row(RM)["amount"] == Decimal(12),
              "routes: the owner changing an active member's repeat is 403 not_allowed", (r.status_code, r.text[:200]))
        r = stop(RM, oh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and row(RM)["status"] == "active",
              "routes: the owner stopping an active member's repeat is 403 not_allowed and it stays active",
              (r.status_code, r.text[:200]))
        r = patch(RM, {"for_whom": [om, mm]}, mh)
        check(r.status_code == 200 and sorted(r.json()["for_whom"]) == sorted([om, mm]),
              "routes: the member changes who their own repeat is for", (r.status_code, r.text[:200]))
        check(patch(RM, {"for_whom": ["stranger"]}, mh).status_code == 400, "routes: for_whom must be family members")
        run(_job(fbook, ftomorrow))
        tags = db.sql("SELECT member_id FROM transaction_beneficiaries WHERE transaction_id = %s",
                      f"{RM}:{ftomorrow:%Y%m%d}")
        check(sorted(t_["member_id"] for t_ in tags) == sorted([om, mm]),
              "routes: the next copy carries the new for_whom", tags)

        # ---- own account makes the caller the payer; the wallet clears both; only the setter may name their own
        kbz = c.post("/api/accounts", headers=member["h"], json={"name": "KBZPay", "kind": "mobile_wallet",
                                                                 "currency": "usd", "opening_balance": 100}).json()["id"]
        ocash = c.post("/api/accounts", headers=owner["h"], json={"name": "OCash", "kind": "cash", "currency": "usd",
                                                                  "opening_balance": 100}).json()["id"]
        RW = start({"frequency": "daily"}, 8, when=_noon(ftoday), headers=mh)
        r = patch(RW, {"account_id": ocash}, oh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and row(RW)["payer_user_id"] is None,
              "routes: an admin naming their own account on a member's repeat is 403 not_allowed", (r.status_code, r.text[:200]))
        r = patch(RW, {"account_id": kbz}, mh)
        rw = row(RW)
        check(r.status_code == 200 and rw["payer_user_id"] == member["id"] and rw["pay_from_account_id"] == kbz
              and r.json()["paid_from_account_id"] == kbz and get(RW, oh).json()["paid_from_account_id"] is None,
              "routes: the member naming their own account becomes the payer (paid_from_account_id for them only)",
              (r.status_code, r.text[:200], rw))
        r = patch(RW, {"account_id": "family_wallet"}, mh)
        rw = row(RW)
        check(r.status_code == 200 and rw["payer_user_id"] is None and rw["pay_from_account_id"] is None,
              "routes: choosing the wallet clears the payer and the pay-from account", (r.status_code, r.text[:200], rw))

        # ---- RP-2: the setter switches a repeat between the wallet and their own account, checked as an entry's
        # account is (accounts.entries: their own, not archived, in its currency); only future copies follow
        old = c.post("/api/accounts", headers=member["h"], json={"name": "Old", "kind": "cash", "currency": "usd",
                                                                 "opening_balance": 0}).json()["id"]
        c.post(f"/api/accounts/{old}/archive", headers=member["h"])
        kmmk = c.post("/api/accounts", headers=member["h"], json={"name": "KBZ MMK", "kind": "mobile_wallet",
                                                                  "currency": "mmk", "opening_balance": 0}).json()["id"]
        for acct, status_, code, what in ((ocash, 422, "account_invalid", "someone else's account"),
                                          (old, 422, "account_archived", "an archived account of their own"),
                                          (kmmk, 422, "account_currency_mismatch",
                                           "their own account in another currency")):
            r = patch(RW, {"account_id": acct}, mh)
            rw = row(RW)
            check(r.status_code == status_ and _code(r) == code and rw["payer_user_id"] is None
                  and rw["pay_from_account_id"] is None,
                  f"routes: RP-2: the setter naming {what} is {status_} {code} and the repeat stays on the wallet",
                  (r.status_code, r.text[:200], rw))
        r = patch(RA, {"account_id": kbz}, mh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and row(RA)["payer_user_id"] is None,
              "routes: RP-2: a member naming their own account on someone else's repeat is 403 not_allowed",
              (r.status_code, r.text[:200]))
        # set: the next copy is paid from KBZPay; the copy made before the switch is left as it was
        before = {x["id"]: x["paid_by_move_id"] for x in _entries_of(RW)}
        r = patch(RW, {"account_id": kbz}, mh)
        check(r.status_code == 200 and row(RW)["payer_user_id"] == member["id"] and row(RW)["pay_from_account_id"] == kbz
              and before == {RW: None},
              "routes: RP-2: setup, the setter switches their wallet repeat to KBZPay (its first entry was wallet-paid)",
              (r.status_code, r.text[:200], before))
        run(_job(fbook, ftomorrow))
        c1 = _tx(f"{RW}:{ftomorrow:%Y%m%d}")
        out1 = db.sql("SELECT account_id, amount FROM transactions WHERE move_id = %s AND type = 'outflow'",
                      f"{RW}:{ftomorrow:%Y%m%d}:move")
        check(bool(c1) and c1["paid_by_move_id"] == f"{c1['id']}:move" and out1 and out1[0]["account_id"] == kbz
              and out1[0]["amount"] == Decimal(8) and _tx(RW)["paid_by_move_id"] is None,
              "routes: RP-2: the next copy is paid from KBZPay; the entry made before the switch is unchanged",
              (c1, out1, _tx(RW)))
        # switch back: the next copy is wallet-only; the copy paid from KBZPay keeps its payment
        r = patch(RW, {"account_id": "family_wallet"}, mh)
        fd2 = ftomorrow + timedelta(days=1)
        run(_job(fbook, fd2))
        c2 = _tx(f"{RW}:{fd2:%Y%m%d}")
        check(r.status_code == 200 and r.json()["paid_from_account_id"] is None and bool(c2)
              and c2["paid_by_move_id"] is None and _tx(c1["id"])["paid_by_move_id"] == f"{c1['id']}:move"
              and db.sql("SELECT 1 FROM money_moves WHERE id = %s", f"{c1['id']}:move"),
              "routes: RP-2: switched back to the wallet, the next copy is wallet-only and the copy KBZPay paid keeps "
              "its payment", (r.status_code, r.text[:200], c2, _tx(c1["id"]) if c1 else None))
        # only spending is paid for: an income repeat can't be paid from the setter's own account
        RI = start({"frequency": "daily"}, 9, when=_noon(ftoday), headers=mh, type="inflow",
                   category_id=_cat(SALARY)["id"])
        r, ri = patch(RI, {"account_id": kbz}, mh), row(RI)
        check(r.status_code == 422 and _code(r) == "account_invalid" and ri and ri["type"] == "inflow"
              and ri["payer_user_id"] is None and ri["pay_from_account_id"] is None,
              "routes: RP-2: the setter naming their own account on an income repeat is 422 account_invalid and the "
              "repeat stays on the wallet", (r.status_code, r.text[:200], ri))
        # a new currency on a repeat paid from the setter's own account needs an account in it, in the same change
        RC = start({"frequency": "daily"}, 7, when=_noon(ftoday), headers=mh, account_id=kbz)
        check(row(RC) and row(RC)["pay_from_account_id"] == kbz,
              "routes: RP-2: setup, another repeat paid from KBZPay", row(RC))
        r, rc = patch(RC, {"currency": "mmk"}, mh), row(RC)
        check(r.status_code == 422 and _code(r) == "account_currency_mismatch" and rc and rc["currency"] == "usd"
              and rc["pay_from_account_id"] == kbz,
              "routes: RP-2: changing only the currency of a repeat paid from their own account is 422 "
              "account_currency_mismatch and changes nothing", (r.status_code, r.text[:200], rc))
        r, rc = patch(RC, {"currency": "mmk", "account_id": kmmk}, mh), row(RC)
        check(r.status_code == 200 and r.json()["currency"] == "mmk" and r.json()["paid_from_account_id"] == kmmk
              and rc["payer_user_id"] == member["id"] and rc["pay_from_account_id"] == kmmk,
              "routes: RP-2: the same change naming their own account in the new currency is 200 and pays from it",
              (r.status_code, r.text[:200], rc))
        db.sql("UPDATE repeats SET status = 'stopped' WHERE id = ANY(%s)", [x for x in (RI, RC) if x])  # no more copies

        # ---- who pays the next copies: paid_by (a name) for the whole family, the account for the payer alone, and
        # paid_from_archived for the payer when that account is archived
        secret = f"Hidden purse {tag}"
        purse = c.post("/api/accounts", headers=member["h"], json={"name": secret, "kind": "mobile_wallet",
                                                                   "currency": "usd", "opening_balance": 4321}).json()["id"]
        RB = start({"frequency": "daily"}, 6, when=_noon(ftoday), headers=mh, account_id=purse)
        by_member = {"member_id": mm, "display_name": "Member"}

        def seen(rid):
            """The repeat as the payer and as the owner read it (one GET and the list agree), and the owner's raw texts."""
            mine, theirs = get(rid, mh), get(rid, oh)
            lm, lo = (c.get("/api/repeats", headers=h) for h in (mh, oh))
            same = all(one.status_code == 200 and lst.status_code == 200
                       and next((i for i in lst.json()["items"] if i["id"] == rid), None) == one.json()
                       for one, lst in ((mine, lm), (theirs, lo)))
            return mine.json(), theirs.json(), theirs.text + lo.text, same

        def private(text):
            return purse not in text and secret not in text and "4321" not in text

        g, o, text, same = seen(RB)
        check(same and g.get("paid_by") == by_member and o.get("paid_by") == by_member
              and g.get("paid_from_archived") is False and o.get("paid_from_archived") is False,
              "routes: paid_by names the payer to the payer and to another member (one repeat and the list), "
              "paid_from_archived is false", (same, g, o))
        check(g.get("paid_from_account_id") == purse and o.get("paid_from_account_id") is None and private(text),
              "routes: another member's answers have neither the payer's account id, its name nor its balance", o)
        r = c.post(f"/api/accounts/{purse}/archive", headers=member["h"])
        g, o, text, same = seen(RB)
        check(r.status_code == 200 and same and "paid_by" in g and g["paid_by"] is None and "paid_by" in o
              and o["paid_by"] is None and g.get("paid_from_archived") is True and o.get("paid_from_archived") is False
              and g.get("paid_from_account_id") == purse and private(text),
              "routes: with the account archived paid_by is null for everyone; only the payer has paid_from_archived true",
              (r.status_code, same, g, o))
        run(_job(fbook, ftomorrow))
        cb = _tx(f"{RB}:{ftomorrow:%Y%m%d}")
        check(bool(cb) and cb["paid_by_move_id"] is None, "routes: ... and its next copy has no payment", cb)
        r = patch(RB, {"amount": 7}, mh)
        rb = row(RB)
        check(r.status_code == 200 and r.json().get("paid_from_archived") is True and r.json().get("paid_by") is None
              and rb["amount"] == Decimal(7) and rb["payer_user_id"] == member["id"] and rb["pay_from_account_id"] == purse,
              "routes: the payer changes only the amount while the account is archived: 200, the payment is left as set",
              (r.status_code, r.text[:300], rb))
        r = c.post(f"/api/accounts/{purse}/restore", headers=member["h"])
        g, o, text, same = seen(RB)
        check(r.status_code == 200 and same and g.get("paid_by") == by_member and o.get("paid_by") == by_member
              and g.get("paid_from_archived") is False and g.get("paid_from_account_id") == purse and private(text),
              "routes: once the account is restored paid_by is back for everyone and paid_from_archived is false",
              (r.status_code, same, g, o))
        # the reads behind it: who pays is worked out once per repeat, one more account read only for the archived one
        import moves
        from families.book import get_book
        c.post(f"/api/accounts/{purse}/archive", headers=member["h"])
        payer_reads, account_reads = [], []
        real_member, real_account = moves.families_db.active_member_user_id, moves.accounts_db.get_account

        async def count_member(book_id, member_id):
            payer_reads.append(member_id)
            return await real_member(book_id, member_id)

        async def count_account(account_id):
            account_reads.append(account_id)
            return await real_account(account_id)
        moves.families_db.active_member_user_id, moves.accounts_db.get_account = count_member, count_account
        try:
            got = {}
            for who in (member, owner):
                payer_reads.clear()
                account_reads.clear()
                in_family = run(get_book({"_id": who["id"], "personal_book_id": who["book"]}, "family"))
                run(repeat_routes.list_repeats(in_family))
                got[who["id"]] = (len(payer_reads), len(account_reads), account_reads.count(purse))
        finally:
            moves.families_db.active_member_user_id, moves.accounts_db.get_account = real_member, real_account
        paid = db.sql("SELECT id FROM repeats WHERE book_id = %s AND payer_user_id IS NOT NULL AND pay_from_account_id "
                      "IS NOT NULL", fbook)
        check(got == {member["id"]: (len(paid), len(paid) + 1, 2), owner["id"]: (len(paid), len(paid), 1)},
              "routes: the list works out who pays once per paid repeat, plus one account read for the payer's archived "
              "account (in-process)", (got, len(paid)))
        # paid from the wallet, and in a personal book: nobody's own account pays
        g, o, _, same = seen(RW)
        p = get(B).json()
        check(same and all("paid_by" in x and x["paid_by"] is None and x.get("paid_from_archived") is False
                           for x in (g, o, p)),
              "routes: a repeat paid from the wallet, and one in a personal book: paid_by null, paid_from_archived false",
              (same, g, o, p))
        # a new currency in one save, also while the account is archived: the wallet named with it takes the payment away
        r = patch(RB, {"currency": "mmk", "account_id": "family_wallet"}, mh)
        rb = row(RB)
        check(r.status_code == 200 and r.json()["currency"] == "mmk" and r.json().get("paid_from_archived") is False
              and r.json().get("paid_by") is None and rb["pay_from_account_id"] is None and rb["payer_user_id"] is None,
              "routes: the payer moves a repeat to a new currency and the wallet in one save, with the account archived",
              (r.status_code, r.text[:300], rb))
        db.sql("UPDATE repeats SET status = 'stopped' WHERE id = %s", RB)  # no more copies

        # ---- Review Focus 2: a paid repeat. M pays from KBZPay; only M changes it; an admin may not stop it while M is active
        RP = start({"frequency": "daily"}, 12, when=_noon(ftoday), headers=mh, account_id=kbz)
        check(row(RP) and row(RP)["payer_user_id"] == member["id"] and row(RP)["pay_from_account_id"] == kbz,
              "routes: setup, a repeat paid from the member's KBZPay account", row(RP))
        r = patch(RP, {"amount": 20}, mh)
        check(r.status_code == 200 and r.json()["amount"] == 20 and row(RP)["pay_from_account_id"] == kbz,
              "routes: the payer raises the amount (200)", (r.status_code, r.text[:200]))
        run(_job(fbook, ftomorrow))
        cp = _tx(f"{RP}:{ftomorrow:%Y%m%d}")
        legs = db.sql("SELECT id, type, account_id, amount FROM transactions WHERE move_id = %s",
                      f"{RP}:{ftomorrow:%Y%m%d}:move")
        out_leg = next((x for x in legs if x["type"] == "outflow"), {})
        check(bool(cp) and cp["amount"] == Decimal(20) and cp["paid_by_move_id"] == f"{cp['id']}:move"
              and out_leg.get("account_id") == kbz and out_leg.get("amount") == Decimal(20),
              "routes: Review Focus 2: the next copy is still paid from KBZPay, at the new amount (move and out-leg 20)",
              (cp, legs))
        r = patch(RP, {"amount": 5}, oh)
        ge = get(RP, oh).json()
        check(r.status_code == 403 and _code(r) == "not_allowed" and _msg(r) and row(RP)["amount"] == Decimal(20)
              and ge.get("can_change") is False and ge.get("can_stop") is False and ge.get("paid_from_account_id") is None
              and get(RP, mh).json().get("paid_from_account_id") == kbz,
              "routes: an admin's PATCH of a member's paid repeat is 403 not_allowed (the rights check runs before "
              "payer_only); their can_change and can_stop are false", (r.status_code, r.text[:200], ge))
        c.post(f"/api/accounts/{kbz}/archive", headers=member["h"])
        d2 = ftomorrow + timedelta(days=1)
        run(_job(fbook, d2))
        cp2 = _tx(f"{RP}:{d2:%Y%m%d}")
        check(bool(cp2) and cp2["paid_by_move_id"] is None and cp2["amount"] == Decimal(20),
              "routes: with KBZPay archived the next copy is wallet-only", cp2)
        r = stop(RP, oh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and row(RP)["status"] == "active",
              "routes: the admin may not stop an active member's paid repeat (403 not_allowed)", (r.status_code, r.text[:200]))
        r = stop(RP, mh)
        check(r.status_code == 200 and r.json()["status"] == "stopped",
              "routes: the member who set the paid repeat up may stop it (200)", (r.status_code, r.text[:200]))
        told = db.sql("SELECT user_id FROM notifications WHERE type = 'recurring_transaction_disabled' AND repeat_id = %s", RP)
        check([t_["user_id"] for t_ in told] == [member["id"]],
              "routes: the stop notice goes to the member who set the repeat up, not to the admin who stopped it", told)
        # ---- delete: as for changing, only the member who set it up; not in a read-only family
        RD = start({"frequency": "daily"}, 9, when=_noon(ftoday), headers=mh, for_whom=[om, mm])
        stop(RD, mh)
        r = delete(RD, oh)
        check(r.status_code == 403 and _code(r) == "not_allowed" and row(RD) and get(RD, oh).json()["can_delete"] is False
              and get(RD, mh).json()["can_delete"] is True,
              "routes: the owner deleting an active member's stopped repeat is 403 not_allowed; the member may",
              (r.status_code, r.text[:200]))
        set_plan_sql(owner["id"], "free")
        r, seen_ro = delete(RD, mh), get(RD, mh).json()
        set_plan_sql(owner["id"], "plus", in_days(30))
        check(r.status_code == 403 and _code(r) == "family_read_only" and row(RD) and seen_ro.get("can_delete") is False,
              "routes: in a read-only family nobody deletes a repeat (403 family_read_only)", (r.status_code, r.text[:200], seen_ro))
        r = delete(RD, mh)
        check(r.status_code == 200 and row(RD) is None and _tx(RD) and _tx(RD)["repeat_id"] is None
              and len(db.sql("SELECT 1 FROM transaction_beneficiaries WHERE transaction_id = %s", RD)) == 2,
              "routes: the member deletes it: 200, its entry stays and keeps who it was for", (r.status_code, r.text[:200]))

        # ---- the payer_only lock lasts only while the payment can still happen (moves.repeat_payer's rule)
        leaver = _person(c, tag, made, "Leaver")
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Leaver', 'account', 'member')", f"rp-{tag}-leaver", fam[0]["id"], leaver["id"])
        _hold_jobs(leaver["id"], fbook)
        lh = {**leaver["h"], "X-Book": "family"}
        lacc = c.post("/api/accounts", headers=leaver["h"], json={"name": "LCash", "kind": "cash", "currency": "usd",
                                                                  "opening_balance": 100}).json()["id"]
        kbz2 = c.post("/api/accounts", headers=member["h"], json={"name": "KBZPay 2", "kind": "mobile_wallet",
                                                                  "currency": "usd", "opening_balance": 100}).json()["id"]
        RL = start({"frequency": "daily"}, 6, when=_noon(ftoday), headers=lh, account_id=lacc)
        RD = start({"frequency": "daily"}, 7, when=_noon(ftoday), headers=mh, account_id=kbz2)
        check(row(RL) and row(RL)["payer_user_id"] == leaver["id"] and row(RL)["pay_from_account_id"] == lacc
              and row(RD) and row(RD)["payer_user_id"] == member["id"] and row(RD)["pay_from_account_id"] == kbz2,
              "routes: setup, two paid repeats (the leaver's and the member's)", (row(RL), row(RD)))
        # (c) regression guard: while the payer is a member and the account is there, an admin is still locked out
        r, g = patch(RD, {"amount": 9}, oh), get(RD, oh).json()
        check(r.status_code == 403 and _code(r) == "not_allowed" and g.get("can_change") is False
              and row(RD)["amount"] == Decimal(7) and row(RD)["payer_user_id"] == member["id"],
              "routes: while the payer is still a member with the account, an admin's PATCH is 403 not_allowed",
              (r.status_code, r.text[:200], g))
        # (a) the payer leaves the family: copies come from the wallet, so the owner and admins may change it
        lr = c.post("/api/family/leave", headers=leaver["h"])
        g = get(RL, oh).json()
        r = patch(RL, {"amount": 9}, oh)
        rl = row(RL)
        check(lr.status_code == 200 and g.get("can_change") is True and g.get("can_stop") is True and r.status_code == 200
              and r.json().get("can_change") is True and rl["amount"] == Decimal(9)
              and rl["payer_user_id"] is None and rl["pay_from_account_id"] is None,
              "routes: once the payer has left, an admin's GET has can_change and can_stop true and PATCH is 200, "
              "clearing the payer and the pay-from account", (lr.status_code, g, r.status_code, r.text[:200], rl))
        check("paid_by" in g and g["paid_by"] is None and g.get("paid_from_archived") is False,
              "routes: once the payer has left, nobody's own account pays: paid_by is null", g)
        listed = {i["id"]: i for i in c.get("/api/repeats", headers=oh).json().get("items", [])}
        check(listed.get(RL, {}).get("can_change") is True and listed.get(RL, {}).get("can_stop") is True
              and listed.get(RD, {}).get("can_change") is False and listed.get(RD, {}).get("can_stop") is False,
              "routes: the repeat list opens the left member's repeat to the owner and keeps the active member's locked",
              {k: (v.get("can_change"), v.get("can_stop")) for k, v in listed.items()})
        r = stop(RL, oh)
        check(r.status_code == 200 and r.json()["status"] == "stopped",
              "routes: once the setter has left, the owner may stop the repeat (200)", (r.status_code, r.text[:200]))
        # (a2) the setter has left, so the rights check passes: the old guard is what refuses an admin naming their own
        # account (only the one who set a repeat up can be its payer)
        leaver2 = _person(c, tag, made, "Leaver2")
        db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role) VALUES "
               "(%s, %s, %s, 'Leaver2', 'account', 'member')", f"rp-{tag}-leaver2", fam[0]["id"], leaver2["id"])
        _hold_jobs(leaver2["id"], fbook)
        RL2 = start({"frequency": "daily"}, 5, when=_noon(ftoday), headers={**leaver2["h"], "X-Book": "family"})
        lr2 = c.post("/api/family/leave", headers=leaver2["h"])
        r = patch(RL2, {"account_id": ocash}, oh)
        rl2 = row(RL2)
        check(RL2 and lr2.status_code == 200 and r.status_code == 403 and _code(r) == "not_allowed"
              and rl2["payer_user_id"] is None and rl2["pay_from_account_id"] is None and rl2["amount"] == Decimal(5),
              "routes: setter has left: an admin naming their own account is 403 not_allowed (the payer guard), "
              "repeat unchanged", (RL2, lr2.status_code, r.status_code, r.text[:200], rl2))
        # (b) the pay-from account is deleted (its first entry and payment go first, so it has no entries)
        d1 = c.delete(f"/api/transactions/{RD}", headers=mh)
        d2 = c.delete(f"/api/accounts/{kbz2}", headers=member["h"])
        mid = row(RD)
        g = get(RD, oh).json()
        r = patch(RD, {"amount": 9}, oh)
        check(d1.status_code == 200 and d2.status_code == 200 and mid["pay_from_account_id"] is None
              and mid["payer_user_id"] == member["id"] and g.get("can_change") is False
              and r.status_code == 403 and _code(r) == "not_allowed" and row(RD)["amount"] == Decimal(7),
              "routes: once the pay-from account is deleted the setter is still an active member: an admin's GET has "
              "can_change false and PATCH is 403 not_allowed", (d1.status_code, d2.status_code, d2.text[:200], mid, g,
                                                                r.status_code, r.text[:200]))
        r = patch(RD, {"amount": 9}, mh)
        rd = row(RD)
        check(r.status_code == 200 and rd["amount"] == Decimal(9) and rd["pay_from_account_id"] is None,
              "routes: ... and the member who set it up may change it (200)", (r.status_code, r.text[:200], rd))

        # ---- a read-only family: the setter may stop, not change
        set_plan_sql(owner["id"], "free")
        gm = get(RM, mh).json()
        r = patch(RM, {"amount": 13}, mh)
        check(gm.get("can_change") is False and gm.get("can_stop") is True and r.status_code == 403
              and _code(r) == "family_read_only" and row(RM)["amount"] == Decimal(12),
              "routes: read-only family: the setter's GET has can_change false and can_stop true; PATCH is 403 "
              "family_read_only", (gm, r.status_code, r.text[:200]))
        r = stop(RM, mh)
        check(r.status_code == 200 and r.json()["status"] == "stopped",
              "routes: read-only family: stop is 200 for the setter", (r.status_code, r.text[:200]))
        r = stop(RA, mh)
        check(r.status_code == 403 and _code(r) == "not_allowed",
              "routes: read-only family: stopping someone else's repeat is still 403 not_allowed", (r.status_code, r.text[:200]))
        set_plan_sql(owner["id"], "plus", in_days(30))

        # ---- a placeholder tagged only by a repeat can't be deleted
        ph, ph2 = f"rp-{tag}-ph", f"rp-{tag}-ph2"
        for pid in (ph, ph2):
            db.sql("INSERT INTO family_members (id, family_id, display_name, kind) VALUES (%s, %s, 'Kid', 'placeholder')",
                   pid, fam[0]["id"])
        RT = start({"frequency": "daily"}, 4, when=_noon(ftoday), headers=oh, for_whom=[ph])
        db.sql("DELETE FROM transaction_beneficiaries WHERE member_id = %s", ph)  # only the repeat is for ph now
        check(not db.sql("SELECT 1 FROM transaction_beneficiaries WHERE member_id = %s", ph)
              and db.sql("SELECT 1 FROM repeat_beneficiaries WHERE repeat_id = %s AND member_id = %s", RT, ph),
              "routes: setup, the placeholder has no entry tag left, only the repeat's")
        r = c.delete(f"/api/family/members/{ph}", headers=owner["h"])
        kept = db.sql("SELECT status FROM family_members WHERE id = %s", ph)
        check(r.status_code == 200 and bool(kept) and kept[0]["status"] == "former"
              and db.sql("SELECT 1 FROM repeat_beneficiaries WHERE repeat_id = %s AND member_id = %s", RT, ph),
              "routes: a placeholder only a repeat is for isn't deleted (it becomes former) and keeps its tag",
              (r.status_code, kept))
        r = c.delete(f"/api/family/members/{ph2}", headers=owner["h"])
        check(r.status_code == 200 and not db.sql("SELECT 1 FROM family_members WHERE id = %s", ph2),
              "routes: a placeholder nothing is tagged with is still deleted", (r.status_code, r.text[:200]))
    finally:
        os.chdir(cwd)
        for fam_id in families:
            db.sql("DELETE FROM families WHERE id = %s", fam_id)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)
        run(dispose_engine())
        loop.close()


def _p_state(repeat_id):
    """What a round trip must keep of a repeat: its status, pointer, schedule and the entries linked to it."""
    r = _repeat_row(repeat_id)
    keep = None if r is None else {k: r[k] for k in (
        "status", "stopped_on", "last_created_date", "starts_at", "frequency", "day_of_week", "day_of_month", "month",
        "day_of_year", "end_date", "amount", "book_id")}
    links = sorted(x["id"] for x in db.sql("SELECT id FROM transactions WHERE repeat_id = %s", repeat_id))
    return keep, links


def section_drop():
    import re
    import test_plans as t  # noqa: E402  (alembic helper)
    from plans_subscription_checks import head_revision  # noqa: E402

    head = head_revision()
    old_columns = {"recurrence_enabled", "recurrence_frequency", "recurrence_day_of_week", "recurrence_day_of_month",
                   "recurrence_month", "recurrence_day_of_year", "recurrence_end_date", "recurrence_last_created_date",
                   "parent_transaction_id"}
    left = old_columns & _columns("transactions")
    check(not left and not any(c.startswith("recurrence_") for c in _columns("transactions")),
          "drop: at head transactions has no recurrence_ column and no parent_transaction_id", sorted(left))
    leftovers = db.sql("SELECT conname FROM pg_constraint WHERE conname IN ('ck_transactions_recurrence_frequency', "
                       "'ck_transactions_recurrence_needs_frequency')") + db.sql(
        "SELECT indexname FROM pg_indexes WHERE indexname IN ('ix_transactions_parent_date', 'ix_transactions_recurring')")
    check(not leftovers, "drop: the two checks and two indexes on the old columns are gone", leftovers)
    backend = os.path.join(stubenv.BACKEND)
    hits = []
    for folder in (backend, os.path.join(backend, "sql")):
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    if re.search(r"recurrence_enabled", f.read()):
                        hits.append(name)
    check(not hits, "drop: no backend/*.py or backend/sql/*.py names recurrence_enabled", hits)

    p = SEED.get("P")
    if not p or _repeat_row(p) is None:
        check(False, "drop: the migrated repeat P is there (run the migration section first)", p)
        return
    before = _p_state(p)
    try:
        ok, out = t.alembic("downgrade", REV_BEFORE)
        check(ok, f"drop: downgrade from head to {REV_BEFORE} runs", out)
        if not ok:
            return
        cols = _columns("transactions")
        check(old_columns <= cols, "drop: the downgrade brings the old columns back", sorted(old_columns - cols))
        back = db.sql("SELECT recurrence_enabled, recurrence_frequency, recurrence_last_created_date "
                      "FROM transactions WHERE id = %s", p)
        check(back and back[0]["recurrence_frequency"] == before[0]["frequency"]
              and back[0]["recurrence_enabled"] is (before[0]["status"] == "active")
              and back[0]["recurrence_last_created_date"] == before[0]["last_created_date"],
              "drop: the downgrade's refill puts P's schedule and pointer back on its first entry", back)
        bad = db.sql("SELECT 1 AS x FROM information_schema.table_constraints WHERE table_name = 'transactions' "
                     "AND constraint_name = 'ck_transactions_recurrence_frequency'")
        check(bad, "drop: the downgrade re-adds the recurrence_frequency check")
        ix = db.sql("SELECT indexname FROM pg_indexes WHERE indexname IN ('ix_transactions_parent_date', "
                    "'ix_transactions_recurring')")
        check(len(ix) == 2, "drop: the downgrade re-adds both indexes", ix)
    finally:
        ok, out = t.alembic("upgrade", "head")
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "drop: the e2e database is left at head", out)
    after = _p_state(p)
    check(after == before, "drop: after the round trip P keeps its status, pointer, schedule and links", (before, after))


SECTIONS = {"migration": section_migration, "drop": section_drop, "job_and_writes": section_job_and_writes,
            "routes": section_routes}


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
