"""Admin accounts and the admin audit log."""
import uuid
from datetime import datetime, UTC
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import delete, func, insert, literal, or_, select, update

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import admin_action_logs, admins, feedback, upgrade_requests


def _row(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {("id" if k == "_id" else k): v for k, v in doc.items()}


async def count_admins() -> int:
    return await fetch_value(select(func.count()).select_from(admins))


async def get_admin_by_id(admin_id: str) -> Optional[Dict[str, Any]]:
    return row_to_doc(await fetch_one(select(admins).where(admins.c.id == admin_id)))


async def get_admin_by_email(email: str) -> Optional[Dict[str, Any]]:
    """Case-insensitive lookup (e-mails are unique on lower(email))."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    return row_to_doc(await fetch_one(select(admins).where(func.lower(admins.c.email) == normalized)))


async def list_admins() -> List[Dict[str, Any]]:
    return rows_to_docs(await fetch_all(select(admins).order_by(admins.c.created_at)))


async def insert_admin(doc: Dict[str, Any]) -> None:
    await execute(insert(admins).values(**_row(doc)))


_SUPER = "super_admin"
# Held (transaction-level) by every change that can lower the number of super admins, so two of them never both see
# "another super admin exists" and leave none (READ COMMITTED would let them).
_SUPER_ADMIN_LOCK = 7_243_001
# Who an upgrade request or a feedback can be assigned to.
ASSIGNABLE_ROLES = ("admin", _SUPER)


def _other_super_admin_exists():
    return select(func.count()).select_from(admins).where(admins.c.role == _SUPER).scalar_subquery() > 1


async def delete_admin(admin_id: str) -> Literal["deleted", "missing", "last_super"]:
    """Delete an admin, never the last super admin."""
    async with transaction():
        await execute(select(func.pg_advisory_xact_lock(_SUPER_ADMIN_LOCK)))
        deleted = await execute(delete(admins).where(
            admins.c.id == admin_id, or_(admins.c.role != _SUPER, _other_super_admin_exists())))
        if deleted:
            return "deleted"
        return "last_super" if await fetch_one(select(admins.c.id).where(admins.c.id == admin_id)) else "missing"


async def set_role(admin_id: str, role: str) -> Tuple[Literal["changed", "unchanged", "last_super", "missing"], Optional[str]]:
    """Set an admin's role in one conditional UPDATE that refuses to move the last super admin out of super_admin.
    Returns (outcome, the role found under the lock), so the caller logs the real "from" role."""
    async with transaction():
        await execute(select(func.pg_advisory_xact_lock(_SUPER_ADMIN_LOCK)))
        current = await fetch_one(select(admins.c.role).where(admins.c.id == admin_id))
        if current is None:
            return "missing", None
        old_role = current["role"]
        if old_role == role:
            return "unchanged", old_role
        changed = await execute(update(admins).where(
            admins.c.id == admin_id,
            or_(admins.c.role != _SUPER, literal(role == _SUPER), _other_super_admin_exists()),
        ).values(role=role))
        if changed and role not in ASSIGNABLE_ROLES:
            # A moderator is never assignable: their pending requests and unresolved feedback become unassigned (done
            # or dismissed requests and resolved feedback keep them, as history).
            await execute(update(upgrade_requests)
                          .where(upgrade_requests.c.assigned_to == admin_id, upgrade_requests.c.status == "pending")
                          .values(assigned_to=None, assigned_at=None))
            await execute(update(feedback)
                          .where(feedback.c.assigned_to == admin_id, feedback.c.status != "resolved")
                          .values(assigned_to=None, assigned_at=None))
        return ("changed" if changed else "last_super"), old_role


async def list_assignable() -> List[Dict[str, Any]]:
    """Admins and super admins ({id, name, role}), by name."""
    return await fetch_all(select(admins.c.id, admins.c.name, admins.c.role)
                           .where(admins.c.role.in_(ASSIGNABLE_ROLES))
                           .order_by(func.lower(admins.c.name), admins.c.id))


async def is_assignable(admin_id: str, lock: bool = False) -> Optional[Dict[str, Any]]:
    """The admin ({id, name, role}) when they exist and are an admin or super admin, else None. lock=True (inside a
    transaction) reads the row FOR SHARE: a role change or delete of that admin (an UPDATE / DELETE of the row) then
    waits for the caller's transaction, or this read waits for theirs and re-checks the role, so an assignment never
    lands on an admin being made a moderator."""
    stmt = select(admins.c.id, admins.c.name, admins.c.role).where(admins.c.id == admin_id,
                                                                   admins.c.role.in_(ASSIGNABLE_ROLES))
    return await fetch_one(stmt.with_for_update(read=True) if lock else stmt)


async def set_last_login(admin_id: str, when: datetime) -> None:
    await execute(update(admins).where(admins.c.id == admin_id).values(last_login=when))


async def change_password(admin_id: str, password_hash: str) -> Optional[Dict[str, Any]]:
    """Store the new hash and bump password_version (revokes older tokens); returns the updated admin.
    Keep in step with auth_codes.set_admin_password_with_code: both set password, password_changed_at and
    password_version + 1."""
    stmt = (
        update(admins).where(admins.c.id == admin_id)
        .values(password=password_hash, password_changed_at=datetime.now(UTC),
                password_version=admins.c.password_version + 1)
        .returning(*admins.c)
    )
    return row_to_doc(await write_returning(stmt))


async def update_profile(admin_id: str, fields: Dict[str, Any], bump_version: bool) -> None:
    values = dict(fields)
    if bump_version:
        values["password_version"] = admins.c.password_version + 1
    await execute(update(admins).where(admins.c.id == admin_id).values(**values))


_CHOICE_COLUMNS = {"alert": admins.c.alert_email, "summary": admins.c.summary_email}


async def set_alert_choices(admin_id: str, alert_email: Optional[bool], summary_email: Optional[bool]) -> Dict[str, bool]:
    """Sets an admin's "Email me alerts" / "Email me the daily summary" choices (None leaves one as it is); returns
    both as stored ({} when the admin is gone)."""
    values = {name: value for name, value in (("alert_email", alert_email), ("summary_email", summary_email))
              if value is not None}
    if values:
        row = await write_returning(update(admins).where(admins.c.id == admin_id).values(**values)
                                    .returning(admins.c.alert_email, admins.c.summary_email))
    else:
        row = await fetch_one(select(admins.c.alert_email, admins.c.summary_email).where(admins.c.id == admin_id))
    return {"alert_email": bool(row["alert_email"]), "summary_email": bool(row["summary_email"])} if row else {}


async def alert_recipients(kind: Literal["alert", "summary"]) -> List[Dict[str, Any]]:
    """The super admins who chose to get alerts (kind "alert") or the daily summary ("summary") by email: id, name,
    email, oldest admin first. An admin who is not (or no longer) a super admin is never one, whatever the flag says."""
    column = _CHOICE_COLUMNS[kind]
    return await fetch_all(select(admins.c.id, admins.c.name, admins.c.email)
                           .where(admins.c.role == _SUPER, column.is_(True))
                           .order_by(admins.c.created_at, admins.c.id))


async def log_action(admin_id: Optional[str], admin_email: str, action: str, target_user_id: Optional[str] = None,
                     target_user_email: Optional[str] = None, details: Optional[str] = None) -> None:
    await execute(insert(admin_action_logs).values(
        id=str(uuid.uuid4()), admin_id=admin_id, admin_email=admin_email, action=action,
        target_user_id=target_user_id, target_user_email=target_user_email, details=details,
        timestamp=datetime.now(UTC),
    ))


async def last_action_at(action: str, target_user_id: str) -> Optional[datetime]:
    """When the newest log row of this action about this person was written, or None."""
    return await fetch_value(select(func.max(admin_action_logs.c.timestamp)).where(
        admin_action_logs.c.action == action, admin_action_logs.c.target_user_id == target_user_id))


async def count_actions_since(admin_id: str, action: str, since: datetime) -> int:
    """How many log rows of this action this admin wrote at or after `since` (the test send's hourly limit)."""
    return int(await fetch_value(select(func.count()).select_from(admin_action_logs).where(
        admin_action_logs.c.admin_id == admin_id, admin_action_logs.c.action == action,
        admin_action_logs.c.timestamp >= since)) or 0)


SIGN_IN_ACTIONS = ("admin_login", "admin_login_failed", "admin_locked_out", "admin_reset_code_sent",
                   "admin_password_reset")
_DOWNLOAD_SUFFIX = "_exported"


def is_download(action: str) -> bool:
    """An export: every action that ends in _exported (today users_exported; later exports join by name)."""
    return (action or "").endswith(_DOWNLOAD_SUFFIX)


def _is_download_sql():
    return admin_action_logs.c.action.like("%\\_exported", escape="\\")


async def list_logs(skip: int, limit: int, admin_email: Optional[str] = None, action: Optional[str] = None,
                    user_email: Optional[str] = None,
                    kind: Optional[Literal["changes", "sign_ins", "downloads"]] = None) -> List[Dict[str, Any]]:
    """Newest first. admin_email and action are exact (the e-mail ignoring case); user_email is a case-insensitive
    substring, matched with strpos so a percent sign, underscore or backslash in it means itself. kind: sign_ins =
    SIGN_IN_ACTIONS, downloads = actions ending in _exported, changes = neither."""
    stmt = select(admin_action_logs)
    if kind == "sign_ins":
        stmt = stmt.where(admin_action_logs.c.action.in_(SIGN_IN_ACTIONS))
    elif kind == "downloads":
        stmt = stmt.where(_is_download_sql())
    elif kind == "changes":
        stmt = stmt.where(admin_action_logs.c.action.not_in(SIGN_IN_ACTIONS), ~_is_download_sql())
    if admin_email:
        stmt = stmt.where(func.lower(admin_action_logs.c.admin_email) == admin_email.lower())
    if action:
        stmt = stmt.where(admin_action_logs.c.action == action)
    if user_email:
        stmt = stmt.where(func.strpos(func.lower(admin_action_logs.c.target_user_email), user_email.lower()) > 0)
    stmt = (stmt.order_by(admin_action_logs.c.timestamp.desc(), admin_action_logs.c.id)
            .offset(skip).limit(limit))
    return rows_to_docs(await fetch_all(stmt))


async def _distinct_actions() -> List[Dict[str, Any]]:
    """Every distinct action in the log, in order: the same rows as SELECT DISTINCT action ... ORDER BY action, found by
    hopping from one action to the next on the (action, timestamp) index instead of reading every row."""
    log = admin_action_logs.alias("log")
    first = select(func.min(admin_action_logs.c.action).label("action")).cte("actions", recursive=True)
    next_one = select(select(func.min(log.c.action)).where(log.c.action > first.c.action).scalar_subquery()
                      ).where(first.c.action.is_not(None))
    actions = first.union_all(next_one)
    return await fetch_all(select(actions.c.action).where(actions.c.action.is_not(None)).order_by(actions.c.action))


async def log_filter_choices() -> Dict[str, List[str]]:
    actions = await _distinct_actions()
    # Real admins, plus "system" (the hourly purge logs with admin_id null): the address of a failed sign-in by nobody
    # (admin_id null, any other e-mail) stays out of the dropdown.
    emails = await fetch_all(select(func.lower(admin_action_logs.c.admin_email).label("email")).distinct()
                             .where(or_(admin_action_logs.c.admin_id.is_not(None),
                                        func.lower(admin_action_logs.c.admin_email) == "system")).order_by("email"))
    return {"actions": [r["action"] for r in actions], "admin_emails": [r["email"] for r in emails]}
