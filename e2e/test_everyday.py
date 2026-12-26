"""The everyday features, server side (docs/superpowers/specs/2026-12-27-everyday-features-design.md). One function per
section, called from main() (or only the sections named on the command line).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  search -- GET /api/transactions?search=: the description, the category's names in both languages, the account's name in a
    personal book only, an amount; % _ and \\ are ordinary characters; together with the other filters and paging.
"""
import os
import sys
import uuid

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_family_deletions as fd  # noqa: E402  (_setup, _account, _fam, _entry, _wallet, _race; runs stubenv)
from test_accounts import GROC, SALARY, _cat  # noqa: E402

import httpx  # noqa: E402


tf, t = fd.tf, fd.t
db = tf.db
failures = 0


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _show(*responses):
    return [(r.status_code, r.text[:300]) for r in responses]


def _one(query, *params):
    rows = db.sql(query, *params)
    return rows[0] if rows else {}


def _run(body):
    """`body(c, tag, made, register)`, and the people (and families) it made are gone afterwards."""
    c = httpx.Client(base_url=tf.BASE, timeout=120)
    made, tag = [], uuid.uuid4().hex[:6]
    try:
        body(c, tag, made)
    finally:
        tf._cleanup_people(made)
        c.close()


def _post(c, headers, amount, description=None, category=GROC, **more):
    """A new entry; its id (None when it was refused)."""
    cat = _cat(category)
    r = c.post("/api/transactions", headers=headers, json={
        "type": cat["type"], "category_id": cat["id"], "date": "2027-01-10T09:30:00", "amount": amount, "currency": "mmk",
        "description": description, **more})
    if r.status_code != 200:
        print("  (an entry was refused)", _show(r))
    return r.json().get("id") if r.status_code == 200 else None


# --------------------------------------------------------------------------------------------------------- search
def section_search():
    def body(c, tag, made):
        w = fd._setup(c, tag, made)
        mum, dad = w["mum"], w["dad"]
        h = mum["h"]
        bank = fd._account(c, mum, f"Blue Bank {tag}")["id"]
        cash = fd._account(c, mum, f"Purse {tag}")["id"]
        ids = {
            "tea": _post(c, h, 4500, "Tea at Shwe Pu Zun", account_id=cash),
            "pct": _post(c, h, 700, "100% juice", account_id=cash),
            "under": _post(c, h, 701, "a_b", account_id=cash),
            "axb": _post(c, h, 702, "axb and 1000 juice", account_id=cash),
            "slash": _post(c, h, 703, "a\\b", account_id=cash),
            "my": _post(c, h, 704, "လက်ဖက်ရည် ၂ ခွက်", account_id=cash),
            "pay": _post(c, h, 1200000, None, SALARY, account_id=bank),
            "usd": _post(c, h, 12.5, "book", currency="usd"),
        }
        check(all(ids.values()), "search: setup", ids)
        names = {v: k for k, v in ids.items()}

        def found(text, headers=h, **params):
            r = c.get("/api/transactions", headers=headers, params={"search": text, "limit": 100, **params})
            return sorted(names.get(x["id"], x["id"]) for x in r.json()) if r.status_code == 200 else _show(r)

        def finds(text, want, why, **params):
            got = found(text, **params)
            check(got == sorted(want), f"search: {why}", got)

        everything = list(ids)
        finds("shwe pu", ["tea"], "part of a description, ignoring case")
        finds("  TEA at  ", ["tea"], "the text is trimmed")
        finds("tea zun", [], "the whole text is one phrase, not words")
        finds("%", ["pct"], "a percent sign is only itself")
        finds("a_b", ["under"], "an underscore is only itself")
        finds("a\\b", ["slash"], "a backslash is only itself")
        finds("\\", ["slash"], "a lone backslash is only itself")
        finds("လက်ဖက်", ["my"], "a Myanmar description")
        salary = _cat(SALARY)
        main = _one("SELECT name, name_my FROM categories WHERE id = %s", salary["parent_id"])
        for text, what in ((salary["name"].lower(), "the category's English name"), (salary["name_my"], "its Myanmar name"),
                           (main["name"].upper(), "the main category's English name"),
                           (main["name_my"], "the main category's Myanmar name")):
            finds(text, ["pay"], f"{what}")
        finds("blue bank", ["pay"], "the account's name in a personal book")

        for text in ("4500", "4,500", " 4 500 ", "4500.00", "Ks4,500", "4500 MMK", "4,500ကျပ်", "၄၅၀၀", "၄,၅၀၀ Ks"):
            finds(text, ["tea"], f"the amount written {text!r}")
        finds("12.5", ["usd"], "an amount with cents")
        finds("$12.50", ["usd"], "an amount with its sign")
        finds("450", [], "an amount is compared as a whole")
        finds("4,50", [], "a comma that is no thousands comma makes no amount")
        finds("5k", [], "k after a number is not taken for the kyat sign")
        finds("9" * 60, [], "a number too long for an amount finds nothing")
        finds("", everything, "an empty search is no search")
        finds("   ", everything, "a blank search is no search")
        r = c.get("/api/transactions", headers=h, params={"search": "tea\x00"})
        check(r.status_code == 400, "search: a zero byte is refused as everywhere (400)", _show(r))

        finds("juice", ["axb", "pct"], "together with the other filters", transaction_type="outflow",
              start_date="2027-01-01", end_date="2027-01-31", currency="mmk")
        finds("juice", [], "the other filters still leave out", currency="usd")
        first, second = (found("juice", limit=1, skip=n) for n in (0, 1))
        check(sorted(first + second) == ["axb", "pct"] and len(first) == 1, "search: paging runs over what was found",
              (first, second))
        r100, r101 = (c.get("/api/transactions", headers=h, params={"search": "x" * n + "  "}) for n in (100, 101))
        check(r100.status_code == 200 and r101.status_code == 422, "search: 100 characters are taken, 101 refused (422)",
              _show(r100, r101))

        # ---- the family's book: never by the name of anybody's own account, not even the payer's
        fam = fd._fam(mum)
        paid = _post(c, fam, 900, "school bus", account_id=bank)
        plain = _post(c, fd._fam(dad), 901, "rice")
        names.update({paid: "paid", plain: "plain"})
        r = c.get(f"/api/transactions/{paid}", headers=fam)
        check(paid and plain and r.json().get("paid_from_account_id") == bank, "search: setup, a bill Mum paid from her "
              "own account", _show(r))
        for who, headers in (("another member", fd._fam(dad)), ("the payer", fam)):
            got = found("blue bank", headers=headers)
            check(got == [], f"search: a family bill isn't found by the account it was paid from ({who})", got)
        wallet = fd._wallet(c, mum)[1]
        got = found(wallet, headers=fam)
        check(got == [], "search: nor by the family wallet's own name", got)
        check(found("school", headers=fam) == ["paid"] and found("901", headers=fam) == ["plain"],
              "search: the family book is searched by description and amount",
              (found("school", headers=fam), found("901", headers=fam)))
        check(found("rice") == [] and found("tea", headers=fam) == [], "search: only the request's own book",
              (found("rice"), found("tea", headers=fam)))
    _run(body)


SECTIONS = {"search": section_search}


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
