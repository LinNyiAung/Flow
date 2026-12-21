import copy
import os
import smtplib
import ssl
import threading
from datetime import datetime, timezone
from email.message import EmailMessage
from html import escape
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlencode

from config import settings
from notification_service import translate

LANGS = ("en", "my")


# ---- the mail server: settings from the environment, today's Gmail values as the fallback ----
# docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 6. Read at each send (a change on the
# server needs a restart anyway; tests change them in-process). The password is only ever handed to smtplib's login:
# never returned by public_mail_view, printed, recorded or stored.
DEFAULT_HOST = "smtp.gmail.com"
DEFAULT_PORT = 587
SSL_PORT = 465
SECURITIES = ("starttls", "ssl")
SMTP_TIMEOUT = 20  # seconds (ruling R19): a hung mail server must not tie up a worker thread for ever


def _env(name: str, strip: bool = True) -> Optional[str]:
    """An environment value, None when unset or empty. The password is not stripped (a space may be part of it)."""
    value = os.getenv(name)
    if value is None:
        return None
    if strip:
        value = " ".join(value.split())  # a header or host never holds a line break
    return value or None


NEW_SETTINGS = ("SMTP_PORT", "SMTP_SECURITY", "SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_FROM")
REQUIRED_WITH_HOST = ("SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_FROM")
TLS_VERIFY_OFF = ("false", "0", "no")


class MailSettingsIncomplete(Exception):
    """SMTP_HOST is set but a setting it needs isn't: nothing is sent (the message names the settings, no value)."""


def _join(names: List[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _port_and_security(warnings: List[str]) -> tuple:
    """(port, port_fallback, security, security_fallback) from SMTP_PORT and SMTP_SECURITY. With no usable port the
    security's own port is used (ssl 465, starttls 587; 587 when neither is set); with no usable security the port's
    (465 ssl, else starttls)."""
    raw_security = _env("SMTP_SECURITY")
    chosen = raw_security.lower() if raw_security is not None and raw_security.lower() in SECURITIES else None
    default_port = SSL_PORT if chosen == "ssl" else DEFAULT_PORT
    raw_port = _env("SMTP_PORT")
    port, port_fallback = default_port, True
    if raw_port is not None:
        try:
            number = int(raw_port)
        except ValueError:
            warnings.append(f"SMTP_PORT isn't a number, so {default_port} is used")
        else:
            if 1 <= number <= 65535:
                port, port_fallback = number, False
            else:
                warnings.append(f"SMTP_PORT isn't between 1 and 65535, so {default_port} is used")
    if chosen is not None:
        return port, port_fallback, chosen, False
    security = "ssl" if port == SSL_PORT else "starttls"
    if raw_security is not None:
        warnings.append(f"SMTP_SECURITY isn't starttls or ssl, so {security.upper()} is used")
    return port, port_fallback, security, True


def mail_settings() -> Dict[str, Any]:
    """The mail server settings in use: {host, port, security, username, password, from_addr, tls_verify, missing,
    warnings, fallback}.

    All or nothing (controller ruling, Task 3 fix round 1): without SMTP_HOST every value is today's Gmail one
    (smtp.gmail.com, 587, STARTTLS, EMAIL_SENDER / EMAIL_PASSWORD, From EMAIL_SENDER) and any other new setting is
    ignored with a warning, so a new mailbox's password never goes to Gmail. With SMTP_HOST the login, password and
    From come only from SMTP_USERNAME, SMTP_PASSWORD and EMAIL_FROM, never from the Gmail values, so the Gmail login
    never goes to another host; one missing is listed in `missing`, warned about, and nothing is sent.

    Each `fallback` flag is true when that value is today's default. No unencrypted option (ruling R20): an unknown
    SMTP_SECURITY or a bad SMTP_PORT falls back with a warning naming the setting (never its value). The mail server's
    certificate is checked unless SMTP_TLS_VERIFY is false / 0 / no (any case)."""
    warnings: List[str] = []
    tls_verify = (_env("SMTP_TLS_VERIFY") or "").lower() not in TLS_VERIFY_OFF
    host = _env("SMTP_HOST")
    missing: List[str] = []
    if host is None:
        ignored = [name for name in NEW_SETTINGS if _env(name, strip=name != "SMTP_PASSWORD") is not None]
        if ignored:
            warnings.append(f"{_join(ignored)} {'is' if len(ignored) == 1 else 'are'} set but SMTP_HOST isn't, "
                            f"so {'it is' if len(ignored) == 1 else 'they are'} ignored and today's Gmail settings "
                            f"are used")
        sender = _env("EMAIL_SENDER")
        if sender is None:
            warnings.append("EMAIL_SENDER isn't set, so mail is sent without a login and without a From address")
        result = {"host": DEFAULT_HOST, "port": DEFAULT_PORT, "security": "starttls", "username": sender,
                  "password": _env("EMAIL_PASSWORD", strip=False), "from_addr": sender,
                  "fallback": {key: True for key in ("host", "port", "security", "username", "password", "from")}}
    else:
        port, port_fallback, security, security_fallback = _port_and_security(warnings)
        username, password = _env("SMTP_USERNAME"), _env("SMTP_PASSWORD", strip=False)
        from_addr = _env("EMAIL_FROM")
        missing = [name for name, value in zip(REQUIRED_WITH_HOST, (username, password, from_addr)) if value is None]
        if missing:
            warnings.append(f"SMTP_HOST is set but {_join(missing)} {'isn' if len(missing) == 1 else 'aren'}'t, "
                            f"so no email can be sent")
        result = {"host": host, "port": port, "security": security, "username": username, "password": password,
                  "from_addr": from_addr,
                  "fallback": {"host": False, "port": port_fallback, "security": security_fallback,
                               "username": False, "password": False, "from": False}}
    if not tls_verify:
        warnings.append("SMTP_TLS_VERIFY is off, so the mail server's certificate isn't checked")
    result.update({"tls_verify": tls_verify, "missing": missing, "warnings": warnings})
    return result


def public_mail_view() -> Dict[str, Any]:
    """The settings as the admin panel shows them: the password only as `password_set`."""
    s = mail_settings()
    return {
        "configured": bool(s["host"] and s["from_addr"]) and not s["missing"],
        "host": s["host"],
        "port": s["port"],
        "security": s["security"],
        "username": s["username"],
        "from": s["from_addr"],
        "password_set": bool(s["password"]),
        "tls_verify": s["tls_verify"],
        "warnings": list(s["warnings"]),
        "using_fallback": dict(s["fallback"]),
    }


# ---- counters since the server started (in memory, thread-safe: the senders run in the thread pool) ----
_stats_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fresh_stats() -> Dict[str, Any]:
    return {"since": _now_iso(), "sent": 0, "failed": 0, "by_kind": {}, "consecutive_failures": 0,
            "last_success_at": None, "last_error": None}


_stats: Dict[str, Any] = _fresh_stats()


def error_text(exc: BaseException) -> str:
    """An error as the panel may show it: its class, and its SMTP code when it has one. Never its message (a server's
    answer could echo what it was sent)."""
    code = getattr(exc, "smtp_code", None)
    name = type(exc).__name__
    return f"{name} ({code})" if isinstance(code, int) else name


def _count(kind: str, exc: Optional[BaseException]) -> None:
    with _stats_lock:
        by_kind = _stats["by_kind"].setdefault(kind, {"sent": 0, "failed": 0})
        if exc is None:
            _stats["sent"] += 1
            by_kind["sent"] += 1
            _stats["consecutive_failures"] = 0
            _stats["last_success_at"] = _now_iso()
        else:
            _stats["failed"] += 1
            by_kind["failed"] += 1
            _stats["consecutive_failures"] += 1
            _stats["last_error"] = {"at": _now_iso(), "kind": kind, "error": error_text(exc)}


def mail_stats() -> Dict[str, Any]:
    """The counters since the server started: {since, sent, failed, by_kind: {kind: {sent, failed}},
    consecutive_failures, last_success_at, last_error: {at, kind, error} | None}; times ISO UTC."""
    with _stats_lock:
        return copy.deepcopy(_stats)


def _reset_stats_for_tests() -> None:
    global _stats
    with _stats_lock:
        _stats = _fresh_stats()


def _redacted(exc: BaseException) -> str:
    """An exception's text for the server's own print, with the mail password cut out should it appear."""
    text = str(exc)
    password = mail_settings()["password"]
    if password and len(password) >= 3:
        text = text.replace(password, "***")
    return text


def _deliver(msg: EmailMessage, kind: str) -> None:
    """Sends `msg` through the configured mail server and counts it under `kind`; any failure is counted and
    re-raised. SSL for `ssl`, else STARTTLS; a login when a username is set; a 20 s timeout; the certificate checked
    (a default SSL context) unless SMTP_TLS_VERIFY turns it off. Refused before connecting (MailSettingsIncomplete)
    when SMTP_HOST is set without a setting it needs."""
    s = mail_settings()
    try:
        if s["missing"]:
            raise MailSettingsIncomplete(f"not set: {', '.join(s['missing'])}")
        tls = {"context": ssl.create_default_context()} if s["tls_verify"] else {}
        if s["security"] == "ssl":
            server = smtplib.SMTP_SSL(s["host"], s["port"], timeout=SMTP_TIMEOUT, **tls)
        else:
            server = smtplib.SMTP(s["host"], s["port"], timeout=SMTP_TIMEOUT)
        with server:
            if s["security"] != "ssl":
                server.starttls(**tls)
            if s["username"]:
                server.login(s["username"], s["password"])
            server.send_message(msg)
    except Exception as e:
        _count(kind, e)
        raise
    _count(kind, None)


def _set_from(msg: EmailMessage) -> None:
    """The From header from the settings; none when there is no From address (EmailMessage would write "None")."""
    from_addr = mail_settings()["from_addr"]
    if from_addr:
        msg['From'] = from_addr


def send_plain_email(to: str, subject: str, text: str, html: Optional[str] = None, kind: str = "test") -> None:
    """A plain email (the test email, alerts, the daily summary) from the configured From; raises on a failure."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(subject)
    _set_from(msg)
    msg['To'] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype='html')
    _deliver(msg, kind)

# ---- the look: the app's jade theme (frontend/lib/theme/app_theme.dart, landing/styles.css) ----
# Email-safe markup only: tables, inline styles, PNG images with width/height, a solid-colour button. No flexbox, no
# CSS gradients, no SVG, no external CSS or fonts, no script. The <style> block only adds niceties (narrow-screen
# padding, Apple's auto-links); everything still reads right where a client drops it.
JADE = "#0B6B54"
SECONDARY_CONTAINER = "#DCEFE8"
PAGE = "#E7EDEA"
CARD = "#FFFFFF"
INK = "#101815"
INK_MUTED = "#3F4A45"
HINT = "#8A948E"
FOOTER_TEXT = "#6B7570"  # the hint colour darkened a step: the footers sit on the page colour and must stay readable
DIVIDER = "#E1E8E4"
FONT = ("-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, "
        "'Noto Sans Myanmar', 'Myanmar Text', Padauk, sans-serif")
FONT_MY = ("'Noto Sans Myanmar', 'Myanmar Text', Padauk, Pyidaungsu, -apple-system, BlinkMacSystemFont, "
           "'Segoe UI', Roboto, Arial, sans-serif")
MONO = "'SF Mono', Menlo, Consolas, 'Liberation Mono', 'Courier New', monospace"

ICON_FILE = "toepwar-icon.png"
MAIL_MASCOT_FILE = "ko-toe-pwar-mail-happy.png"
MASCOT_ALT = "Ko Toe Pwar"
# The inbox preview line of the verification email (hidden in the body). Not one of the editable texts.
VERIFY_PREHEADER = "One tap to confirm your email and start using Toe Pwar."
TAGLINE = "Toe Pwar – Personal Finance AI"


def asset_url(name: str) -> str:
    """Absolute URL of an image in backend/static/email/ (served by the API at /static; main.py mounts it)."""
    return f"{settings.PUBLIC_BASE_URL}/static/email/{name}"


def _font(lang: str) -> str:
    return FONT_MY if lang == "my" else FONT


def _lang_attr(lang: str) -> str:
    return ' lang="my"' if lang == "my" else ""


def _shown_lang(lang: str) -> str:
    """The language the texts came out in: translate() answers English for a language it does not know."""
    return lang if lang in LANGS else "en"


def _card(content: str, footer: str, *, lang: str = "en", hero: str = "", preheader: str = "") -> str:
    """The shared email layout: the brand row, a white card (an optional `hero` row on top, then `content`), and
    `footer` under the card. `content`, `footer` and `hero` are markup built by the callers below, every text in them
    already escaped; `preheader` is plain text and escaped here."""
    hidden = ""
    if preheader:
        # Shown by the inbox as the preview line, never in the opened email. The padding of zero-width non-joiners
        # stops the client from pulling the body's first words into the preview after it.
        hidden = (f'<div style="display:none; font-size:1px; line-height:1px; max-height:0; max-width:0; opacity:0; '
                  f'overflow:hidden; mso-hide:all; color:{PAGE};">{escape(preheader)}'
                  + "&#8204;&nbsp;" * 40 + "</div>\n")
    html_lang = _shown_lang(lang)
    return f"""\
<!DOCTYPE html>
<html lang="{html_lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>Toe Pwar</title>
<style>
  body {{ margin:0; padding:0; }}
  a[x-apple-data-detectors] {{ color:inherit !important; text-decoration:none !important; }}
  @media (max-width: 520px) {{
    .tp-outer {{ padding:20px 10px 28px !important; }}
    .tp-pad {{ padding-left:22px !important; padding-right:22px !important; }}
  }}
</style>
</head>
<body style="margin:0; padding:0; background-color:{PAGE}; -webkit-text-size-adjust:100%; -ms-text-size-adjust:100%;">
{hidden}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PAGE}" style="background-color:{PAGE};">
<tr>
<td align="center" class="tp-outer" style="padding:32px 16px 40px;">
<!--[if mso]><table role="presentation" width="560" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%; max-width:560px;">
<tr>
<td align="center" style="padding:0 0 20px;">
<table role="presentation" cellpadding="0" cellspacing="0" border="0">
<tr>
<td style="padding:0 10px 0 0; vertical-align:middle;"><img src="{escape(asset_url(ICON_FILE), quote=True)}" width="36" height="36" alt="" style="display:block; border:0; outline:none; width:36px; height:36px;"></td>
<td style="vertical-align:middle; font-family:{FONT}; font-size:20px; font-weight:800; letter-spacing:-0.01em; line-height:1.3; color:{INK};">Toe Pwar</td>
</tr>
</table>
</td>
</tr>
<tr>
<td bgcolor="{CARD}" style="background-color:{CARD}; border-radius:20px; box-shadow:0 1px 3px rgba(16,24,21,0.08);">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
{hero}<tr>
<td class="tp-pad"{_lang_attr(lang)} style="padding:32px 36px 36px; font-family:{_font(lang)}; color:{INK_MUTED};">
{content}
</td>
</tr>
</table>
</td>
</tr>
<tr>
<td align="center" style="padding:24px 16px 0; font-family:{FONT}; color:{FOOTER_TEXT};">
{footer}
<p style="margin:16px 0 0; font-size:12px; line-height:1.6; color:{FOOTER_TEXT};">{escape(TAGLINE)}</p>
</td>
</tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td>
</tr>
</table>
</body>
</html>
"""


def _mascot_hero(file: str) -> str:
    """The card's top band in the soft jade container colour, Ko Toe Pwar standing on its lower edge."""
    return f"""\
<tr>
<td align="center" bgcolor="{SECONDARY_CONTAINER}" style="background-color:{SECONDARY_CONTAINER}; border-radius:20px 20px 0 0; padding:28px 24px 0;">
<img src="{escape(asset_url(file), quote=True)}" width="132" height="160" alt="{escape(MASCOT_ALT, quote=True)}" style="display:block; border:0; outline:none; width:132px; height:160px; margin:0 auto;">
</td>
</tr>
"""


def _heading(text: str, lang: str = "en", tag: str = "h1") -> str:
    if lang == "my":
        size, height, spacing = 20, 1.6, "0"
    else:
        size, height, spacing = 24, 1.3, "-0.01em"
    return (f'<{tag}{_lang_attr(lang)} style="margin:0 0 10px; font-family:{_font(lang)}; font-size:{size}px; '
            f'font-weight:800; line-height:{height}; letter-spacing:{spacing}; color:{INK};">{escape(text)}</{tag}>')


def _multiline(text: str) -> str:
    """Escaped text with its line breaks kept (as <br>) in the HTML."""
    return escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def _one_line(text: str) -> str:
    """A header value must not hold a line break (EmailMessage refuses it): collapse all whitespace."""
    return " ".join(text.split())


def _intro(text: str, lang: str = "en") -> str:
    height = 1.85 if lang == "my" else 1.6
    return (f'<p{_lang_attr(lang)} style="margin:0; font-family:{_font(lang)}; font-size:16px; line-height:{height}; '
            f'color:{INK_MUTED};">{_multiline(text)}</p>')


def _footer(text: str, lang: str = "en") -> str:
    height = 1.85 if lang == "my" else 1.6
    return (f'<p{_lang_attr(lang)} style="margin:0 0 10px; font-family:{_font(lang)}; font-size:13px; '
            f'line-height:{height}; color:{FOOTER_TEXT};">{_multiline(text)}</p>')


def _divider() -> str:
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td style="padding:24px 0;"><div style="height:1px; line-height:1px; font-size:1px; '
            f'background-color:{DIVIDER};">&nbsp;</div></td></tr></table>')


def _code_box(code: str) -> str:
    """A reset code: jade digits on the soft jade container (the extra left padding balances the letter spacing)."""
    return f"""\
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0 4px;">
<tr>
<td align="center" bgcolor="{SECONDARY_CONTAINER}" style="background-color:{SECONDARY_CONTAINER}; border-radius:16px; padding:22px 12px 22px 22px;">
<span style="font-family:{MONO}; font-size:36px; font-weight:700; letter-spacing:10px; line-height:44px; color:{JADE};">{escape(code)}</span>
</td>
</tr>
</table>"""


def _button(href_html: str, label: str) -> str:
    """A bulletproof button: the jade cell is the button where a client ignores the link's padding (Outlook)."""
    return f"""\
<table role="presentation" align="center" cellpadding="0" cellspacing="0" border="0" style="margin:28px auto 0;">
<tr>
<td align="center" bgcolor="{JADE}" style="background-color:{JADE}; border-radius:14px;">
<a href="{href_html}" target="_blank" style="display:inline-block; padding:15px 30px; border:1px solid {JADE}; border-radius:14px; background-color:{JADE}; font-family:{FONT}; font-size:16px; font-weight:700; line-height:1.5; color:#FFFFFF; text-decoration:none;">{escape(label)}</a>
</td>
</tr>
</table>"""


def build_verification_email(receiver_email: str, verification_token: str) -> EmailMessage:
    """The verification email: English then Myanmar texts, one button labelled "EN / MY", the link also printed as text."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(" / ".join(translate("email_verify_subject", lang) for lang in LANGS))
    _set_from(msg)
    msg['To'] = receiver_email

    query = urlencode({"email": receiver_email, "token": verification_token}, quote_via=quote)
    link = f"{settings.PUBLIC_BASE_URL}/api/auth/verify-email?{query}"
    link_html = escape(link, quote=True)
    button = " / ".join(translate("email_verify_button", lang) for lang in LANGS)

    def texts(key):
        return [translate(f"email_verify_{key}", lang) for lang in LANGS]

    headings, intros, footers = texts("heading"), texts("intro"), texts("footer")

    msg.set_content("\n\n".join([
        "\n\n".join([headings[0], intros[0]]),
        "\n\n".join([headings[1], intros[1]]),
        f"{button}:\n{link}",
        "\n\n".join(footers),
    ]) + "\n")

    content = "\n".join([
        _heading(headings[0], "en", "h1"), _intro(intros[0], "en"),
        _divider(),
        _heading(headings[1], "my", "h2"), _intro(intros[1], "my"),
        _button(link_html, button),
        f'<p style="margin:22px 0 0; font-family:{FONT}; font-size:12px; line-height:1.6; color:{HINT}; '
        f'text-align:center; word-break:break-all;">{link_html}</p>',
    ])
    footer = "\n".join(_footer(f, lang) for f, lang in zip(footers, LANGS))
    msg.add_alternative(_card(content, footer, hero=_mascot_hero(MAIL_MASCOT_FILE), preheader=VERIFY_PREHEADER),
                        subtype='html')
    return msg


def build_reset_email(receiver_email: str, otp: str, lang: str) -> EmailMessage:
    """The password-reset email in the person's language, with the code in its fixed box."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(translate("email_reset_subject", lang))
    _set_from(msg)
    msg['To'] = receiver_email

    heading = translate("email_reset_heading", lang)
    intro = translate("email_reset_intro", lang)
    footer = translate("email_reset_footer", lang)

    msg.set_content(f"{heading}\n\n{intro}\n\n    {otp}\n\n{footer}\n")

    shown = _shown_lang(lang)
    content = "\n".join([_heading(heading, shown), _intro(intro, shown), _code_box(otp)])
    msg.add_alternative(_card(content, _footer(footer, shown), lang=shown), subtype='html')
    return msg


def build_email_changed_email(old_email: str, lang: str) -> EmailMessage:
    """Tells the old address that support changed the sign-in email. It never names the new address."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(translate("email_changed_subject", lang))
    _set_from(msg)
    msg['To'] = old_email

    heading = translate("email_changed_heading", lang)
    intro = translate("email_changed_intro", lang)
    footer = translate("email_changed_footer", lang)

    msg.set_content(f"{heading}\n\n{intro}\n\n{footer}\n")
    shown = _shown_lang(lang)
    msg.add_alternative(_card("\n".join([_heading(heading, shown), _intro(intro, shown)]), _footer(footer, shown),
                              lang=shown), subtype='html')
    return msg


def send_email_changed_email(old_email: str, lang: str = "en") -> None:
    """Sends the notice to the old address; a failure is logged, never raised (the change is already made)."""
    try:
        msg = build_email_changed_email(old_email, lang)
        _deliver(msg, "email_changed")
        print(f"✅ Email-changed notice sent to {old_email}")
    except Exception as e:
        print(f"❌ Failed to send the email-changed notice: {_redacted(e)}")


def send_verification_email(receiver_email: str, verification_token: str):
    """Sends a verification email through the configured mail server; a failure is logged, never raised."""
    try:
        msg = build_verification_email(receiver_email, verification_token)
        _deliver(msg, "verify")
        print(f"✅ Verification email sent to {receiver_email}")
    except Exception as e:
        print(f"❌ Failed to send email: {_redacted(e)}")


def send_otp_email(receiver_email: str, otp: str, lang: str = "en"):
    """Sends a 6-digit OTP for password reset through the configured mail server."""
    try:
        msg = build_reset_email(receiver_email, otp, lang)
        _deliver(msg, "reset")
        print(f"✅ OTP email sent to {receiver_email}")
    except Exception as e:
        print(f"❌ Failed to send OTP email: {_redacted(e)}")
        raise  # re-raise so the caller can log it


ADMIN_RESET_SUBJECT = "Your admin panel reset code"
ADMIN_RESET_HEADING = "Admin panel password reset"
ADMIN_RESET_INTRO = "Use this code to set a new password for the admin panel. It expires in 10 minutes."
ADMIN_RESET_FOOTER = ("You get this email because someone asked to reset this admin's password on the sign-in page "
                      "or a super admin sent it. If that wasn't you or expected, ignore it; your password stays "
                      "the same.")


def build_admin_reset_email(receiver_email: str, code: str) -> EmailMessage:
    """The admin-panel reset email: English only, same card and code box as build_reset_email."""
    msg = EmailMessage()
    msg['Subject'] = ADMIN_RESET_SUBJECT
    _set_from(msg)
    msg['To'] = receiver_email

    msg.set_content(f"{ADMIN_RESET_HEADING}\n\n{ADMIN_RESET_INTRO}\n\n    {code}\n\n{ADMIN_RESET_FOOTER}\n")

    content = "\n".join([_heading(ADMIN_RESET_HEADING), _intro(ADMIN_RESET_INTRO), _code_box(code)])
    msg.add_alternative(_card(content, _footer(ADMIN_RESET_FOOTER)), subtype='html')
    return msg


def send_admin_reset_email(receiver_email: str, code: str) -> None:
    """Sends an admin's reset code; a failure is logged and re-raised like send_otp_email."""
    try:
        msg = build_admin_reset_email(receiver_email, code)
        _deliver(msg, "admin_reset")
        print(f"✅ Admin reset email sent to {receiver_email}")
    except Exception as e:
        print(f"❌ Failed to send the admin reset email: {_redacted(e)}")
        raise
