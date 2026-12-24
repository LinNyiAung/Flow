"""Analysis per account e2e (docs/superpowers/specs/2026-12-24-account-analysis-design.md). One function per section,
called from main() (or only the sections named on the command line).

Sections:
  figures -- GET /api/accounts/{id}/analysis: the sum identity over income, spending, own-account moves, family-wallet
    moves, a family bill and a correction; the window's edges; the totals against the report's; categories; an
    archived account.
  period -- the default month in the person's zone, the refusals (404, 422).
  points -- daily and monthly balance points, where they stop, a future-dated entry.
  reports -- by_account on the single and multi-currency reports, the moves-only path, and none of it in a family book.
  pdf -- the "By Account" table: two accounts, one, Myanmar / long / markup / newline names, and the family PDF.
"""
import base64
import os
import re
import sys
import uuid
import zlib
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

import httpx  # noqa: E402

from test_accounts import (BASE, CORRECTION_IN, GROC, SALARY, _acct, _backend_async, _cat, _code,  # noqa: E402
                           _entry, _family_of, _move, _person, db)

failures = 0
MARCH = {"start_date": "2025-03-01", "end_date": "2025-03-31"}


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _run(name, body):
    """A section's body with a client, and the people and families it made removed afterwards."""
    c = httpx.Client(base_url=BASE, timeout=60)
    made, families = [], []
    try:
        body(c, uuid.uuid4().hex[:6], made, families)
    finally:
        for fam in families:
            db.sql("DELETE FROM families WHERE id = %s", fam)
        for uid in made:
            db.sql("DELETE FROM users WHERE id = %s", uid)


def _account(c, u, name, kind="cash", currency="mmk", opening=0):
    r = _acct(c, u, name, kind, currency, opening)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _get(c, u, account_id, headers=None, **params):
    return c.get(f"/api/accounts/{account_id}/analysis", headers={**u["h"], **(headers or {})}, params=params)


def _report(c, u, path="generate", family=False, currency="mmk", start="2025-03-01", end="2025-03-31"):
    body = {"period": "custom", "start_date": start, "end_date": end}
    if currency:
        body["currency"] = currency
    return c.post(f"/api/reports/{path}", headers={**u["h"], **({"X-Book": "family"} if family else {})}, json=body)


def _identity(f):
    return round(f["start_balance"] + f["income"] + f["moved_in"] - f["spending"] - f["moved_out"]
                 - f["paid_for_family"] - f["end_balance"], 2) == 0


def _expense_keys(n):
    rows = db.sql("SELECT key FROM categories WHERE type = 'outflow' AND parent_id IS NOT NULL AND NOT hidden AND key "
                  "IS NOT NULL AND key <> %s AND key NOT LIKE 'outflow:transfer/%%' ORDER BY key LIMIT %s", GROC, n)
    return [r["key"] for r in rows]


def _march_book(c, tag, made, families):
    """A person with a March 2025 of everything: returns (person, {name: account id}, family book, wallet id)."""
    u = _person(c, tag, made)
    ids = {"cash": _account(c, u, "ZZCashSecret", "cash", opening=1000),
           "kbz": _account(c, u, "ZZKbzSecret", "mobile_wallet", opening=5000),
           "empty": _account(c, u, "Empty", "other"),
           "idle": _account(c, u, "Idle", "bank", opening=70),
           "usd": _account(c, u, "Dollars", "cash", "usd", 9)}
    fbook, wallets = _family_of(c, u, tag, families)
    wallet = wallets["mmk"]
    kbz = ids["kbz"]
    _entry(u["book"], kbz, "outflow", 200, when=datetime(2025, 2, 28, 23, 59, 59))
    _entry(u["book"], kbz, "inflow", 3000, when=datetime(2025, 3, 1, 0, 0), key=SALARY)
    _entry(u["book"], kbz, "outflow", 500, when=datetime(2025, 3, 31, 23, 59, 59))
    _entry(u["book"], kbz, "outflow", 100, when=datetime(2025, 3, 10, 12, 0))
    for key, amount in zip(_expense_keys(6), (10, 20, 30, 40, 50, 60)):
        _entry(u["book"], kbz, "outflow", amount, when=datetime(2025, 3, 12, 9, 0), key=key)
    _entry(u["book"], kbz, "inflow", 50, when=datetime(2025, 3, 15, 9, 0), key=CORRECTION_IN)
    _entry(u["book"], kbz, "inflow", 999, when=datetime(2025, 4, 1, 0, 0), key=SALARY)
    on = "2025-03-20T10:00:00"
    for r in (_move(c, u, kbz, ids["cash"], 400, date=on), _move(c, u, kbz, wallet, 300, date=on),
              _move(c, u, wallet, ids["cash"], 100, date=on),
              c.post("/api/transactions", headers={**u["h"], "X-Book": "family"},
                     json={"type": "outflow", "category_id": _cat(GROC)["id"], "date": on, "amount": 250,
                           "currency": "mmk", "account_id": kbz})):
        assert r.status_code == 200, r.text
    return u, ids, fbook, wallet


# -------------------------------------------------------------------------------------------------------- figures
def section_figures():
    def body(c, tag, made, families):
        u, ids, _, _ = _march_book(c, tag, made, families)
        r = _get(c, u, ids["kbz"], **MARCH)
        kbz = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and set(kbz) == {
            "account_id", "currency", "start_date", "end_date", "start_balance", "income", "spending", "moved_in",
            "moved_out", "paid_for_family", "end_balance", "income_count", "spending_count", "spending_by_category",
            "income_by_category", "balance_points"} and kbz["account_id"] == ids["kbz"] and kbz["currency"] == "mmk"
              and (kbz["start_date"], kbz["end_date"]) == ("2025-03-01", "2025-03-31"),
              "figures: the analysis answers with the spec's shape", (r.status_code, r.text[:400]))
        if not kbz:
            return
        got = {k: kbz[k] for k in ("start_balance", "income", "spending", "moved_in", "moved_out", "paid_for_family",
                                   "end_balance", "income_count", "spending_count")}
        want = {"start_balance": 4800, "income": 3050, "spending": 810, "moved_in": 0, "moved_out": 700,
                "paid_for_family": 250, "end_balance": 6090, "income_count": 2, "spending_count": 8}
        check(got == want and _identity(kbz),
              "figures: moves and the family bill are apart from spending, entries at 00:00 on the first day and 23:59 "
              "on the last count, those just outside do not; the figures add up", (got, want))
        cash = _get(c, u, ids["cash"], **MARCH).json()
        check((cash["start_balance"], cash["moved_in"], cash["income"], cash["spending"], cash["end_balance"])
              == (1000, 500, 0, 0, 1500) and _identity(cash),
              "figures: the other side of the moves is moved in, not income", cash)

        spent = kbz["spending_by_category"]
        check(len(spent) == 5 and [s["amount"] for s in spent] == [600, 60, 50, 40, 30]
              and abs(spent[0]["percentage"] - 600 / 810 * 100) < 1e-6 and spent[0]["transaction_count"] == 2
              and spent[0]["category_id"] == _cat(GROC)["id"] and spent[0]["main_category"]
              and [s["amount"] for s in kbz["income_by_category"]] == [3000, 50],
              "figures: at most 5 categories, largest first, as shares of the account's own spending",
              (spent, kbz["income_by_category"]))

        rep = _report(c, u).json()
        rows = [_get(c, u, ids[n], **MARCH).json() for n in ("cash", "kbz", "empty", "idle")]
        check(rep["total_inflow"] == sum(x["income"] for x in rows) == 3050
              and rep["total_outflow"] == sum(x["spending"] for x in rows) == 810,
              "figures: the accounts' income and spending add up to the report's totals",
              (rep["total_inflow"], rep["total_outflow"], rows))

        r = c.post(f"/api/accounts/{ids['kbz']}/archive", headers=u["h"])
        a = _get(c, u, ids["kbz"], **MARCH)
        row = next((x for x in _report(c, u).json()["by_account"] if x["account_id"] == ids["kbz"]), None)
        check(r.status_code == 200 and a.status_code == 200 and a.json() == kbz and row and row["archived"] is True
              and row["name"] == "ZZKbzSecret",
              "figures: an archived account keeps its analysis and its place in the report", (a.status_code, row))
        cents = _account(c, u, "Cents", "bank", "usd", 0.10)
        for _ in range(10):
            _entry(u["book"], cents, "inflow", "0.10", "usd", when=datetime(2025, 3, 5, 8, 0), key=SALARY)
        _entry(u["book"], cents, "outflow", "0.33", "usd", when=datetime(2025, 3, 31, 23, 59, 59, 999999))
        got = _get(c, u, cents, **MARCH).json()
        check((got["start_balance"], got["income"], got["spending"], got["end_balance"]) == (0.1, 1.0, 0.33, 0.77)
              and _identity(got), "figures: cents add up exactly", got)

        async def one():
            from sql import accounts as accounts_db
            return list(await accounts_db.period_figures(u["book"], datetime(2025, 3, 1), datetime(2025, 3, 31),
                                                         account_id=cents))
        try:
            got = _backend_async(one)
        except TypeError as e:
            got = repr(e)
        check(got == [cents], "figures: the query can be narrowed to one account", got)
    _run("figures", body)


# --------------------------------------------------------------------------------------------------------- period
def section_period():
    def body(c, tag, made, families):
        u, other = _person(c, tag, made), _person(c, tag, made, name="Other")
        mine = _account(c, u, "Mine")
        theirs = _account(c, other, "Theirs")
        _, wallets = _family_of(c, u, tag, families)

        today = datetime.now(ZoneInfo("Asia/Yangon")).date()
        first = today.replace(day=1)
        last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        r = _get(c, u, mine)
        check(r.status_code == 200 and (r.json()["start_date"], r.json()["end_date"])
              == (first.isoformat(), last.isoformat()), "period: no dates is the current month", r.text[:300])

        async def months():
            import tz_utils
            from accounts import service
            user = {"_id": u["id"], "personal_book_id": u["book"]}
            real = tz_utils.utc_now
            tz_utils.utc_now = lambda: datetime(2026, 1, 31, 20, 0, tzinfo=UTC)
            try:
                got = []
                for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
                    doc = await service.analysis({**user, "timezone": zone}, mine, None, None)
                    got.append((str(doc["start_date"]), str(doc["end_date"])))
                return got
            finally:
                tz_utils.utc_now = real
        try:
            got = _backend_async(months)
        except Exception as e:  # noqa: BLE001
            got = repr(e)[:300]
        check(got == [("2026-02-01", "2026-02-28"), ("2026-01-01", "2026-01-31")],
              "period: the current month is the one in the person's own zone, not UTC's", got)

        for label, account in (("another person's account", theirs), ("the family wallet", wallets["mmk"]),
                               ("an unknown id", str(uuid.uuid4()))):
            r = _get(c, u, account, **MARCH)
            check(r.status_code == 404 and _code(r) == "account_not_found", f"period: {label} is 404", r.text[:200])
        for label, params in (("only a start", {"start_date": "2025-03-01"}),
                              ("only an end", {"end_date": "2025-03-01"}),
                              ("an end before the start", {"start_date": "2025-03-02", "end_date": "2025-03-01"}),
                              ("367 days", {"start_date": "2024-01-01", "end_date": "2025-01-01"})):
            r = _get(c, u, mine, **params)
            msg = (r.json().get("detail") or {}) if r.status_code == 422 else {}
            check(r.status_code == 422 and _code(r) == "account_period_invalid"
                  and msg.get("message") not in (None, "", "account_account_period_invalid_msg"),
                  f"period: {label} is 422 account_period_invalid", (r.status_code, r.text[:200]))
        r = _get(c, u, mine, start_date="2024-01-01", end_date="2024-12-31")
        check(r.status_code == 200, "period: 366 days are fine", r.text[:200])
        r = _get(c, u, mine, start_date="2024-01-01", end_date="2025-01-01")
        check("a period of no more than 366 days" in r.text, "period: the refusal states the limit as the period's "
              "length", r.text[:200])

        asked = {"X-Book": "family"}
        a, w = _get(c, u, mine, headers=asked, **MARCH), _get(c, u, wallets["mmk"], headers=asked, **MARCH)
        check(a.status_code == 200 and a.json()["account_id"] == mine and w.status_code == 404,
              "period: asked with the family book, still only the caller's own accounts", (a.status_code, w.status_code))

        last_day = _account(c, u, "Far")
        _entry(u["book"], last_day, "inflow", 1, when=datetime(9999, 12, 31, 10, 0), key=SALARY)
        for label, start in (("a month", "9999-12-01"), ("a year", "9999-01-01")):
            r = _get(c, u, last_day, start_date=start, end_date="9999-12-31")
            check(r.status_code == 200 and r.json()["balance_points"][-1] == {"date": "9999-12-31", "balance": 1},
                  f"period: {label} ending on the last day there is, with an entry on it", r.text[:300])
    _run("period", body)


# --------------------------------------------------------------------------------------------------------- points
def section_points():
    def body(c, tag, made, families):
        u = _person(c, tag, made)

        def points(account, start, end):
            r = _get(c, u, account, start_date=str(start), end_date=str(end))
            return [(p["date"], p["balance"]) for p in r.json()["balance_points"]] if r.status_code == 200 else r.text

        acc = _account(c, u, "Points", opening=100)
        _entry(u["book"], acc, "inflow", 10, when=datetime(2025, 3, 1, 0, 0), key=SALARY)
        _entry(u["book"], acc, "outflow", 4, when=datetime(2025, 3, 3, 23, 59))
        got = points(acc, "2025-03-01", "2025-03-31")
        check(len(got) == 31 and got[:4] == [("2025-03-01", 110), ("2025-03-02", 110), ("2025-03-03", 106),
                                             ("2025-03-04", 106)] and got[-1] == ("2025-03-31", 106),
              "points: a month has one point per day, the balance at the end of it", got)
        got = points(acc, "2025-03-01", "2025-04-01")
        check(got == [("2025-03-31", 106), ("2025-04-01", 106)],
              "points: more than 31 days is one point per month, dated its last day or the window's end", got)
        got = points(acc, "2025-01-15", "2025-04-30")
        check(got == [("2025-01-31", 100), ("2025-02-28", 100), ("2025-03-31", 106), ("2025-04-30", 106)],
              "points: monthly points from a window starting inside a month", got)

        today = datetime.now(ZoneInfo("Asia/Yangon")).date()
        noon = lambda d: datetime.combine(d, datetime.min.time().replace(hour=12))  # noqa: E731
        start, end = today - timedelta(days=10), today + timedelta(days=10)
        live = _account(c, u, "Live")
        _entry(u["book"], live, "inflow", 30, when=noon(today - timedelta(days=3)), key=SALARY)
        got = points(live, start, end)
        check(len(got) == 11 and got[-1] == (today.isoformat(), 30), "points: they stop at today", got)
        wide = points(live, today - timedelta(days=100), today + timedelta(days=100))
        check(wide[-1] == (today.isoformat(), 30) and len({d[:7] for d, _ in wide}) == len(wide),
              "points: a monthly series stops at today too, the last point dated that day", wide)
        _entry(u["book"], live, "outflow", 5, when=noon(today + timedelta(days=5)))
        got = points(live, start, end)
        r = _get(c, u, live, start_date=str(start), end_date=str(end)).json()
        check(len(got) == 16 and got[-1] == ((today + timedelta(days=5)).isoformat(), 25) and r["end_balance"] == 25
              and r["spending"] == 5,
              "points: a future-dated entry in the window counts and the points reach it", (got, r))
        got = points(live, today + timedelta(days=20), today + timedelta(days=30))
        check(got == [], "points: a window wholly in the future with no entries has none", got)
        got = points(live, today + timedelta(days=2), today + timedelta(days=30))
        check(len(got) == 4 and got[-1] == ((today + timedelta(days=5)).isoformat(), 25),
              "points: a future window with an entry reaches that entry", got)
    _run("points", body)


# -------------------------------------------------------------------------------------------------------- reports
def section_reports():
    def body(c, tag, made, families):
        u, ids, _, _ = _march_book(c, tag, made, families)
        r = _report(c, u)
        rows = r.json().get("by_account") if r.status_code == 200 else None
        check(rows is not None and [x["account_id"] for x in rows] == [ids["cash"], ids["kbz"], ids["idle"]],
              "reports: by_account lists the currency's accounts with movement or a balance, in the person's order",
              (r.status_code, rows))
        if not rows:
            return
        check(rows[1] == {"account_id": ids["kbz"], "name": "ZZKbzSecret", "kind": "mobile_wallet", "archived": False,
                          "income": 3050, "spending": 810, "moved_in": 0, "moved_out": 700, "paid_for_family": 250,
                          "end_balance": 6090, "income_count": 2, "spending_count": 8},
              "reports: an account's row carries its figures", rows[1])

        r = _report(c, u, "generate-multi-currency", currency=None)
        by = {x["currency"]: x["by_account"] for x in r.json()["currency_reports"]}
        check(by.get("mmk") == rows, "reports: the multi-currency report has the same rows", by)
        _entry(u["book"], ids["usd"], "outflow", 2, "usd", when=datetime(2025, 3, 5, 8, 0))
        r = _report(c, u, "generate-multi-currency", currency=None)
        by = {x["currency"]: x["by_account"] for x in r.json()["currency_reports"]}
        check([x["name"] for x in by.get("usd", [])] == ["Dollars"] and by.get("mmk") == rows,
              "reports: each currency has its own accounts", by)

        # a period with only moves: no income or spending, the accounts are still there
        move = _move(c, u, ids["kbz"], ids["cash"], 5, date="2025-07-02T10:00:00")
        r = _report(c, u, start="2025-07-01", end="2025-07-31").json()
        got = {x["account_id"]: (x["moved_in"], x["moved_out"]) for x in r.get("by_account", [])}
        check(move.status_code == 200 and r["total_transactions"] == 0 and got.get(ids["cash"]) == (5, 0)
              and got.get(ids["kbz"]) == (0, 5), "reports: a period with only moves still lists them", r)

        r = _report(c, u, family=True)
        m = _report(c, u, "generate-multi-currency", family=True, currency=None)
        e = _report(c, u, family=True, start="2025-07-01", end="2025-07-31")
        texts = r.text + m.text + e.text
        secrets = ["ZZKbzSecret", "ZZCashSecret", ids["kbz"], ids["cash"]]
        check(r.status_code == m.status_code == e.status_code == 200 and r.json()["by_account"] == []
              and e.json()["by_account"] == [] and m.json()["currency_reports"]
              and all(x["by_account"] == [] for x in m.json()["currency_reports"])
              and not any(s in texts for s in secrets),
              "reports: a family report has no account figures and no personal account name or id", texts[:600])
    _run("reports", body)


# ------------------------------------------------------------------------------------------------------------ pdf
def _pdf_strings(data):
    """The strings drawn in a reportlab PDF, in drawing order."""
    return [s for page in _pdf_pages(data) for s in page]


def _pdf_pages(data):
    """The strings drawn in a reportlab PDF, one list per content stream (a page)."""
    pages = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            raw = zlib.decompress(base64.a85decode(stream.strip(), adobe=True))
        except ValueError:
            continue
        out = []
        pages.append(out)
        for s in re.findall(rb"\(((?:\\.|[^\\()])*)\)\s*Tj", raw):
            s = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), s)
            out.append(re.sub(rb"\\(.)", rb"\1", s).decode("cp1252"))
    return pages


def section_pdf():
    def body(c, tag, made, families):
        def pdf(u, family=False, **kw):
            r = _report(c, u, "download", family=family, **kw)
            return _pdf_strings(r.content) if r.status_code == 200 else [f"HTTP {r.status_code} {r.text[:200]}"]

        u = _person(c, tag, made)
        one = _account(c, u, "OnlyOne", opening=10)
        s = pdf(u)
        check("Financial Summary" in s and "By Account" not in s and "OnlyOne" not in s,
              "pdf: one account has no By Account table", s)
        two = _account(c, u, "Second", "bank", opening=20)
        _entry(u["book"], one, "outflow", 3, when=datetime(2025, 3, 2, 9, 0))
        s = pdf(u)
        text = " ".join(s)
        check("By Account" in s and all(h in s for h in ("Account", "Money in", "Spent", "Moved in", "Moved out",
                                                           "End balance")) and "OnlyOne" in s and "Second" in s
              and s.index("Expense Breakdown by Category") < s.index("By Account") and "Ks20" in s
              and "family" not in text.lower() and "not income or spending" not in text,
              "pdf: two accounts have the table after the expenses, with no note when nothing moved", s)

        assert _move(c, u, one, two, 1, date="2025-03-03T10:00:00").status_code == 200
        text = " ".join(pdf(u))
        check("not income or spending" in text and "family" not in text.lower(),
              "pdf: moves add the note that moving money is not income or spending", text)
        u2, ids, _, _ = _march_book(c, tag + "f", made, families)
        text = " ".join(pdf(u2))
        check("Moved out includes what was paid for the family" in text and "not income or spending" in text
              and "Ks950" in text, "pdf: Moved out includes the family bill and a line says so", text)
        fam = " ".join(pdf(u2, family=True))
        check("Financial Summary" in fam and "By Account" not in fam
              and "ZZKbzSecret" not in fam and "ZZCashSecret" not in fam,
              "pdf: the family PDF has no account and no personal account name", fam)

        n = _person(c, tag, made, name="Names")
        long = "Abcdefghij" * 4
        for name, kind in (("ကေဘီဇက်", "mobile_wallet"), ("ဝေ့ပေး", "mobile_wallet"), ("ငွေသား", "cash"),
                           (long, "bank"), ("A<b>&co", "other"), ("Line\nTwo", "other")):
            _account(c, n, name, kind, opening=1)
        s = pdf(n)
        check("Mobile wallet 1" in s and "Mobile wallet 2" in s and "Cash" in s and "Cash 1" not in s,
              "pdf: a Myanmar name is printed as its kind, numbered only when two need telling apart", s)
        chunks = [x for x in s if len(x) > 4 and x in long]
        check("".join(chunks) == long and len(chunks) > 1, "pdf: a 40-character name wraps inside its cell", s)
        check("A<b>&co" in "".join(s), "pdf: markup in a name is printed as text", s)
        check("Line Two" in " ".join(s), "pdf: a newline in a name becomes a space", s)
        for count in (2, 3, 4):
            p = _person(c, f"{tag}p{count}", made)
            first = _account(c, p, "First", opening=10)
            _account(c, p, "Second", "bank", opening=20)
            for key in _expense_keys(count):
                _entry(p["book"], first, "outflow", 1, when=datetime(2025, 3, 2, 9, 0), key=key)
            r = _report(c, p, "download")
            pages = [x for x in _pdf_pages(r.content) if "By Account" in x]
            check(len(pages) == 1 and "End balance" in pages[0],
                  f"pdf: with {count} expense categories the By Account heading is on its table's page", pages)
    _run("pdf", body)


SECTIONS = {"figures": section_figures, "period": section_period, "points": section_points,
            "reports": section_reports, "pdf": section_pdf}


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
