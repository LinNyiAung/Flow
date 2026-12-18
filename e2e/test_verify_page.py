"""The verification link in a browser, and the restyled account emails (docs: .superpowers/sdd/2026-12-17-verify-email-style).
One function per section, called from main(); name sections on the command line to run only those (all by default).

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.

Sections:
  page -- with Accept: text/html the link answers a styled page: 200 verified, 200 already verified, 400 for a wrong
    token or an unknown address, as text/html with the security headers, the state's mascot, both languages' texts and
    never the address or the token. Without that header (or with Accept: application/json) the JSON answers are
    exactly as before.
  negotiation -- the Accept header decides by q-value: text/html;q=0, JSON preferred over text/html, and */* alone
    get the JSON; a real browser header gets the page; every answer (page, JSON 200/400, the 422) carries Vary:
    Accept. A cut-off link (no token, no email, blank token) in a browser gets the 400 invalid page; an API call
    without the parameters still gets FastAPI's 422 with the same body.
  static -- GET /static/email/<file>.png answers 200 image/png for every image the emails and the page use; no
    listing, an unknown file is 404.
  emails -- the verification email links the mascot under PUBLIC_BASE_URL, has the jade button and still the exact
    link once as a link; no email has the old purple (#667eea / #764ba2) left; the reset, email-changed and admin
    reset emails have the brand icon and no mascot.

Nothing here prints a token: failure details carry status codes, content types and booleans only.
"""
import html as htmllib
import os
import re
import sys
import uuid
from urllib.parse import quote

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_family as tf  # noqa: E402  (stubenv, db, BASE, _cleanup_people)
import test_auth_codes as tac  # noqa: E402  (_register, _row, the answer texts)

db = tf.db
failures = 0

BROWSER = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"}
SECURITY_HEADERS = {
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    "content-security-policy": ("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
                                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
}
IMAGES = ("toepwar-icon.png", "ko-toe-pwar-mail-happy.png", "ko-toe-pwar-celebrate-joy.png",
          "ko-toe-pwar-wave-happy.png", "ko-toe-pwar-oops-sad.png")


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""))


def _texts():
    from notification_service import NOTIFICATION_TRANSLATIONS as T
    return T


def _page_checks(r, state, code, pose, heading_key, next_key, email, token):
    T = _texts()
    body = r.text
    check(r.status_code == code and r.headers.get("content-type", "").startswith("text/html"),
          f"page: {state} answers {code} text/html", (r.status_code, r.headers.get("content-type")))
    check(all(r.headers.get(h) == v for h, v in SECURITY_HEADERS.items()),
          f"page: {state} carries the security headers", {h: r.headers.get(h) for h in SECURITY_HEADERS})
    check(f'src="/static/email/ko-toe-pwar-{pose}.png"' in body, f"page: {state} shows Ko Toe Pwar's {pose} pose")
    check(all(htmllib.escape(T[lang][k]) in body for lang in ("en", "my") for k in (heading_key, next_key)),
          f"page: {state} has the English and Myanmar texts")
    check(body.index(htmllib.escape(T["en"][heading_key])) < body.index(htmllib.escape(T["my"][heading_key])),
          f"page: {state} English comes before Myanmar")
    check('<html lang="en">' in body and 'lang="my"' in body, f"page: {state} marks the Myanmar block lang=my")
    leaks = [x for x in (email, email.split("@")[0], quote(email, safe=""), token) if x and x in body]
    check(not leaks, f"page: {state} shows neither the address nor the token", len(leaks))
    check("<script" not in body.lower() and "https://" not in body and "http://" not in body,
          f"page: {state} has no script and loads nothing from elsewhere")


def section_page():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    try:
        p, p_email, tok = tac._register(c, "vp", tag, made)
        check(bool(p and tok), "page: P registers and the link is in the outbox", bool(p and tok))
        if not (p and tok):
            return
        url = "/api/auth/verify-email"

        r = c.get(url, params={"email": p_email, "token": tok}, headers=BROWSER)
        _page_checks(r, "verified", 200, "celebrate-joy", "verify_page_verified_heading", "verify_page_signin", p_email, tok)
        verified = db.sql("SELECT is_verified FROM users WHERE id = %s", p)[0]["is_verified"]
        check(verified is True and tac._row(p) is None, "page: opening the link in a browser verifies P")

        r = c.get(url, params={"email": p_email, "token": tok}, headers=BROWSER)
        _page_checks(r, "already", 200, "wave-happy", "verify_page_already_heading", "verify_page_signin", p_email, tok)

        r = c.get(url, params={"email": p_email, "token": tok})
        check(r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json")
              and r.json() == {"message": tac.ALREADY}, "page: without Accept text/html the same link answers the JSON",
              (r.status_code, r.headers.get("content-type")))
        r = c.get(url, params={"email": p_email, "token": tok}, headers={"Accept": "application/json"})
        check(r.status_code == 200 and r.json() == {"message": tac.ALREADY}, "page: Accept application/json answers the JSON",
              r.status_code)

        q, q_email, qtok = tac._register(c, "vq", tag, made)
        r = c.get(url, params={"email": q_email, "token": "wrong-" + tag}, headers=BROWSER)
        _page_checks(r, "invalid", 400, "oops-sad", "verify_page_invalid", "verify_page_resend", q_email, "wrong-" + tag)
        T = _texts()
        check(T["en"]["verify_page_invalid"] == tac.GENERIC_VERIFY_ERROR,
              "page: the English error text is the API's GENERIC_VERIFY_ERROR")
        still = db.sql("SELECT is_verified FROM users WHERE id = %s", q)[0]["is_verified"]
        check(still is False and tac._row(q) is not None, "page: a wrong token verifies nothing, Q's link stays")
        r = c.get(url, params={"email": q_email, "token": "wrong-" + tag})
        check(r.status_code == 400 and r.json() == {"detail": tac.GENERIC_VERIFY_ERROR},
              "page: a wrong token without Accept text/html answers the JSON 400", r.status_code)

        db.sql("UPDATE email_verifications SET expires_at = now() - interval '1 minute' WHERE user_id = %s", q)
        r = c.get(url, params={"email": q_email, "token": qtok}, headers=BROWSER)
        _page_checks(r, "expired", 400, "oops-sad", "verify_page_invalid", "verify_page_resend", q_email, qtok)

        nobody = f"vp-nobody-{tag}@example.com"
        r = c.get(url, params={"email": nobody, "token": "x" + tag}, headers=BROWSER)
        _page_checks(r, "unknown address", 400, "oops-sad", "verify_page_invalid", "verify_page_resend", nobody, "x" + tag)

        # The app's JSON path is untouched for a fresh link too.
        s, s_email, stok = tac._register(c, "vs", tag, made)
        r = c.get(url, params={"email": s_email, "token": stok})
        check(r.status_code == 200 and r.json() == {"message": tac.VERIFIED_OK}, "page: the JSON client still verifies",
              r.status_code)
    finally:
        tf._cleanup_people(made)


CHROME = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"


def varies_on_accept(r):
    """Vary names Accept (the app's CORS layer may add Origin to the same header)."""
    return "accept" in [v.strip().lower() for v in r.headers.get("vary", "").split(",")]


def section_negotiation():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    tag = uuid.uuid4().hex[:6]
    made = []
    url = "/api/auth/verify-email"
    try:
        n, n_email, tok = tac._register(c, "vn", tag, made)
        check(bool(n and tok), "negotiation: N registers and the link is in the outbox", bool(n and tok))
        if not (n and tok):
            return

        def is_json(r, code, body):
            return (r.status_code == code and r.headers.get("content-type", "").startswith("application/json")
                    and r.json() == body)

        r = c.get(url, params={"email": n_email, "token": tok}, headers={"Accept": "text/html;q=0"})
        check(is_json(r, 200, {"message": tac.VERIFIED_OK}), "negotiation: Accept text/html;q=0 gets the JSON (and verifies)",
              (r.status_code, r.headers.get("content-type")))
        check(varies_on_accept(r), "negotiation: the JSON 200 carries Vary: Accept", r.headers.get("vary"))
        r = c.get(url, params={"email": n_email, "token": tok}, headers={"Accept": "application/json, text/html;q=0.1"})
        check(is_json(r, 200, {"message": tac.ALREADY}), "negotiation: JSON preferred over text/html gets the JSON",
              (r.status_code, r.headers.get("content-type")))
        r = c.get(url, params={"email": n_email, "token": tok}, headers={"Accept": "*/*"})
        check(is_json(r, 200, {"message": tac.ALREADY}), "negotiation: Accept */* alone gets the JSON",
              (r.status_code, r.headers.get("content-type")))
        r = c.get(url, params={"email": n_email, "token": tok}, headers={"Accept": CHROME})
        check(r.status_code == 200 and r.headers.get("content-type", "").startswith("text/html")
              and 'src="/static/email/ko-toe-pwar-wave-happy.png"' in r.text,
              "negotiation: a real browser Accept header gets the page", (r.status_code, r.headers.get("content-type")))
        check(varies_on_accept(r), "negotiation: the page carries Vary: Accept", r.headers.get("vary"))
        # N is verified by now (a verified person gets "already verified" whatever the token), so use an unknown email.
        r = c.get(url, params={"email": f"nobody-{tag}@example.com", "token": "wrong-" + tag})
        check(is_json(r, 400, {"detail": tac.GENERIC_VERIFY_ERROR}) and varies_on_accept(r),
              "negotiation: the JSON 400 carries Vary: Accept", (r.status_code, r.headers.get("vary")))

        # A cut-off link: a browser gets the 400 invalid page; an API client the same 422 as before.
        m, m_email, mtok = tac._register(c, "vm", tag, made)
        for params, what in (({"email": m_email}, "no token"), ({"token": mtok}, "no email"),
                             ({"email": m_email, "token": ""}, "a blank token")):
            r = c.get(url, params=params, headers={"Accept": CHROME})
            check(r.status_code == 400 and r.headers.get("content-type", "").startswith("text/html")
                  and 'src="/static/email/ko-toe-pwar-oops-sad.png"' in r.text
                  and all(r.headers.get(h) == v for h, v in SECURITY_HEADERS.items()) and varies_on_accept(r),
                  f"negotiation: a browser link with {what} gets the 400 invalid page with the headers",
                  (r.status_code, r.headers.get("content-type")))
            check(mtok not in r.text and m_email not in r.text, f"negotiation: the {what} page echoes nothing")
        check(db.sql("SELECT is_verified FROM users WHERE id = %s", m)[0]["is_verified"] is False and tac._row(m) is not None,
              "negotiation: cut-off links verify nothing, M's link stays")
        def missing(r):  # FastAPI's own 422, untouched: status, error type and field (its wording may change)
            return [(e.get("type"), e.get("loc")) for e in r.json().get("detail", [])] if r.status_code == 422 else None
        r = c.get(url, params={"email": m_email})
        check(missing(r) == [("missing", ["query", "token"])],
              "negotiation: an API call without token still gets FastAPI's 422, same body", (r.status_code, r.text[:200]))
        check(varies_on_accept(r), "negotiation: that 422 carries Vary: Accept", r.headers.get("vary"))
        r = c.get(url)
        check(missing(r) == [("missing", ["query", "email"]), ("missing", ["query", "token"])],
              "negotiation: an API call with neither still gets the same 422", (r.status_code, r.text[:200]))
        r = c.get(url, params={"email": m_email, "token": mtok})
        check(r.status_code == 200 and r.json() == {"message": tac.VERIFIED_OK}, "negotiation: M's full link still verifies",
              r.status_code)
    finally:
        tf._cleanup_people(made)


def section_static():
    c = httpx.Client(base_url=tf.BASE, timeout=60)
    for name in IMAGES:
        r = c.get(f"/static/email/{name}")
        check(r.status_code == 200 and r.headers.get("content-type") == "image/png"
              and r.content[:8] == b"\x89PNG\r\n\x1a\n" and len(r.content) < 40_000,
              f"static: {name} answers 200 image/png (under 40 KB)",
              (r.status_code, r.headers.get("content-type"), len(r.content)))
    check(c.get("/static/email/").status_code == 404, "static: the folder is not listed")
    check(c.get("/static/email/no-such-file.png").status_code == 404, "static: an unknown file is 404")
    check(c.get("/static/").status_code == 404, "static: only static/email is mounted")


def section_emails():
    import email_service as es
    from config import settings
    T = _texts()

    def parts(msg):
        return (msg.get_body(preferencelist=("plain",)).get_content(),
                msg.get_body(preferencelist=("html",)).get_content())

    plain, html = parts(es.build_verification_email("a+b@example.com", "tok en"))
    mascot = f"{settings.PUBLIC_BASE_URL}/static/email/ko-toe-pwar-mail-happy.png"
    check(f'src="{htmllib.escape(mascot)}"' in html and 'alt="Ko Toe Pwar"' in html,
          "emails: the verification email shows the mascot from PUBLIC_BASE_URL/static/email/")
    links = re.findall(r'href="([^"]*)"', html)
    link = htmllib.unescape(links[0]) if len(links) == 1 else ""
    check(link.startswith(f"{settings.PUBLIC_BASE_URL}/api/auth/verify-email?") and "token=tok%20en" in link
          and "email=a%2Bb%40example.com" in link and link in plain,
          "emails: the one link is still the exact verification link (also in the plain part)", len(links))
    a_tag = html.split("<a ", 1)[1].split(">", 1)[0] if "<a " in html else ""
    check("background-color:#0B6B54" in a_tag and "color:#FFFFFF" in a_tag and 'bgcolor="#0B6B54"' in html,
          "emails: the button is jade with white text, on a jade cell (bulletproof)")
    check(T["en"]["email_verify_button"] + " / " + T["my"]["email_verify_button"] in htmllib.unescape(html),
          "emails: the button is still labelled EN / MY")
    check(es.VERIFY_PREHEADER in html and html.index(es.VERIFY_PREHEADER) < html.index("<table"),
          "emails: the verification email has its hidden preview line first")

    built = {
        "verification": html,
        "reset (en)": parts(es.build_reset_email("a@example.com", "123456", "en"))[1],
        "reset (my)": parts(es.build_reset_email("a@example.com", "123456", "my"))[1],
        "email changed": parts(es.build_email_changed_email("a@example.com", "en"))[1],
        "admin reset": parts(es.build_admin_reset_email("a@example.com", "123456"))[1],
    }
    for name, h in built.items():
        low = h.lower()
        check("#667eea" not in low and "#764ba2" not in low and "linear-gradient" not in low,
              f"emails: {name} has none of the old purple")
        check(f"{settings.PUBLIC_BASE_URL}/static/email/toepwar-icon.png" in h, f"emails: {name} has the brand icon")
        check(("ko-toe-pwar-" in h) == (name == "verification"), f"emails: only the verification email has the mascot ({name})")
        check("<script" not in low and "<svg" not in low and "display:flex" not in low.replace(" ", ""),
              f"emails: {name} uses no script, SVG or flexbox")
    check('<html lang="my">' in built["reset (my)"], "emails: the Myanmar reset email is marked lang=my")


SECTIONS = {"page": section_page, "negotiation": section_negotiation, "static": section_static, "emails": section_emails}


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
