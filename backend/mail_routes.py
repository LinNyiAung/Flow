"""Mail sending settings (admin panel, Server health's "Email sending" card): the mail server settings read from the
server environment with today's Gmail values as the fallback, the counters since the server started, and "Send a test
email to me". Super admin only. See docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md, section 6.

The password is never in an answer: only `password_set`. A failed test answers the error's class and SMTP code only
(email_service.error_text), never the server's message.

POST /test is refused:
- 429 test_email_too_soon (not `too_soon`: the panel already has that code for another refusal): the same admin
  asked less than 60 s ago (in memory; a restart forgets it);
- 502 mail_failed: the mail server refused or couldn't be reached, or SMTP_HOST is set without a setting it needs
  (error "MailSettingsIncomplete").
It goes only to the caller's own admin address (ruling R26) and is logged `mail_test_sent` ("sent" / "failed: <class>").
"""
import asyncio
import time
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, status

import email_service
from admin_utils import log_admin_action, require_super_admin

router = APIRouter(prefix="/api/admin/mail", tags=["admin", "mail"])

TEST_SUBJECT = "Test email from Toe Pwar"
TEST_GAP_S = 60
_last_test: Dict[str, float] = {}  # admin id -> time.monotonic() of the admin's last test


def _test_texts(view: dict) -> tuple:
    """The test email's plain text and HTML: the settings it went through, never the password."""
    server = f"{view['host']}:{view['port']} ({view['security'].upper()})"
    lines = [
        "This is a test email from the Toe Pwar admin panel.",
        "If you can read it, the server can send email.",
        f"Mail server: {server}",
        f"From: {view['from'] or '-'}",
    ]
    text = "\n\n".join(lines) + "\n"
    content = "\n".join([email_service._heading("Email sending works")] +
                        [email_service._intro(line) for line in lines])
    html = email_service._card(content, email_service._footer(
        "You get this email because you pressed \"Send a test email to me\" on the admin panel."))
    return text, html


@router.get("")
async def get_mail_settings(current_admin: dict = Depends(require_super_admin)):
    return {**email_service.public_mail_view(), "stats": email_service.mail_stats()}


@router.post("/test")
async def send_test_email(current_admin: dict = Depends(require_super_admin)):
    admin_id, to = current_admin["_id"], current_admin["email"]
    now = time.monotonic()
    last = _last_test.get(admin_id)
    if last is not None and now - last < TEST_GAP_S:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail={"code": "test_email_too_soon",
                                    "message": "Wait a minute before sending another test email"})
    _last_test[admin_id] = now  # claimed before the send: a second press meanwhile is refused too
    text, html = _test_texts(email_service.public_mail_view())
    try:
        await asyncio.to_thread(email_service.send_plain_email, to, TEST_SUBJECT, text, html, "test")
    except Exception as e:  # noqa: BLE001 - every failure is the same answer
        await log_admin_action(admin_id=admin_id, admin_email=to, action="mail_test_sent",
                               details=f"failed: {type(e).__name__}")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail={"code": "mail_failed", "error": email_service.error_text(e)})
    await log_admin_action(admin_id=admin_id, admin_email=to, action="mail_test_sent", details="sent")
    return {"sent": True, "to": to}
