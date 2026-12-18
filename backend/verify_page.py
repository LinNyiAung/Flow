"""The page a browser sees after opening the e-mail verification link (GET /api/auth/verify-email).

auth_routes.verify_email answers this page only when the request's Accept header asks for text/html (a browser);
every other caller (the app, tests, in-process calls) keeps the JSON answer. One page per outcome, English then
Myanmar like the verification email, Ko Toe Pwar in a pose for each. Plain HTML and CSS: no script, no external
font or file, only the app icon and the mascot from /static/email/ (same origin). The page never shows the e-mail
address or the token.
"""
from html import escape
from typing import Dict, Tuple

from fastapi.responses import HTMLResponse

from notification_service import translate

STATIC = "/static/email"  # main.py mounts backend/static at /static
ICON = f"{STATIC}/toepwar-icon.png"
MASCOT_ALT = "Ko Toe Pwar"
PAGE_TITLE = "Email verification · Toe Pwar"
TAGLINE = "Toe Pwar – Personal Finance AI"

# state -> (status code, mascot file, heading key, next-step key, tone)
STATES: Dict[str, Tuple[int, str, str, str, str]] = {
    "verified": (200, "ko-toe-pwar-celebrate-joy.png", "verify_page_verified_heading", "verify_page_signin", "ok"),
    "already": (200, "ko-toe-pwar-wave-happy.png", "verify_page_already_heading", "verify_page_signin", "ok"),
    "invalid": (400, "ko-toe-pwar-oops-sad.png", "verify_page_invalid", "verify_page_resend", "oops"),
}
# The mascot PNGs' pixel size (backend/static/email/, 2x the 160-px display height): width, height.
MASCOT_SIZE = {
    "ko-toe-pwar-celebrate-joy.png": (241, 320),
    "ko-toe-pwar-wave-happy.png": (263, 320),
    "ko-toe-pwar-oops-sad.png": (263, 320),
}
DISPLAY_HEIGHT = 160

# The URL carries the token: never send it on (Referrer-Policy), never keep the page (Cache-Control), and allow
# nothing but our own images and the inline styles.
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": ("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
                                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
}

_CSS = """\
:root{color-scheme:light dark;--page:#E7EDEA;--card:#FFFFFF;--ink:#101815;--muted:#3F4A45;--hint:#6B7570;
--line:#E1E8E4;--hero-ok:#DCEFE8;--hero-oops:#FBF3DE;--edge:rgba(16,24,21,0.06);
--shadow:0 1px 3px rgba(16,24,21,0.08),0 12px 28px rgba(5,38,30,0.10);
--font:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,"Noto Sans Myanmar","Myanmar Text",Padauk,sans-serif;
--font-my:"Noto Sans Myanmar","Myanmar Text",Padauk,Pyidaungsu,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
@media (prefers-color-scheme:dark){:root{--page:#0F1412;--card:#171E1B;--ink:#E4EAE6;--muted:#A9B4AE;--hint:#87928C;
--line:#26302C;--hero-ok:#17352C;--hero-oops:#352E1C;--edge:rgba(228,234,230,0.06);
--shadow:0 1px 3px rgba(0,0,0,0.4),0 12px 28px rgba(0,0,0,0.35)}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
body{margin:0;min-height:100vh;min-height:100svh;display:flex;flex-direction:column;align-items:center;justify-content:center;
padding:32px 16px 40px;background:var(--page);color:var(--ink);font-family:var(--font);line-height:1.55;
-webkit-font-smoothing:antialiased}
main{width:100%;max-width:480px}
.brand{display:flex;align-items:center;justify-content:center;gap:10px;margin:0 0 20px;font-size:19px;font-weight:800;
letter-spacing:-0.01em;line-height:1.3;color:var(--ink)}
.brand img{display:block;width:32px;height:32px;border-radius:8px}
.card{background:var(--card);border-radius:24px;box-shadow:var(--shadow);outline:1px solid var(--edge);overflow:hidden}
.hero{display:flex;justify-content:center;padding:28px 24px 0;background:var(--hero-ok)}
.oops .hero{background:var(--hero-oops)}
.hero img{display:block;width:auto;height:160px}
.body{padding:28px 32px 32px;text-align:center}
h1,h2{margin:0 0 8px;font-weight:800;color:var(--ink)}
h1{font-size:24px;line-height:1.3;letter-spacing:-0.01em}
h1,h2{text-wrap:balance}
p{margin:0;font-size:16px;color:var(--muted);text-wrap:pretty}
.my{font-family:var(--font-my)}
.my h2{font-size:20px;line-height:1.6;letter-spacing:0}
.my p{line-height:1.85}
.oops h1{font-size:21px}.oops .my h2{font-size:18px}
hr{border:0;height:1px;margin:24px 0;background:var(--line)}
.foot{margin:20px 0 0;font-size:13px;color:var(--hint);text-align:center}
@media (max-width:380px){body{padding:20px 12px 28px}.body{padding:24px 20px 26px}.hero{padding-top:22px}
.hero img{height:136px}h1{font-size:22px}.my h2{font-size:19px}p{font-size:15px}}
"""


def _multiline(text: str) -> str:
    """Escaped text with its line breaks kept (an admin's edited text may hold one)."""
    return escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def render(state: str) -> str:
    """The whole page for `state` ("verified", "already" or "invalid")."""
    _status, mascot, heading_key, next_key, tone = STATES[state]
    w, h = MASCOT_SIZE[mascot]
    width = round(w * DISPLAY_HEIGHT / h)
    en_heading, my_heading = translate(heading_key, "en"), translate(heading_key, "my")
    en_next, my_next = translate(next_key, "en"), translate(next_key, "my")
    return f"""\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#E7EDEA" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0F1412" media="(prefers-color-scheme: dark)">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex">
<title>{escape(PAGE_TITLE)}</title>
<link rel="icon" type="image/png" href="{ICON}">
<style>
{_CSS}</style>
</head>
<body>
<main>
<div class="brand"><img src="{ICON}" width="32" height="32" alt=""><span>Toe Pwar</span></div>
<section class="card {tone}" aria-labelledby="heading-en">
<div class="hero"><img src="{STATIC}/{mascot}" width="{width}" height="{DISPLAY_HEIGHT}" alt="{escape(MASCOT_ALT, quote=True)}"></div>
<div class="body">
<h1 id="heading-en">{_multiline(en_heading)}</h1>
<p>{_multiline(en_next)}</p>
<hr>
<div class="my" lang="my">
<h2>{_multiline(my_heading)}</h2>
<p>{_multiline(my_next)}</p>
</div>
</div>
</section>
<p class="foot">{escape(TAGLINE)}</p>
</main>
</body>
</html>
"""


def page_response(state: str) -> HTMLResponse:
    """The page for `state` with its status code (200, or 400 for a link that cannot be used), the headers above and
    Vary: Accept (the same URL answers JSON to other callers)."""
    return HTMLResponse(render(state), status_code=STATES[state][0], headers={**SECURITY_HEADERS, **VARY})


VARY = {"Vary": "Accept"}
HTML_TYPES = ("text/html", "application/xhtml+xml")


def _accept_qualities(accept: str) -> Dict[str, float]:
    """{media range: its best q} from an Accept header. A missing q is 1; an unreadable or out-of-range q is 0
    (not acceptable), so a malformed header never turns into a web page."""
    best: Dict[str, float] = {}
    for item in accept.split(","):
        parts = [p.strip() for p in item.split(";")]
        media = parts[0].lower()
        if not media:
            continue
        q = 1.0
        for param in parts[1:]:
            name, _, value = param.partition("=")
            if name.strip().lower() == "q":
                try:
                    q = float(value.strip())
                except ValueError:
                    q = 0.0
                if not 0.0 <= q <= 1.0:  # also catches nan
                    q = 0.0
        best[media] = max(q, best.get(media, 0.0))
    return best


def wants_html(request) -> bool:
    """True when the caller asked for a web page: the best q it gives text/html (or application/xhtml+xml) by name is
    above 0 and above the q of application/json (0 when not named). Wildcards never count, so `*/*` alone (httpx,
    Dart, curl) stays JSON, while a browser's `text/html,...,*/*;q=0.8` gets the page. False for a missing request."""
    if request is None:
        return False
    q = _accept_qualities(request.headers.get("accept", ""))
    html_q = max(q.get(t, 0.0) for t in HTML_TYPES)
    return html_q > 0.0 and html_q > q.get("application/json", 0.0)
