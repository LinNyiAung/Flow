"""Admin accounts and the admin audit log."""
import uuid
from datetime import datetime, UTC
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import delete, func, insert, literal, or_, select, update

from sql.db import execute, fetch_all, fetch_one, fetch_value, transaction, write_returning
from sql.docs import row_to_doc, rows_to_docs
from sql.tables import admin_action_logs, admins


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
        return ("changed" if changed else "last_super"), old_role


async def set_last_login(admin_id: str, when: datetime) -> None:
    await execute(update(admins).where(admins.c.id == admin_id).values(last_login=when))


async def change_password(admin_id: str, password_hash: str) -> Optional[Dict[str, Any]]:
    """Store the new hash and bump password_version (revokes older tokens); returns the updated admin.
    Keep in step with reset_password_with_code: both set password, password_changed_at and password_version + 1."""
    stmt = (
        update(admins).where(admins.c.id == admin_id)
        .values(password=password_hash, password_changed_at=datetime.now(UTC),
                password_version=admins.c.password_version + 1)
        .returning(*admins.c)
    )
    return row_to_doc(await write_returning(stmt))


async def set_reset_code(admin_id: str, **fields: Any) -> None:
    """Store or clear the admin's reset fields (password_reset_*); a SQL expression or None is fine as a value."""
    await execute(update(admins).where(admins.c.id == admin_id).values(**fields))


async def consume_reset_attempt(admin_id: str, now: datetime, max_attempts: int) -> Optional[Dict[str, Any]]:
    """Count one code attempt in a single UPDATE, only while an unexpired code exists, attempts remain and the admin
    is not locked. Returns the updated admin, or None when no attempt was allowed."""
    stmt = (
        update(admins).where(
            admins.c.id == admin_id,
            admins.c.password_reset_otp.is_not(None),
            admins.c.password_reset_otp_expiry > now,
            or_(admins.c.password_reset_attempts.is_(None), admins.c.password_reset_attempts < max_attempts),
            or_(admins.c.password_reset_locked_until.is_(None), admins.c.password_reset_locked_until <= now),
        )
        .values(password_reset_attempts=func.coalesce(admins.c.password_reset_attempts, 0) + 1)
        .returning(*admins.c)
    )
    return row_to_doc(await write_returning(stmt))


async def reset_password_with_code(admin_id: str, code_hash: str, password_hash: str) -> Optional[Dict[str, Any]]:
    """Single use: sets the new password (bumping password_version) and clears the reset fields only while the stored
    code is still `code_hash`, so two requests with the right code can't both win. Returns the updated admin or None.
    Keep in step with change_password: both set password, password_changed_at and password_version + 1."""
    stmt = (
        update(admins).where(admins.c.id == admin_id, admins.c.password_reset_otp == code_hash)
        .values(password=password_hash, password_changed_at=datetime.now(UTC),
                password_version=admins.c.password_version + 1,
                password_reset_otp=None, password_reset_otp_expiry=None, password_reset_attempts=None,
                password_reset_attempts_since=None, password_reset_locked_until=None)
        .returning(*admins.c)
    )
    return row_to_doc(await write_returning(stmt))


async def update_profile(admin_id: str, fields: Dict[str, Any], bump_version: bool) -> None:
    values = dict(fields)
    if bump_version:
        values["password_version"] = admins.c.password_version + 1
    await execute(update(admins).where(admins.c.id == admin_id).values(**values))


async def log_action(admin_id: Optional[str], admin_email: str, action: str, target_user_id: Optional[str] = None,
                     target_user_email: Optional[str] = None, details: Optional[str] = None) -> None:
    await execute(insert(admin_action_logs).values(
        id=str(uuid.uuid4()), admin_id=admin_id, admin_email=admin_email, action=action,
        target_user_id=target_user_id, target_user_email=target_user_email, details=details,
        timestamp=datetime.now(UTC),
    ))


async def list_logs(skip: int, limit: int, admin_email: Optional[str] = None, action: Optional[str] = None,
                    user_email: Optional[str] = None) -> List[Dict[str, Any]]:
    """Newest first. admin_email and action are exact (the e-mail ignoring case); user_email is a case-insensitive
    substring, matched with strpos so a percent sign, underscore or backslash in it means itself."""
    stmt = select(admin_action_logs)
    if admin_email:
        stmt = stmt.where(func.lower(admin_action_logs.c.admin_email) == admin_email.lower())
    if action:
        stmt = stmt.where(admin_action_logs.c.action == action)
    if user_email:
        stmt = stmt.where(func.strpos(func.lower(admin_action_logs.c.target_user_email), user_email.lower()) > 0)
    stmt = (stmt.order_by(admin_action_logs.c.timestamp.desc(), admin_action_logs.c.id)
            .offset(skip).limit(limit))
    return rows_to_docs(await fetch_all(stmt))


async def log_filter_choices() -> Dict[str, List[str]]:
    actions = await fetch_all(select(admin_action_logs.c.action).distinct().order_by(admin_action_logs.c.action))
    # Only real admins: the address of a failed sign-in by nobody (admin_id null) stays out of the dropdown.
    emails = await fetch_all(select(func.lower(admin_action_logs.c.admin_email).label("email")).distinct()
                             .where(admin_action_logs.c.admin_id.is_not(None)).order_by("email"))
    return {"actions": [r["action"] for r in actions], "admin_emails": [r["email"] for r in emails]}
