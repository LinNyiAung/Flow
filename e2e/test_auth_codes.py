"""Sign-in codes off users (docs/superpowers/specs/2026-12-17-auth-codes-and-bill-race-design.md). One function per
section, called from main(); name sections on the command line to run only those (all by default). `migration` always
runs last.

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  schema -- the email_verifications and password_resets tables (columns, constraints, cascade) and the columns that
    moved off users and admins.
  verification -- the link is stored hashed; wrong, right, expired, resent and double-clicked links answer as they
    always did.
  resets -- a person's password reset: the code (HMAC) and token (sha256) in password_resets, the attempt window, the
    lockout (8 wrong codes at once count 5), the single-use token (two at once), an unverified person's reset, and a
    person deleted mid-request (the upserts do nothing and the answers stay as they were).
  admin_tools -- an admin's reset row, an admin and a person sharing an address, the super admin's e-mail correction
    (clears the codes, keeps the lockout), a correction for a person with no row.
  migration -- the a8c4e2f6d1b9 revision, downgrade and upgrade, with links, codes, tokens and lockouts issued before it
    (a real token verifies, no expiry gets 48 hours, a pending code verifies, a token resets, a lockout refuses).
    Downgrades the SHARED e2e database, leaves it at head: run nothing else against the stub at the same time. Always
    runs last.

Nothing here prints a code or a token: failure details carry status codes and booleans only.
"""
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plans as t  # noqa: E402  (its alembic / connect helpers; it also runs stubenv)
import test_family as tf  # noqa: E402  (_columns, _expect_cols, _violates, _backend_async, _registrar, BASE)
import test_family_deletions as fd  # noqa: E402  (_race)
import test_api as tapi  # noqa: E402  (latest_verify_token, latest_otp; its suite runs only under __main__)
import test_admin_accounts as taa  # noqa: E402  (_admin, _request, _reset, _admin_code, _wait_mails, _person)

db = tf.db
failures = 0

REVISION = "a8c4e2f6d1b9"
BEFORE = "d4f8b2a6c9e1"

GENERIC_VERIFY_ERROR = "Invalid or expired verification link. Please request a new one."
VERIFIED_OK = "Email verified successfully! Your account is now active."
ALREADY = "Email is already verified. You can log in."
GENERIC_REQUEST = "If that email is registered, you will receive an OTP shortly."
GENERIC_OTP_ERROR = "Invalid or expired OTP. Please request a new one."
GENERIC_RESET_ERROR = "Invalid or expired reset session. Please start over."
RESET_OK = "Password reset successfully. You can now log in."
OTP_URL = "/api/auth/forgot-password/request-otp"
VERIFY_URL = "/api/auth/forgot-password/verify-otp"
RESET_URL = "/api/auth/forgot-password/reset-password"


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


def _hmac(owner_id, code):
    """The stored form of a reset code (auth_routes._hash_otp): HMAC-SHA256 over "<owner id>:<code>" under SECRET_KEY."""
    return hmac.new(os.environ["SECRET_KEY"].encode(), f"{owner_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _prow(uid):
    rows = db.sql("SELECT * FROM password_resets WHERE user_id = %s", uid)
    return rows[0] if rows else None


def _arow(aid):
    rows = db.sql("SELECT * FROM password_resets WHERE admin_id = %s", aid)
    return rows[0] if rows else None


def _mail_count(email):
    """How many password-reset-code mails the stub's SMTP outbox holds for `email`. Only those: the welcome mail of a
    just-registered person can land late (a cold stub), and counting it made a new code look arrived before it was."""
    path = os.path.join(tapi.HERE, "outbox.jsonl")
    n = 0
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            rec = json.loads(line)
            text = " ".join(rec.get("args", []))
            if rec.get("kind") == "smtp" and f"To: {email} " in text and "Password Reset Code" in text:
                n += 1
    return n


def _new_code(email, before):
    """The 6-digit code of the reset mail that arrived after `before` mails (None if none does)."""
    for _ in range(40):
        if _mail_count(email) > before:
            return tapi.latest_otp(email)
        time.sleep(0.25)
    return None


def _ask(c, email):
    """Request a reset code through the API -> (response, the code from the new mail or None)."""
    before = _mail_count(email)
    r = c.post(OTP_URL, json={"email": email})
    return r, _new_code(email, before)


def _verify_otp(c, email, code):
    return c.post(VERIFY_URL, json={"email": email, "otp": code})


def _reset_pw(c, email, token, pw="newsecret1"):
    return c.post(RESET_URL, json={"email": email, "reset_token": token, "new_password": pw, "confirm_password": pw})


def _ahead(ts):
    return (ts - datetime.now(UTC)).total_seconds() if ts is not None else None


def _constraint_names(table):
    return {r["conname"] for r in db.sql(
        "SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass", table)}


def section_schema():
    _schema_verification()
    _schema_resets()


def _schema_resets():
    cols = tf._columns("password_resets")
    check(bool(cols), "schema: the password_resets table exists")
    if not cols:
        return
    tf._expect_cols("password_resets", {
        "id": "NO", "user_id": "YES", "admin_id": "YES", "otp_hash": "YES", "otp_expires_at": "YES", "attempts": "NO",
        "attempts_since": "YES", "locked_until": "YES", "token_hash": "YES", "token_expires_at": "YES"})
    check(len(cols) == 10, "schema: password_resets has exactly 10 columns", sorted(cols))
    check("0" in str(cols["attempts"]["column_default"]), "schema: attempts defaults to 0", cols["attempts"])
    ucols = tf._columns("users")
    gone = {"verification_token", "verification_token_expires_at", "password_reset_otp", "password_reset_otp_expiry",
            "password_reset_attempts", "password_reset_attempts_since", "password_reset_locked_until",
            "password_reset_token", "password_reset_token_expiry"}
    check(not gone & set(ucols), "schema: users has none of the nine sign-in secret columns",
          (len(ucols), sorted(gone & set(ucols))))
    acols = tf._columns("admins")
    check(not {c for c in acols if c.startswith("password_reset")}, "schema: admins has none of the five password_reset_* columns",
          sorted(c for c in acols if c.startswith("password_reset")))
    names = _constraint_names("password_resets")
    want = {"pk_password_resets", "uq_password_resets_user_id", "uq_password_resets_admin_id",
            "fk_password_resets_user_id_users", "fk_password_resets_admin_id_admins",
            "ck_password_resets_one_owner", "ck_password_resets_otp_pair", "ck_password_resets_token_pair",
            "ck_password_resets_admin_no_token", "ck_password_resets_attempts_nonnegative"}
    check(want <= names, "schema: password_resets has the five CHECKs, both unique constraints, the keys", sorted(want - names))

    tag = uuid.uuid4().hex[:8]
    uid, aid = f"t-{tag}-u1", f"t-{tag}-a1"
    exp = datetime.now(UTC) + timedelta(minutes=5)
    ins = ("INSERT INTO password_resets (id, user_id, admin_id, otp_hash, otp_expires_at, token_hash, token_expires_at, "
           "attempts) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)")

    def put(owner_u=None, owner_a=None, otp=None, otp_exp=None, tok=None, tok_exp=None, attempts=0):
        return tf._violates(ins, str(uuid.uuid4()), owner_u, owner_a, otp, otp_exp, tok, tok_exp, attempts)

    try:
        db.sql("INSERT INTO users (id, name, email, password) VALUES (%s, 'x', %s, 'x')", uid, f"ac-rs-{tag}@example.com")
        db.sql("INSERT INTO admins (id, name, email, password, role) VALUES (%s, 'x', %s, 'x', 'admin')", aid,
               f"ac-ra-{tag}@example.com")
        check(put(uid, aid) is not None, "schema: a row with both owners is refused")
        check(put() is not None, "schema: a row with no owner is refused")
        check(put(uid, otp="h") is not None, "schema: an otp_hash without its expiry is refused")
        check(put(uid, otp_exp=exp) is not None, "schema: an otp_expires_at without its hash is refused")
        check(put(uid, tok="h") is not None, "schema: a token_hash without its expiry is refused")
        check(put(uid, tok_exp=exp) is not None, "schema: a token_expires_at without its hash is refused")
        check(put(None, aid, tok="h", tok_exp=exp) is not None, "schema: an admin's row with a token is refused")
        check(put(uid, attempts=-1) is not None, "schema: attempts = -1 is refused")
        check(put("no-such-person") is not None, "schema: an unknown person is refused")
        check(put(None, "no-such-admin") is not None, "schema: an unknown admin is refused")
        check(put(uid, tok="h", tok_exp=exp) is None, "schema: a person's row with a token is accepted")
        check(put(None, aid, otp="h", otp_exp=exp) is None, "schema: an admin's row with a code is accepted")
        check(put(uid) is not None, "schema: a second row for one person is refused")
        check(put(None, aid) is not None, "schema: a second row for one admin is refused")
        db.sql("DELETE FROM users WHERE id = %s", uid)
        check(_prow(uid) is None, "schema: deleting the person removes their row")
        db.sql("DELETE FROM admins WHERE id = %s", aid)
        check(_arow(aid) is None, "schema: deleting the admin removes their row")
    finally:
        db.sql("DELETE FROM users WHERE id = %s", uid)
        db.sql("DELETE FROM admins WHERE id = %s", aid)


def _schema_verification():
    cols = tf._columns("email_verifications")
    check(bool(cols), "schema: the email_verifications table exists")
    if not cols:
        return
    tf._expect_cols("email_verifications", {"user_id": "NO", "token_hash": "NO", "expires_at": "NO", "created_at": "NO"})
    check(cols["created_at"]["column_default"] is not None, "schema: created_at has a default", cols["created_at"])
    ucols = tf._columns("users")
    check("verification_token" not in ucols and "verification_token_expires_at" not in ucols,
          "schema: users has neither verification_token nor verification_token_expires_at")
    check({"is_verified", "verified_at"} <= set(ucols) and "verified_via" not in ucols,
          "schema: users keeps is_verified and verified_at, and has no verified_via")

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


def _issue_in_process(uid):
    """auth_routes.issue_reset_code for the person, in this process (its own request limiter) -> (reason, retry_at)."""
    async def go():
        from fastapi import BackgroundTasks
        import auth_routes
        from sql import users as users_db
        res = await auth_routes.issue_reset_code(await users_db.get_user(uid), BackgroundTasks())
        return res.reason, res.retry_at
    return tf._backend_async(go)


def section_resets():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    register = tf._registrar(c, tag, made)
    try:
        # ---- request, verify, reset
        p = register("P")
        r, code = _ask(c, p["email"])
        check(r.status_code == 200 and r.json() == {"message": GENERIC_REQUEST} and code is not None,
              "resets: P's request gives the generic 200 and a code in the outbox", r.status_code)
        if code is None:
            return
        row = _prow(p["id"]) or {}
        check(row.get("otp_hash") == _hmac(p["id"], code) and row.get("otp_hash") != code,
              "resets: the row holds the HMAC of the code, not the code")
        check(540 <= (_ahead(row.get("otp_expires_at")) or 0) <= 601, "resets: the code lasts 10 minutes",
              _ahead(row.get("otp_expires_at")))
        since = row.get("attempts_since")
        check(row.get("attempts") == 0 and since is not None and abs(_ahead(since)) < 10
              and row.get("locked_until") is None and row.get("token_hash") is None,
              "resets: attempts 0, the window starts now, no lockout, no token", {k: row.get(k) is None for k in row})

        wrong = "000000" if code != "000000" else "111111"
        r = _verify_otp(c, p["email"], wrong)
        check(r.status_code == 400 and r.json() == {"detail": GENERIC_OTP_ERROR} and (_prow(p["id"]) or {}).get("attempts") == 1,
              "resets: a wrong code gives the generic 400 and counts one attempt", r.status_code)
        r = _verify_otp(c, p["email"], code)
        rt = r.json().get("reset_token") if r.status_code == 200 else None
        row = _prow(p["id"]) or {}
        check(r.status_code == 200 and bool(rt) and r.json().get("message") == "OTP verified successfully.",
              "resets: the right code gives 200 and a reset token", r.status_code)
        check(rt is not None and row.get("token_hash") == _sha(rt) and 540 <= (_ahead(row.get("token_expires_at")) or 0) <= 601
              and row.get("otp_hash") is None and row.get("attempts_since") is None and row.get("locked_until") is None
              and row.get("attempts") == 0,
              "resets: the row holds the sha256 of the token (10 minutes), the code, window and lockout are cleared")
        r = _reset_pw(c, p["email"], rt)
        check(r.status_code == 200 and r.json() == {"message": RESET_OK} and _prow(p["id"]) is None,
              "resets: the token resets the password and the row is gone", r.status_code)
        r = c.post("/api/auth/login", json={"email": p["email"], "password": "newsecret1"})
        check(r.status_code == 200, "resets: sign-in works with the new password", r.status_code)
        r = _reset_pw(c, p["email"], rt, "another-pass1")
        check(r.status_code == 400 and r.json() == {"detail": GENERIC_RESET_ERROR},
              "resets: the same token again gives the generic 400", r.status_code)

        # ---- a new code while a token is out leaves the token alone
        s = register("S")
        r, code = _ask(c, s["email"])
        r = _verify_otp(c, s["email"], code)
        rt = r.json().get("reset_token") if r.status_code == 200 else None
        reason, _ = _issue_in_process(s["id"])
        r = _reset_pw(c, s["email"], rt)
        check(reason == "sent" and r.status_code == 200,
              "resets: a new code while a token is out is sent, and the token still resets", (reason, r.status_code))

        # ---- the attempt window survives a new request
        p2 = register("P2")
        r, code = _ask(c, p2["email"])
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(3):
            _verify_otp(c, p2["email"], wrong)
        before = _prow(p2["id"]) or {}
        reason, _ = _issue_in_process(p2["id"])
        after = _prow(p2["id"]) or {}
        check(reason == "sent" and before.get("attempts") == 3 and after.get("attempts") == 3
              and after.get("attempts_since") == before.get("attempts_since") and after.get("otp_hash") != before.get("otp_hash"),
              "resets: a new request keeps the attempt count and window but replaces the code", (reason, before.get("attempts"), after.get("attempts")))

        # ---- Review Focus 3: 8 wrong codes at once count 5 and lock
        q = register("Q")
        r, code = _ask(c, q["email"])
        wrong = "000000" if code != "000000" else "111111"
        res = fd._race(*[("POST", VERIFY_URL, {}, {"email": q["email"], "otp": wrong}) for _ in range(8)])
        row = _prow(q["id"]) or {}
        lock_ahead = _ahead(row.get("locked_until"))
        check([x.status_code for x in res] == [400] * 8 and all(x.json() == {"detail": GENERIC_OTP_ERROR} for x in res),
              "resets: 8 wrong codes at once all answer the generic 400", [x.status_code for x in res])
        check(row.get("attempts") == 5 and lock_ahead is not None and 29 * 60 <= lock_ahead <= 30 * 60 + 5
              and row.get("otp_hash") is None,
              "resets: exactly 5 attempts counted, a 30-minute lockout, the code gone", (row.get("attempts"), lock_ahead))
        r = _verify_otp(c, q["email"], code)
        check(r.status_code == 400 and r.json() == {"detail": GENERIC_OTP_ERROR}, "resets: the right code afterwards is 400",
              r.status_code)
        mails, row_before = _mail_count(q["email"]), _prow(q["id"])
        r = c.post(OTP_URL, json={"email": q["email"]})
        time.sleep(1.5)
        check(r.status_code == 200 and r.json() == {"message": GENERIC_REQUEST} and _mail_count(q["email"]) == mails
              and _prow(q["id"]) == row_before,
              "resets: a new request during the lockout gives the generic 200, no mail, an unchanged row", r.status_code)
        reason, retry = _issue_in_process(q["id"])
        check(reason == "locked" and retry is not None and abs((retry - row_before["locked_until"]).total_seconds()) < 1,
              "resets: in-process issue_reset_code during the lockout answers locked with the lock time", reason)
        db.sql("UPDATE password_resets SET locked_until = now() - interval '1 second' WHERE user_id = %s", q["id"])
        reason, _ = _issue_in_process(q["id"])
        row = _prow(q["id"]) or {}
        check(reason == "sent" and row.get("attempts") == 0 and row.get("locked_until") is None and row.get("otp_hash") is not None,
              "resets: once the lockout has ended a request sends a fresh code and starts a new window", reason)

        # ---- Review Focus 4: one token sent twice at once
        rr = register("R")
        r, code = _ask(c, rr["email"])
        r = _verify_otp(c, rr["email"], code)
        rt = r.json().get("reset_token") if r.status_code == 200 else None
        v0 = db.sql("SELECT password_version FROM users WHERE id = %s", rr["id"])[0]["password_version"]
        res = fd._race(("POST", RESET_URL, {}, {"email": rr["email"], "reset_token": rt, "new_password": "racepass-1",
                                                "confirm_password": "racepass-1"}),
                       ("POST", RESET_URL, {}, {"email": rr["email"], "reset_token": rt, "new_password": "racepass-2",
                                                "confirm_password": "racepass-2"}))
        statuses = sorted(x.status_code for x in res)
        loser = next((x for x in res if x.status_code != 200), None)
        v1 = db.sql("SELECT password_version FROM users WHERE id = %s", rr["id"])[0]["password_version"]
        check(statuses == [200, 400] and loser is not None and loser.json() == {"detail": GENERIC_RESET_ERROR},
              "resets: one token sent twice at once: one 200, one generic 400", statuses)
        check(v1 == v0 + 1 and _prow(rr["id"]) is None, "resets: password_version rose by exactly 1 and the row is gone",
              (v0, v1))

        # ---- an unverified person's reset verifies them
        u, u_email, _ = _register(c, "u", tag, made)
        had_link = _row(u) is not None
        r, code = _ask(c, u_email)
        r = _verify_otp(c, u_email, code)
        rt = r.json().get("reset_token") if r.status_code == 200 else None
        r = _reset_pw(c, u_email, rt)
        urow = db.sql("SELECT is_verified, verified_at FROM users WHERE id = %s", u)[0]
        check(had_link and r.status_code == 200 and urow["is_verified"] is True and urow["verified_at"] is not None
              and _row(u) is None and _prow(u) is None,
              "resets: an unverified person's reset verifies them and leaves neither link nor reset row", r.status_code)

        _vanished(tag)
        _hardening(tag, register("H")["id"], _register(c, "hv", tag, made))
    finally:
        tf._cleanup_people(made)


def _hardening(tag, uid, unverified):
    """Review-wave fixes, in-process: only a foreign-key error is swallowed; a lockout that lands after the read is not
    cleared by a fresh code; a link replaced or used between the check and the use never answers "verified"."""
    vid, v_email, v_tok = unverified

    async def go():
        from fastapi import BackgroundTasks, HTTPException
        from sqlalchemy.exc import IntegrityError
        import admin_reset
        import auth_routes
        from sql import auth_codes as codes
        from sql import users as users_db
        out = {}
        soon = datetime.now(UTC) + timedelta(minutes=5)

        class Plain(Exception):  # no sqlstate, like a unique or check violation
            pass
        class Fk(Exception):
            sqlstate = "23503"

        def swallowed(orig):
            try:
                codes.ignore_vanished_owner(IntegrityError("stmt", {}, orig), uid)
                return "swallowed"
            except IntegrityError:
                return "raised"
            except AttributeError:
                return "no helper"
        out["other_error"], out["fk_error"] = swallowed(Plain()), swallowed(Fk())

        # store_code on a locked row: untouched and reported not written; on an expired lock: written
        db.sql("DELETE FROM password_resets WHERE user_id = %s", uid)
        out["insert"] = await codes.store_code("user", uid, "h-old", soon, datetime.now(UTC))
        db.sql("UPDATE password_resets SET attempts = 5, locked_until = now() + interval '20 minutes', otp_hash = NULL, "
               "otp_expires_at = NULL WHERE user_id = %s", uid)
        before = _prow(uid)
        out["fresh_locked"] = await codes.store_code("user", uid, "h-new", soon, datetime.now(UTC))
        out["plain_locked"] = await codes.store_code("user", uid, "h-new", soon, None)
        out["locked_row_same"] = _prow(uid) == before
        db.sql("UPDATE password_resets SET locked_until = now() - interval '1 second' WHERE user_id = %s", uid)
        out["expired_lock"] = await codes.store_code("user", uid, "h-new", soon, datetime.now(UTC))
        row = _prow(uid)
        out["expired_row"] = (row["otp_hash"], row["attempts"], row["locked_until"])

        # the lockout lands after issue_reset_code's read: it reads a row with no lock, the upsert meets the lock
        real_get = codes.get_reset

        calls = {"n": 0}

        async def stale(who, owner_id):  # the first read (the guard) sees no lock; the re-read is the real row
            calls["n"] += 1
            return None if calls["n"] == 1 else await real_get(who, owner_id)
        db.sql("UPDATE password_resets SET attempts = 5, locked_until = now() + interval '20 minutes', otp_hash = NULL, "
               "otp_expires_at = NULL WHERE user_id = %s", uid)
        before = _prow(uid)
        user = await users_db.get_user(uid)
        user["email"] = f"ac-h-{tag}@example.com"
        bt = BackgroundTasks()
        codes.get_reset = stale
        try:
            first = await auth_routes.issue_reset_code(user, bt)
        finally:
            codes.get_reset = real_get
        out["person_race"] = (first.sent, first.reason, first.retry_at is not None, len(bt.tasks), _prow(uid) == before)

        # the same for an admin
        aid = f"t-{tag}-hadm"
        db.sql("INSERT INTO admins (id, name, email, password, role) VALUES (%s, 'x', %s, 'x', 'admin')",
               aid, f"ac-hadm-{tag}@example.com")
        try:
            db.sql("INSERT INTO password_resets (id, admin_id, attempts, locked_until) "
                   "VALUES (%s, %s, 5, now() + interval '20 minutes')", f"t-{tag}-hrow", aid)
            before = _arow(aid)
            bt = BackgroundTasks()
            calls["n"] = 0
            codes.get_reset = stale
            try:
                res = await admin_reset.issue_admin_reset_code({"_id": aid, "email": f"ac-hadm-{tag}@example.com"}, bt)
            finally:
                codes.get_reset = real_get
            out["admin_race"] = (res.sent, res.reason, res.retry_at is not None, len(bt.tasks), _arow(aid) == before)
        finally:
            db.sql("DELETE FROM admins WHERE id = %s", aid)

        # verify_email: the link replaced between the check and the use, then verified by someone else
        real_use = codes.use_verification

        async def replaced(user_id, token_hash, now):
            await codes.set_verification(user_id, auth_routes._hash_token("replacement"), soon)
            return await real_use(user_id, token_hash, now)
        codes.use_verification = replaced
        try:
            await auth_routes.verify_email(v_email, v_tok)
            out["verify_replaced"] = "answered"
        except HTTPException as e:
            out["verify_replaced"] = (e.status_code, e.detail)
        finally:
            codes.use_verification = real_use
        out["still_unverified"] = (await users_db.get_user(vid)).get("is_verified") is not True

        await codes.set_verification(vid, auth_routes._hash_token(v_tok), soon)  # put the original link back

        async def used_elsewhere(user_id, token_hash, now):
            await real_use(user_id, token_hash, now)  # another request uses the same link first and verifies them
            return await real_use(user_id, token_hash, now)
        codes.use_verification = used_elsewhere
        try:
            out["verify_used"] = await auth_routes.verify_email(v_email, v_tok)
        except HTTPException as e:
            out["verify_used"] = (e.status_code, e.detail)
        finally:
            codes.use_verification = real_use
        return out
    out = tf._backend_async(go)
    check(out["other_error"] == "raised" and out["fk_error"] == "swallowed",
          "hardening: only a foreign-key error is swallowed; any other integrity error is raised", out)
    check(out["insert"] is True and out["fresh_locked"] is False and out["plain_locked"] is False and out["locked_row_same"],
          "hardening: store_code on a locked row writes nothing and reports False (hash, attempts, lock unchanged)", out)
    check(out["expired_lock"] is True and out["expired_row"][0] == "h-new" and out["expired_row"][1] == 0
          and out["expired_row"][2] is None,
          "hardening: store_code once the lock has ended writes, and a fresh window clears it", out["expired_row"])
    check(out["person_race"][:3] == (False, "locked", True) and out["person_race"][3] == 0 and out["person_race"][4],
          "hardening: a lockout landing after the read stands: answered locked, no mail, row unchanged", out["person_race"])
    check(out["admin_race"][:3] == (False, "locked", True) and out["admin_race"][3] == 0 and out["admin_race"][4],
          "hardening: the same for an admin's code", out["admin_race"])
    check(out["verify_replaced"] == (400, GENERIC_VERIFY_ERROR) and out["still_unverified"],
          "hardening: a link replaced between the check and the use gives the generic 400 and verifies nobody",
          (out["verify_replaced"], out["still_unverified"]))
    check(out["verify_used"] == {"message": ALREADY},
          "hardening: a link used elsewhere between the check and the use answers already verified", out["verify_used"])


def _vanished(tag):
    """The parked finding: a person or admin deleted mid-request must not turn the answer into a 500. In-process, with
    ids that do not exist (the same place the foreign key refuses an INSERT)."""
    async def go():
        from fastapi import BackgroundTasks
        from sqlalchemy.exc import IntegrityError
        import admin_reset
        import auth_routes
        from models import ResendVerificationRequest, VerifyOTPRequest
        from sql import auth_codes as codes
        ghost, ghost_admin = f"t-{tag}-ghost", f"t-{tag}-ghost-admin"
        out = {}
        try:
            await codes.store_code("user", ghost, "h", datetime.now(UTC) + timedelta(minutes=5), None)
            out["raw_upsert_refused"] = False
        except IntegrityError:
            out["raw_upsert_refused"] = True

        res = await auth_routes.issue_reset_code({"_id": ghost, "email": f"ac-ghost-{tag}@example.com"}, BackgroundTasks())
        out["person_code"] = (res.sent, res.reason)
        res = await admin_reset.issue_admin_reset_code({"_id": ghost_admin, "email": f"ac-ghost-a-{tag}@example.com"},
                                                       BackgroundTasks())
        out["admin_code"] = (res.sent, res.reason)

        real_find, real_consume = auth_routes.find_user_by_email, codes.consume_attempt

        async def find(email):
            return {"_id": ghost, "email": email, "is_verified": False}

        async def consume(who, owner_id, now, max_attempts):  # the code was right, then the person was deleted
            return {"otp_hash": auth_routes._hash_otp(ghost, "123456"), "attempts": 1}
        auth_routes.find_user_by_email, codes.consume_attempt = find, consume
        try:
            out["token"] = bool((await auth_routes.verify_password_reset_otp(
                VerifyOTPRequest(email=f"ac-ghost-{tag}@example.com", otp="123456"))).get("reset_token"))
            out["resend"] = await auth_routes.resend_verification_email(
                ResendVerificationRequest(email=f"ac-ghost-r-{tag}@example.com"), BackgroundTasks())
        finally:
            auth_routes.find_user_by_email, codes.consume_attempt = real_find, real_consume
        return out
    out = tf._backend_async(go)
    check(out["raw_upsert_refused"], "vanished: the raw upsert for an unknown person is refused by the foreign key (the case to handle)")
    check(out["person_code"] == (True, "sent") and out["admin_code"] == (True, "sent"),
          "vanished: issuing a code for a person or admin who no longer exists still answers as sent, with no error", out)
    check(out["token"] is True, "vanished: a right code for a person deleted meanwhile still answers with a reset token")
    check(out["resend"] == {"message": "If that email is registered and not yet verified, a new verification link has been sent."},
          "vanished: a resend for a person deleted meanwhile still gives the generic answer", out["resend"])
    left = db.sql("SELECT count(*) AS n FROM password_resets WHERE user_id LIKE %s OR admin_id LIKE %s",
                  f"t-{tag}-%", f"t-{tag}-%")[0]["n"]
    check(left == 0, "vanished: none of it left a row behind", left)


def section_admin_tools():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made, made_admins = [], []
    try:
        # ---- an admin's reset row
        _, aid, a_email = taa._admin(c, "admin")
        made_admins.append(aid)
        r = taa._request(c, a_email)
        taa._wait_mails(a_email, 1, taa.SUBJECT)
        code = taa._admin_code(a_email)
        row = _arow(aid) or {}
        check(r.status_code == 200 and row.get("user_id") is None and row.get("admin_id") == aid
              and row.get("otp_hash") == _hmac(aid, code) and row.get("token_hash") is None,
              "admin_tools: an admin's request makes a row with admin_id set, user_id NULL and the HMAC of the code", r.status_code)
        r = taa._reset(c, a_email, code)
        check(r.status_code == 200 and _arow(aid) is None, "admin_tools: after a full admin reset the row is gone", r.status_code)

        # ---- an admin and a person sharing one address
        shared = f"ac-shared-{tag}@example.com"
        _, aid_s, _ = taa._admin(c, "admin", shared)
        made_admins.append(aid_s)
        person = taa._person(c, made, "shared", shared)
        taa._request(c, shared)
        c.post(OTP_URL, json={"email": shared})
        time.sleep(1.5)
        a_row, p_row = _arow(aid_s), _prow(person["id"])
        n = db.sql("SELECT count(*) AS n FROM password_resets WHERE admin_id = %s OR user_id = %s", aid_s, person["id"])[0]["n"]
        check(a_row is not None and p_row is not None and a_row["id"] != p_row["id"] and n == 2
              and a_row["user_id"] is None and p_row["admin_id"] is None,
              "admin_tools: an admin and a person sharing an address have two separate rows", n)

        # ---- the super admin corrects a person's e-mail
        e = taa._person(c, made, "fix", f"ac-fix-{tag}@example.com")
        r, code = _ask(c, e["email"])
        r = _verify_otp(c, e["email"], code)
        old_token = r.json().get("reset_token") if r.status_code == 200 else None
        db.sql("UPDATE password_resets SET locked_until = now() + interval '20 minutes' WHERE user_id = %s", e["id"])
        before = _prow(e["id"]) or {}
        sh, super_id, _ = taa._admin(c, "super_admin")  # a throwaway super admin: the root login is rate limited after test_api's failed-login burst
        made_admins.append(super_id)
        new = f"ac-fixed-{tag}@example.com"
        r = c.put(f"/api/admin/users/{e['id']}/email", headers=sh, json={"email": new})
        row = _prow(e["id"]) or {}
        check(r.status_code == 200 and r.json().get("email") == new,
              "admin_tools: the super admin's e-mail correction answers 200", r.status_code)
        check(before.get("token_hash") is not None and row.get("locked_until") == before.get("locked_until")
              and row.get("otp_hash") is None and row.get("token_hash") is None and row.get("attempts") == 0
              and row.get("attempts_since") is None,
              "admin_tools: the correction keeps the lockout and clears the code, the token and the attempts")
        r = _reset_pw(c, new, old_token)
        check(r.status_code == 400 and r.json() == {"detail": GENERIC_RESET_ERROR},
              "admin_tools: the old token cannot reset the new address", r.status_code)

        # ---- a person with no row
        f = taa._person(c, made, "norow", f"ac-norow-{tag}@example.com")
        r = c.put(f"/api/admin/users/{f['id']}/email", headers=sh, json={"email": f"ac-norow2-{tag}@example.com"})
        check(r.status_code == 200 and _prow(f["id"]) is None,
              "admin_tools: a correction for a person with no row answers 200 and makes no row", r.status_code)
    finally:
        taa._cleanup(made, made_admins)


def section_migration():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    ids = {k: f"t-{tag}-{k}" for k in ("v1", "v2", "v3", "v4")}
    emails = {k: f"ac-{k}-{tag}@example.com" for k in ids}
    t1, t2, t3, t4 = (secrets.token_urlsafe(32) for _ in range(4))
    rids = {k: f"t-{tag}-{k}" for k in ("r1", "r2", "r3", "r4", "a1", "a2")}
    remails = {k: f"ac-{k}-{tag}@example.com" for k in rids}
    rt3 = secrets.token_urlsafe(32)
    with t.connect() as conn:
        at_head = t.current_revision(conn)
        try:
            from alembic.config import Config
            from alembic.script import ScriptDirectory
            script = ScriptDirectory.from_config(Config(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "..", "backend", "alembic.ini")))
            script_head = script.get_current_head()
            applied = {s.revision for s in script.walk_revisions(base="base", head=script_head)}
            check(at_head == script_head and REVISION in applied,
                  "migration: the e2e database is at the script head, which includes the auth_codes revision",
                  f"{at_head} vs {script_head}")
            ok, out = t.alembic("downgrade", BEFORE)
            check(ok and t.current_revision(conn) == BEFORE and "email_verifications" not in t.table_names(conn)
                  and {"verification_token", "verification_token_expires_at", "password_reset_otp",
                       "password_reset_token"} <= t.column_names(conn, "users")
                  and {"password_reset_otp", "password_reset_locked_until"} <= t.column_names(conn, "admins")
                  and "password_resets" not in t.table_names(conn),
                  "migration: downgrade drops both tables and brings back the users and admins columns", out)

            seed = ("INSERT INTO users (id, name, email, password, is_verified, verification_token, "
                    "verification_token_expires_at) VALUES (%s, 'x', %s, 'x', %s, %s, {})")
            conn.execute(seed.format("now() + interval '10 hours'"), (ids["v1"], emails["v1"], False, t1))
            conn.execute(seed.format("NULL"), (ids["v2"], emails["v2"], False, t2))
            conn.execute(seed.format("now() + interval '10 hours'"), (ids["v3"], emails["v3"], True, t3))
            conn.execute(seed.format("now() - interval '1 hour'"), (ids["v4"], emails["v4"], False, t4))
            v1_exp = conn.execute("SELECT verification_token_expires_at FROM users WHERE id = %s", (ids["v1"],)).fetchone()[0]

            # reset state as the old columns held it: R1 a pending code, R2 a lockout, R3 a token, R4 a code with no
            # expiry; A1 an admin's pending code, A2 an admin's lockout
            useed = "INSERT INTO users (id, name, email, password, {}) VALUES (%s, 'x', %s, 'x', {})"
            aseed = "INSERT INTO admins (id, name, email, password, role, {}) VALUES (%s, 'x', %s, 'x', 'admin', {})"
            cols = ("password_reset_otp, password_reset_otp_expiry, password_reset_attempts, password_reset_attempts_since",
                    "%s, now() + interval '5 minutes', 2, now() - interval '1 minute'")
            conn.execute(useed.format(*cols), (rids["r1"], remails["r1"], _hmac(rids["r1"], "123456")))
            conn.execute(useed.format("password_reset_locked_until, password_reset_attempts, password_reset_attempts_since",
                                      "now() + interval '20 minutes', 5, now() - interval '5 minutes'"),
                         (rids["r2"], remails["r2"]))
            conn.execute(useed.format("password_reset_token, password_reset_token_expiry",
                                      "%s, now() + interval '5 minutes'"), (rids["r3"], remails["r3"], _sha(rt3)))
            conn.execute(useed.format("password_reset_otp", "%s"), (rids["r4"], remails["r4"], _hmac(rids["r4"], "999999")))
            conn.execute(aseed.format("password_reset_otp, password_reset_otp_expiry, password_reset_attempts, "
                                      "password_reset_attempts_since",
                                      "%s, now() + interval '5 minutes', 1, now()"),
                         (rids["a1"], remails["a1"], _hmac(rids["a1"], "654321")))
            conn.execute(aseed.format("password_reset_locked_until", "now() + interval '20 minutes'"),
                         (rids["a2"], remails["a2"]))
            r2_lock = conn.execute("SELECT password_reset_locked_until FROM users WHERE id = %s", (rids["r2"],)).fetchone()[0]
            a2_lock = conn.execute("SELECT password_reset_locked_until FROM admins WHERE id = %s", (rids["a2"],)).fetchone()[0]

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
            check(not {c for c in t.column_names(conn, "users") | t.column_names(conn, "admins") if c.startswith("password_reset")},
                  "migration: the password_reset_* columns are dropped from users and admins")
            rr = {}
            for r in conn.execute("SELECT user_id, admin_id, otp_hash, otp_expires_at, attempts, attempts_since, "
                                  "locked_until, token_hash, token_expires_at FROM password_resets "
                                  "WHERE user_id = ANY(%s) OR admin_id = ANY(%s)", (list(rids.values()), list(rids.values()))):
                rr[r[0] or r[1]] = r
            r1, r2, r3, r4, a1, a2 = (rr.get(rids[k]) for k in ("r1", "r2", "r3", "r4", "a1", "a2"))
            check(len(rr) == 6, "migration: one password_resets row per seeded person and admin", len(rr))
            check(r1 is not None and r1[2] == _hmac(rids["r1"], "123456") and r1[3] is not None and r1[4] == 2
                  and r1[5] is not None and r1[7] is None,
                  "migration: R1's pending code, expiry, attempts and window are copied")
            check(r2 is not None and r2[4] == 5 and r2[2] is None and r2[6] == r2_lock,
                  "migration: R2's lockout and attempts are copied, with no code")
            check(r3 is not None and r3[7] == _sha(rt3) and r3[8] is not None and r3[4] == 0 and r3[2] is None,
                  "migration: R3's reset token is copied (attempts 0)")
            check(r4 is not None and r4[2] is None and r4[3] is None,
                  "migration: R4's code with no expiry is dropped (both otp columns NULL)")
            check(a1 is not None and a1[0] is None and a1[1] == rids["a1"] and a1[2] == _hmac(rids["a1"], "654321")
                  and a1[4] == 1 and a1[7] is None,
                  "migration: A1 (an admin) gets a row with admin_id set, user_id NULL, its code and attempts")
            check(a2 is not None and a2[0] is None and a2[6] == a2_lock, "migration: A2's lockout is copied to an admin row")

            r1 = _verify(c, emails["v1"], t1)
            r2 = _verify(c, emails["v2"], t2)
            r4 = _verify(c, emails["v4"], t4)
            check(r1.status_code == 200 and r1.json() == {"message": VERIFIED_OK}
                  and r2.status_code == 200 and r2.json() == {"message": VERIFIED_OK},
                  "migration: V1's and V2's old links verify them", (r1.status_code, r1.text[:100], r2.status_code, r2.text[:100]))
            check(r4.status_code == 400 and r4.json().get("detail") == GENERIC_VERIFY_ERROR,
                  "migration: V4's expired link gives 400", f"{r4.status_code} {r4.text[:100]}")
            vstate = {k: conn.execute("SELECT is_verified FROM users WHERE id = %s", (ids[k],)).fetchone()[0] for k in ("v1", "v2")}
            vleft = conn.execute("SELECT count(*) FROM email_verifications WHERE user_id = ANY(%s)",
                                 ([ids["v1"], ids["v2"]],)).fetchone()[0]
            check(vstate == {"v1": True, "v2": True} and vleft == 0,
                  "migration: V1 and V2 are now verified and no link row is left for them", (vstate, vleft))

            ok, out = t.alembic("downgrade", BEFORE)
            v4 = conn.execute("SELECT verification_token FROM users WHERE id = %s", (ids["v4"],)).fetchone()
            check(ok and "email_verifications" not in t.table_names(conn) and v4 is not None and v4[0] is None,
                  "migration: a second downgrade drops the table and leaves the token NULL (the link is lost)", out)
            back = {k: conn.execute("SELECT password_reset_otp, password_reset_attempts, password_reset_locked_until, "
                                    "password_reset_token FROM users WHERE id = %s", (rids[k],)).fetchone()
                    for k in ("r1", "r2", "r3")}
            aback = {k: conn.execute("SELECT password_reset_otp, password_reset_attempts, password_reset_locked_until "
                                     "FROM admins WHERE id = %s", (rids[k],)).fetchone() for k in ("a1", "a2")}
            check(back["r1"][0] == _hmac(rids["r1"], "123456") and back["r1"][1] == 2 and back["r2"][2] == r2_lock
                  and back["r3"][3] == _sha(rt3) and aback["a1"][0] == _hmac(rids["a1"], "654321")
                  and aback["a2"][2] == a2_lock and "password_resets" not in t.table_names(conn),
                  "migration: the downgrade puts R1's code and attempts, R2's lock, R3's token, A1's code and A2's lock back")
            ok, out = t.alembic("upgrade", "head")
            check(ok and t.current_revision(conn) == at_head, "migration: upgrade to head works again", out)

            # codes, a token and a lockout issued before the migration still work after it (Review Focus 2)
            r = _verify_otp(c, remails["r1"], "123456")
            token = r.json().get("reset_token") if r.status_code == 200 else None
            r_reset = _reset_pw(c, remails["r1"], token) if token else None
            check(r.status_code == 200 and r_reset is not None and r_reset.status_code == 200,
                  "migration: R1's pending code verifies and its token resets the password",
                  (r.status_code, r_reset.status_code if r_reset is not None else None))
            r = _reset_pw(c, remails["r3"], rt3)
            check(r.status_code == 200, "migration: R3's outstanding reset token resets the password", r.status_code)
            reason, retry = _issue_in_process(rids["r2"])
            check(reason == "locked" and retry is not None and abs((retry - r2_lock).total_seconds()) < 1,
                  "migration: R2's running lockout still refuses a new code", reason)
            r = taa._reset(c, remails["a1"], "654321")
            check(r.status_code == 200 and _arow(rids["a1"]) is None,
                  "migration: A1's pending admin code resets the admin and the row is gone", r.status_code)
        finally:
            ok, out = t.alembic("upgrade", "head")  # whatever happened above, leave the database at head
            conn.execute("DELETE FROM users WHERE id = ANY(%s)", (list(ids.values()) + list(rids.values()),))
            conn.execute("DELETE FROM admins WHERE id = ANY(%s)", (list(rids.values()),))
            check(ok and t.current_revision(conn) == at_head, "migration: the e2e database is left at head", out)


SECTIONS = {
    "schema": section_schema,
    "verification": section_verification,
    "resets": section_resets,
    "admin_tools": section_admin_tools,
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
