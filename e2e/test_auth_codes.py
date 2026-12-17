"""Sign-in codes off users (docs/superpowers/specs/2026-12-17-auth-codes-and-bill-race-design.md). One function per
section, called from main(); name sections on the command line to run only those (all by default). `migration` always
runs last.

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  schema -- Task 3: the email_verifications table (columns, constraints, cascade) and the two users columns that moved.
  verification -- Task 3: the link is stored hashed; wrong, right, expired, resent and double-clicked links answer as
    they always did.
  migration -- Task 3: the a8c4e2f6d1b9 revision, downgrade and upgrade, with links issued before it (a real token
    verifies, no expiry gets 48 hours). Downgrades the SHARED e2e database, leaves it at head: run nothing else against
    the stub at the same time. Always runs last.
"""
import hashlib
import os
import secrets
import sys
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plans as t  # noqa: E402  (its alembic / connect helpers; it also runs stubenv)
import test_family as tf  # noqa: E402  (_columns, _expect_cols, _violates, _backend_async, _registrar, BASE)
import test_family_deletions as fd  # noqa: E402  (_race)
import test_api as tapi  # noqa: E402  (latest_verify_token, latest_otp; its suite runs only under __main__)

db = tf.db
failures = 0

REVISION = "a8c4e2f6d1b9"
BEFORE = "d4f8b2a6c9e1"

GENERIC_VERIFY_ERROR = "Invalid or expired verification link. Please request a new one."
VERIFIED_OK = "Email verified successfully! Your account is now active."
ALREADY = "Email is already verified. You can log in."


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""))


def _sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _row(user_id):
    rows = db.sql("SELECT * FROM email_verifications WHERE user_id = %s", user_id)
    return rows[0] if rows else None


def _latest(email):
    """tapi.latest_verify_token, tolerating an outbox that does not exist yet (a fresh database removes it)."""
    for _ in range(40):
        try:
            return tapi.latest_verify_token(email)
        except FileNotFoundError:
            time.sleep(0.25)
    return None


def _register(c, name, tag, made):
    """Register through the API (unverified) -> (id, email, link token from the outbox)."""
    email = f"ac-{name}-{tag}@example.com"
    r = c.post("/api/auth/register", json={"name": name, "email": email, "password": "secret123"})
    uid = r.json()["user"]["id"] if r.status_code == 200 else None
    if uid:
        made.append(uid)
    return uid, email, _latest(email)


def _next_token(email, old):
    """The token of the verification mail sent to `email` after `old` (the mail is sent from a background task)."""
    tok = old
    for _ in range(40):
        tok = _latest(email)
        if tok != old:
            return tok
        time.sleep(0.25)
    return tok


def _verify(c, email, token):
    return c.get("/api/auth/verify-email", params={"email": email, "token": token})


def section_schema():
    cols = tf._columns("email_verifications")
    check(bool(cols), "schema: the email_verifications table exists")
    if not cols:
        return
    tf._expect_cols("email_verifications", {"user_id": "NO", "token_hash": "NO", "expires_at": "NO", "created_at": "NO"})
    check(cols["created_at"]["column_default"] is not None, "schema: created_at has a default", cols["created_at"])
    ucols = tf._columns("users")
    check("verification_token" not in ucols and "verification_token_expires_at" not in ucols,
          "schema: users has neither verification_token nor verification_token_expires_at")
    check({"is_verified", "verified_at", "verified_via"} <= set(ucols),
          "schema: users keeps is_verified, verified_at and verified_via")

    tag = uuid.uuid4().hex[:8]
    uid = f"t-{tag}-u1"
    insert = "INSERT INTO email_verifications (user_id, token_hash, expires_at) VALUES (%s, %s, %s)"
    try:
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'x', %s, 'x')", uid, f"ac-schema-{tag}@example.com")
        check(tf._violates(insert, "no-such-user", "h", datetime.now(UTC)) is not None,
              "schema: an unknown user_id is refused")
        check(tf._violates(insert, uid, None, datetime.now(UTC)) is not None, "schema: a NULL token_hash is refused")
        check(tf._violates(insert, uid, "h", None) is not None, "schema: a NULL expires_at is refused")
        check(tf._violates(insert, uid, "h1", datetime.now(UTC)) is None, "schema: a valid row is accepted")
        row = _row(uid)
        check(row is not None and row["created_at"] is not None, "schema: created_at defaults to now()")
        check(tf._violates(insert, uid, "h2", datetime.now(UTC)) is not None,
              "schema: a second row for one person is refused")
        db.sql("DELETE FROM users WHERE id = %s", uid)
        check(_row(uid) is None, "schema: deleting the person removes their row")
    finally:
        db.sql("DELETE FROM users WHERE id = %s", uid)


def section_verification():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        # Register: the row holds the hash, the person's row holds nothing.
        p, p_email, tok = _register(c, "p", tag, made)
        check(bool(p and tok), "verification: P registers and the link is in the outbox", (p, tok))
        if not (p and tok):
            return
        row = _row(p)
        check(row is not None and row["token_hash"] == _sha(tok) and row["token_hash"] != tok,
              "verification: the row's token_hash is the sha256 of the link token, not the token")
        urow = db.sql("SELECT * FROM users WHERE id = %s", p)[0]
        check(not any(tok in str(v) for v in urow.values()), "verification: the token is in no column of P's users row")
        span = (row["expires_at"] - row["created_at"]).total_seconds() if row else None
        check(span is not None and abs(span - 48 * 3600) <= 60, "verification: the link lasts 48 hours", span)

        # Wrong and right tokens.
        r = _verify(c, p_email, "wrong")
        check(r.status_code == 400 and r.json().get("detail") == GENERIC_VERIFY_ERROR,
              "verification: a wrong token gives 400 with the generic message", f"{r.status_code} {r.text[:200]}")
        r = _verify(c, p_email, tok)
        check(r.status_code == 200 and r.json() == {"message": VERIFIED_OK}, "verification: the right token verifies",
              f"{r.status_code} {r.text[:200]}")
        urow = db.sql("SELECT is_verified, verified_at FROM users WHERE id = %s", p)[0]
        check(_row(p) is None and urow["is_verified"] is True and urow["verified_at"] is not None
              and abs((datetime.now(UTC) - urow["verified_at"]).total_seconds()) < 10,
              "verification: the row is gone, P is verified, verified_at is now", urow)
        r = _verify(c, p_email, tok)
        check(r.status_code == 200 and r.json() == {"message": ALREADY}, "verification: the same link again says already verified",
              f"{r.status_code} {r.text[:200]}")

        # Expired link.
        q, q_email, qtok = _register(c, "q", tag, made)
        db.sql("UPDATE email_verifications SET expires_at = now() - interval '1 minute' WHERE user_id = %s", q)
        r = _verify(c, q_email, qtok)
        still = db.sql("SELECT is_verified FROM users WHERE id = %s", q)[0]["is_verified"]
        check(r.status_code == 400 and r.json().get("detail") == GENERIC_VERIFY_ERROR and still is False and _row(q) is not None,
              "verification: an expired link gives 400, Q stays unverified, the row stays", f"{r.status_code} {r.text[:200]}")

        # Resend.
        r = c.post("/api/auth/resend-verification", json={"email": q_email})
        generic = "If that email is registered and not yet verified, a new verification link has been sent."
        check(r.status_code == 200 and r.json() == {"message": generic}, "verification: the resend gives the generic 200",
              f"{r.status_code} {r.text[:200]}")
        tok2 = _next_token(q_email, qtok)
        check(tok2 != qtok and _row(q) is not None and _row(q)["token_hash"] == _sha(tok2),
              "verification: the resend's new token replaces the old hash")
        r = _verify(c, q_email, qtok)
        check(r.status_code == 400 and r.json().get("detail") == GENERIC_VERIFY_ERROR, "verification: the old token gives 400",
              f"{r.status_code} {r.text[:200]}")
        r = _verify(c, q_email, tok2)
        check(r.status_code == 200 and r.json() == {"message": VERIFIED_OK}, "verification: the new token verifies",
              f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/resend-verification", json={"email": p_email})
        check(r.status_code == 200 and r.json() == {"message": generic} and _row(p) is None,
              "verification: a resend for a verified person makes no row", f"{r.status_code} {r.text[:200]}")
        r = c.post("/api/auth/resend-verification", json={"email": f"ac-nobody-{tag}@example.com"})
        check(r.status_code == 200 and r.json() == {"message": generic}, "verification: a resend for an unknown address gives the generic 200",
              f"{r.status_code} {r.text[:200]}")

        # One link clicked twice at once.
        rr, r_email, rtok = _register(c, "r", tag, made)
        path = f"/api/auth/verify-email?email={quote(r_email)}&token={quote(rtok)}"
        a, b = fd._race(("GET", path, {}), ("GET", path, {}))
        verified = db.sql("SELECT is_verified FROM users WHERE id = %s", rr)[0]["is_verified"]
        check(a.status_code == 200 and b.status_code == 200 and verified is True and _row(rr) is None,
              "verification: one link clicked twice at once answers 200 twice, verifies, leaves no row",
              (a.status_code, a.text[:100], b.status_code, b.text[:100]))
    finally:
        tf._cleanup_people(made)


def section_migration():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    ids = {k: f"t-{tag}-{k}" for k in ("v1", "v2", "v3", "v4")}
    emails = {k: f"ac-{k}-{tag}@example.com" for k in ids}
    t1, t2, t3, t4 = (secrets.token_urlsafe(32) for _ in range(4))
    with t.connect() as conn:
        at_head = t.current_revision(conn)
        try:
            check(at_head == REVISION, "migration: the e2e database is at the auth_codes revision", at_head)
            ok, out = t.alembic("downgrade", BEFORE)
            check(ok and t.current_revision(conn) == BEFORE and "email_verifications" not in t.table_names(conn)
                  and {"verification_token", "verification_token_expires_at"} <= t.column_names(conn, "users"),
                  "migration: downgrade drops email_verifications and brings back both users columns", out)

            seed = ("INSERT INTO users (id, name, email, password, is_verified, verification_token, "
                    "verification_token_expires_at) VALUES (%s, 'x', %s, 'x', %s, %s, {})")
            conn.execute(seed.format("now() + interval '10 hours'"), (ids["v1"], emails["v1"], False, t1))
            conn.execute(seed.format("NULL"), (ids["v2"], emails["v2"], False, t2))
            conn.execute(seed.format("now() + interval '10 hours'"), (ids["v3"], emails["v3"], True, t3))
            conn.execute(seed.format("now() - interval '1 hour'"), (ids["v4"], emails["v4"], False, t4))
            v1_exp = conn.execute("SELECT verification_token_expires_at FROM users WHERE id = %s", (ids["v1"],)).fetchone()[0]

            ok, out = t.alembic("upgrade", "head")
            check(ok and t.current_revision(conn) == at_head, "migration: upgrade to head runs on the seeded people", out)
            rows = {r[0]: r for r in conn.execute(
                "SELECT user_id, token_hash, expires_at FROM email_verifications WHERE user_id = ANY(%s)", (list(ids.values()),))}
            check(ids["v1"] in rows and rows[ids["v1"]][1] == _sha(t1)
                  and abs((rows[ids["v1"]][2] - v1_exp).total_seconds()) < 1,
                  "migration: V1's link is copied hashed, with its own expiry")
            span = (rows[ids["v2"]][2] - datetime.now(UTC)).total_seconds() if ids["v2"] in rows else None
            check(span is not None and abs(span - 48 * 3600) <= 60, "migration: V2's link with no expiry gets 48 hours", span)
            check(ids["v3"] not in rows, "migration: a verified person's leftover token is not copied")
            check({"verification_token", "verification_token_expires_at"} & t.column_names(conn, "users") == set(),
                  "migration: both columns are dropped from users")

            r1 = _verify(c, emails["v1"], t1)
            r2 = _verify(c, emails["v2"], t2)
            r4 = _verify(c, emails["v4"], t4)
            check(r1.status_code == 200 and r1.json() == {"message": VERIFIED_OK}
                  and r2.status_code == 200 and r2.json() == {"message": VERIFIED_OK},
                  "migration: V1's and V2's old links verify them", (r1.status_code, r1.text[:100], r2.status_code, r2.text[:100]))
            check(r4.status_code == 400 and r4.json().get("detail") == GENERIC_VERIFY_ERROR,
                  "migration: V4's expired link gives 400", f"{r4.status_code} {r4.text[:100]}")

            ok, out = t.alembic("downgrade", BEFORE)
            v4 = conn.execute("SELECT verification_token FROM users WHERE id = %s", (ids["v4"],)).fetchone()
            check(ok and "email_verifications" not in t.table_names(conn) and v4 is not None and v4[0] is None,
                  "migration: a second downgrade drops the table and leaves the token NULL (the link is lost)", out)
            ok, out = t.alembic("upgrade", "head")
            check(ok and t.current_revision(conn) == at_head, "migration: upgrade to head works again", out)
        finally:
            ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
            conn.execute("DELETE FROM users WHERE id = ANY(%s)", (list(ids.values()),))
            check(ok and t.current_revision(conn) == at_head, "migration: the e2e database is left at head", out)


SECTIONS = {
    "schema": section_schema,
    "verification": section_verification,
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
