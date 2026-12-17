"""Entry races e2e (docs/superpowers/specs/2026-12-17-auth-codes-and-bill-race-design.md, part B). One function per
section, called from main(); name sections on the command line to run only those (all by default).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

An entry's payment link (paid_by_move_id) or account can change while a delete or an edit waits for the money lock. The
checks hold one request at a pause point (stubenv.arm_pause: a wrapper on moves.payer_move, which the delete and edit routes
call after reading the entry and before taking the lock, or one keyed by an account id on the account checks and the
set-balance read, or by a repeat id on a repeat copy's checks), send the competing request, release, and read the held
request's answer.

Sections:
  delete -- a delete re-checks the payment under the lock: the payer switched the bill to an own account or to the wallet
    meanwhile (the payment goes, or not, as the entry is then), and an admin's delete never takes a payment (Review Focus 1).
  edit -- an edit whose entry changed its payment link or account meanwhile is 409 entry_changed and writes nothing (EN and
    MY message; edit vs edit; currency; the personal book); a plain edit is 200.
  delete_twice -- a second delete of an entry is 404 "Transaction not found", also when the stale goal guard would refuse.
  accounts -- an entry edit / personal create / batch create re-checks its account under the money lock: the account's
    currency changed or the account deleted after the pre-lock check gives the existing 422, nothing is written.
  set_balance -- set-balance re-reads its account under the lock: currency changed meanwhile (the correction is in the fresh
    currency), account deleted (404 account_not_found).
  repeats -- a repeat's copy needs a usable account in the repeat's currency (D4), checked again under the lock (account
    switched meanwhile); a paid repeat's copy is paid from the wallet alone when the payer's account was archived/switched.
  archive -- archive and restore wait for the personal book's money lock; a create held after its check is refused once
    the account is archived; an archive of an account deleted meanwhile is 404 account_not_found.
  edit_amount -- an edit is judged against the entry as it is under the lock: the goal guard and a family payment made
    for an attach use the amount another edit left, not the one read before the lock.
  retry_limit -- in-process, a faked payer_move that flips every call: the delete tries 3 times, then 409 entry_changed.
  stress -- real concurrent requests: delete vs switch and switch vs switch, repeated; nothing is orphaned.
"""
import os
import sys
import time
import uuid
from datetime import datetime, time as day_time, timedelta
from concurrent.futures import ThreadPoolExecutor

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_family_deletions as fd  # noqa: E402  (_setup, _account, _entry, _fam, _records, _race; runs stubenv)
import stubenv  # noqa: E402

tf = fd.tf
db = tf.db
failures = 0

CHANGED_EN = "This entry was changed meanwhile. Reload it and try again."
CHANGED_MY = "ဤစာရင်းကို ဤအတောအတွင်း ပြောင်းလဲထားပါသည်။ ပြန်လည်ဖွင့်ပြီး ထပ်ကြိုးစားပါ။"


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""))


def _paused(method, path, headers, body=None):
    """Starts the request on its own thread; returns the Future of its response."""
    def go():
        with httpx.Client(base_url=tf.BASE, timeout=60) as cc:
            return cc.request(method, path, headers=headers, json=body)
    ex = ThreadPoolExecutor(1)
    fut = ex.submit(go)
    ex.shutdown(wait=False)
    return fut


def _orphans(user_id):
    """family_payment moves made by the user that no entry's paid_by_move_id points at."""
    return db.sql(
        "SELECT m.id FROM money_moves m WHERE m.kind = 'family_payment' AND m.created_by = %s "
        "AND NOT EXISTS (SELECT 1 FROM transactions t WHERE t.paid_by_move_id = m.id)", user_id)


def _legs(move_id):
    return db.sql("SELECT count(*) n FROM transactions WHERE move_id = %s", move_id)[0]["n"]


def _pause(c, name, bill, first, second):
    """Holds `first` at the pause point for `bill`, sends `second`, releases; returns (first's answer, second's answer)."""
    stubenv.arm_pause(bill)
    fut = _paused(*first)
    try:
        held = stubenv.wait_paused(bill)
        check(held, f"{name}: the first request is held at the pause point")
        second_answer = c.request(second[0], second[1], headers=second[2], json=second[3] if len(second) > 3 else None)
    finally:
        stubenv.release_pause()
    first_answer = fut.result(timeout=60)
    stubenv.clear_pause()
    return first_answer, second_answer


def _bill(c, u, **kw):
    r = fd._entry(c, u, amount=300, **kw)
    return r.json() if r.status_code == 200 else {}


def _tx(bill_id):
    rows = db.sql("SELECT * FROM transactions WHERE id = %s", bill_id)
    return rows[0] if rows else None


def _snap(book_id, bill_id):
    rows = fd._records(book_id, bill_id)
    return rows[0]["snapshot"] if rows else {}


def section_delete():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        mum, dad, mid, fbook = s["mum"], s["dad"], s["mid"], s["fbook"]
        check(bool(fbook and mid.get("dad")), "delete: setup, Mum's family with Dad", (fbook, mid))
        if not fbook:
            return
        a = fd._account(c, dad, f"A {tag}")["id"]

        # ---- the bill was wallet-paid when the delete read it; Dad switches it to his own account meanwhile
        bill = _bill(c, dad)["id"]
        d, p = _pause(c, "delete: switched to own", bill, ("DELETE", f"/api/transactions/{bill}", fd._fam(dad)),
                      ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": a}))
        move = p.json().get("paid_by_move_id") if p.status_code == 200 else None
        check(p.status_code == 200 and bool(move), "delete: switched to own: Dad's switch is 200 with a payment move",
              f"{p.status_code} {p.text[:200]}")
        check(d.status_code == 200, "delete: switched to own: the delete answers 200", f"{d.status_code} {d.text[:200]}")
        check(_tx(bill) is None and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", move)
              and _legs(move) == 0,
              "delete: switched to own: the bill, the payment move and its legs are gone")
        n = db.sql("SELECT count(*) n FROM transactions WHERE account_id = %s AND move_id IS NOT NULL", a)[0]["n"]
        check(n == 0, "delete: switched to own: nothing is left on Dad's account", n)
        snap = _snap(fbook, bill)
        check(snap.get("payment_removed") is True and snap.get("paid_by") == {"member_id": mid["dad"]},
              "delete: switched to own: the record says payment_removed and paid_by Dad", snap)
        check(_orphans(dad["id"]) == [], "delete: switched to own: no orphaned payment move", _orphans(dad["id"]))

        # ---- the bill was paid from A when the delete read it; Dad switches it to the wallet meanwhile
        bill = _bill(c, dad, account_id=a)
        m1 = bill.get("paid_by_move_id")
        bill = bill.get("id")
        check(bool(m1), "delete: switched to the wallet: Dad's bill is paid from his account", m1)
        d, p = _pause(c, "delete: switched to the wallet", bill, ("DELETE", f"/api/transactions/{bill}", fd._fam(dad)),
                      ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": "family_wallet"}))
        check(p.status_code == 200, "delete: switched to the wallet: Dad's switch is 200", f"{p.status_code} {p.text[:200]}")
        check(d.status_code == 200, "delete: switched to the wallet: the delete answers 200", f"{d.status_code} {d.text[:200]}")
        check(_tx(bill) is None and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", m1),
              "delete: switched to the wallet: the bill is gone and no payment move M1 remains")
        snap = _snap(fbook, bill)
        check(snap.get("payment_removed") is False and snap.get("paid_by") is None,
              "delete: switched to the wallet: the record says payment_removed false and no payer", snap)

        # ---- Review Focus 1: an admin's delete while the payer switches to their own account
        bill = _bill(c, dad)["id"]
        d, p = _pause(c, "delete: admin", bill, ("DELETE", f"/api/transactions/{bill}", fd._fam(mum)),
                      ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": a}))
        move = p.json().get("paid_by_move_id") if p.status_code == 200 else None
        check(p.status_code == 200 and bool(move), "delete: admin: Dad's switch is 200 with a payment move",
              f"{p.status_code} {p.text[:200]}")
        check(d.status_code == 200, "delete: admin: Mum's delete answers 200 (no retry, no 409)", f"{d.status_code} {d.text[:200]}")
        check(_tx(bill) is None and bool(db.sql("SELECT 1 FROM money_moves WHERE id = %s", move)) and _legs(move) == 2,
              "delete: admin: the bill is gone and the payment move stays with both legs", _legs(move) if move else None)
        snap = _snap(fbook, bill)
        check(snap.get("payment_removed") is False and snap.get("paid_by") == {"member_id": mid["dad"]},
              "delete: admin: the record says payment_removed false and paid_by Dad", snap)
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def section_edit():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        mum, dad, fbook = s["mum"], s["dad"], s["fbook"]
        check(bool(fbook), "edit: setup, Mum's family with Dad", fbook)
        if not fbook:
            return
        a, b = fd._account(c, dad, f"A {tag}")["id"], fd._account(c, dad, f"B {tag}")["id"]

        def changed(r, message=CHANGED_EN):
            return r.status_code == 409 and r.json().get("detail") == {"code": "entry_changed", "message": message}

        # ---- edit vs edit
        bill = _bill(c, dad)["id"]
        e1, e2 = _pause(c, "edit: edit vs edit", bill, ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": a}),
                        ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": b}))
        m2 = e2.json().get("paid_by_move_id") if e2.status_code == 200 else None
        check(e2.status_code == 200 and bool(m2), "edit: edit vs edit: the second edit is 200 (M2)", f"{e2.status_code} {e2.text[:200]}")
        check(changed(e1), "edit: edit vs edit: the held edit is 409 entry_changed with the message", f"{e1.status_code} {e1.text[:300]}")
        row = _tx(bill)
        moves = {r["move_id"] for r in db.sql("SELECT DISTINCT move_id FROM transactions WHERE account_id IN (%s, %s) "
                                               "AND move_id IS NOT NULL", a, b)}
        out_leg = db.sql("SELECT account_id FROM transactions WHERE move_id = %s AND type = 'outflow'", m2) if m2 else []
        on_a = db.sql("SELECT count(*) n FROM transactions WHERE account_id = %s AND move_id IS NOT NULL", a)[0]["n"]
        check(row and row["paid_by_move_id"] == m2 and moves == {m2} and out_leg and out_leg[0]["account_id"] == b and on_a == 0,
              "edit: edit vs edit: the bill is paid by M2 alone, its out-leg is on B and A has no legs",
              (row and row["paid_by_move_id"], moves, out_leg, on_a))
        check(_orphans(dad["id"]) == [], "edit: edit vs edit: no orphaned payment move", _orphans(dad["id"]))

        # ---- Review Focus 5 (server): a Myanmar-language person; a sync loses to a switch to the wallet
        r = c.put("/api/auth/language", headers=dad["h"], json={"language": "my"})
        check(r.status_code == 200, "edit: Dad's language is Myanmar", f"{r.status_code} {r.text[:200]}")
        try:
            bill = _bill(c, dad, account_id=a)
            m1 = bill.get("paid_by_move_id")
            bill = bill.get("id")
            e1, e2 = _pause(c, "edit: sync vs wallet", bill, ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"amount": 999}),
                            ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": "family_wallet"}))
            check(e2.status_code == 200, "edit: sync vs wallet: the switch to the wallet is 200", f"{e2.status_code} {e2.text[:200]}")
            check(changed(e1, CHANGED_MY), "edit: sync vs wallet: the held edit is 409 entry_changed with the Myanmar message",
                  f"{e1.status_code} {e1.text[:300]}")
            row = _tx(bill)
            check(row and float(row["amount"]) == 300 and row["paid_by_move_id"] is None
                  and not db.sql("SELECT 1 FROM money_moves WHERE id = %s", m1),
                  "edit: sync vs wallet: the amount stays 300, nothing pays the bill and M1 is gone",
                  (row and (row["amount"], row["paid_by_move_id"]), m1))
        finally:
            c.put("/api/auth/language", headers=dad["h"], json={"language": "en"})

        # ---- the account changed (its currency)
        bill = _bill(c, dad)["id"]
        e1, e2 = _pause(c, "edit: currency", bill, ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"amount": 999}),
                        ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"currency": "usd"}))
        check(e2.status_code == 200, "edit: currency: the change to USD is 200", f"{e2.status_code} {e2.text[:200]}")
        check(changed(e1), "edit: currency: the held edit is 409 entry_changed", f"{e1.status_code} {e1.text[:300]}")
        row = _tx(bill)
        usd_wallet = fd._wallet(c, dad, "usd")[0]
        check(row and row["currency"] == "usd" and float(row["amount"]) == 300 and usd_wallet and row["account_id"] == usd_wallet,
              "edit: currency: the bill is USD with amount 300 on the USD wallet", row and (row["currency"], row["amount"], row["account_id"]))

        # ---- the personal book
        p1, p2 = fd._account(c, mum, f"P1 {tag}")["id"], fd._account(c, mum, f"P2 {tag}")["id"]
        r = fd._entry(c, mum, family=False, amount=50, account_id=p1)
        pid = r.json().get("id") if r.status_code == 200 else None
        check(bool(pid), "edit: Mum's personal entry on P1", f"{r.status_code} {r.text[:200]}")
        e1, e2 = _pause(c, "edit: personal book", pid, ("PUT", f"/api/transactions/{pid}", mum["h"], {"amount": 5}),
                        ("PUT", f"/api/transactions/{pid}", mum["h"], {"account_id": p2}))
        check(e2.status_code == 200, "edit: personal book: the move to P2 is 200", f"{e2.status_code} {e2.text[:200]}")
        check(changed(e1), "edit: personal book: the held edit is 409 entry_changed", f"{e1.status_code} {e1.text[:300]}")
        row = _tx(pid)
        check(row and float(row["amount"]) == 50 and row["account_id"] == p2,
              "edit: personal book: the entry keeps its amount and is on P2", row and (row["amount"], row["account_id"]))

        # ---- nothing changed meanwhile
        bill = _bill(c, dad)["id"]
        r = c.put(f"/api/transactions/{bill}", headers=fd._fam(dad), json={"amount": 301})
        check(r.status_code == 200 and float(r.json().get("amount", 0)) == 301,
              "edit: nothing changed meanwhile: a plain edit is 200 with the new amount", f"{r.status_code} {r.text[:200]}")
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def _day_body(**kw):
    return {"type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "date": fd._day(),
            "amount": 100, "currency": "mmk"} | kw


def section_delete_twice():
    """A second delete of an entry answers 404 "Transaction not found" (never 500 or 400)."""
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        mum, dad, fbook = s["mum"], s["dad"], s["fbook"]
        check(bool(fbook), "delete_twice: setup, Mum's family with Dad", fbook)
        if not fbook:
            return

        def gone(r):
            return r.status_code == 404 and r.json().get("detail") == "Transaction not found"

        # ---- a family bill: the first delete is held after its first read; the second one runs; the first then finds it gone
        bill = _bill(c, dad)["id"]
        d1, d2 = _pause(c, "delete_twice: bill", bill, ("DELETE", f"/api/transactions/{bill}", fd._fam(dad)),
                        ("DELETE", f"/api/transactions/{bill}", fd._fam(dad)))
        check(d2.status_code == 200, "delete_twice: bill: the delete that ran first is 200", f"{d2.status_code} {d2.text[:200]}")
        check(gone(d1), "delete_twice: bill: the delete that found it gone is 404 Transaction not found",
              f"{d1.status_code} {d1.text[:200]}")
        check(len(fd._records(fbook, bill)) == 1, "delete_twice: bill: exactly one deletion record", len(fd._records(fbook, bill)))

        # ---- the entry is gone before the request reads it
        r = c.delete(f"/api/transactions/{bill}", headers=fd._fam(dad))
        check(gone(r), "delete_twice: bill: a later delete is 404 Transaction not found", f"{r.status_code} {r.text[:200]}")

        # ---- an income entry whose amount money is allocated to goals around: the stale goal guard used to answer 400
        first = fd._entry(c, mum, family=False, type="inflow", main_category="Employment Income", sub_category="Salary", amount=1000)
        second = fd._entry(c, mum, family=False, type="inflow", main_category="Employment Income", sub_category="Salary", amount=500)
        check(first.status_code == 200 and second.status_code == 200, "delete_twice: Mum's two income entries",
              f"{first.status_code} {first.text[:200]} {second.status_code} {second.text[:200]}")
        goal = c.post("/api/goals", headers=mum["h"], json={"name": f"Pot {tag}", "target_amount": 5000, "goal_type": "savings",
                                                              "initial_contribution": 500, "currency": "mmk"})
        check(goal.status_code == 200, "delete_twice: income: 500 is put into a goal", f"{goal.status_code} {goal.text[:200]}")
        income = first.json().get("id")
        d1, d2 = _pause(c, "delete_twice: income", income, ("DELETE", f"/api/transactions/{income}", mum["h"]),
                        ("DELETE", f"/api/transactions/{income}", mum["h"]))
        check(d2.status_code == 200, "delete_twice: income: the delete that ran first is 200", f"{d2.status_code} {d2.text[:200]}")
        check(gone(d1), "delete_twice: income: the delete that found it gone is 404, not 400 or 500",
              f"{d1.status_code} {d1.text[:200]}")
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def section_accounts():
    """An entry written onto an account re-checks that account under the book's money lock (edit, create, batch create): the
    account's currency changed or the account deleted after the pre-lock check gives the existing refusal, nothing written."""
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        mum = s["mum"]
        check(bool(s["fbook"]), "accounts: setup", s["fbook"])
        h = mum["h"]
        x = fd._account(c, mum, f"X {tag}")["id"]

        def refused(r, code):
            d = r.json().get("detail") if r.status_code == 422 else None
            return isinstance(d, dict) and d.get("code") == code

        def on(account_id):
            return db.sql("SELECT count(*) n FROM transactions WHERE account_id = %s", account_id)[0]["n"]

        for how, change, code in (("currency changed", lambda y: c.patch(f"/api/accounts/{y}", headers=h, json={"currency": "usd"}),
                                   "account_currency_mismatch"),
                                  ("deleted", lambda y: c.delete(f"/api/accounts/{y}", headers=h), "account_invalid")):
            # ---- R1: an edit that moves an entry to account Y
            y = fd._account(c, mum, f"Y1 {how} {tag}")["id"]
            pid = fd._entry(c, mum, family=False, amount=50, account_id=x).json().get("id")
            stubenv.arm_pause(y)
            fut = _paused("PUT", f"/api/transactions/{pid}", h, {"account_id": y})
            try:
                check(stubenv.wait_paused(y), f"accounts: edit, Y {how}: the edit is held after its account check")
                r = change(y)
                check(r.status_code in (200, 204), f"accounts: edit, Y {how}: the account change is {r.status_code}", r.text[:200])
            finally:
                stubenv.release_pause()
            e = fut.result(timeout=60)
            stubenv.clear_pause()
            row = _tx(pid)
            check(refused(e, code), f"accounts: edit, Y {how}: the edit is refused 422 {code}", f"{e.status_code} {e.text[:200]}")
            check(bool(row) and row["account_id"] == x and on(y) == 0,
                  f"accounts: edit, Y {how}: the entry stays on X and Y has none", row and (row["account_id"], on(y)))

            # ---- R2: a personal create on account Y
            y = fd._account(c, mum, f"Y2 {how} {tag}")["id"]
            stubenv.arm_pause(y)
            fut = _paused("POST", "/api/transactions", h, _day_body(account_id=y))
            try:
                check(stubenv.wait_paused(y), f"accounts: create, Y {how}: the create is held after its account check")
                r = change(y)
                check(r.status_code in (200, 204), f"accounts: create, Y {how}: the account change is {r.status_code}", r.text[:200])
            finally:
                stubenv.release_pause()
            e = fut.result(timeout=60)
            stubenv.clear_pause()
            check(refused(e, code), f"accounts: create, Y {how}: the create is refused 422 {code}", f"{e.status_code} {e.text[:200]}")
            check(on(y) == 0, f"accounts: create, Y {how}: no entry is written on Y", on(y))

            # ---- R3: a batch create on account Y
            y = fd._account(c, mum, f"Y3 {how} {tag}")["id"]
            stubenv.arm_pause(y)
            fut = _paused("POST", "/api/transactions/batch-create", h, {"transactions": [_day_body(account_id=y)]})
            try:
                check(stubenv.wait_paused(y), f"accounts: batch, Y {how}: the batch is held after its account check")
                r = change(y)
                check(r.status_code in (200, 204), f"accounts: batch, Y {how}: the account change is {r.status_code}", r.text[:200])
            finally:
                stubenv.release_pause()
            e = fut.result(timeout=60)
            stubenv.clear_pause()
            check(refused(e, code), f"accounts: batch, Y {how}: the batch is refused 422 {code}", f"{e.status_code} {e.text[:200]}")
            check(on(y) == 0, f"accounts: batch, Y {how}: nothing is written on Y", on(y))
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def section_set_balance():
    """Set-balance re-reads its account under the money lock: the account's currency changed meanwhile (the correction is in
    the account's fresh currency) or the account deleted (404 account_not_found); never a correction in the old currency."""
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        h = s["mum"]["h"]
        check(bool(s["fbook"]), "set_balance: setup", s["fbook"])
        for how in ("currency changed", "deleted"):
            y = fd._account(c, s["mum"], f"Y {how} {tag}")["id"]
            stubenv.arm_pause(y)
            fut = _paused("POST", f"/api/accounts/{y}/set-balance", h, {"balance": 500})
            try:
                check(stubenv.wait_paused(y), f"set_balance: Y {how}: the request is held after its account read")
                r = (c.patch(f"/api/accounts/{y}", headers=h, json={"currency": "usd"}) if how == "currency changed"
                     else c.delete(f"/api/accounts/{y}", headers=h))
                check(r.status_code == 200, f"set_balance: Y {how}: the account change is {r.status_code}", r.text[:200])
            finally:
                stubenv.release_pause()
            e = fut.result(timeout=60)
            stubenv.clear_pause()
            rows = db.sql("SELECT t.currency, a.currency AS account_currency FROM transactions t JOIN accounts a "
                          "ON a.id = t.account_id WHERE t.account_id = %s", y)
            if how == "deleted":
                d = e.json().get("detail") if e.status_code == 404 else None
                check(isinstance(d, dict) and d.get("code") == "account_not_found",
                      "set_balance: Y deleted: the request is 404 account_not_found", f"{e.status_code} {e.text[:200]}")
                check(db.sql("SELECT 1 FROM accounts WHERE id = %s", y) == [], "set_balance: Y deleted: the account is gone")
            else:
                check(e.status_code == 200 and len(rows) == 1 and rows[0]["currency"] == rows[0]["account_currency"] == "usd",
                      "set_balance: Y currency changed: the correction is in the account's fresh currency (usd)",
                      (e.status_code, e.text[:200], rows))
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def _hold_jobs(person, book):
    """Hold the stub's 15-minute local-jobs tick for this person and book on the days around today (as test_repeats), so
    only this section's own runs make copies."""
    import local_jobs
    today = datetime.now().date()
    for job in local_jobs.LOCAL_JOBS:
        for offset in (-2, -1, 0, 1, 2):
            db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, done_at) VALUES (%s, %s, %s, now()) "
                   "ON CONFLICT DO NOTHING", job.id, person if job.subject == "person" else book,
                   today + timedelta(days=offset))


def _book_today(book_id):
    async def go():
        from tz_utils import local_today
        from user_zones import book_zone
        return local_today(await book_zone(book_id))
    return tf._backend_async(go)


def _run_job(book_id, day):
    """The book's repeats run (the recurring_transactions local job) as if the book's today were `day`, in this process."""
    async def go():
        import recurring_transaction_service as rts
        from user_zones import book_zone
        stubenv.patch_loaded_modules()
        return await rts.recurring_for_book(book_id, day, await book_zone(book_id))
    return tf._backend_async(go)


def _job_started(book_id, day):
    """Starts the run on its own thread (so a pause point can hold it); returns its Future."""
    ex = ThreadPoolExecutor(1)
    fut = ex.submit(_run_job, book_id, day)
    ex.shutdown(wait=False)
    return fut


def _new_repeat(c, headers, today, **kw):
    """A daily repeat started by an entry dated `today`: (the repeat's id, the response)."""
    body = {"type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "amount": 30,
            "currency": "mmk", "date": datetime.combine(today, day_time(10, 30)).isoformat(),
            "recurrence": {"enabled": True, "config": {"frequency": "daily"}}} | kw
    r = c.post("/api/transactions", headers=headers, json=body)
    return (r.json().get("id") if r.status_code == 200 else None), r


def section_repeats():
    """A repeat's copies go on its account only while it is usable (exists, not archived, in the repeat's currency), checked
    again under the book's money lock; a paid repeat's copy re-reads the payer's account under the locks and is paid from
    the wallet alone when that account is gone, archived or in another currency by then."""
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    cwd = os.getcwd()
    try:
        os.chdir(stubenv.BACKEND)
        s = fd._setup(c, tag, made)
        mum, fbook = s["mum"], s["fbook"]
        h = mum["h"]
        check(bool(fbook), "repeats: setup, Mum's family", fbook)
        if not fbook:
            return
        pbook = db.sql("SELECT id FROM books WHERE person_id = %s", mum["id"])[0]["id"]
        _hold_jobs(mum["id"], pbook)
        _hold_jobs(mum["id"], fbook)
        today, ftoday = _book_today(pbook), _book_today(fbook)
        tomorrow, ftomorrow = today + timedelta(days=1), ftoday + timedelta(days=1)
        fd._account(c, mum, f"Other {tag}")  # a second mmk account, so the default account is not Y

        def copy_of(repeat_id, day):
            rows = db.sql("SELECT * FROM transactions WHERE id = %s", f"{repeat_id}:{day:%Y%m%d}")
            return rows[0] if rows else None

        # ---- D4 (no race): the repeat's account was switched to another currency after its entries were gone
        y = fd._account(c, mum, f"Y plain {tag}")["id"]
        rid, r = _new_repeat(c, h, today, account_id=y)
        check(bool(rid), "repeats: a repeat started on Y", f"{r.status_code} {r.text[:200]}")
        c.delete(f"/api/transactions/{rid}", headers=h)
        r = c.patch(f"/api/accounts/{y}", headers=h, json={"currency": "usd"})
        check(r.status_code == 200, "repeats: Y (no entries left) is switched to usd", f"{r.status_code} {r.text[:200]}")
        _run_job(pbook, tomorrow)
        cp = copy_of(rid, tomorrow)
        on = db.sql("SELECT currency FROM accounts WHERE id = %s", cp["account_id"]) if cp else []
        check(bool(cp) and cp["account_id"] != y and on and on[0]["currency"] == "mmk",
              "repeats: its next copy (mmk) goes on a default mmk account, not on Y (now usd)", cp and cp["account_id"])

        # ---- R5 (race): the copy is held after its account check; Y's currency changes; the copy must not land on Y
        y = fd._account(c, mum, f"Y race {tag}")["id"]
        rid, r = _new_repeat(c, h, today, account_id=y)
        c.delete(f"/api/transactions/{rid}", headers=h)
        stubenv.arm_pause(rid)
        fut = _job_started(pbook, tomorrow)
        try:
            check(stubenv.wait_paused(rid), "repeats: race: the run is held after its account check")
            r = c.patch(f"/api/accounts/{y}", headers=h, json={"currency": "usd"})
            check(r.status_code == 200, f"repeats: race: Y is switched to usd meanwhile ({r.status_code})", r.text[:200])
        finally:
            stubenv.release_pause()
        fut.result(timeout=90)
        stubenv.clear_pause()
        cp = copy_of(rid, tomorrow)
        check(bool(cp) and cp["account_id"] != y,
              "repeats: race: the copy is made, on a default account and not on Y", cp and cp["account_id"])
        check(db.sql("SELECT count(*) n FROM transactions WHERE account_id = %s", y)[0]["n"] == 0,
              "repeats: race: nothing is on Y")

        # ---- R6 (race): a paid repeat's copy; the payer's account is archived / switched after repeat_payer read it
        for how in ("archived", "currency changed"):
            y = fd._account(c, mum, f"Y paid {how} {tag}", opening=1000)["id"]
            rid, r = _new_repeat(c, fd._fam(mum), ftoday, account_id=y)
            check(bool(rid) and bool(r.json().get("paid_by_move_id")), f"repeats: paid, Y {how}: a bill paid from Y starts a repeat",
                  f"{r.status_code} {r.text[:200]}")
            if how == "currency changed":  # Y needs no entries to change currency: delete the first bill (and its payment)
                d = c.delete(f"/api/transactions/{rid}", headers=fd._fam(mum))
                check(d.status_code == 200, "repeats: paid, Y currency changed: the first bill is deleted", d.text[:200])
            stubenv.arm_pause(rid, skip=1)  # the first call with this key is the plain account check; hold repeat_payer
            fut = _job_started(fbook, ftomorrow)
            try:
                check(stubenv.wait_paused(rid), f"repeats: paid, Y {how}: the run is held after repeat_payer read Y")
                r = (c.post(f"/api/accounts/{y}/archive", headers=h) if how == "archived"
                     else c.patch(f"/api/accounts/{y}", headers=h, json={"currency": "usd"}))
                check(r.status_code == 200, f"repeats: paid, Y {how}: the account change is {r.status_code}", r.text[:200])
            finally:
                stubenv.release_pause()
            fut.result(timeout=90)
            stubenv.clear_pause()
            cp = copy_of(rid, ftomorrow)
            legs = db.sql("SELECT count(*) n FROM transactions WHERE move_id = %s", f"{rid}:{ftomorrow:%Y%m%d}:move")[0]["n"]
            on_y = db.sql("SELECT count(*) n FROM transactions WHERE account_id = %s", y)[0]["n"]
            expect_on_y = 1 if how == "archived" else 0  # the first bill's out-leg stays on an archived Y
            check(bool(cp) and cp["paid_by_move_id"] is None and legs == 0,
                  f"repeats: paid, Y {how}: the copy is made without a payment (wallet only)", cp and cp["paid_by_move_id"])
            check(on_y == expect_on_y, f"repeats: paid, Y {how}: no new leg on Y", on_y)
    finally:
        os.chdir(cwd)
        stubenv.clear_pause()
        tf._cleanup_people(made)


def section_archive():
    """Archive and restore take the personal book's money lock: a create held after its account check is refused once the
    account is archived, and an archive waits for a create that is inside its lock."""
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        h = s["mum"]["h"]
        check(bool(s["fbook"]), "archive: setup", s["fbook"])

        def on(account_id):
            return db.sql("SELECT count(*) n FROM transactions WHERE account_id = %s", account_id)[0]["n"]

        # ---- a create held after its account check; the account is archived; release
        y = fd._account(c, s["mum"], f"Y1 {tag}")["id"]
        stubenv.arm_pause(y)
        fut = _paused("POST", "/api/transactions", h, _day_body(account_id=y))
        try:
            check(stubenv.wait_paused(y), "archive: the create is held after its account check")
            r = c.post(f"/api/accounts/{y}/archive", headers=h)
            check(r.status_code == 200, f"archive: the archive is {r.status_code}", r.text[:200])
        finally:
            stubenv.release_pause()
        e = fut.result(timeout=60)
        stubenv.clear_pause()
        d = e.json().get("detail") if e.status_code == 422 else None
        check(isinstance(d, dict) and d.get("code") == "account_archived",
              "archive: the create is refused 422 account_archived", f"{e.status_code} {e.text[:200]}")
        check(on(y) == 0, "archive: no entry is written on the archived account", on(y))

        # ---- a create held inside its lock (after its re-check): the archive of its account and the restore of another
        # account wait for it (the restore is checked on an account archived before, the create goes on a usable one)
        z = fd._account(c, s["mum"], f"Z {tag}")["id"]
        c.post(f"/api/accounts/{z}/archive", headers=h)
        for how in ("archive", "restore"):
            y = fd._account(c, s["mum"], f"Y2 {how} {tag}")["id"]
            moved = y if how == "archive" else z  # the account the competing request changes
            stubenv.arm_pause(y, skip=1)
            fut = _paused("POST", "/api/transactions", h, _day_body(account_id=y))
            other = None
            try:
                check(stubenv.wait_paused(y), f"archive: {how}: the create is held inside its lock")
                other = _paused("POST", f"/api/accounts/{moved}/{how}", h)
                time.sleep(1.0)
                still = db.sql("SELECT archived_at IS NOT NULL AS archived FROM accounts WHERE id = %s", moved)[0]["archived"]
                check(not other.done() and still == (how == "restore"),
                      f"archive: {how}: the {how} waits for the create's lock and has not changed the account yet", (other.done(), still))
            finally:
                stubenv.release_pause()
            e = fut.result(timeout=60)
            a = other.result(timeout=60) if other else None
            stubenv.clear_pause()
            check(e.status_code == 200 and on(y) == 1, f"archive: {how}: the create is 200 and written",
                  f"{e.status_code} {e.text[:200]}")
            check(a is not None and a.status_code == 200, f"archive: {how}: the {how} is 200 after it",
                  a and f"{a.status_code} {a.text[:200]}")

        # ---- an archive / restore held after its ownership check; the account is deleted meanwhile
        for how in ("archive", "restore"):
            y = fd._account(c, s["mum"], f"Y3 {how} {tag}")["id"]
            if how == "restore":
                c.post(f"/api/accounts/{y}/archive", headers=h)
            stubenv.arm_pause(y)
            fut = _paused("POST", f"/api/accounts/{y}/{how}", h)
            try:
                check(stubenv.wait_paused(y), f"archive: {how} of a deleted account: held after its ownership check")
                r = c.delete(f"/api/accounts/{y}", headers=h)
                check(r.status_code in (200, 204), f"archive: {how} of a deleted account: the delete is {r.status_code}", r.text[:200])
            finally:
                stubenv.release_pause()
            e = fut.result(timeout=60)
            stubenv.clear_pause()
            d = e.json().get("detail") if e.status_code == 404 else None
            check(isinstance(d, dict) and d.get("code") == "account_not_found",
                  f"archive: {how} of a deleted account: 404 account_not_found, not 500", f"{e.status_code} {e.text[:200]}")
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def section_edit_amount():
    """Two edits of one entry: the one that waited for the lock judges its change against the entry as the other left it."""
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        mum, dad, fbook = s["mum"], s["dad"], s["fbook"]
        check(bool(fbook), "edit_amount: setup, Mum's family with Dad", fbook)
        if not fbook:
            return

        # ---- the goal guard: income 500 with 400 in a goal; A raises it to 1500, B (read 500) lowers it to 100
        r = fd._entry(c, mum, family=False, type="inflow", main_category="Employment Income", sub_category="Salary", amount=500)
        income = r.json().get("id") if r.status_code == 200 else None
        check(bool(income), "edit_amount: Mum's income entry of 500", f"{r.status_code} {r.text[:200]}")
        goal = c.post("/api/goals", headers=mum["h"], json={"name": f"Pot {tag}", "target_amount": 5000, "goal_type": "savings",
                                                              "initial_contribution": 400, "currency": "mmk"})
        check(goal.status_code == 200, "edit_amount: 400 is put into a goal", f"{goal.status_code} {goal.text[:200]}")
        b, a = _pause(c, "edit_amount: goal guard", income, ("PUT", f"/api/transactions/{income}", mum["h"], {"amount": 100}),
                      ("PUT", f"/api/transactions/{income}", mum["h"], {"amount": 1500}))
        check(a.status_code == 200, "edit_amount: goal guard: the raise to 1500 is 200", f"{a.status_code} {a.text[:200]}")
        row = _tx(income)
        check(b.status_code == 400 and "negative" in str(b.json().get("detail")),
              "edit_amount: goal guard: the held lowering to 100 is refused 400 (it would leave the goal uncovered)",
              f"{b.status_code} {b.text[:200]}")
        check(row and float(row["amount"]) == 1500, "edit_amount: goal guard: the entry stays at 1500", row and row["amount"])

        # ---- a wallet-paid bill switched to Dad's own account (held) while the amount is changed to 999
        acct = fd._account(c, dad, f"A {tag}")["id"]
        bill = _bill(c, dad)["id"]
        b, a = _pause(c, "edit_amount: attach", bill, ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"account_id": acct}),
                      ("PUT", f"/api/transactions/{bill}", fd._fam(dad), {"amount": 999}))
        check(a.status_code == 200, "edit_amount: attach: the amount change is 200", f"{a.status_code} {a.text[:200]}")
        move = b.json().get("paid_by_move_id") if b.status_code == 200 else None
        check(b.status_code == 200 and bool(move), "edit_amount: attach: the held switch is 200 with a payment move",
              f"{b.status_code} {b.text[:200]}")
        legs = db.sql("SELECT amount FROM transactions WHERE move_id = %s", move) if move else []
        row = _tx(bill)
        check(row and float(row["amount"]) == 999 and len(legs) == 2 and all(float(x["amount"]) == 999 for x in legs),
              "edit_amount: attach: the bill and both legs of its payment are 999",
              (row and row["amount"], [x["amount"] for x in legs]))
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


def section_retry_limit():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        dad, fbook = s["dad"], s["fbook"]
        check(bool(fbook), "retry_limit: setup, Mum's family with Dad", fbook)
        if not fbook:
            return
        bill = _bill(c, dad)["id"]

        async def run():
            from fastapi import BackgroundTasks, HTTPException
            from families.book import get_book
            import moves
            import transaction_routes
            calls = []

            async def flipping(book, entry):
                calls.append(entry.get("_id"))
                return None if len(calls) % 2 == 1 else {"_id": "fake-move", "created_by": dad["id"]}

            real = moves.payer_move
            moves.payer_move = flipping
            try:
                book = await get_book(current_user=await tf._person_with_book(dad["id"]), x_book="family")
                try:
                    await transaction_routes.delete_transaction(background_tasks=BackgroundTasks(), transaction_id=bill,
                                                                book=book)
                except HTTPException as e:
                    return e.status_code, e.detail, len(calls)
                return None, None, len(calls)
            finally:
                moves.payer_move = real
        status, detail, calls = tf._backend_async(run)
        check(status == 409 and isinstance(detail, dict) and detail.get("code") == "entry_changed",
              "retry_limit: the delete gives up with 409 entry_changed", (status, detail))
        check(calls == 6, "retry_limit: payer_move was called 6 times (3 tries, before and under the lock)", calls)
        check(_tx(bill) is not None and not fd._records(fbook, bill),
              "retry_limit: the bill still exists and has no record")

        async def texts():
            from notification_service import translate
            return translate("family_entry_changed_msg", "en"), translate("family_entry_changed_msg", "my")
        en, my = tf._backend_async(texts)
        check(en == CHANGED_EN and my == CHANGED_MY, "retry_limit: family_entry_changed_msg in English and Myanmar", (en, my))
    finally:
        tf._cleanup_people(made)


def section_stress():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        s = fd._setup(c, tag, made)
        dad, fbook = s["dad"], s["fbook"]
        check(bool(fbook), "stress: setup, Mum's family with Dad", fbook)
        if not fbook:
            return
        a, b = fd._account(c, dad, f"A {tag}")["id"], fd._account(c, dad, f"B {tag}")["id"]
        h = fd._fam(dad)

        for n in range(5):
            bill = _bill(c, dad)["id"]
            got = fd._race(("DELETE", f"/api/transactions/{bill}", h), ("PUT", f"/api/transactions/{bill}", h, {"account_id": a}))
            codes = [x.status_code for x in got]
            check(codes[0] == 200 and codes[1] in (200, 404) and _tx(bill) is None and _orphans(dad["id"]) == [],
                  f"stress: delete vs switch (round {n + 1}): the delete is 200, the switch 200 or 404, nothing orphaned",
                  (codes, _orphans(dad["id"])))

        for n in range(5):
            bill = _bill(c, dad)["id"]
            before = db.sql("SELECT count(*) n FROM money_moves WHERE kind = 'family_payment' AND created_by = %s",
                            dad["id"])[0]["n"]
            got = fd._race(("PUT", f"/api/transactions/{bill}", h, {"account_id": a}),
                           ("PUT", f"/api/transactions/{bill}", h, {"account_id": b}))
            codes = sorted(x.status_code for x in got)
            row = _tx(bill)
            after = db.sql("SELECT count(*) n FROM money_moves WHERE kind = 'family_payment' AND created_by = %s",
                           dad["id"])[0]["n"]
            move = row["paid_by_move_id"] if row else None
            check(set(codes) <= {200, 409} and 200 in codes,
                  f"stress: switch vs switch (round {n + 1}): the answers are 200 and/or 409 with at least one 200", codes)
            check(bool(move) and after == before + 1 and _legs(move) == 2 and _orphans(dad["id"]) == [],
                  f"stress: switch vs switch (round {n + 1}): exactly one payment move, with two legs, nothing orphaned",
                  (move, before, after, move and _legs(move), _orphans(dad["id"])))
    finally:
        stubenv.clear_pause()
        tf._cleanup_people(made)


SECTIONS = {
    "delete": section_delete,
    "edit": section_edit,
    "edit_amount": section_edit_amount,
    "delete_twice": section_delete_twice,
    "accounts": section_accounts,
    "set_balance": section_set_balance,
    "repeats": section_repeats,
    "archive": section_archive,
    "retry_limit": section_retry_limit,
    "stress": section_stress,
}


def main():
    """Runs every section, or only the ones named on the command line."""
    wanted = sys.argv[1:] or list(SECTIONS)
    unknown = [w for w in wanted if w not in SECTIONS]
    if unknown:
        print(f"unknown section(s) {unknown}; choose from {list(SECTIONS)}")
        sys.exit(2)
    for name in wanted:
        SECTIONS[name]()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
