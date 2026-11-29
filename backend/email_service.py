import os
import smtplib
from email.message import EmailMessage
from html import escape
from urllib.parse import quote, urlencode

from notification_service import translate

LANGS = ("en", "my")


def _card(icon: str, heading: str, intro: str, middle: str, footer: str) -> str:
    """The shared card layout. Every text is escaped here; `middle` is built by the caller from trusted markup."""
    return f"""\
<html>
  <body style="font-family: Arial, sans-serif; background: #f4f4f4; padding: 40px 0;">
    <div style="max-width: 480px; margin: auto; background: #fff;
                border-radius: 12px; padding: 40px; box-shadow: 0 4px 20px rgba(0,0,0,.08);">
      <div style="text-align:center; margin-bottom: 32px;">
        <div style="background: linear-gradient(135deg,#667eea,#764ba2);
                    width:64px; height:64px; border-radius:16px;
                    display:inline-flex; align-items:center; justify-content:center;">
          <span style="font-size:32px;">{icon}</span>
        </div>
        {heading}
        <p style="color:#888; margin:0;">Toe Pwar – Personal Finance AI</p>
      </div>
{intro}
{middle}
{footer}
    </div>
  </body>
</html>
"""


def _heading(text: str) -> str:
    return f'<h1 style="margin:16px 0 4px; color:#333; font-size:22px;">{escape(text)}</h1>'


def _sub_heading(text: str) -> str:
    return f'      <h2 style="margin:20px 0 6px; color:#333; font-size:18px;">{escape(text)}</h2>'


def _multiline(text: str) -> str:
    """Escaped text with its line breaks kept (as <br>) in the HTML."""
    return escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def _one_line(text: str) -> str:
    """A header value must not hold a line break (EmailMessage refuses it): collapse all whitespace."""
    return " ".join(text.split())


def _intro(text: str) -> str:
    return f'      <p style="color:#555; font-size:15px;">{_multiline(text)}</p>'


def _footer(text: str) -> str:
    return f'      <p style="color:#aaa; font-size:13px; text-align:center;">{_multiline(text)}</p>'


def build_verification_email(receiver_email: str, verification_token: str) -> EmailMessage:
    """The verification email: English then Myanmar texts, one button labelled "EN / MY", the link also printed as text."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(" / ".join(translate("email_verify_subject", lang) for lang in LANGS))
    msg['From'] = os.getenv("EMAIL_SENDER")
    msg['To'] = receiver_email

    base_url = os.getenv("PUBLIC_BASE_URL", "https://toepwar-t9vc.onrender.com").rstrip("/")
    query = urlencode({"email": receiver_email, "token": verification_token}, quote_via=quote)
    link = f"{base_url}/api/auth/verify-email?{query}"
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

    middle = f"""\
      <div style="text-align:center; margin:28px 0;">
        <a href="{link_html}" style="display:inline-block; background:#667eea; background-image:linear-gradient(135deg,#667eea,#764ba2);
                  color:#ffffff; text-decoration:none; font-weight:bold; font-size:16px;
                  padding:14px 28px; border-radius:10px;">{escape(button)}</a>
      </div>
      <p style="color:#888; font-size:12px; text-align:center; word-break:break-all;">{link_html}</p>"""
    body = "\n".join([
        _sub_heading(headings[0]), _intro(intros[0]),
        _sub_heading(headings[1]), _intro(intros[1]),
    ])
    msg.add_alternative(_card("✉️", "", body, middle,
                              "\n".join(_footer(f) for f in footers)), subtype='html')
    return msg


def build_reset_email(receiver_email: str, otp: str, lang: str) -> EmailMessage:
    """The password-reset email in the person's language, with the code in its fixed box."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(translate("email_reset_subject", lang))
    msg['From'] = os.getenv("EMAIL_SENDER")
    msg['To'] = receiver_email

    heading = translate("email_reset_heading", lang)
    intro = translate("email_reset_intro", lang)
    footer = translate("email_reset_footer", lang)

    msg.set_content(f"{heading}\n\n{intro}\n\n    {otp}\n\n{footer}\n")

    middle = f"""\
      <div style="background:#f0f0ff; border-radius:12px; padding:24px; text-align:center; margin:24px 0;">
        <span style="font-size:40px; font-weight:bold; letter-spacing:12px;
                     color:#667eea; font-family:monospace;">{escape(otp)}</span>
      </div>"""
    msg.add_alternative(_card("🔐", _heading(heading), _intro(intro), middle, _footer(footer)), subtype='html')
    return msg


def build_email_changed_email(old_email: str, lang: str) -> EmailMessage:
    """Tells the old address that support changed the sign-in email. It never names the new address."""
    msg = EmailMessage()
    msg['Subject'] = _one_line(translate("email_changed_subject", lang))
    msg['From'] = os.getenv("EMAIL_SENDER")
    msg['To'] = old_email

    heading = translate("email_changed_heading", lang)
    intro = translate("email_changed_intro", lang)
    footer = translate("email_changed_footer", lang)

    msg.set_content(f"{heading}\n\n{intro}\n\n{footer}\n")
    msg.add_alternative(_card("✉️", _heading(heading), _intro(intro), "",_footer(footer)), subtype='html')
    return msg


def send_email_changed_email(old_email: str, lang: str = "en") -> None:
    """Sends the notice to the old address; a failure is logged, never raised (the change is already made)."""
    try:
        msg = build_email_changed_email(old_email, lang)
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(os.getenv("EMAIL_SENDER"), os.getenv("EMAIL_PASSWORD"))
            server.send_message(msg)
            print(f"✅ Email-changed notice sent to {old_email}")
    except Exception as e:
        print(f"❌ Failed to send the email-changed notice: {e}")


def send_verification_email(receiver_email: str, verification_token: str):
    """Sends a verification email using Gmail."""
    sender_email = os.getenv("EMAIL_SENDER")
    app_password = os.getenv("EMAIL_PASSWORD")

    try:
        msg = build_verification_email(receiver_email, verification_token)
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, app_password)
            server.send_message(msg)
            print(f"✅ Verification email sent to {receiver_email}")
    except Exception as e:
        print(f"❌ Failed to send email: {e}")


# ── NEW ────────────────────────────────────────────────────────────────────────
def send_otp_email(receiver_email: str, otp: str, lang: str = "en"):
    """Sends a 6-digit OTP for password reset via Gmail."""
    sender_email = os.getenv("EMAIL_SENDER")
    app_password = os.getenv("EMAIL_PASSWORD")

    try:
        msg = build_reset_email(receiver_email, otp, lang)
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, app_password)
            server.send_message(msg)
            print(f"✅ OTP email sent to {receiver_email}")
    except Exception as e:
        print(f"❌ Failed to send OTP email: {e}")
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
    msg['From'] = os.getenv("EMAIL_SENDER")
    msg['To'] = receiver_email

    msg.set_content(f"{ADMIN_RESET_HEADING}\n\n{ADMIN_RESET_INTRO}\n\n    {code}\n\n{ADMIN_RESET_FOOTER}\n")

    middle = f"""      <div style="background:#f0f0ff; border-radius:12px; padding:24px; text-align:center; margin:24px 0;">
        <span style="font-size:40px; font-weight:bold; letter-spacing:12px;
                     color:#667eea; font-family:monospace;">{escape(code)}</span>
      </div>"""
    msg.add_alternative(_card("🔐", _heading(ADMIN_RESET_HEADING), _intro(ADMIN_RESET_INTRO), middle,
                              _footer(ADMIN_RESET_FOOTER)), subtype='html')
    return msg


def send_admin_reset_email(receiver_email: str, code: str) -> None:
    """Sends an admin's reset code via Gmail; a failure is logged and re-raised like send_otp_email."""
    try:
        msg = build_admin_reset_email(receiver_email, code)
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(os.getenv("EMAIL_SENDER"), os.getenv("EMAIL_PASSWORD"))
            server.send_message(msg)
            print(f"✅ Admin reset email sent to {receiver_email}")
    except Exception as e:
        print(f"❌ Failed to send the admin reset email: {e}")
        raise
