"""Alerts & summary (admin panel, Owner group): where alerts go, which alerts are on, the daily summary's settings, and
"Send a test alert". Super admin only (every route). See docs/superpowers/specs/2026-12-20-admin-step2-round-c-design.md,
section 3.

Telegram is set up only in the server's environment (telegram_alerts): the answers say whether it is on and show the
chat id masked, never the token. Email goes only to super admins who ticked it for themselves (PUT /me).

Refusals:
- 422: PUT "" with an unknown rule, a switch that isn't true or false, email on for email_failing, a summary time not
  HH:MM on a 15-minute step, or an unknown include id (the message says which); PUT /me with a choice that isn't true
  or false, or an unknown field.
- 429 alert_test_too_soon (not `too_soon`: the panel already has that code for another refusal): POST /test less than
  60 s after the last test by anyone (in memory, server-wide; a restart forgets it).

GET /summary-preview: today's daily summary as it would be sent (daily_summary.preview); nothing is sent or claimed.

Logged: alert_settings_changed (what changed; nothing when nothing did), alert_email_choice_changed ("alert emails on",
"summary emails off"), alert_test_sent (each channel's result).
"""
import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, StrictBool

import alert_rules
import alert_settings
import daily_summary
import email_service
import telegram_alerts
from admin_utils import log_admin_action, require_super_admin
from sql import admins as admins_db
from sql import alerts as alerts_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/alerts", tags=["admin", "alerts"])

TEST_TEXT = "Test: alerts from Toe Pwar reach you here."
TEST_SUBJECT = "Toe Pwar alert: Test"
TEST_GAP_S = 60
MAX_LOG_DETAILS = 2000
_last_test: Dict[str, Optional[float]] = {"at": None}  # time.monotonic() of the last test alert, server-wide


def _people(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"name": r["name"], "email": r["email"]} for r in rows]


def _event(row: Dict[str, Any]) -> Dict[str, Any]:
    """An alert_events row for the panel, with the rule's title. closed_quietly: closed without a "Fixed" message (its
    day ended, its rule was switched off, its job is gone); the page shows it "Ended", not "Fixed"."""
    rule = alert_settings.RULES_BY_ID.get(row.get("rule"))
    return {**row, "title": rule.title if rule else row.get("rule"), "closed_quietly": bool(row.get("closed_quietly"))}


def _me(admin: Dict[str, Any]) -> Dict[str, bool]:
    return {"alert_email": bool(admin.get("alert_email")), "summary_email": bool(admin.get("summary_email"))}


async def _view(admin: Dict[str, Any]) -> Dict[str, Any]:
    cfg = await alert_settings.load()
    alert_to = await admins_db.alert_recipients("alert")
    summary_to = await admins_db.alert_recipients("summary")
    open_rows = await alerts_db.open_events()
    recent_rows = await alerts_db.recent()
    return {
        "rules": alert_settings.rules_view(cfg),
        "summary": cfg["summary"],
        "include_options": alert_settings.include_options(),
        "channels": {
            "telegram": telegram_alerts.view(),
            "email": {"configured": email_service.public_mail_view()["configured"],
                      "alert_recipients": _people(alert_to), "summary_recipients": _people(summary_to)},
        },
        "me": _me(admin),
        "open_alerts": [_event(r) for r in open_rows],
        "recent": [_event(r) for r in recent_rows],
    }


@router.get("")
async def get_alerts(current_admin: dict = Depends(require_super_admin)):
    return await _view(current_admin)


@router.get("/summary-preview")
async def get_summary_preview(current_admin: dict = Depends(require_super_admin)):
    """Today's daily summary as it would be sent with the saved settings ({day, subject, text, html}); sends nothing."""
    return await daily_summary.preview()


@router.put("")
async def put_alerts(body: Dict[str, Any] = Body(...), current_admin: dict = Depends(require_super_admin)):
    try:
        cfg = alert_settings.validate(body, await alert_settings.load())
    except alert_settings.SettingsError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    lines = await alert_settings.save(cfg)
    # A rule saved off: its open problems close quietly now, so Open problems and the Overview stop counting them
    # before the next check.
    try:
        await alert_rules.close_switched_off(cfg)
    except Exception:
        logger.exception("Closing switched-off alerts failed; the next check closes them")
    if lines:
        details = "; ".join(lines)
        if len(details) > MAX_LOG_DETAILS:
            details = details[:MAX_LOG_DETAILS - 3] + "..."
        await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                               action="alert_settings_changed", details=details)
    return await _view(current_admin)


class MeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alert_email: Optional[StrictBool] = None
    summary_email: Optional[StrictBool] = None


@router.put("/me")
async def put_my_alert_choices(body: MeBody, current_admin: dict = Depends(require_super_admin)):
    before = _me(current_admin)
    after = await admins_db.set_alert_choices(current_admin["_id"], body.alert_email, body.summary_email)
    if not after:  # removed meanwhile
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin not found")
    lines = [f"{label} emails {'on' if after[key] else 'off'}"
             for key, label in (("alert_email", "alert"), ("summary_email", "summary"))
             if after.get(key) != before[key]]
    if lines:
        await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                               action="alert_email_choice_changed", details="; ".join(lines))
    return after


@router.post("/test")
async def send_test_alert(current_admin: dict = Depends(require_super_admin)):
    now = time.monotonic()
    last = _last_test["at"]
    if last is not None and now - last < TEST_GAP_S:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail={"code": "alert_test_too_soon",
                                    "message": "Wait a minute before sending another test alert"})
    _last_test["at"] = now  # claimed before the sends: a second press meanwhile is refused too
    telegram = await telegram_alerts.send(TEST_TEXT)
    telegram_error = (telegram_alerts.last_error() or {}).get("error") if telegram == "failed" else None
    email = await alert_settings.email_admins(
        "alert", TEST_SUBJECT, TEST_TEXT, alert_settings.email_html("alert", "Alerts reach you here", TEST_TEXT))
    email_text = ("nobody chose alert emails" if email is None
                  else f"{email['sent']} sent, {email['failed']} failed")
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                           action="alert_test_sent", details=f"telegram {telegram}; email {email_text}")
    return {"telegram": telegram, "telegram_error": telegram_error, "email": email}
