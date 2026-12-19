"""Admin redesign Step 2, Round B: deleting and data (docs/superpowers/specs/2026-12-19-admin-step2-round-b-design.md).

Sections (named on the command line, all by default):
  currency -- the currencies editor: list, add, edit, switch on and off, order; who may; the word rules and the
    sign-up currency; two admins at once.
  clean -- no throwaway users, admins or test currencies are left; keep this section last.
"""
import os
import sys
import threading
import uuid
from datetime import UTC, datetime

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

if stubenv.BACKEND not in sys.path:
    sys.path.insert(0, stubenv.BACKEND)

db = __import__("pgcompat").get_db()
failures = 0
BASE = "http://127.0.0.1:8765"
PREFIX = "ad-"
PW = "secret123"
TEST_CODES = ("xta", "xtb")


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _admin(c, role):
    import admin_utils
    email, pw = f"{PREFIX}{role}-{uuid.uuid4().hex[:8]}@example.com", "ad-admin-pass-1"
    aid = str(uuid.uuid4())
    db.admins.insert_one({"_id": aid, "name": f"ad {role}", "email": email,
                          "password": admin_utils.get_password_hash(pw), "role": role,
                          "created_at": datetime.now(UTC), "last_login": None})
    r = c.post("/api/admin/login", json={"email": email, "password": pw})
    return {"Authorization": "Bearer " + r.json().get("access_token", "")}, aid


def _person(c, made, label):
    """A verified person (id, email, h: the auth header), its id added to `made`."""
    email = f"{PREFIX}{label}-{uuid.uuid4().hex[:8]}@example.com"
    c.post("/api/auth/register", json={"name": label, "email": email, "password": PW})
    uid = db.users.find_one({"email": email})["_id"]
    made.append(uid)
    db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
    token = c.post("/api/auth/login", json={"email": email, "password": PW}).json().get("access_token")
    return {"id": uid, "email": email, "h": {"Authorization": f"Bearer {token}"}}


def _cleanup(made_users, made_admins):
    if made_users:
        db.sql("DELETE FROM users WHERE id = ANY(%s)", made_users)
    if made_admins:
        db.sql("DELETE FROM admins WHERE id = ANY(%s)", made_admins)
        db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", made_admins)


def _code(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return None
    return d.get("code") if isinstance(d, dict) else None


def _detail(r):
    try:
        d = r.json().get("detail")
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def _logs(admin_id, action):
    return db.sql("SELECT details, target_user_id FROM admin_action_logs WHERE admin_id = %s AND action = %s",
                  admin_id, action)


# ------------------------------------------------------------------------------------------------------- currency
def section_currency():
    import httpx
    c = httpx.Client(base_url=BASE, timeout=60)
    made_users, made_admins = [], []
    seeds = None
    try:
        # ---- the pure helpers
        from currency_admin_routes import alias_owner, clean_aliases, switch_off_refusal
        check(clean_aliases([" Ks ", "ks", "", "XTA", "Toe"], "xta") == ["ks", "toe"],
              "currency: clean_aliases lowercases, trims, drops empties, the own code and duplicates")
        for bad, what in ((["w%d" % i for i in range(21)], "21 words"), (["x" * 21], "a 21-character word")):
            try:
                clean_aliases(bad, "xta")
                ok = False
            except ValueError:
                ok = True
            check(ok, f"currency: clean_aliases refuses {what}")
        check(len(clean_aliases(["w%d" % i for i in range(20)], "xta")) == 20 and clean_aliases(["x" * 20], "xta"),
              "currency: clean_aliases accepts 20 words and a 20-character word")
        rows = [{"code": "mmk", "active": True, "aliases": ["k", "ks"]}, {"code": "usd", "active": True, "aliases": []},
                {"code": "xta", "active": False, "aliases": []}]
        check(alias_owner("ks", rows, "xta") == "mmk" and alias_owner(" USD ", rows, "xta") == "usd"
              and alias_owner("ks", rows, "mmk") is None and alias_owner("zzz", rows, "xta") is None,
              "currency: alias_owner names another currency holding the word as alias or code")
        check(switch_off_refusal("usd", rows) == "signup_currency", "currency: the sign-up currency is never switched off")
        only = [{"code": "xta", "active": True, "aliases": []}, {"code": "mmk", "active": False, "aliases": []}]
        check(switch_off_refusal("xta", only) == "last_active" and switch_off_refusal("mmk", only) is None,
              "currency: the last switched-on currency is never switched off")

        # ---- set up
        db.sql("DELETE FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))
        seeds = db.sql("SELECT code, position, active FROM currencies ORDER BY position, code")
        ah, admin_id = _admin(c, "admin")
        sh, super_id = _admin(c, "super_admin")
        mh, mod_id = _admin(c, "moderator")
        made_admins += [admin_id, super_id, mod_id]
        p = _person(c, made_users, "cur")

        # ---- who may
        r = c.get("/api/admin/currencies", headers=mh)
        items = r.json().get("items") if r.status_code == 200 else []
        mmk = next((i for i in items if i["code"] == "mmk"), {})
        check(r.status_code == 200 and "ks" in mmk.get("aliases", []) and mmk.get("signup_default") is False
              and next((i for i in items if i["code"] == "usd"), {}).get("signup_default") is True,
              "currency: a moderator reads the list with aliases and the sign-up flag", f"{r.status_code} {r.text[:200]}")
        check(c.get("/api/admin/currencies").status_code in (401, 403), "currency: the list needs an admin sign-in")
        body = {"code": "xta", "symbol": "T$", "name": "Test dollar", "decimals": 2}
        for verb, path, payload in (("post", "", body), ("patch", "/xta", {"symbol": "Q"}),
                                    ("put", "/order", {"codes": ["mmk", "usd", "thb"]})):
            r = getattr(c, verb)("/api/admin/currencies" + path, headers=mh, json=payload)
            check(r.status_code == 403, f"currency: a moderator is refused {verb.upper()} {path or '/'}", str(r.status_code))
        check(not db.sql("SELECT 1 FROM currencies WHERE code = 'xta'"), "currency: the refused moderator write made nothing")

        # ---- add
        last_pos = max(s["position"] for s in seeds)
        r = c.post("/api/admin/currencies", headers=ah, json={"code": " XTA ", "symbol": "T$", "name": "Test dollar",
                                                               "decimals": 2, "aliases": ["tdollar"]})
        j = r.json() if r.status_code == 201 else {}
        check(r.status_code == 201 and j.get("code") == "xta" and j.get("position") == last_pos + 1
              and j.get("aliases") == ["tdollar"] and j.get("active") is True and j.get("decimals") == 2,
              "currency: an admin adds a currency (code stored lowercase, last position)", f"{r.status_code} {r.text[:200]}")
        pub = c.get("/api/currencies").json().get("items", [])
        check(any(i["code"] == "xta" and i["active"] for i in pub),
              "currency: the public list shows the new currency at once")
        r = c.put("/api/auth/currency", headers=p["h"], json={"default_currency": "xta"})
        check(r.status_code == 200, "currency: a person can pick the new currency at once", f"{r.status_code} {r.text[:150]}")
        r = c.post("/api/admin/currencies", headers=ah, json=body)
        check(r.status_code == 409 and _code(r) == "currency_exists", "currency: the same code again is 409 currency_exists",
              f"{r.status_code} {r.text[:150]}")
        for bad in ({**body, "code": "xt"}, {**body, "code": "x1a"}, {**body, "code": ""}, {**body, "decimals": 5},
                    {**body, "decimals": -1}, {**body, "code": "xtc", "symbol": ""}, {**body, "code": "xtc", "extra": 1}):
            r = c.post("/api/admin/currencies", headers=ah, json=bad)
            check(r.status_code == 422, f"currency: POST {str({k: v for k, v in bad.items() if k != 'name'})[:60]} is 422",
                  f"{r.status_code} {r.text[:150]}")
        check(not db.sql("SELECT 1 FROM currencies WHERE code IN ('xt', 'x1a', 'xtc')"), "currency: refused adds wrote nothing")
        for words, owner in ((["KS"], "mmk"), ([" Kyat "], "mmk"), (["\u1000\u103b\u1015\u103a"], "mmk"), (["usd"], "usd"),
                             (["THB"], "thb")):
            r = c.post("/api/admin/currencies", headers=ah, json={**body, "code": "xtb", "aliases": words})
            d = _detail(r)
            check(r.status_code == 409 and d.get("code") == "alias_taken" and d.get("currency") == owner,
                  f"currency: adding the word {words[0]!r} is 409 alias_taken naming {owner}", f"{r.status_code} {r.text[:150]}")
        check(not db.sql("SELECT 1 FROM currencies WHERE code = 'xtb'"), "currency: the refused adds left no xtb")
        r = c.post("/api/admin/currencies", headers=ah, json={**body, "code": "xtb", "aliases": ["w" * 21]})
        check(r.status_code == 422 and _code(r) == "bad_aliases", "currency: a 21-character word is 422 bad_aliases",
              f"{r.status_code} {r.text[:150]}")

        # ---- edit
        for bad in ({"decimals": 0}, {"code": "xtb"}, {}, {"symbol": ""}, {"symbol": None}):
            r = c.patch("/api/admin/currencies/xta", headers=ah, json=bad)
            check(r.status_code == 422, f"currency: PATCH {bad} is 422", f"{r.status_code} {r.text[:150]}")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"symbol": "TT", "aliases": ["tdollar", "tdl"]})
        check(r.status_code == 200 and r.json().get("symbol") == "TT" and r.json().get("aliases") == ["tdollar", "tdl"],
              "currency: an admin changes the sign and the words", f"{r.status_code} {r.text[:150]}")
        det = [x["details"] for x in _logs(admin_id, "currency_updated")]
        check(len(det) == 1 and "symbol T$ -> TT" in det[0] and "aliases tdollar -> tdollar, tdl" in det[0]
              and det[0].startswith("XTA:"), "currency: the log names both changes", str(det))
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"symbol": "TT"})
        check(r.status_code == 200 and len(_logs(admin_id, "currency_updated")) == 1,
              "currency: a change that changes nothing writes no log")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"aliases": ["ks"]})
        check(r.status_code == 409 and _detail(r).get("code") == "alias_taken" and _detail(r).get("currency") == "mmk",
              "currency: a word of another currency can't be added by an edit", f"{r.status_code} {r.text[:150]}")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"name_my": "\u1000\u103b\u1015\u103a\u1010\u1005\u103a"})
        check(r.status_code == 200 and r.json().get("name_my"), "currency: an admin sets the Myanmar name")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"name_my": ""})
        check(r.status_code == 200 and r.json().get("name_my") is None, "currency: an empty Myanmar name clears it")

        # ---- switch off and on
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"active": False})
        check(r.status_code == 200 and r.json().get("active") is False, "currency: an admin switches a currency off",
              f"{r.status_code} {r.text[:150]}")
        r = c.put("/api/auth/currency", headers=p["h"], json={"default_currency": "xta"})
        check(r.status_code == 422 and _code(r) == "currency_not_available",
              "currency: a switched-off currency can't be picked", f"{r.status_code} {r.text[:150]}")
        pub = c.get("/api/currencies").json().get("items", [])
        check(any(i["code"] == "xta" and i["active"] is False for i in pub),
              "currency: the public list shows it switched off at once")
        check(len(_logs(admin_id, "currency_switched_off")) == 1 and _logs(admin_id, "currency_switched_off")[0]["details"] == "XTA"
              and _logs(admin_id, "currency_switched_off")[0]["target_user_id"] is None,
              "currency: switching off is logged without a person")
        r = c.patch("/api/admin/currencies/usd", headers=ah, json={"active": False})
        check(r.status_code == 409 and _code(r) == "signup_currency", "currency: the sign-up currency can't be switched off",
              f"{r.status_code} {r.text[:150]}")
        r = c.patch("/api/admin/currencies/xta", headers=sh, json={"active": True})
        check(r.status_code == 200 and r.json().get("active") is True and len(_logs(super_id, "currency_switched_on")) == 1,
              "currency: a super admin switches it back on (and the log is theirs)")
        r = c.patch("/api/admin/currencies/zzz", headers=ah, json={"symbol": "Q"})
        check(r.status_code == 404 and _code(r) == "currency_not_found", "currency: an unknown code is 404 currency_not_found",
              f"{r.status_code} {r.text[:150]}")
        # the last switched-on currency: only xta stays on
        keep = {s["code"]: s["active"] for s in seeds}
        db.sql("UPDATE currencies SET active = (code = 'xta')")
        r = c.patch("/api/admin/currencies/xta", headers=ah, json={"active": False})
        check(r.status_code == 409 and _code(r) == "last_active", "currency: the last switched-on currency can't be switched off",
              f"{r.status_code} {r.text[:150]}")
        for code, was in keep.items():
            db.sql("UPDATE currencies SET active = %s WHERE code = %s", was, code)

        # ---- order
        codes = [r_["code"] for r_ in db.sql("SELECT code FROM currencies ORDER BY position, code")]
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": codes[:-1]})
        check(r.status_code == 422 and _code(r) == "bad_order", "currency: an order missing a code is 422 bad_order")
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": codes + [codes[0]]})
        check(r.status_code == 422 and _code(r) == "bad_order", "currency: an order with a code twice is 422 bad_order")
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": ["x" * 3] + codes[1:]})
        check(r.status_code == 422 and _code(r) == "bad_order", "currency: an order with an unknown code is 422 bad_order")
        new_order = list(reversed(codes))
        before_logs = len(_logs(admin_id, "currencies_reordered"))
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": new_order})
        got = [i["code"] for i in r.json().get("items", [])] if r.status_code == 200 else []
        pos = [x["code"] for x in db.sql("SELECT code FROM currencies ORDER BY position")]
        poss = [x["position"] for x in db.sql("SELECT position FROM currencies ORDER BY position")]
        check(r.status_code == 200 and got == new_order and pos == new_order and poss == list(range(1, len(codes) + 1)),
              "currency: a full new order is saved with positions 1..n", f"{r.status_code} {got} {pos} {poss}")
        check(len(_logs(admin_id, "currencies_reordered")) == before_logs + 1, "currency: the new order is logged once")
        pub = [i["code"] for i in c.get("/api/currencies").json().get("items", [])]
        check(pub == new_order, "currency: the public list follows the new order at once", str(pub))
        r = c.put("/api/admin/currencies/order", headers=ah, json={"codes": new_order})
        check(r.status_code == 200 and len(_logs(admin_id, "currencies_reordered")) == before_logs + 1,
              "currency: the same order again is 200 and writes no new log")

        # ---- two admins at once with the same new word
        db.sql("DELETE FROM currencies WHERE code = 'xtb'")
        results = {}
        gate = threading.Barrier(2)

        def run(name, fn):
            cl = httpx.Client(base_url=BASE, timeout=60)
            gate.wait()
            results[name] = fn(cl)

        t1 = threading.Thread(target=run, args=("add", lambda cl: cl.post(
            "/api/admin/currencies", headers=ah, json={"code": "xtb", "symbol": "B", "name": "Test b", "decimals": 0,
                                                       "aliases": ["samew"]})))
        t2 = threading.Thread(target=run, args=("edit", lambda cl: cl.patch(
            "/api/admin/currencies/xta", headers=sh, json={"aliases": ["samew"]})))
        t1.start(); t2.start(); t1.join(); t2.join()
        ok_n = sum(1 for r_ in results.values() if r_.status_code in (200, 201))
        bad_n = sum(1 for r_ in results.values() if r_.status_code == 409 and _code(r_) == "alias_taken")
        holders = db.sql("SELECT code FROM currencies WHERE 'samew' = ANY(aliases)")
        check(ok_n == 1 and bad_n == 1 and len(holders) == 1,
              "currency: two admins adding the same new word at once: one wins, one is 409 alias_taken",
              f"{[(k, v.status_code) for k, v in results.items()]} holders {holders}")

        # ---- two admins add the same new code at once
        db.sql("DELETE FROM currencies WHERE code = 'xtb'")
        results.clear()
        gate = threading.Barrier(2)
        mk = lambda cl: cl.post("/api/admin/currencies", headers=ah, json={"code": "xtb", "symbol": "B", "name": "Test b", "decimals": 0})  # noqa: E731
        t1 = threading.Thread(target=run, args=("one", mk))
        t2 = threading.Thread(target=run, args=("two", mk))
        t1.start(); t2.start(); t1.join(); t2.join()
        codes_ = sorted(v.status_code for v in results.values())
        check(codes_ == [201, 409] and len(db.sql("SELECT 1 FROM currencies WHERE code = 'xtb'")) == 1,
              "currency: two admins adding the same new code at once: one 201, one 409", str(codes_))
    finally:
        # put the seeds back, then remove the test currencies and everything that used them
        _cleanup(made_users, [])
        db.sql("DELETE FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))
        if seeds:
            for s in seeds:
                db.sql("UPDATE currencies SET position = %s, active = %s WHERE code = %s",
                       s["position"], s["active"], s["code"])
        try:
            ah2, aid2 = _admin(c, "admin")  # any admin write re-reads the server's list from the table
            made_admins.append(aid2)
            c.put("/api/admin/currencies/order",
                  headers=ah2, json={"codes": [s["code"] for s in (seeds or [])]})
        except Exception:  # noqa: BLE001
            pass
        _cleanup([], made_admins)


# --------------------------------------------------------------------------------------------------------------- clean
def section_clean():
    n = db.sql("SELECT count(*) AS n FROM users WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    m = db.sql("SELECT count(*) AS n FROM admins WHERE email LIKE %s", PREFIX + "%")[0]["n"]
    k = db.sql("SELECT count(*) AS n FROM currencies WHERE code = ANY(%s)", list(TEST_CODES))[0]["n"]
    check(n == 0 and m == 0 and k == 0, "clean: no throwaway users, admins or test currencies are left",
          f"users {n}, admins {m}, currencies {k}")


SECTIONS = {"currency": section_currency, "clean": section_clean}


def main():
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
