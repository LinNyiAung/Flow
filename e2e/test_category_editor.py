"""Category editor e2e (Task 7: the admin category API and the Myanmar drafts). One function per section, called from
main() (or only the sections named on the command line).

Sections:
  access -- a moderator reads the editor list (every category but the transfer ones, in order, hidden ones included),
    cannot write (403); an admin and a super admin write.
  rename -- a rename and a Myanmar name show at once in the app's category list and on old entries.
  rules -- every name rule, for English and Myanmar names, on add and rename; hidden categories count too.
  hide -- hiding removes a category from the app's list and the fake AI's prompt, unhiding restores it, a sub hidden
    alone stays hidden when its main is unhidden, and an unhide whose name clashes is 409 name_taken.
  protected -- the transfer categories and the catch-alls can't be hidden; the catch-all can be renamed.
  add_order -- add a main and a sub, icons, bad parents, reorder siblings, bad orders.
  log -- every write is in the admin log; a refused write is not.
  transfer -- the transfer categories are never listed and always 404.
  drafts -- the Myanmar drafts: the data migration fills every seeded category's name_my and never overwrites an
    admin-set one; the drafts follow the name rules; the migration's frozen copy, the defaults and the review document
    agree.
Every section puts the categories table back as it found it (names, Myanmar names, icons, hidden flags, order) and
deletes what it added.
"""
import asyncio
import os
import re
import sys
import uuid
from datetime import UTC, datetime

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401
from plan_fixture import set_plan_sql, in_days  # noqa: E402

import httpx  # noqa: E402

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
API = "/api/admin/categories"
REV_FINISH = "d8a4f6c2b9e3"  # the revision the Myanmar-drafts migration revises
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GROC, FUEL, TAXI = ("outflow:food_daily_living/groceries", "outflow:transportation/fuel",
                    "outflow:transportation/taxi")
FOOD, TRANSPORT = "outflow:food_daily_living", "outflow:transportation"
CATCH_ALLS = ("outflow:other_adjustments/other_expenses", "outflow:other_adjustments",
              "inflow:other_income/other_income", "inflow:other_income")
TRANSFERS = ("inflow:transfer/family_wallet", "inflow:transfer", "outflow:transfer/family_wallet", "outflow:transfer")
# The balance-correction subs (accounts' "Set real balance" uses them): protected too.
CORRECTIONS = ("outflow:other_adjustments/correction_adjustment", "inflow:other_income/correction_adjustment")
CASH_WITHDRAWAL = "outflow:other_adjustments/cash_withdrawal"


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _backend_async(coro_fn):
    """Run backend async code in-process (its DB engine binds to the loop: one asyncio.run per call, a fresh engine)."""
    async def go():
        from sql import db as sqldb
        try:
            return await coro_fn()
        finally:
            await sqldb.dispose_engine()
    return asyncio.run(go())


def _code(r):
    try:
        d = r.json().get("detail")
    except ValueError:
        return None
    return d.get("code") if isinstance(d, dict) else None


def _err(r, status, code):
    return r.status_code == status and _code(r) == code and bool((r.json().get("detail") or {}).get("message"))


def _cat(key):
    rows = db.sql("SELECT * FROM categories WHERE key = %s", key)
    return rows[0] if rows else None


def _admin(c, role, made):
    import admin_utils
    email, pw = f"ce-{role}-{uuid.uuid4().hex[:8]}@example.com", "ce-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"ce {role}", "email": email,
                          "password": admin_utils.get_password_hash(pw), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    made.append(aid)
    r = c.post("/api/admin/login", json={"email": email, "password": pw})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}


def _person(c, tag, made):
    email = f"ce-user-{tag}-{uuid.uuid4().hex[:4]}@example.com"
    c.post("/api/auth/register", json={"name": "Cat Ed", "email": email, "password": "secret123"})
    db.sql("UPDATE users SET is_verified = true WHERE lower(email) = %s", email)
    uid = db.sql("SELECT id FROM users WHERE lower(email) = %s", email)[0]["id"]
    set_plan_sql(uid, "plus", in_days(30))
    made.append(uid)
    token = c.post("/api/auth/login", json={"email": email, "password": "secret123"}).json()["access_token"]
    return {"id": uid, "h": {"Authorization": f"Bearer {token}"}}


def _new_tx(c, user, **kw):
    body = {"type": "outflow", "date": datetime.now().replace(microsecond=0).isoformat(), "amount": 10,
            "currency": "usd"} | kw
    return c.post("/api/transactions", headers=user["h"], json=body)


def _app_list(c, user, type_="outflow"):
    r = c.get(f"/api/categories/{type_}", headers=user["h"])
    return r.json() if r.status_code == 200 else []


def _app_ids(lst):
    return {m["id"] for m in lst} | {s["id"] for m in lst for s in m.get("subs", [])}


# ---------------------------------------------------------------------------------- snapshot of the categories table
_FIELDS = ("name", "name_my", "icon", "hidden", "position")


def _snapshot():
    return {r["id"]: r for r in db.sql("SELECT id, parent_id, name, name_my, icon, hidden, position FROM categories")}


def _restore(snap):
    """Put the table back: delete rows added since (and anything pointing at them), restore every changed field.
    Names go through a temporary unique value first so no step trips the unique name indexes."""
    now = _snapshot()
    added = [i for i in now if i not in snap]
    if added:
        db.sql("DELETE FROM transactions WHERE category_id = ANY(%s)", added)
        db.sql("DELETE FROM budget_allocations WHERE category_id = ANY(%s)", added)
        db.sql("DELETE FROM categories WHERE id = ANY(%s) AND parent_id IS NOT NULL", added)
        db.sql("DELETE FROM categories WHERE id = ANY(%s)", added)
    changed = [i for i, row in snap.items() if i in now and any(now[i][f] != row[f] for f in _FIELDS)]
    for i in changed:
        db.sql("UPDATE categories SET name = %s, hidden = true WHERE id = %s", f"__restore__{i}", i)
    for i in changed:
        row = snap[i]
        db.sql("UPDATE categories SET name = %s, name_my = %s, icon = %s, hidden = %s, position = %s WHERE id = %s",
               row["name"], row["name_my"], row["icon"], row["hidden"], row["position"], i)


def _section(fn):
    """Run a section body with fresh admins and users; restore the table and delete them afterwards."""
    def run():
        c = httpx.Client(base_url=BASE, timeout=60)
        snap = _snapshot()
        admins, users = [], []
        try:
            fn(c, admins, users, uuid.uuid4().hex[:6])
        finally:
            _restore(snap)
            if users:
                db.sql("DELETE FROM users WHERE id = ANY(%s)", users)
            if admins:
                db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", admins)
                db.sql("DELETE FROM admins WHERE id = ANY(%s)", admins)
            check(_snapshot() == snap, f"{fn.__name__}: the categories table is left as it was")
    run.__name__ = fn.__name__
    return run


def _post(c, h, type_="outflow", parent_id=None, name="x", **extra):
    return c.post(API, headers=h, json={"type": type_, "parent_id": parent_id, "name": name, **extra})


def _patch(c, h, cid, **body):
    return c.patch(f"{API}/{cid}", headers=h, json=body)


def _order(c, h, type_, parent_id, ids):
    return c.put(f"{API}/order", headers=h, json={"type": type_, "parent_id": parent_id, "ids": ids})


def _db_tree(type_):
    """The editor's expected list straight from the table: mains then subs by position, transfer ones left out."""
    rows = sorted(db.sql("SELECT * FROM categories WHERE type = %s", type_), key=lambda r: (r["position"], r["id"]))
    protected = set(CATCH_ALLS) | set(TRANSFERS) | set(CORRECTIONS)
    out = []
    for m in [r for r in rows if r["parent_id"] is None and (r["key"] or "").split(":")[-1] != "transfer"]:
        subs = [{"id": s["id"], "name": s["name"], "name_my": s["name_my"], "hidden": s["hidden"],
                 "protected": s["key"] in protected} for s in rows if s["parent_id"] == m["id"]]
        out.append({"id": m["id"], "name": m["name"], "name_my": m["name_my"], "icon": m["icon"],
                    "hidden": m["hidden"], "protected": m["key"] in protected, "subs": subs})
    return out


# ------------------------------------------------------------------------------------------------------------ access
@_section
def access(c, admins, users, tag):
    name = "editor: moderator reads, cannot write (403); admin writes"
    mh, ah, sh = _admin(c, "moderator", admins), _admin(c, "admin", admins), _admin(c, "super_admin", admins)
    groc = _cat(GROC)
    r = c.get(API, headers=mh)
    body = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and set(body) == {"inflow", "outflow"}
          and body["outflow"] == _db_tree("outflow") and body["inflow"] == _db_tree("inflow"),
          f"{name}: a moderator gets both types in order, every field, hidden ones included",
          f"{r.status_code} {r.text[:300]}")
    mains = body.get("outflow", [])
    check(bool(mains) and set(mains[0]) == {"id", "name", "name_my", "icon", "hidden", "protected", "subs"}
          and set(mains[0]["subs"][0]) == {"id", "name", "name_my", "hidden", "protected"},
          f"{name}: a main is {{id, name, name_my, icon, hidden, protected, subs}}, a sub {{id, name, name_my, hidden, "
          "protected}}", mains[:1])
    r = c.get(API)
    check(r.status_code in (401, 403), f"{name}: no token is refused", r.status_code)
    for label, resp in (("add", _post(c, mh, name=f"Mod {tag}")),
                        ("change", _patch(c, mh, groc["id"], name_my=f"mod {tag}")),
                        ("reorder", _order(c, mh, "outflow", None, [m["id"] for m in mains]))):
        check(resp.status_code == 403, f"{name}: a moderator cannot {label} (403)", f"{resp.status_code} {resp.text[:200]}")
    check(_cat(GROC)["name_my"] == groc["name_my"] and not db.sql("SELECT 1 FROM categories WHERE name = %s",
                                                                  f"Mod {tag}"),
          f"{name}: nothing was written by the moderator")
    r = _post(c, ah, name=f"Admin Main {tag}")
    check(r.status_code == 201 and r.json().get("name") == f"Admin Main {tag}", f"{name}: an admin adds (201)",
          f"{r.status_code} {r.text[:200]}")
    r = _patch(c, ah, groc["id"], name_my=f"admin {tag}")
    check(r.status_code == 200 and r.json().get("name_my") == f"admin {tag}", f"{name}: an admin changes (200)",
          f"{r.status_code} {r.text[:200]}")
    ids = [m["id"] for m in c.get(API, headers=ah).json()["outflow"]]
    r = _order(c, ah, "outflow", None, ids)
    check(r.status_code == 200, f"{name}: an admin reorders (200)", f"{r.status_code} {r.text[:200]}")
    r = _patch(c, sh, groc["id"], name_my=f"super {tag}")
    check(r.status_code == 200 and _cat(GROC)["name_my"] == f"super {tag}", f"{name}: a super admin writes too",
          f"{r.status_code} {r.text[:200]}")


# ------------------------------------------------------------------------------------------------------------ rename
@_section
def rename(c, admins, users, tag):
    name = "editor: rename shows at once in the app's category list and on old entries"
    ah = _admin(c, "admin", admins)
    u = _person(c, tag, users)
    groc, food = _cat(GROC), _cat(FOOD)
    r = _new_tx(c, u, category_id=groc["id"], description="before the rename")
    tid = r.json().get("id") if r.status_code == 200 else None
    check(tid is not None, f"{name}: an entry in the category exists", f"{r.status_code} {r.text[:200]}")
    r = _patch(c, ah, groc["id"], name=f"  Supermarket {tag}  ", name_my=f"ဈေး {tag}")
    j = r.json() if r.status_code == 200 else {}
    check(r.status_code == 200 and j.get("id") == groc["id"] and j.get("name") == f"Supermarket {tag}"
          and j.get("name_my") == f"ဈေး {tag}" and j.get("parent_id") == food["id"] and j.get("type") == "outflow",
          f"{name}: the answer is the renamed category (name trimmed)", f"{r.status_code} {r.text[:300]}")
    r = _patch(c, ah, food["id"], name=f"Eating {tag}", name_my=f"စားသောက် {tag}")
    check(r.status_code == 200 and r.json().get("icon") == food["icon"] and "subs" in r.json(),
          f"{name}: a main's answer carries its icon and subs", f"{r.status_code} {r.text[:300]}")
    lst = _app_list(c, u)
    main = next((m for m in lst if m["id"] == food["id"]), {})
    sub = next((s for s in main.get("subs", []) if s["id"] == groc["id"]), {})
    check(main.get("main_category") == f"Eating {tag}" and main.get("name_my") == f"စားသောက် {tag}"
          and sub.get("name") == f"Supermarket {tag}" and sub.get("name_my") == f"ဈေး {tag}"
          and f"Supermarket {tag}" in main.get("sub_categories", []) and groc["name"] not in main["sub_categories"],
          f"{name}: the app's category list shows the new names at once", main)
    check(sub.get("key") == GROC, f"{name}: and the app still gets its permanent key", sub)
    listed = c.get("/api/transactions", headers=u["h"], params={"limit": 50}).json()
    entry = next((t for t in listed if t.get("id") == tid), {})
    check(entry.get("category_id") == groc["id"] and entry.get("sub_category") == f"Supermarket {tag}"
          and entry.get("main_category") == f"Eating {tag}" and entry.get("sub_category_my") == f"ဈေး {tag}"
          and entry.get("main_category_my") == f"စားသောက် {tag}",
          f"{name}: the old entry shows the new names", entry)
    r = _patch(c, ah, groc["id"], name_my="")
    check(r.status_code == 200 and r.json().get("name_my") is None and _cat(GROC)["name_my"] is None,
          "editor: an empty name_my clears it", f"{r.status_code} {r.text[:200]}")
    r = _patch(c, ah, groc["id"], name_my=None)
    check(r.status_code == 200 and _cat(GROC)["name_my"] is None, "editor: a null name_my clears it too",
          f"{r.status_code} {r.text[:200]}")


# ------------------------------------------------------------------------------------------------------------- rules
@_section
def rules(c, admins, users, tag):
    rule = "editor: every name rule"
    ah = _admin(c, "admin", admins)
    groc, food, fuel, transport = _cat(GROC), _cat(FOOD), _cat(FUEL), _cat(TRANSPORT)
    emp, inv, gifts = _cat("inflow:employment_income"), _cat("inflow:investment_income"), _cat("inflow:gifts_support")
    se, side = _cat("inflow:self_employment_business"), _cat("inflow:self_employment_business/side_hustle")
    oi_main, oi_sub = _cat("inflow:other_income"), _cat("inflow:other_income/other_income")

    # length 1-60 after trimming
    rs = [_post(c, ah, name="   "), _post(c, ah, name="x" * 61), _patch(c, ah, groc["id"], name=""),
          _patch(c, ah, groc["id"], name=" " * 3), _post(c, ah, parent_id=food["id"], name="y" * 61)]
    ok61 = _post(c, ah, name="  " + "L" * 59 + f"{tag[:1]}  ")
    check(all(_err(r, 422, "bad_name") for r in rs) and ok61.status_code == 201
          and ok61.json().get("name") == "L" * 59 + tag[:1],
          f"{rule}: length 1-60 after trimming (blank and 61 are 422 bad_name, 60 with spaces around is kept trimmed)",
          [(r.status_code, r.text[:80]) for r in rs + [ok61]])

    # no " - " or " > "
    rs = [_post(c, ah, name=f"A - B {tag}"), _post(c, ah, parent_id=food["id"], name=f"A > B {tag}"),
          _patch(c, ah, groc["id"], name=f"Groc - {tag}"), _patch(c, ah, food["id"], name=f"Food > {tag}")]
    ok = [_post(c, ah, name=f"A-B>{tag}"), _post(c, ah, parent_id=food["id"], name=f"C/D {tag}")]
    check(all(_err(r, 422, "bad_name") for r in rs) and all(r.status_code == 201 for r in ok),
          f"{rule}: no \" - \" or \" > \" (422 bad_name; \"-\" and \">\" without spaces are fine)",
          [(r.status_code, r.text[:80]) for r in rs + ok])

    # main names unique per type among mains (case-insensitive)
    rs = [_post(c, ah, name=transport["name"].upper()), _patch(c, ah, food["id"], name=transport["name"].lower())]
    other_type = _post(c, ah, type_="inflow", name=transport["name"])
    check(all(_err(r, 409, "name_taken") for r in rs) and other_type.status_code == 201,
          f"{rule}: main names are unique per type among mains, case-insensitive (409 name_taken; the other type "
          "may use it)", [(r.status_code, r.text[:80]) for r in rs + [other_type]])

    # sub names unique per type across all mains
    rs = [_post(c, ah, parent_id=food["id"], name=fuel["name"].lower()),
          _patch(c, ah, groc["id"], name=fuel["name"].upper())]
    other_type = _post(c, ah, type_="inflow", parent_id=emp["id"], name=fuel["name"])
    check(all(_err(r, 409, "name_taken") for r in rs) and other_type.status_code == 201,
          f"{rule}: sub names are unique per type across all mains, case-insensitive (409 name_taken)",
          [(r.status_code, r.text[:80]) for r in rs + [other_type]])

    # a name may not equal a name at the other level
    rs = [_post(c, ah, name=groc["name"]), _post(c, ah, parent_id=food["id"], name=transport["name"]),
          _patch(c, ah, food["id"], name=fuel["name"]), _patch(c, ah, groc["id"], name=transport["name"]),
          _post(c, ah, type_="inflow", parent_id=emp["id"], name=gifts["name"])]
    check(all(_err(r, 409, "name_taken") for r in rs),
          f"{rule}: a name may not equal a name at the other level within the type (409 name_taken)",
          [(r.status_code, r.text[:80]) for r in rs])

    # ... except a sub sharing its own main's name ("Other Income" › "Other Income")
    listed = c.get(API, headers=ah).json()["inflow"]
    oi = next((m for m in listed if m["id"] == oi_main["id"]), {})
    r1 = _post(c, ah, type_="inflow", parent_id=inv["id"], name=inv["name"].upper())
    r2 = _patch(c, ah, se["id"], name=side["name"])
    r3 = _patch(c, ah, oi_sub["id"], name=f"Misc {tag}")
    r4 = _patch(c, ah, oi_main["id"], name=f"misc {tag}")
    check(oi.get("name") == "Other Income" and any(s["name"] == "Other Income" for s in oi.get("subs", []))
          and r1.status_code == 201 and r2.status_code == 200 and r3.status_code == 200 and r4.status_code == 200,
          f"{rule}: a sub may share its own main's name (\"Other Income\" › \"Other Income\"; add, rename a main to "
          "its own sub's name, rename both catch-alls alike)",
          [(r.status_code, r.text[:80]) for r in (r1, r2, r3, r4)])

    # hidden categories count too (a later unhide can't collide)
    hid_sub, hid_main = str(uuid.uuid4()), str(uuid.uuid4())
    db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES (%s, 'outflow', %s, %s, 90, true)",
           hid_sub, food["id"], f"Legacy Sub {tag}")
    db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES (%s, 'outflow', NULL, %s, 90, true)",
           hid_main, f"Legacy Main {tag}")
    rs = [_post(c, ah, parent_id=transport["id"], name=f"legacy sub {tag}"), _post(c, ah, name=f"LEGACY MAIN {tag}"),
          _patch(c, ah, fuel["id"], name=f"Legacy Sub {tag}"), _patch(c, ah, food["id"], name=f"Legacy Main {tag}")]
    check(all(_err(r, 409, "name_taken") for r in rs),
          f"{rule}: hidden categories count too (409 name_taken against a hidden sub or main)",
          [(r.status_code, r.text[:80]) for r in rs])

    # Myanmar names: the same rules among Myanmar names
    for cat, my in ((groc, f"ကုန် {tag}"), (fuel, f"ဆီ {tag}"), (food, f"စား {tag}"), (transport, f"သွား {tag}")):
        r = _patch(c, ah, cat["id"], name_my=my)
        check(r.status_code == 200, f"{rule}: Myanmar names can be set ({my})", f"{r.status_code} {r.text[:200]}")
    rs_bad = [_patch(c, ah, groc["id"], name_my="မ" * 61), _patch(c, ah, groc["id"], name_my=f"က - ခ {tag}"),
              _post(c, ah, name=f"My bad {tag}", name_my=f"က > ခ {tag}")]
    rs_taken = [_patch(c, ah, groc["id"], name_my=f"ဆီ {tag}"),          # another sub's
                _patch(c, ah, food["id"], name_my=f"သွား {tag}"),         # another main's
                _patch(c, ah, groc["id"], name_my=f"သွား {tag}"),         # another main's, from a sub
                _post(c, ah, name=f"My new {tag}", name_my=f"ဆီ {tag}"),  # a sub's, for a new main
                _post(c, ah, parent_id=transport["id"], name=f"My new sub {tag}", name_my=f"ကုန် {tag}")]
    own = _patch(c, ah, groc["id"], name_my=f"စား {tag}")                # its own main's: allowed
    trimmed = _patch(c, ah, fuel["id"], name_my=f"  ဆီ {tag}  ")
    check(all(_err(r, 422, "bad_name") for r in rs_bad) and all(_err(r, 409, "name_taken") for r in rs_taken)
          and own.status_code == 200 and trimmed.status_code == 200 and trimmed.json().get("name_my") == f"ဆီ {tag}",
          f"{rule}: Myanmar names follow the same rules (length, separators, unique per level, other level except "
          "its own main)", [(r.status_code, r.text[:80]) for r in rs_bad + rs_taken + [own, trimmed]])


# -------------------------------------------------------------------------------------------------------------- hide
def _prompt_lines():
    """{main: [subs]} from the category list in the prompt the fake AI got for a text extraction (run in-process; the
    fake SDK clients keep their last call's arguments in stubenv.LAST_KWARGS)."""
    import transaction_routes as tr
    from models import TextExtractionRequest

    stubenv.LAST_KWARGS.clear()
    _backend_async(lambda: tr._extract_transaction_from_text(TextExtractionRequest(text="coffee 2.5 dollars"),
                                                             {"_id": None}, "usd"))
    texts = []

    def walk(v):
        if isinstance(v, str):
            texts.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif hasattr(v, "model_dump"):
            walk(v.model_dump())
        elif hasattr(v, "__dict__"):
            walk(vars(v))
    walk(dict(stubenv.LAST_KWARGS))
    text = "\n".join(t for t in texts if "AVAILABLE CATEGORIES" in t)
    out_part = text.split("OUTFLOW:", 1)[1] if "OUTFLOW:" in text else ""
    lines = {}
    for line in out_part.splitlines():
        m = re.match(r"- (.+?): (.*)$", line.strip())
        if m:
            lines[m.group(1)] = [s.strip() for s in m.group(2).split(",")]
        elif lines and line.strip() == "":
            break
    return lines


def _budget_list():
    """{main: [subs]} from the category list the budget prompts offer the AI (budget_service._categories_list)."""
    import budget_service
    from sql.categories import load_index
    text = budget_service._categories_list(_backend_async(load_index))
    out = {}
    for line in text.splitlines():
        m = re.match(r"- (.+?): \[(.*)\]$", line.strip())
        if m:
            out[m.group(1)] = [s.strip() for s in m.group(2).split(",")]
    return out


@_section
def hide(c, admins, users, tag):
    name = ("editor: hide removes from the app list and the fake AI's prompt; unhide restores; a sub hidden alone "
            "stays hidden when its main is unhidden")
    ah = _admin(c, "admin", admins)
    u = _person(c, tag, users)
    fuel, taxi, transport, food = _cat(FUEL), _cat(TAXI), _cat(TRANSPORT), _cat(FOOD)
    tname, fname = transport["name"], fuel["name"]

    def state():
        lst = _app_list(c, u)
        tr = next((m for m in lst if m["id"] == transport["id"]), None)
        subs = [s["id"] for s in tr["subs"]] if tr else []
        prompt = _prompt_lines()
        budget_tree = _budget_list()
        return {"main": tr is not None, "fuel": fuel["id"] in subs, "taxi": taxi["id"] in subs,
                "prompt_main": tname in prompt, "prompt_fuel": fname in prompt.get(tname, []),
                "prompt_taxi": taxi["name"] in prompt.get(tname, []),
                "budget_fuel": fname in budget_tree.get(tname, []), "prompt_any": bool(prompt)}

    s0 = state()
    check(s0["prompt_any"] and s0 == {"main": True, "fuel": True, "taxi": True, "prompt_main": True, "prompt_fuel": True,
                                      "prompt_taxi": True, "budget_fuel": True, "prompt_any": True},
          f"{name}: before, the sub is in the app list, the fake AI's prompt and the budget prompt's list", s0)

    r = _patch(c, ah, fuel["id"], hidden=True)
    s1 = state()
    entry = _new_tx(c, u, category_id=fuel["id"])
    check(r.status_code == 200 and r.json().get("hidden") is True and not s1["fuel"] and not s1["prompt_fuel"]
          and not s1["budget_fuel"] and s1["taxi"] and s1["prompt_taxi"]
          and entry.status_code == 422 and _code(entry) == "category_hidden",
          f"{name}: hiding a sub removes it from the app list and the prompts, and a new entry in it is 422 "
          "category_hidden", (r.status_code, s1, entry.status_code))
    r = _patch(c, ah, fuel["id"], hidden=False)
    s2 = state()
    check(r.status_code == 200 and r.json().get("hidden") is False and s2 == s0,
          f"{name}: unhiding the sub restores it", s2)

    _patch(c, ah, taxi["id"], hidden=True)
    r = _patch(c, ah, transport["id"], hidden=True)
    s3 = state()
    listed = c.get(API, headers=ah).json()["outflow"]
    tr_admin = next((m for m in listed if m["id"] == transport["id"]), {})
    check(r.status_code == 200 and not s3["main"] and not s3["prompt_main"] and not s3["fuel"]
          and tr_admin.get("hidden") is True and any(s["id"] == fuel["id"] and not s["hidden"]
                                                     for s in tr_admin.get("subs", [])),
          f"{name}: hiding a main removes it and its subs from the app list and the prompt; the editor still lists "
          "it, its subs keep their own flags", s3)
    r = _patch(c, ah, transport["id"], hidden=False)
    s4 = state()
    check(r.status_code == 200 and s4["main"] and s4["fuel"] and not s4["taxi"] and s4["prompt_fuel"]
          and not s4["prompt_taxi"],
          f"{name}: unhiding the main restores it; the sub hidden alone stays hidden", s4)
    _patch(c, ah, taxi["id"], hidden=False)
    check(state() == s0, f"{name}: unhiding that sub too restores everything")

    # an unhide whose name clashes with a visible category: 409 name_taken
    clash = "editor: unhiding a category whose name clashes with a visible one is 409 name_taken"
    legacy, legacy_main = str(uuid.uuid4()), str(uuid.uuid4())
    db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES (%s, 'outflow', %s, %s, 91, true)",
           legacy, transport["id"], _cat(GROC)["name"].lower())
    db.sql("INSERT INTO categories (id, type, parent_id, name, position, hidden) VALUES (%s, 'outflow', NULL, %s, 91, true)",
           legacy_main, food["name"])
    r1 = _patch(c, ah, legacy, hidden=False)
    r2 = _patch(c, ah, legacy_main, hidden=False)
    r3 = _patch(c, ah, legacy, name_my=f"ဟောင်း {tag}")
    check(_err(r1, 409, "name_taken") and _err(r2, 409, "name_taken") and r3.status_code == 200
          and db.sql("SELECT hidden FROM categories WHERE id = %s", legacy)[0]["hidden"] is True,
          f"{clash} (a hidden legacy sub and main named like visible ones stay hidden; they can still get a Myanmar "
          "name)", [(r.status_code, r.text[:100]) for r in (r1, r2, r3)])
    r4 = _patch(c, ah, legacy, name=f"Old groceries {tag}")
    r5 = _patch(c, ah, legacy, hidden=False)
    r6 = _patch(c, ah, legacy_main, name=f"Old food {tag}", hidden=False)
    lst = _app_list(c, u)
    check(r4.status_code == 200 and r5.status_code == 200 and r6.status_code == 200
          and legacy in _app_ids(lst) and r6.json().get("hidden") is False,
          f"{clash}: after a rename the unhide works", [(r.status_code, r.text[:100]) for r in (r4, r5, r6)])


# --------------------------------------------------------------------------------------------------------- protected
@_section
def protected(c, admins, users, tag):
    name = "editor: protected categories can't be hidden; the catch-all can be renamed"
    ah = _admin(c, "admin", admins)
    u = _person(c, tag, users)
    listed = c.get(API, headers=ah).json()
    flags = {x["id"]: x["protected"] for t in listed.values() for m in t for x in [m] + m["subs"]}
    want = {_cat(k)["id"] for k in CATCH_ALLS + CORRECTIONS}
    check({i for i, p in flags.items() if p} == want,
          f"{name}: exactly the catch-alls and their mains, and the correction subs, are listed as protected",
          {i for i, p in flags.items() if p})
    rs = [_patch(c, ah, _cat(k)["id"], hidden=True) for k in CATCH_ALLS]
    check(all(_err(r, 409, "protected") for r in rs)
          and not any(_cat(k)["hidden"] for k in CATCH_ALLS),
          f"{name}: hiding a catch-all or its main is 409 protected (both types)", [(r.status_code, r.text[:100]) for r in rs])
    fb = _cat(CATCH_ALLS[0])
    r = _patch(c, ah, fb["id"], name=f"Everything Else {tag}", name_my=f"အခြားအရာ {tag}")
    lst = _app_list(c, u)
    subs = {s["id"]: s["name"] for m in lst for s in m["subs"]}
    tx = _new_tx(c, u, category_id=fb["id"])
    check(r.status_code == 200 and subs.get(fb["id"]) == f"Everything Else {tag}" and tx.status_code == 200
          and tx.json().get("sub_category") == f"Everything Else {tag}",
          f"{name}: the catch-all is renamed and still takes entries", (r.status_code, r.text[:200]))
    r = _patch(c, ah, fb["id"], name=f"Everything Else {tag}", hidden=False)
    check(r.status_code == 200, f"{name}: hidden=false on a protected category is fine", r.text[:200])


# --------------------------------------------------------------------------------------------------------- add_order
@_section
def add_order(c, admins, users, tag):
    name = "editor: add a main and a sub; reorder siblings; a bad order is 422"
    ah = _admin(c, "admin", admins)
    u = _person(c, tag, users)
    food, groc, fuel, emp = _cat(FOOD), _cat(GROC), _cat(FUEL), _cat("inflow:employment_income")
    r = _post(c, ah, name=f"  Pets {tag} ", name_my=f"အိမ်မွေးတိရစ္ဆာန် {tag}", icon="favorite")
    pm = r.json() if r.status_code == 201 else {}
    check(r.status_code == 201 and pm.get("name") == f"Pets {tag}" and pm.get("name_my") == f"အိမ်မွေးတိရစ္ဆာန် {tag}"
          and pm.get("icon") == "favorite" and pm.get("hidden") is False and pm.get("protected") is False
          and pm.get("subs") == [] and pm.get("parent_id") is None and pm.get("type") == "outflow" and pm.get("id"),
          f"{name}: a main is added (201) with its Myanmar name and icon", f"{r.status_code} {r.text[:300]}")
    r = _post(c, ah, parent_id=pm.get("id"), name=f"Vet {tag}", name_my=f"တိရစ္ဆာန်ဆေးခန်း {tag}")
    ps = r.json() if r.status_code == 201 else {}
    row = db.sql("SELECT * FROM categories WHERE id = %s", ps.get("id"))
    check(r.status_code == 201 and ps.get("parent_id") == pm.get("id") and ps.get("name") == f"Vet {tag}"
          and "icon" not in ps and row and row[0]["key"] is None and row[0]["icon"] is None,
          f"{name}: a sub is added under it (no key, no icon)", f"{r.status_code} {r.text[:300]}")
    r2 = _post(c, ah, parent_id=pm.get("id"), name=f"Food {tag}")
    lst = _app_list(c, u)
    check(lst and lst[-1]["id"] == pm.get("id") and [s["id"] for s in lst[-1]["subs"]] == [ps.get("id"),
                                                                                          r2.json().get("id")]
          and lst[-1]["icon"] == "favorite",
          f"{name}: the app's list shows the new main last with its subs in order", lst[-1:] if lst else lst)
    tx = _new_tx(c, u, category_id=ps.get("id"))
    check(tx.status_code == 200 and tx.json().get("main_category") == f"Pets {tag}",
          f"{name}: an entry can be made in the new sub", f"{tx.status_code} {tx.text[:200]}")
    r = _post(c, ah, name=f"No icon {tag}")
    check(r.status_code == 201 and r.json().get("icon") == "category", f"{name}: a main added without an icon gets "
          "\"category\"", r.text[:200])

    # icons
    rs = [_post(c, ah, name=f"Dog {tag}", icon="dog"), _post(c, ah, parent_id=food["id"], name=f"Ic {tag}", icon="home"),
          _patch(c, ah, groc["id"], icon="home"), _patch(c, ah, food["id"], icon="pets"),
          _patch(c, ah, food["id"], icon=None)]
    ok = _patch(c, ah, pm.get("id"), icon="home")
    check(all(_err(r, 422, "bad_icon") for r in rs) and ok.status_code == 200 and ok.json().get("icon") == "home",
          f"{name}: an icon must be one of the icon keys and is for mains only (422 bad_icon)",
          [(r.status_code, r.text[:80]) for r in rs + [ok]])

    # parents
    tm = _cat("outflow:transfer")
    rs = [_post(c, ah, parent_id=groc["id"], name=f"Under sub {tag}"),
          _post(c, ah, type_="inflow", parent_id=food["id"], name=f"Wrong type {tag}")]
    rs404 = [_post(c, ah, parent_id=str(uuid.uuid4()), name=f"No parent {tag}"),
             _post(c, ah, parent_id=tm["id"], name=f"Transfer child {tag}")]
    check(all(_err(r, 422, "bad_parent") for r in rs) and all(_err(r, 404, "not_found") for r in rs404),
          f"{name}: a sub's parent must be a main of the same type (422 bad_parent; an unknown or transfer parent is "
          "404)", [(r.status_code, r.text[:80]) for r in rs + rs404])

    # reorder subs and mains
    admin_food = next(m for m in c.get(API, headers=ah).json()["outflow"] if m["id"] == food["id"])
    ids = [s["id"] for s in admin_food["subs"]]
    r = _order(c, ah, "outflow", food["id"], list(reversed(ids)))
    admin_food2 = next(m for m in c.get(API, headers=ah).json()["outflow"] if m["id"] == food["id"])
    app_food = next(m for m in _app_list(c, u) if m["id"] == food["id"])
    check(r.status_code == 200 and [s["id"] for s in admin_food2["subs"]] == list(reversed(ids))
          and [s["id"] for s in app_food["subs"]] == [i for i in reversed(ids)
                                                      if any(s["id"] == i for s in app_food["subs"])]
          and app_food["sub_categories"] == [s["name"] for s in app_food["subs"]],
          f"{name}: reordering subs shows in the editor and the app at once", f"{r.status_code} {r.text[:200]}")
    mains = [m["id"] for m in c.get(API, headers=ah).json()["outflow"]]
    new_order = [pm.get("id")] + [i for i in mains if i != pm.get("id")]
    r = _order(c, ah, "outflow", None, new_order)
    lst = _app_list(c, u)
    check(r.status_code == 200 and [m["id"] for m in c.get(API, headers=ah).json()["outflow"]] == new_order
          and lst and lst[0]["id"] == pm.get("id"),
          f"{name}: reordering mains shows in the editor and the app at once", f"{r.status_code} {r.text[:200]}")
    bad = [_order(c, ah, "outflow", None, new_order[:-1]),                       # one missing
           _order(c, ah, "outflow", None, new_order + [new_order[0]]),           # a duplicate
           _order(c, ah, "outflow", None, new_order + [str(uuid.uuid4())]),      # an unknown id
           _order(c, ah, "outflow", None, new_order + [_cat("outflow:transfer")["id"]]),  # the transfer main
           _order(c, ah, "outflow", food["id"], ids[:-1] + [fuel["id"]]),         # another main's sub
           _order(c, ah, "inflow", None, new_order),                             # the other type's mains
           _order(c, ah, "outflow", food["id"], [])]
    bad_parent = [_order(c, ah, "outflow", groc["id"], [])]
    bad_parent_type = [_order(c, ah, "inflow", food["id"], ids)]
    after = [m["id"] for m in c.get(API, headers=ah).json()["outflow"]]
    check(all(_err(r, 422, "bad_order") for r in bad) and all(_err(r, 422, "bad_parent") for r in bad_parent
                                                               + bad_parent_type)
          and after == new_order,
          f"{name}: an order that isn't exactly the siblings is 422 bad_order (nothing changes); a sub or other-type "
          "parent is 422 bad_parent", [(r.status_code, r.text[:80]) for r in bad + bad_parent + bad_parent_type])
    r = _order(c, ah, "inflow", None, [m["id"] for m in c.get(API, headers=ah).json()["inflow"]])
    check(r.status_code == 200 and emp["id"] in [m["id"] for m in r.json().get("inflow", [])],
          f"{name}: the reorder answer is the editor list", r.text[:200])


# --------------------------------------------------------------------------------------------------------------- log
@_section
def log(c, admins, users, tag):
    name = "editor: every write is in the admin log"
    ah = _admin(c, "admin", admins)
    aid = admins[-1]
    food, groc = _cat(FOOD), _cat(GROC)
    m = _post(c, ah, name=f"Logged {tag}").json()
    s = _post(c, ah, parent_id=m["id"], name=f"Logged sub {tag}").json()
    _patch(c, ah, groc["id"], name=f"Logged groc {tag}", name_my=f"လော့ {tag}")
    _patch(c, ah, m["id"], icon="home")
    _patch(c, ah, s["id"], hidden=True)
    _patch(c, ah, s["id"], hidden=False)
    _patch(c, ah, m["id"], name=f"Logged both {tag}", hidden=True)
    _order(c, ah, "outflow", food["id"],
           list(reversed([x["id"] for x in next(x for x in c.get(API, headers=ah).json()["outflow"]
                                                if x["id"] == food["id"])["subs"]])))
    n_before = len(db.sql("SELECT 1 FROM admin_action_logs WHERE admin_id = %s AND action <> %s", aid, "admin_login"))
    _post(c, ah, name="  ")                              # refused: no log line
    _patch(c, ah, _cat(CATCH_ALLS[0])["id"], hidden=True)
    _patch(c, ah, groc["id"], name=f"Logged groc {tag}")  # no change: no log line
    _patch(c, ah, groc["id"], hidden=False)               # no change: no log line
    _order(c, ah, "outflow", None, [x["id"] for x in c.get(API, headers=ah).json()["outflow"]])  # same order: none
    rows = db.sql("SELECT action, details, admin_email FROM admin_action_logs WHERE admin_id = %s AND action <> %s "
                  "ORDER BY timestamp, id", aid, "admin_login")
    actions = [r["action"] for r in rows]
    want = ["category_created", "category_created", "category_updated", "category_updated", "category_hidden",
            "category_unhidden", "category_updated", "category_hidden", "categories_reordered"]
    det = "\n".join(r["details"] or "" for r in rows)
    check(sorted(actions) == sorted(want) and len(rows) == n_before
          and f"Logged {tag}" in det and f"Logged groc {tag}" in det and groc["name"] in det
          and f"လော့ {tag}" in det and "home" in det and food["name"] in det
          and all(r["admin_email"] for r in rows),
          f"{name} (created, updated, hidden, unhidden, reordered, with names; refused and unchanged writes are not "
          "logged)", (actions, det[:600]))


# ---------------------------------------------------------------------------------------------------------- transfer
@_section
def transfer(c, admins, users, tag):
    name = "editor: transfer categories are 404 and not listed"
    ah = _admin(c, "admin", admins)
    listed = c.get(API, headers=ah).json()
    ids = {x["id"] for t in listed.values() for m in t for x in [m] + m["subs"]}
    tids = [_cat(k)["id"] for k in TRANSFERS]
    names = {x["name"] for t in listed.values() for m in t for x in [m] + m["subs"]}
    check(not (ids & set(tids)) and "Transfer" not in names and "Family wallet" not in names,
          f"{name}: never in the editor's list", ids & set(tids))
    rs = [_patch(c, ah, i, name=f"Moved {tag}") for i in tids] + [_patch(c, ah, i, hidden=True) for i in tids] \
        + [_patch(c, ah, i, name_my=f"လွှဲ {tag}") for i in tids] + [_patch(c, ah, str(uuid.uuid4()), name="x")]
    check(all(_err(r, 404, "not_found") for r in rs)
          and all(_cat(k)["name"] in ("Transfer", "Family wallet") for k in TRANSFERS),
          f"{name}: changing one (or an unknown id) is 404 not_found", [(r.status_code, r.text[:80]) for r in rs])
    r = _order(c, ah, "outflow", _cat("outflow:transfer")["id"], [_cat("outflow:transfer/family_wallet")["id"]])
    check(_err(r, 404, "not_found"), f"{name}: reordering under the transfer main is 404", r.text[:200])
    r = _post(c, ah, name="Transfer")
    r2 = _post(c, ah, parent_id=_cat(FOOD)["id"], name="family WALLET")
    check(_err(r, 409, "name_taken") and _err(r2, 409, "name_taken"),
          f"{name}: their names are taken all the same (an older app sends them for transfers)",
          [(x.status_code, x.text[:80]) for x in (r, r2)])


# ------------------------------------------------------------------------------------------------------------ drafts
def _migration_module():
    import importlib.util
    folder = os.path.join(ROOT, "backend", "alembic", "versions")
    path = next((os.path.join(folder, f) for f in os.listdir(folder) if f.endswith("_category_names_my.py")), None)
    if path is None:
        return None
    spec = importlib.util.spec_from_file_location("category_names_my_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rule_problems(tree):
    """The name rules applied to the Myanmar drafts, written out here independently of the server's checks."""
    problems = []
    for type_, mains in tree.items():
        mains_my = [(m.get("name_my") or "") for m in mains]
        subs = [(m.get("name_my") or "", s.get("name_my") or "") for m in mains for s in m["subs"]]
        for v in mains_my + [s for _, s in subs]:
            t = v.strip()
            if t != v or not 1 <= len(t) <= 60 or " - " in t or " > " in t:
                problems.append((type_, "format", v))
        low = [v.lower() for v in mains_my]
        problems += [(type_, "main twice", v) for v in set(low) if low.count(v) > 1]
        low_subs = [s.lower() for _, s in subs]
        problems += [(type_, "sub twice", v) for v in set(low_subs) if low_subs.count(v) > 1]
        for main_my, sub_my in subs:
            if sub_my.lower() in low and sub_my.lower() != main_my.lower():
                problems.append((type_, "sub equals another main", sub_my))
    return problems


def drafts():
    import test_plans as t  # noqa: E402  (alembic helper)
    import category_defaults as cd
    from plans_subscription_checks import head_revision  # noqa: E402

    DEFAULT_TREE, TRANSFER_KEYS = cd.DEFAULT_TREE, cd.TRANSFER_KEYS
    TRANSFER_MAIN_NAME_MY = getattr(cd, "TRANSFER_MAIN_NAME_MY", None)
    TRANSFER_SUB_NAME_MY = getattr(cd, "TRANSFER_SUB_NAME_MY", None)
    mod = _migration_module()
    frozen = getattr(mod, "NAMES_MY", None) if mod else None
    want = {}
    for type_, mains in DEFAULT_TREE.items():
        for m in mains:
            want[m["key"]] = m.get("name_my")
            for s in m["subs"]:
                want[s["key"]] = s.get("name_my")
        want[TRANSFER_KEYS[type_].split("/")[0]] = TRANSFER_MAIN_NAME_MY
        want[TRANSFER_KEYS[type_]] = TRANSFER_SUB_NAME_MY
        want[cd.OWN_MOVE_KEYS[type_]] = cd.OWN_MOVE_SUB_NAME_MY
    n_subs = sum(1 for k in want if "/" in k)
    # The drafts migration predates the accounts one, which added the own-move subs and the inflow correction (with
    # their Myanmar names) and dropped Cash Withdrawal from the defaults.
    # Family & Pets came later still, and the same migration deleted Cash Withdrawal.
    added_later = (set(cd.OWN_MOVE_KEYS.values()) | {cd.CORRECTION_KEYS["inflow"]}
                   | {k for k in want if k.startswith("outflow:family_pets")})
    cash_withdrawal = {CASH_WITHDRAWAL: "ငွေသား ထုတ်ယူမှု"}
    want_frozen = {**{k: v for k, v in want.items() if k not in added_later}, **cash_withdrawal}
    check(mod is not None and getattr(mod, "down_revision", None) == REV_FINISH and frozen == want_frozen
          and n_subs == 102 and all(want.values()),
          "drafts: the migration's frozen copy equals the defaults of its day (102 subs now: 98 seeded and the 4 "
          "transfer ones, and every main)", (mod and mod.down_revision, n_subs, frozen and set(frozen) ^ set(want_frozen)))
    with_transfer = {k: [dict(m) for m in v] for k, v in DEFAULT_TREE.items()}
    for type_ in with_transfer:
        with_transfer[type_].append({"name_my": TRANSFER_MAIN_NAME_MY, "subs": [{"name_my": TRANSFER_SUB_NAME_MY},
                                                                       {"name_my": cd.OWN_MOVE_SUB_NAME_MY}]})
    problems = _rule_problems(with_transfer)
    check(not problems, "drafts: the Myanmar drafts follow the name rules (with the transfer categories and the own-move sub)", problems)
    doc_path = os.path.join(ROOT, "docs", "category-names-my-review.md")
    doc = open(doc_path, encoding="utf-8").read() if os.path.exists(doc_path) else ""
    rows = {}
    for line in doc.splitlines():
        cells = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(cells) >= 2:
            rows.setdefault(cells[0], set()).add(cells[1])
    missing = []
    for type_, mains in DEFAULT_TREE.items():
        for m in mains:
            if (m.get("name_my") or "\0") not in doc or m["name"] not in doc:
                missing.append(m["name"])
            missing += [s["name"] for s in m["subs"] if s.get("name_my") not in rows.get(s["name"], set())]
    check(doc and not missing and TRANSFER_SUB_NAME_MY and doc.count(TRANSFER_SUB_NAME_MY) >= 2 and not doc.startswith("﻿"),
          "drafts: the review document lists every draft next to its English name (UTF-8, no BOM)", missing[:10])

    name = "drafts: every seeded category has a name_my after migration, and an admin-set name_my is not overwritten"
    snap = _snapshot()
    # Going below the accounts migration deletes its categories; coming back up makes them again with new ids.
    later_ids = {r["key"]: r["id"] for r in db.sql("SELECT key, id FROM categories WHERE key = ANY(%s)", sorted(added_later))}
    head = head_revision()
    tag = uuid.uuid4().hex[:6]
    groc, fuel = _cat(GROC), _cat(FUEL)
    try:
        keyed = {r["key"]: r["name_my"] for r in db.sql("SELECT key, name_my FROM categories WHERE key IS NOT NULL")}
        check(keyed == want and all(want.values()), f"{name}: at head every seeded category has its draft (fresh seed or migration)",
              {k: (v, want.get(k)) for k, v in keyed.items() if v != want.get(k)})
        db.sql("UPDATE categories SET name_my = %s WHERE id = %s", f"Admin set {tag}", groc["id"])
        ok, out = t.alembic("downgrade", REV_FINISH)
        rows = {r["key"]: r["name_my"] for r in db.sql("SELECT key, name_my FROM categories WHERE key IS NOT NULL")}
        check(ok and rows.get(GROC) == f"Admin set {tag}" and all(v is None for k, v in rows.items() if k != GROC),
              f"{name}: downgrade clears the drafts and keeps an admin-set name", (ok, out[-300:]))
        db.sql("UPDATE categories SET name_my = %s WHERE id = %s", f"Admin too {tag}", fuel["id"])
        ok, out = t.alembic("upgrade", "head")
        rows = {r["key"]: r["name_my"] for r in db.sql("SELECT key, name_my FROM categories WHERE key IS NOT NULL")}
        check(ok and rows.get(GROC) == f"Admin set {tag}" and rows.get(FUEL) == f"Admin too {tag}"
              and all(v == want[k] for k, v in rows.items() if k not in (GROC, FUEL)) and set(rows) == set(want)
              and all(want.values()),
              name, (ok, out[-300:], {k: v for k, v in rows.items() if v != want.get(k)}))
    finally:
        ok, out = t.alembic("upgrade", "head")
        with t.connect() as conn:
            check(ok and t.current_revision(conn) == head, "drafts: the e2e database is left at head", out)
        for key, old_id in later_ids.items():  # give the re-made rows their old ids back so _restore keeps them
            for r in db.sql("SELECT id FROM categories WHERE key = %s AND id <> %s", key, old_id):
                # in one statement: the foreign key is checked at its end, so a main takes its subs along
                db.sql("WITH renamed AS (UPDATE categories SET id = %s WHERE id = %s) "
                       "UPDATE categories SET parent_id = %s WHERE parent_id = %s", old_id, r["id"], old_id, r["id"])
        _restore(snap)
        check(_snapshot() == snap, "drafts: the categories table is left as it was")


SECTIONS = {"access": access, "rename": rename, "rules": rules, "hide": hide, "protected": protected,
            "add_order": add_order, "log": log, "transfer": transfer, "drafts": drafts}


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
