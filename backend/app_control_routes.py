"""Admin API for App control: pause features for everyone, maintenance mode, announcements; and the public config
endpoint the app reads (GET /api/app/config).

Moderators can view; admins and super admins can change. A change applies in this process at once and in other
workers within a minute. Every change is written to the admin action log and, with its before and after values, to the
change history (settings_changes_service), from where it can be undone. These routes are never blocked.
"""
import logging
from datetime import UTC, datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Header, Path, Query
from pydantic import BaseModel, ConfigDict

import app_control
import settings_changes_service
import settings_history
import tunables
import utils
from admin_utils import email_for, log_admin_action, require_admin_or_super, require_moderator_or_above
from notification_service import translate
from plans.access import effective_plan
from sql import app_control as app_control_db
from sql import users as users_db

logger = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/api/admin/app-control", tags=["admin", "app-control"])
public_router = APIRouter(prefix="/api/app", tags=["app-control"])


class SwitchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: bool = False
    message_en: str = ""
    message_my: str = ""


class MaintenanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool = False
    message_en: str = ""
    message_my: str = ""
    back_by: Optional[str] = None
    testers: List[str] = []


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    switches: Dict[str, SwitchBody] = {}
    maintenance: MaintenanceBody = MaintenanceBody()
    # R17: App control's newest change when the page loaded (GET's head_change_id; announcements don't count, ruling
    # 29). Sent as null: the page saw no change yet. Left out (an older panel): no check.
    base_change_id: Optional[str] = None


@admin_router.get("")
async def get_app_control(current_admin: dict = Depends(require_moderator_or_above)):
    """The settings as the database holds them (testers masked for a moderator), the switch names and head_change_id
    (App control's newest change; read first, so a save in between only gives an older base)."""
    head = await settings_changes_service.head_id("app_control")
    settings = await app_control.stored_document()  # a fresh copy: masking it never touches the stored settings
    role = current_admin.get("role")
    settings["maintenance"]["testers"] = [email_for(role, e) for e in settings["maintenance"]["testers"]]
    return {"settings": settings,
            "switches": [{"key": k, "name_en": translate(f"app_switch_{k}", "en")} for k in app_control.SWITCHES],
            "head_change_id": head}


@admin_router.put("")
async def put_app_control(body: SettingsBody, current_admin: dict = Depends(require_admin_or_super)):
    """Replace the settings document -> the document plus change_id (null when nothing changed) and head_change_id.
    409 changed_since for a stale base_change_id; 422 with the validation message. Logged app_control_update when
    something changed."""
    after, row, head = await settings_changes_service.save_app_control(
        body.model_dump(exclude={"base_change_id"}), current_admin, base_change_id=body.base_change_id,
        check_base="base_change_id" in body.model_fields_set)
    if row is not None:
        await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                               action="app_control_update", details=row["summary"])
    return {**after, "change_id": row["id"] if row is not None else None, "head_change_id": head}


@admin_router.get("/changes")
async def list_app_control_changes(skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                                   current_admin: dict = Depends(require_moderator_or_above)):
    """App control's and the announcements' change history together, newest first: {items, total, head_change_id
    (App control's own), history_start} (spec section 6; tester emails masked for a moderator)."""
    return await settings_changes_service.change_list(("app_control", "announcements"), current_admin.get("role"),
                                                      skip, limit)


@admin_router.post("/changes/{change_id}/undo")
async def undo_app_control_change(change_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    """Put an App control or announcement change's earlier values back as a new change -> that change. 404 (gone, or
    a Plans change), 409 changed_since, 422 when the values no longer pass validation."""
    return await settings_changes_service.undo(change_id, current_admin, areas=("app_control", "announcements"))


# ==================== ANNOUNCEMENTS ====================

class AnnouncementBody(BaseModel):
    """Checked by app_control.validate_announcement (one readable 422), so the fields are loose here."""
    model_config = ConfigDict(extra="forbid")
    text_en: Optional[str] = None
    text_my: Optional[str] = None
    style: Optional[str] = None
    link_url: Optional[str] = None
    link_label_en: Optional[str] = None
    link_label_my: Optional[str] = None
    plans: List[str] = []
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None


def _change_id(change: Optional[dict]) -> Optional[str]:
    return change["id"] if change is not None else None


@admin_router.get("/announcements")
async def list_announcements(current_admin: dict = Depends(require_moderator_or_above)):
    role = current_admin.get("role")
    return [{**a, "created_by": email_for(role, a.get("created_by"))} if a.get("created_by") else a
            for a in await app_control_db.list_announcements()]


# Create, update and delete go through the change history (area announcements): each answer adds change_id (null when
# an update changed nothing; then nothing is logged either). 422 carries app_control.validate_announcement's message.

@admin_router.post("/announcements")
async def create_announcement(body: AnnouncementBody, current_admin: dict = Depends(require_admin_or_super)):
    row, change = await settings_changes_service.save_announcement("create", None, body.model_dump(), current_admin)
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                           action="announcement_create", details=settings_history.announcement_summary(row))
    return {**row, "change_id": _change_id(change)}


@admin_router.put("/announcements/{announcement_id}")
async def update_announcement(body: AnnouncementBody, announcement_id: str = Path(...),
                              current_admin: dict = Depends(require_admin_or_super)):
    row, change = await settings_changes_service.save_announcement("update", announcement_id, body.model_dump(),
                                                                   current_admin)
    if change is not None:  # an update that changes nothing writes nothing and logs nothing
        await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                               action="announcement_update", details=settings_history.announcement_summary(row))
    return {**row, "change_id": _change_id(change)}


@admin_router.delete("/announcements/{announcement_id}")
async def delete_announcement(announcement_id: str = Path(...), current_admin: dict = Depends(require_admin_or_super)):
    _, change = await settings_changes_service.save_announcement("delete", announcement_id, None, current_admin)
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                           action="announcement_delete", details=announcement_id)
    return {"message": "Announcement deleted", "change_id": _change_id(change)}


# ==================== CONFIG THE APP READS ====================

async def _signed_in_user(authorization: Optional[str]) -> Optional[dict]:
    """The user of a valid bearer token, or None: a missing, invalid or unknown token means signed out, never a 401."""
    try:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        email = utils._decode_user_token(token.strip())["sub"]
        return await users_db.get_user_by_email(email)
    except Exception:  # noqa: BLE001 - any failure is "signed out"
        return None


@public_router.get("/config")
async def app_config(lang: str = Query("en"), authorization: Optional[str] = Header(None)):
    """What the app reads at start and on resume: maintenance, the paused features and the live announcement.

    No token needed: a signed-out caller gets maintenance and the paused list but no announcement."""
    return await config_for(await _signed_in_user(authorization), lang)


async def config_for(user: Optional[dict], lang: str) -> dict:
    """The body of GET /api/app/config for this person (None: signed out)."""
    lang = "my" if lang == "my" else "en"
    on = app_control.maintenance_on()
    back_by = app_control.maintenance_back_by()
    announcement = None
    if user is not None:
        row = await app_control_db.live_announcement(effective_plan(user), datetime.now(UTC))
        if row is not None:
            link = row["link_url"]
            announcement = {
                "id": row["id"], "updated_at": row["updated_at"], "style": row["style"],
                "text": row[f"text_{lang}"], "link_url": link,
                "link_label": (row[f"link_label_{lang}"] or translate("announcement_open", lang)) if link else None,
            }
    return {
        "maintenance": {"on": on, "message": app_control.maintenance_message(lang),
                        "back_by": back_by.isoformat() if back_by else None,
                        "can_enter": (not on) or app_control.is_tester(user["email"] if user else None)},
        "paused": {k: app_control.paused_message(k, lang) for k in app_control.SWITCHES if app_control.is_paused(k)},
        "announcement": announcement,
        "numbers": {"trial_days": tunables.get("trial_days"), "invite_days": tunables.get("invite_days")},
    }
