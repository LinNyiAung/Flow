import ipaddress
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, UTC
from typing import Callable, Dict, List, Literal, NamedTuple, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Request, status, Depends, Query, Path
from pydantic import BaseModel, ConfigDict, field_validator
from starlette.concurrency import run_in_threadpool


from admin_utils import (
    ADMIN_TOKEN_TTL,
    admin_token_claims,
    create_admin_access_token,
    email_for,
    initial_admin_password_version,
    get_current_admin,
    get_password_hash,
    log_admin_action,
    require_admin_or_super,
    require_moderator_or_above,
    require_super_admin,
    verify_password
)
import account_hold
import admin_reset
from account_guard import is_suspended
import custom_insights_service
from admin_models import (
    FixInfo,
    SignInInfo,
    SuspensionInfo,
    AdminActionLog,
    AdminCreate,
    AdminRoleChange,
    AdminFeedbackListResponse,
    FeedbackStatsResponse,
    AdminLogin,
    AdminPasswordChange,
    AdminResponse,
    AdminRole,
    AdminToken,
    AdminUpdate,
    BroadcastNotificationRequest,
    BroadcastNotificationResponse,
    SystemStatsResponse,
    UpdateUserSubscriptionRequest,
    UserDetailResponse,
    FamilyRef,
    UserListResponse,
    UserStatsResponse
)
from firebase_service import send_push
from subscription_service import active_paid_filter, active_plan_filter, effectively_free_filter, notify_plan_activated
from models import SubscriptionType
from plans import periods, quota, store
from plans.access import effective_plan, is_trial
from plans.catalog import FEATURES, PERIODS, PLAN_RANK
from sql import plans as plans_db
from sql import upgrade_requests as upgrade_requests_db
from sqlalchemy.exc import IntegrityError
from sql import admins as admins_db
from sql import auth_codes as auth_codes_db
from utils import ensure_utc_datetime
from sql import devices as devices_db
from sql import plan_periods as periods_db
from sql import users as users_db
from sql import admin_tags as tags_db
from sql import money as money_db
from sql import broadcasts as broadcasts_db
import broadcast_service
import saved_groups_service
from broadcast_service import EMPTY_AUDIENCE_ERROR
from money_pricing import quote_payment
from sql import feedback as feedback_db
from feedback_admin_routes import feedback_row
from sql import ai_usage as ai_usage_db
from user_zones import user_zone
from sql import notifications as notifications_db
from sql import chat as chat_db
from sql import goals as goals_db
from sql import transactions as transactions_db
from sql import trends as trends_db
from sql import budgets as budgets_db
from sql import books as books_db
from sql import families as families_db
from sql import insights as insights_db
from sql.db import transaction
from ai_usage_models import AIUsageResponse, UserAIUsageStats, AIUsageStatsResponse, AIFeatureType, AIProviderType
from ai_usage_service import served_differs
from config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


# ==================== HELPERS ====================

def _to_aware_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalise a datetime to timezone-aware UTC (naive values are assumed UTC)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def _plan_counts(now: datetime, *conditions) -> Dict[str, int]:
    """Users per plan right now, with any extra conditions: free (incl. expired paid plans), plus, pro, paid (plus+pro)."""
    return await users_db.count_users_by({
        "free": effectively_free_filter(now),
        "plus": active_plan_filter("plus", now),
        "pro": active_plan_filter("pro", now),
        "paid": active_paid_filter(now),
    }, *conditions)


async def _find_admin_by_email(email: str) -> Optional[dict]:
    """Case-insensitive admin lookup (e-mails are unique on lower(email))."""
    return await admins_db.get_admin_by_email(email)


# In-memory admin login lockout (single uvicorn worker assumed):
# 5 failed attempts within 15 minutes from one client IP for one email -> that
# (email, IP) pair is locked for 15 minutes. Keying by the pair means an attacker can't
# lock a real admin out from their own IP. Entries are purged opportunistically and the
# maps are capped so they can't grow without bound.
ADMIN_MAX_FAILED_LOGINS = 5
ADMIN_LOCKOUT_SECONDS = 15 * 60
ADMIN_LOCKOUT_MAX_ENTRIES = 10_000
_LockKey = Tuple[str, str]  # (normalized email, client ip)
_admin_failed_logins: Dict[_LockKey, List[float]] = {}
_admin_locked_until: Dict[_LockKey, float] = {}
# Audit-log cap: [when the last admin_login_failed row was written, failures since then that were not written], per key.
# One row per (email, IP) per lockout window, so attack traffic on one pair cannot flood admin_action_logs.
_admin_logged: Dict[_LockKey, List[float]] = {}
_admin_lockout_lock = threading.Lock()


_IPV4_MAPPED_NET = ipaddress.ip_network("::ffff:0:0/96")


def _unmap_ip(ip):
    """IPv4-mapped IPv6 (::ffff:a.b.c.d) -> the IPv4 address; anything else unchanged."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _parse_ip(value: Optional[str]):
    """
    Parse one address as found in X-Forwarded-For / request.client.host; None if unusable.

    Accepts surrounding whitespace/quotes, "1.2.3.4", "1.2.3.4:5678", "2001:db8::1",
    "[2001:db8::1]" and "[2001:db8::1]:443"; IPv4-mapped IPv6 is normalised to IPv4.
    """
    if not isinstance(value, str):
        return None
    s = value.strip().strip('"').strip()
    if not s or len(s) > 100:
        return None
    if s.startswith("["):
        end = s.find("]")
        if end == -1:
            return None
        host, rest = s[1:end], s[end + 1:]
        if rest and not (rest.startswith(":") and rest[1:].isdigit()):
            return None
    elif s.count(":") == 1:
        # IPv4 with a port (a bare IPv6 address always has 2+ colons)
        host, port = s.split(":")
        if not port.isdigit():
            return None
    else:
        host = s
    try:
        return _unmap_ip(ipaddress.ip_address(host))
    except ValueError:
        return None


def _parse_trusted_network(entry: str):
    """One TRUSTED_PROXY_IPS entry (IP or CIDR) as a network; IPv4-mapped ranges become IPv4."""
    net = ipaddress.ip_network(entry.strip(), strict=False)
    if (
        isinstance(net, ipaddress.IPv6Network)
        and net.prefixlen >= 96
        and net.network_address in _IPV4_MAPPED_NET
    ):
        net = ipaddress.ip_network(f"{net.network_address.ipv4_mapped}/{net.prefixlen - 96}", strict=False)
    return net


def _trusted_proxy_networks():
    networks = []
    for entry in settings.TRUSTED_PROXY_IPS:
        try:
            networks.append(_parse_trusted_network(entry))
        except ValueError:
            pass  # ignore malformed entries
    return networks


def _is_trusted_proxy(ip, networks) -> bool:
    return ip is not None and any(ip.version == net.version and ip in net for net in networks)


def client_ip_from_request(request: Optional[Request]) -> str:
    """
    Client IP for rate limiting / lockout (see TRUSTED_PROXY_IPS / TRUST_FORWARDED_FOR in config.py).

    - Default: the TCP peer; X-Forwarded-For is ignored (it is client-controlled).
    - TRUST_FORWARDED_FOR=true: the RIGHT-most X-Forwarded-For entry, i.e. the address
      appended by the immediate proxy (e.g. Render); the entries left of it are
      client-controlled. Falls back to the peer when that entry is unparseable.
    - Peer in TRUSTED_PROXY_IPS: X-Forwarded-For walked right-to-left, skipping trusted
      proxies; the first untrusted hop is the client.
    Addresses are normalised (IPv4-mapped IPv6 -> IPv4, ports stripped).
    """
    if request is None:
        return "unknown"
    raw_peer = request.client.host if request.client else None
    peer_ip = _parse_ip(raw_peer)
    peer = str(peer_ip) if peer_ip is not None else (raw_peer or "unknown")
    forwarded = ",".join(request.headers.getlist("x-forwarded-for")) if hasattr(request.headers, "getlist") \
        else (request.headers.get("x-forwarded-for") or "")
    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    if hops:
        if settings.TRUST_FORWARDED_FOR:
            last = _parse_ip(hops[-1])
            if last is not None:
                return str(last)
        else:
            networks = _trusted_proxy_networks()
            if networks and _is_trusted_proxy(peer_ip, networks):
                for hop in reversed(hops):
                    ip = _parse_ip(hop)
                    if ip is None:
                        return peer  # garbage in the chain: don't trust anything left of it
                    if not _is_trusted_proxy(ip, networks):
                        return str(ip)
                # every hop is a trusted proxy: the left-most one is the origin
                return str(_parse_ip(hops[0]))
    return peer


def _admin_lock_key(email: Optional[str], request: Optional[Request]) -> _LockKey:
    return ((email or "").strip().lower(), client_ip_from_request(request))


def _admin_purge_locked(now: float) -> None:
    """Drop expired entries and enforce the size cap. Caller holds _admin_lockout_lock."""
    for key in [k for k, until in _admin_locked_until.items() if until <= now]:
        del _admin_locked_until[key]
    for key in [k for k, ts in _admin_failed_logins.items() if not ts or now - ts[-1] >= ADMIN_LOCKOUT_SECONDS]:
        del _admin_failed_logins[key]
    # (An entry still holding failures that no row has reported yet stays until the next write reports them.)
    for key in [k for k, (at, n) in _admin_logged.items() if n == 0 and now - at >= ADMIN_LOCKOUT_SECONDS]:
        del _admin_logged[key]
    # Still too big: evict the oldest (dicts keep insertion order; refreshed keys move last).
    for mapping in (_admin_failed_logins, _admin_locked_until, _admin_logged):
        overflow = len(mapping) - ADMIN_LOCKOUT_MAX_ENTRIES
        if overflow > 0:
            for key in list(mapping)[:overflow]:
                del mapping[key]


def _admin_is_locked(key: _LockKey) -> bool:
    now = time.monotonic()
    with _admin_lockout_lock:
        until = _admin_locked_until.get(key)
        if until is None:
            return False
        if until > now:
            return True
        _admin_locked_until.pop(key, None)
        return False


class _Failure(NamedTuple):
    locked_now: bool   # this failure starts the lockout
    log_row: bool      # write an admin_login_failed row (the first failure of this pair in the window)
    carried: int       # earlier failures of this pair that no row reported: they go in the failed row's details
    lock_unlogged: int  # the same for the lockout row's details (exact: counted once, then reset)


def _admin_record_failure(key: _LockKey) -> _Failure:
    """Count a failed sign-in. The lockout still starts at the ADMIN_MAX_FAILED_LOGINS-th; only the first failure of a
    (email, IP) pair per lockout window is written to the audit log. The others are counted in _admin_logged[key][1]
    and reported by the next row written for the pair (the next window's failed row, the lockout row or a good
    sign-in's row), then reset, so none is lost or counted twice."""
    started = False
    carried = lock_unlogged = 0
    now = time.monotonic()
    with _admin_lockout_lock:
        attempts = [t for t in _admin_failed_logins.pop(key, []) if now - t < ADMIN_LOCKOUT_SECONDS]
        attempts.append(now)
        logged = _admin_logged.get(key)
        if logged is None or now - logged[0] >= ADMIN_LOCKOUT_SECONDS:
            carried = int(logged[1]) if logged else 0
            _admin_logged.pop(key, None)
            logged = _admin_logged[key] = [now, 0]
            log_row = True
        else:
            logged[1] += 1
            log_row = False
        if len(attempts) >= ADMIN_MAX_FAILED_LOGINS:
            _admin_locked_until.pop(key, None)
            _admin_locked_until[key] = now + ADMIN_LOCKOUT_SECONDS
            started = True
            lock_unlogged, logged[1] = int(logged[1]), 0  # the lockout row reports them
        else:
            _admin_failed_logins[key] = attempts  # re-inserted -> newest
        if (
            len(_admin_failed_logins) > ADMIN_LOCKOUT_MAX_ENTRIES
            or len(_admin_locked_until) > ADMIN_LOCKOUT_MAX_ENTRIES
            or len(_admin_logged) > ADMIN_LOCKOUT_MAX_ENTRIES
            or len(_admin_failed_logins) % 256 == 0
        ):
            _admin_purge_locked(now)
    return _Failure(started, log_row, carried, lock_unlogged)


def _admin_clear_failures(key: _LockKey) -> int:
    """Forget the pair's failures (a good sign-in, an unlock); returns the failures no row had reported yet."""
    with _admin_lockout_lock:
        _admin_failed_logins.pop(key, None)
        _admin_locked_until.pop(key, None)
        logged = _admin_logged.pop(key, None)
        return int(logged[1]) if logged else 0


# ==================== ADMIN AUTHENTICATION ====================

@router.post("/login", response_model=AdminToken)
async def admin_login(credentials: AdminLogin, request: Request):
    """Admin login (locked for 15 minutes after 5 failed attempts per email + client IP)"""
    lock_key = _admin_lock_key(credentials.email, request)

    if _admin_is_locked(lock_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again in 15 minutes."
        )

    admin = await _find_admin_by_email(lock_key[0])

    if (
        not admin
        or not admin.get("password")
        or not await run_in_threadpool(verify_password, credentials.password, admin["password"])
    ):
        failure = _admin_record_failure(lock_key)
        who = admin["_id"] if admin else None
        if failure.log_row:
            earlier = f" ({failure.carried} earlier not logged one by one)" if failure.carried else ""
            await log_admin_action(who, lock_key[0], "admin_login_failed",
                                   details=("wrong password" if admin else "unknown address") + earlier)
        if failure.locked_now:
            more = f" ({failure.lock_unlogged} more not logged one by one)" if failure.lock_unlogged else ""
            await log_admin_action(who, lock_key[0], "admin_locked_out",
                                   details=f"{ADMIN_MAX_FAILED_LOGINS} failed sign-ins{more}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password"
        )

    unlogged = _admin_clear_failures(lock_key)

    login_time = datetime.now(UTC)
    await admins_db.set_last_login(admin["_id"], login_time)
    await log_admin_action(admin["_id"], lock_key[0], "admin_login",
                           details=f"{unlogged} failed sign-ins before this one not logged one by one" if unlogged else None)

    access_token = create_admin_access_token(
        data=admin_token_claims(admin),
        expires_delta=ADMIN_TOKEN_TTL
    )

    return AdminToken(
        access_token=access_token,
        token_type="bearer",
        admin=AdminResponse(
            id=admin["_id"],
            name=admin["name"],
            email=admin["email"],
            role=AdminRole(admin["role"]),
            created_at=admin["created_at"],
            last_login=login_time
        )
    )


@router.get("/me", response_model=AdminResponse)
async def get_current_admin_info(current_admin: dict = Depends(get_current_admin)):
    """Get current admin info"""
    return AdminResponse(
        id=current_admin["_id"],
        name=current_admin["name"],
        email=current_admin["email"],
        role=AdminRole(current_admin["role"]),
        created_at=current_admin["created_at"],
        last_login=current_admin.get("last_login")
    )


class AdminForgotRequest(BaseModel):
    email: str


class AdminForgotReset(BaseModel):
    email: str
    code: str
    new_password: str
    confirm_password: str


ADMIN_FORGOT_GENERIC = {"message": "If that email belongs to an admin, a code is on its way."}


@router.post("/forgot-password/request")
async def admin_forgot_password_request(body: AdminForgotRequest, background_tasks: BackgroundTasks):
    """Public. E-mail an admin a reset code. Always the same 200 answer, so it never tells whether the address is an
    admin; limits (1 a minute, 5 an hour per address) and a lock after wrong codes just mean no code is sent."""
    email = body.email.strip().lower()
    admin = await _find_admin_by_email(email)
    if not admin:
        admin_reset.use_up_request_budget(email)
        return ADMIN_FORGOT_GENERIC
    await admin_reset.issue_admin_reset_code(admin, background_tasks)
    return ADMIN_FORGOT_GENERIC


@router.post("/forgot-password/reset")
async def admin_forgot_password_reset(body: AdminForgotReset, request: Request):
    """Public. Set a new password with the e-mailed code. The password rules are checked first and do not use up the
    code; every failure of the code itself is the same 400. A reset signs the admin out everywhere."""
    if len(body.new_password) < 8:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="New password must be at least 8 characters")
    if body.new_password != body.confirm_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New passwords do not match")

    admin = await admin_reset.reset_admin_password(body.email, body.code, body.new_password)
    if not admin:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The code is wrong or has expired.")
    # The usual reason to reset is several failed sign-ins: lift the requester's own lockout so the new password works.
    # The failures no row has reported yet go into this one, so none is lost.
    unlogged = _admin_clear_failures(_admin_lock_key(admin["email"], request))
    earlier = f"; {unlogged} failed sign-ins before this not logged one by one" if unlogged else ""
    await log_admin_action(admin_id=admin["_id"], admin_email=admin["email"], action="admin_password_reset",
                           details="via emailed code" + earlier)
    return {"message": "Password changed. Sign in with your new password."}


@router.put("/change-password")
async def admin_change_password(
    password_data: AdminPasswordChange,
    current_admin: dict = Depends(get_current_admin)
):
    """Change admin password"""
    if not await run_in_threadpool(verify_password, password_data.current_password, current_admin["password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect"
        )

    if len(password_data.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 8 characters"
        )

    if password_data.new_password != password_data.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New passwords do not match"
        )

    hashed_password = await run_in_threadpool(get_password_hash, password_data.new_password)
    # Bumping password_version revokes every token issued before the change (tokens
    # carry it as "pwv"; get_current_admin rejects mismatches).
    updated_admin = await admins_db.change_password(current_admin["_id"], hashed_password)
    if not updated_admin:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin not found")

    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="changed_password"
    )

    # Fresh token for the session that made the change (all older tokens are now invalid).
    access_token = create_admin_access_token(
        data=admin_token_claims(updated_admin),
        expires_delta=ADMIN_TOKEN_TTL,
    )
    return {
        "message": "Password changed successfully",
        "access_token": access_token,
        "token_type": "bearer",
    }


@router.put("/me", response_model=AdminResponse)
async def update_admin_profile(
    update_data: AdminUpdate,
    current_admin: dict = Depends(get_current_admin)
):
    """Update current admin profile"""
    update_fields = {}

    if update_data.name and update_data.name != current_admin["name"]:
        update_fields["name"] = update_data.name

    new_email = (update_data.email or "").strip().lower()
    if new_email and new_email != (current_admin.get("email") or "").strip().lower():
        # Same normalisation + case-insensitive duplicate check as create-admin.
        existing = await _find_admin_by_email(new_email)
        if existing and existing["_id"] != current_admin["_id"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already in use"
            )
        update_fields["email"] = new_email

    if not update_fields:
        return AdminResponse(
            id=current_admin["_id"],
            name=current_admin["name"],
            email=current_admin["email"],
            role=AdminRole(current_admin["role"]),
            created_at=current_admin["created_at"],
            last_login=current_admin.get("last_login")
        )

    # Changing the sign-in e-mail revokes every existing token of this admin
    # (including the current session: the admin signs in again with the new e-mail).
    await admins_db.update_profile(current_admin["_id"], update_fields, bump_version="email" in update_fields)

    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="updated_profile",
        details=f"Updated profile fields: {', '.join(update_fields.keys())}"
    )

    updated_admin = await admins_db.get_admin_by_id(current_admin["_id"])

    return AdminResponse(
        id=updated_admin["_id"],
        name=updated_admin["name"],
        email=updated_admin["email"],
        role=AdminRole(updated_admin["role"]),
        created_at=updated_admin["created_at"],
        last_login=updated_admin.get("last_login")
    )


# ==================== ADMIN MANAGEMENT (Super Admin Only) ====================

@router.post("/admins", response_model=AdminResponse)
async def create_admin(
    admin_data: AdminCreate,
    current_admin: dict = Depends(require_super_admin)
):
    """Create new admin (super admin only)"""
    new_email = admin_data.email.strip().lower()
    if await _find_admin_by_email(new_email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )

    admin_id = str(uuid.uuid4())
    new_admin = {
        "_id": admin_id,
        "name": admin_data.name,
        "email": new_email,
        "password": await run_in_threadpool(get_password_hash, admin_data.password),
        "role": admin_data.role.value,
        # Random starting version: stale tokens of a deleted admin with the same e-mail
        # (pwv 0 / missing) can never match (tokens are also bound to the _id via "aid").
        "password_version": initial_admin_password_version(),
        "created_at": datetime.now(UTC),
        "last_login": None
    }

    try:
        await admins_db.insert_admin(new_admin)
    except IntegrityError:
        # Unique lower(email): a concurrent request created the same admin first.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="created_admin",
        details=f"Created admin: {admin_data.email} with role {admin_data.role.value}"
    )

    return AdminResponse(
        id=admin_id,
        name=new_admin["name"],
        email=new_admin["email"],
        role=AdminRole(new_admin["role"]),
        created_at=new_admin["created_at"],
        last_login=None
    )


@router.get("/admins", response_model=List[AdminResponse])
async def get_all_admins(current_admin: dict = Depends(require_super_admin)):
    """Get all admins (super admin only)"""
    admins = await admins_db.list_admins()

    return [
        AdminResponse(
            id=admin["_id"],
            name=admin["name"],
            email=admin["email"],
            role=AdminRole(admin["role"]),
            created_at=admin["created_at"],
            last_login=admin.get("last_login")
        )
        for admin in admins
    ]


@router.post("/admins/{admin_id}/reset-code")
async def send_admin_reset_code(
    background_tasks: BackgroundTasks,
    admin_id: str = Path(...),
    current_admin: dict = Depends(require_super_admin)
):
    """E-mail another admin a reset code (super admin only); the sender never sees the code."""
    if admin_id == current_admin["_id"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={
            "code": "own_account", "message": "Change your own password in Settings."})
    target = await admins_db.get_admin_by_id(admin_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin not found")

    result = await admin_reset.issue_admin_reset_code(target, background_tasks)
    if not result.sent:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "reset_code_not_sent", "reason": result.reason, "message": admin_reset.NOT_SENT[result.reason],
            "retry_at": result.retry_at.isoformat() if result.retry_at else None})
    await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                           action="admin_reset_code_sent", details=target["email"])
    return {"sent": True}


LAST_SUPER_ADMIN = {"code": "last_super_admin", "message": "There must be at least one super admin."}


@router.put("/admins/{admin_id}/role", response_model=AdminResponse)
async def set_admin_role(
    admin_id: str = Path(...),
    body: AdminRoleChange = ...,
    current_admin: dict = Depends(require_super_admin)
):
    """Change another admin's role (super admin only); there is always at least one super admin."""
    if admin_id == current_admin["_id"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={
            "code": "own_role", "message": "You can't change your own role."})
    target = await admins_db.get_admin_by_id(admin_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin not found")

    outcome, old_role = await admins_db.set_role(admin_id, body.role.value)
    if outcome == "missing":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin not found")
    if outcome == "last_super":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=LAST_SUPER_ADMIN)
    if outcome == "changed":
        await log_admin_action(admin_id=current_admin["_id"], admin_email=current_admin["email"],
                               action="admin_role_changed",
                               details=f"{target['email']}: {old_role} -> {body.role.value}")

    updated = await admins_db.get_admin_by_id(admin_id) or target
    return AdminResponse(id=updated["_id"], name=updated["name"], email=updated["email"],
                         role=AdminRole(updated["role"]), created_at=updated["created_at"],
                         last_login=updated.get("last_login"))


@router.delete("/admins/{admin_id}")
async def delete_admin(
    admin_id: str = Path(...),
    current_admin: dict = Depends(require_super_admin)
):
    """Delete admin (super admin only)"""
    if admin_id == current_admin["_id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete yourself"
        )

    admin_to_delete = await admins_db.get_admin_by_id(admin_id)
    if not admin_to_delete:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found"
        )

    outcome = await admins_db.delete_admin(admin_id)
    if outcome == "last_super":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=LAST_SUPER_ADMIN)
    if outcome == "missing":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin not found"
        )

    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="deleted_admin",
        details=f"Deleted admin: {admin_to_delete['email']}"
    )

    return {"message": "Admin deleted successfully"}


# ==================== USER MANAGEMENT ====================

def users_filters(
    search: Optional[str] = Query(None),
    subscription_type: Optional[SubscriptionType] = Query(None),
    status_filter: Optional[Literal["active", "suspended"]] = Query(None, alias="status"),
    tag: Optional[str] = Query(None),
    group: Optional[str] = Query(None),
) -> Dict[str, Optional[str]]:
    """The filters of the users list, as a dependency: the list, the matching-people count and the CSV download all
    read them through this one, so a new filter is added once. `group` is a saved group's id: each route turns it into
    conditions with saved_groups_service.filter_conditions (404 group_not_found when it is gone)."""
    return {"search": search, "subscription_type": subscription_type.value if subscription_type else None,
            "status": status_filter, "tag": tag, "group": group}


@router.get("/users", response_model=List[UserListResponse])
async def get_all_users(
    current_admin: dict = Depends(require_moderator_or_above),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    sort: Literal["newest", "oldest", "last_active", "ai_cost"] = Query("newest"),
    f: Dict[str, Optional[str]] = Depends(users_filters),
):
    """Get all users with pagination, filters and a sort. The counts, last activity, devices and AI cost come with the
    rows (one query), whatever the page size."""
    # The plan filter, like the badge, is about the plan a user has now (an expired Plus is Free).
    now = datetime.now(UTC)
    _, extra = await saved_groups_service.filter_conditions(f["group"], now)
    users = await users_db.admin_list(f["search"], f["subscription_type"], skip, limit, now,
                                      sort, f["status"], exact_email=current_admin.get("role") not in ("admin", "super_admin"),
                                      tag=f["tag"], extra=extra)
    tags_by_user = await tags_db.tags_for_users([u["_id"] for u in users])  # one query for the page

    user_list = []
    for user in users:
        user_list.append(UserListResponse(
            id=user["_id"],
            name=user["name"],
            email=email_for(current_admin.get("role"), user["email"]),
            subscription_type=SubscriptionType(user.get("subscription_type", "free")),
            effective_plan=SubscriptionType(effective_plan(user, now)),
            subscription_expires_at=user.get("subscription_expires_at"),
            default_currency=user.get("default_currency", "usd"),
            language=user.get("language", "en"),
            created_at=user["created_at"],
            total_transactions=user["total_transactions"],
            total_goals=user["total_goals"],
            last_active=user["last_active"],
            device_count=user["device_count"],
            ai_cost_month=round(float(user["ai_cost_month"] or 0), 4),
            suspended=is_suspended(user),
            tags=tags_by_user.get(user["_id"], [])
        ))

    return user_list


@router.get("/users/{user_id}", response_model=UserDetailResponse)
async def get_user_detail(
    user_id: str = Path(...),
    current_admin: dict = Depends(require_moderator_or_above)
):
    """Get detailed user information"""
    user = await users_db.get_user(user_id)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    return await build_user_detail(user, role=current_admin.get("role"))


async def build_user_detail(user: dict, *, role: str) -> UserDetailResponse:
    """The detail view of a person (also what the admin actions on a person answer with); the e-mail is shown as
    `role` may see it."""
    user_id = user["_id"]
    # Book counts are the person's personal book (a None id would count every book); chat sessions are the person's.
    book_id = await books_db.personal_book_id(user_id)
    transaction_count = await transactions_db.count_transactions(book_id) if book_id else 0
    goals_count = await goals_db.count_goals(book_id) if book_id else 0
    budgets_count = await budgets_db.count_budgets(book_id) if book_id else 0
    chat_sessions_count = await chat_db.count_sessions(user_id)
    devices = await devices_db.list_for(user_id)

    last_tx_at = await transactions_db.latest_created_at(book_id) if book_id else None
    last_transaction = {"created_at": last_tx_at} if last_tx_at else None
    last_chat_at = await chat_db.latest_activity(user_id)
    last_chat = {"updated_at": last_chat_at} if last_chat_at else None

    last_active = None
    if last_transaction and last_chat:
        last_active = max(
            last_transaction.get("created_at"),
            last_chat.get("updated_at")
        )
    elif last_transaction:
        last_active = last_transaction.get("created_at")
    elif last_chat:
        last_active = last_chat.get("updated_at")

    return UserDetailResponse(
        id=user["_id"],
        name=user["name"],
        email=email_for(role, user["email"]),
        subscription_type=SubscriptionType(user.get("subscription_type", "free")),
        effective_plan=SubscriptionType(effective_plan(user)),
        subscription_expires_at=user.get("subscription_expires_at"),
        trial_ends_at=user.get("trial_ends_at") if is_trial(user) else None,
        default_currency=user.get("default_currency", "usd"),
        language=user.get("language", "en"),
        created_at=user["created_at"],
        total_transactions=transaction_count,
        total_goals=goals_count,
        total_budgets=budgets_count,
        total_chat_sessions=chat_sessions_count,
        last_active=last_active,
        device_count=len(devices),
        devices=devices,
        suspension=await _suspension_info(user),
        sign_in=await _sign_in_info(user),
        fix=await _fix_info(user_id, book_id),
        tags=(await tags_db.tags_for_users([user_id])).get(user_id, []),
        family=await _family_ref(user_id)
    )


async def _family_ref(user_id: str) -> Optional[FamilyRef]:
    """The person's active family with its member and placeholder counts, or None (in no family)."""
    me = await families_db.active_membership(user_id)
    if me is None:
        return None
    family = await families_db.get_family(me["family_id"])
    if family is None:
        return None
    return FamilyRef(id=family["id"], name=family["name"], role=me["role"] or "member",
                     members=await families_db.count_active(family["id"], "account"),
                     placeholders=await families_db.count_active(family["id"], "placeholder"))


REGENERATE_EVERY = timedelta(hours=24)  # one "write this week's insight again" per person per day


async def _fix_info(user_id: str, book_id: Optional[str]) -> FixInfo:
    """The "Fix it" card: the oldest pending report, the latest real weekly insight, and when the next rewrite is allowed."""
    pending = await custom_insights_service.person_pending(user_id)
    latest = await insights_db.latest(book_id, "weekly", real_only=True) if book_id else None
    last = await admins_db.last_action_at("user_insight_regenerated", user_id)
    after = ensure_utc_datetime(last) + REGENERATE_EVERY if last else None
    if after is not None and after <= datetime.now(UTC):
        after = None
    return FixInfo(stuck_report_since=pending[0]["created_at"] if pending else None,
                   weekly_insight_at=latest["generated_at"] if latest else None, insight_regenerate_after=after)


async def _sign_in_info(user: dict) -> SignInInfo:
    """The sign-in card: verification, the last app sign-in, and the reset-code lockout while it is running."""
    reset = await auth_codes_db.get_reset("user", user["_id"])
    locked_until = ensure_utc_datetime(reset.get("locked_until")) if reset and reset.get("locked_until") else None
    if locked_until is not None and locked_until <= datetime.now(UTC):
        locked_until = None
    return SignInInfo(is_verified=bool(user.get("is_verified", False)), verified_at=user.get("verified_at"),
                      last_sign_in_at=user.get("last_sign_in_at"), reset_locked_until=locked_until)


async def _suspension_info(user: dict) -> Optional[SuspensionInfo]:
    if not is_suspended(user):
        return None
    by = await admins_db.get_admin_by_id(user["suspended_by"]) if user.get("suspended_by") else None
    return SuspensionInfo(at=user["suspended_at"], reason=user.get("suspended_reason"),
                          by_email=by["email"] if by else None)


async def push_plan_refresh(user_id: str, plan: str) -> int:
    """Send the silent "subscription_updated" message to every signed-in device so the app refreshes at once. Returns
    the number of devices reached. Never raises: the plan is already saved, a device read or clean-up that fails must
    not fail the caller or skip its audit log. The blocking firebase call runs in a threadpool."""
    sent = 0
    try:
        tokens = await devices_db.active_tokens(user_id, datetime.now(UTC))
        if tokens:
            result = await run_in_threadpool(
                send_push,
                tokens,
                None,
                None,
                {
                    "type": "subscription_updated",
                    "subscription_type": plan,
                },
            )
            sent = result.get("success", 0)
            await devices_db.delete_tokens(result.get("unregistered") or [])
            if sent > 0:
                print(f"✅ Subscription refresh FCM sent to user {user_id}")
            else:
                print(f"⚠️  Could not send FCM refresh to user {user_id} (tokens may be stale)")
    except Exception as e:
        logger.warning(f"Could not send subscription refresh push to user {user_id}: {e}")
    return sent


async def apply_plan(admin: dict, user: dict, plan: str, expires_at: Optional[datetime],
                     amount_received_mmk: Optional[int] = None, upgrade_request_id: Optional[str] = None,
                     guard: Optional[Callable[[dict], None]] = None, months: Optional[int] = None,
                     log_note: Optional[str] = None) -> dict:
    """Set the user's plan and end date, record the payment it brings in, close the upgrade requests it answers, tell
    the user and refresh their devices, and log it. Shared by the plan editor and the one-click grant of an upgrade
    request (which passes `upgrade_request_id`: the new plan period links to it). The result has "fcm_refresh_sent" and
    "payment" (the inserted row, or None when nothing is recorded). `months` (Renew as before): the payment records
    exactly that many months (money_pricing.quote_payment); `log_note` is added to the log details ("; <note>").

    The plan is a new plan period (sql.plan_periods.change_plan): the current one is closed, a running trial included,
    so a plan an admin sets is never shown or treated as a trial. Free ignores any end date; Plus or Pro with an end
    date that is not in the future is refused (400) before anything changes."""
    user_id = user["_id"]
    # Always store timezone-aware UTC.
    expires_at = None if plan == "free" else _to_aware_utc(expires_at)
    now = datetime.now(UTC)
    if expires_at is not None and expires_at <= now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The end date must be in the future")
    new_plan = effective_plan({"subscription_type": plan,
                               "subscription_expires_at": expires_at})
    # The plan change and its payment are one unit. The user's row is locked and read again inside it, so two saves at
    # once see each other's result and the time added is counted once.
    payment = None
    try:
        async with transaction():
            await users_db.lock_user(user_id)
            before = await users_db.get_user(user_id)
            if before is None:
                # Deleted, or held by an admin's delete (account_hold), since the caller read them: never write a
                # plan or a payment for an account that is gone or held.
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
            if guard is not None:
                guard(before)  # may raise (an HTTPException): the person's plan as it is under the lock, nothing changed
            # A pending upgrade request for this plan (or a lower one) is answered by this change. That includes a
            # renewal request (the plan the user already has): setting that plan with a new end date answers it.
            # Re-saving the plan and end date the user already had changes nothing for them, so it writes nothing and
            # answers nothing.
            unchanged = (effective_plan(before) == new_plan and not is_trial(before)
                         and _to_aware_utc(before.get("subscription_expires_at")) == expires_at)
            if not unchanged:
                quote = quote_payment(before, plan, expires_at, amount_received_mmk, now, await money_db.load_prices(),
                                      months=months)
                if quote.records:
                    payment = await money_db.insert_payment({
                        "user_id": user_id, "user_email": before["email"], "plan": plan, "months": quote.months,
                        "amount_mmk": quote.amount_mmk, "source": quote.source, "list_price_mmk": quote.list_price_mmk,
                        "paid_at": now, "admin_id": admin["_id"]})
                await periods_db.change_plan(
                    user_id, plan, expires_at, now, admin["_id"], source="request" if upgrade_request_id else "admin",
                    upgrade_request_id=upgrade_request_id, payment_id=payment["id"] if payment else None)
    except IntegrityError:
        # Kept as a safety net: a person deleted while the admin was saving is answered 404 above (the re-read under
        # the lock finds no row); should an insert still break its foreign key to users, the whole change, payment
        # included, was rolled back. (The user row lock rules out two writers opening a period at once.)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This person's plan was changed at the same moment. Reload and try again.")

    # One conditional UPDATE (the plan test is in its WHERE), so a request that changed to a higher plan between a
    # read and the write could not be closed by mistake.
    covered = [plan for plan, rank in PLAN_RANK.items() if rank <= PLAN_RANK[new_plan]]
    closed = None
    if not unchanged:
        closed = await upgrade_requests_db.mark_user_done_if_covered(
            user_id, covered, admin["_id"], datetime.now(UTC))
    if closed:
        await log_admin_action(
            admin_id=admin["_id"],
            admin_email=admin["email"],
            action="upgrade_request_done",
            target_user_id=user_id,
            target_user_email=user["email"],
            details=f"Upgrade request for {closed['plan']}: done (plan set to {plan})",
        )

    # Tell the user (stored notification + push) that Plus / Pro is now theirs, whether or not they had asked for it.
    # Nothing for Free, or for a plan whose end date has already passed (it is not active), or when the admin saved
    # the plan the user already had with the same end date (nothing changed for them). Never fails this call.
    if new_plan != "free" and not unchanged:
        await notify_plan_activated(user, new_plan, expires_at)

    # Send a silent FCM data-only message to every signed-in device so the app refreshes instantly.
    # Blocking firebase call runs in a threadpool so the event loop isn't blocked.
    # The plan is already saved: a device read or clean-up that fails must not fail this call or skip the audit log.
    fcm_sent = await push_plan_refresh(user_id, plan) > 0  # at least one device got it
    # ────────────────────────────────────────────────────────────────────────────

    await log_admin_action(
        admin_id=admin["_id"],
        admin_email=admin["email"],
        action="updated_user_subscription",
        target_user_id=user_id,
        target_user_email=user["email"],
        details=f"Updated subscription to {plan}{_payment_suffix(payment)}{f'; {log_note}' if log_note else ''}"
    )

    return {"fcm_refresh_sent": fcm_sent, "payment": payment}


def _payment_suffix(payment: Optional[dict]) -> str:
    """The note on the plan-change log line: " (3 months, 45,000 Ks, list price)", with "typed", or "free" for a typed 0."""
    if payment is None:
        return ""
    months = payment["months"]
    how = "list price" if payment["source"] == "list_price" else ("free" if payment["amount_mmk"] == 0 else "typed")
    return f" ({months} month{'' if months == 1 else 's'}, {payment['amount_mmk']:,} Ks, {how})"


def payment_summary(payment: Optional[dict]) -> Optional[dict]:
    """What the admin panel is told about the payment a plan change recorded."""
    if payment is None:
        return None
    return {"months": payment["months"], "amount_mmk": payment["amount_mmk"], "source": payment["source"]}


@router.put("/users/{user_id}/subscription")
async def update_user_subscription(
    user_id: str = Path(...),
    subscription_data: UpdateUserSubscriptionRequest = ...,
    current_admin: dict = Depends(require_admin_or_super)
):
    """Update user subscription and instantly notify their device to refresh"""
    user = await users_db.get_user(user_id)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    result = await apply_plan(current_admin, user, subscription_data.subscription_type.value,
                              subscription_data.subscription_expires_at, subscription_data.amount_received_mmk)
    return {
        "message": "User subscription updated successfully",
        "fcm_refresh_sent": result["fcm_refresh_sent"],
        "payment": payment_summary(result["payment"]),
    }


@router.get("/users/{user_id}/usage")
async def get_user_usage(
    user_id: str = Path(...),
    current_admin: dict = Depends(require_moderator_or_above)
):
    """This period's AI usage per feature for one user, plus this month's AI spend and the hidden cost cap.

    Costs are for admins only; users never see them. Spend is measured from the later of the month start and the
    user's last usage reset, the same window the cost cap uses.
    """
    user = await users_db.get_user(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    now = datetime.now(UTC)
    plan = effective_plan(user, now)
    limits = store.limits(plan)
    tz = user_zone(user)  # the counters' weeks and months are the user's own
    counts = await plans_db.read_counters(user_id, {p: periods.period_start(p, now, tz) for p in PERIODS})

    features = {}
    for feature in FEATURES:
        limit = limits[feature]
        if limit.mode == "counted":
            features[feature] = {"mode": "counted", "used": counts.get((feature, limit.period), 0),
                                 "limit": limit.quota, "period": limit.period}
        else:
            features[feature] = {"mode": limit.mode, "used": None, "limit": None, "period": None}

    return {
        "plan": plan,
        "features": features,
        "month_spend_usd": round(await quota.month_spend(user, now), 6),
        "cost_cap_usd": store.cost_cap(plan),
        "cost_cap_reached": await quota.over_cost_cap(user, now),
    }


@router.get("/users/{user_id}/plan-history")
async def get_user_plan_history(
    user_id: str = Path(...),
    current_admin: dict = Depends(require_moderator_or_above)
):
    """Every plan period of one person, newest first, with who granted and who ended each (null name and e-mail when
    that admin has since been deleted)."""
    user = await users_db.get_user(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    def iso(value):
        return value.isoformat() if value else None

    def admin_ref(row, key):
        admin_id = row[key]
        if admin_id is None:
            return None
        return {"id": admin_id, "name": row[f"{key}_name"], "email": row[f"{key}_email"]}

    return {"items": [{
        "id": p["id"],
        "plan": p["plan"],
        "source": p["source"],
        "starts_at": iso(p["starts_at"]),
        "ends_at": iso(p["ends_at"]),
        "ended_at": iso(p["ended_at"]),
        "end_reason": p["end_reason"],
        "current": p["ended_at"] is None,
        "granted_by": admin_ref(p, "granted_by"),
        "ended_by": admin_ref(p, "ended_by"),
        "upgrade_request_id": p["upgrade_request_id"],
        "payment_id": p["payment_id"],
    } for p in await periods_db.history(user_id)]}


@router.post("/users/{user_id}/reset-usage")
async def reset_user_usage(
    user_id: str = Path(...),
    current_admin: dict = Depends(require_admin_or_super)
):
    """Give the user a fresh allowance: clears this week's and month's counts and restarts the cost-cap window.

    ai_usage rows are kept (cost reports depend on them).
    """
    user = await users_db.get_user(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    await quota.reset_usage(user_id, current_admin["_id"], tz=user_zone(user))

    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="reset_user_usage",
        target_user_id=user_id,
        target_user_email=user["email"],
        details="Reset AI usage: cleared this week's and month's counts and restarted the cost-cap window"
    )

    return {"message": "User usage reset successfully"}


DELETE_REASON_MAX = 200  # users.deleted_reason (ck_users_deleted_reason_len)


class DeleteUserBody(BaseModel):
    """The optional body of an admin's delete: why (kept with the hold, shown in Recently deleted). Trimmed; blank is
    no reason; over DELETE_REASON_MAX characters is 422."""
    model_config = ConfigDict(extra="forbid")
    reason: Optional[str] = None

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: Optional[str]) -> Optional[str]:
        v = v.strip() if v is not None else None
        if v and len(v) > DELETE_REASON_MAX:
            raise ValueError(f"A reason is at most {DELETE_REASON_MAX} characters")
        return v or None


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str = Path(...),
    body: Optional[DeleteUserBody] = Body(None),
    current_admin: dict = Depends(require_super_admin)
):
    """Delete a person (super admin only): the account is held for account_hold.HOLD_DAYS (hidden everywhere, every
    session ended, devices forgotten, nothing else touched), then removed for good. Restore or remove it now from
    Recently deleted (deleted_users_routes). The reason goes in the JSON body, never the URL."""
    user = await users_db.get_user(user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    reason = body.reason if body is not None else None
    removal = await account_hold.hold_account(current_admin, user_id, reason)

    details = f"Hidden for {account_hold.HOLD_DAYS} days; removed for good on {account_hold.yangon_day(removal)} (Yangon)"
    if reason:
        details += f"; reason: {reason}"
    await log_admin_action(
        admin_id=current_admin["_id"],
        admin_email=current_admin["email"],
        action="user_held",  # not "deleted_user": older rows with that name were permanent deletes
        target_user_id=user_id,
        target_user_email=user["email"],
        details=details,
    )
    return {"deleted": True, "removed_on": removal.isoformat()}


# ==================== STATISTICS ====================

@router.get("/stats/users", response_model=UserStatsResponse)
async def get_user_stats(current_admin: dict = Depends(require_moderator_or_above)):
    """Get user statistics"""
    total_users = await users_db.count_users()
    # An expired Plus/Pro counts as free (subscription_service has the one definition).
    now = datetime.now(UTC)
    plan_counts = await _plan_counts(now)

    thirty_days_ago = datetime.now(UTC) - timedelta(days=30)
    new_users_last_30_days = await users_db.count_users(users_db.users.c.created_at >= thirty_days_ago)

    seven_days_ago = datetime.now(UTC) - timedelta(days=7)
    active_user_ids = set()

    active_user_ids.update(await transactions_db.active_user_ids(seven_days_ago))

    active_user_ids.update(await chat_db.active_user_ids(seven_days_ago))

    active_users_last_7_days = len(active_user_ids)

    total_transactions = await transactions_db.count_transactions(None)
    total_goals = await goals_db.count_goals(None)

    return UserStatsResponse(
        total_users=total_users,
        free_users=plan_counts["free"],
        plus_users=plan_counts["plus"],
        pro_users=plan_counts["pro"],
        paid_users=plan_counts["paid"],
        new_users_last_30_days=new_users_last_30_days,
        active_users_last_7_days=active_users_last_7_days,
        total_transactions=total_transactions,
        total_goals=total_goals
    )


@router.get("/stats/system", response_model=SystemStatsResponse)
async def get_system_stats(current_admin: dict = Depends(require_moderator_or_above)):
    """Get comprehensive system statistics"""
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    total_users = await users_db.count_users()
    plan_counts = await _plan_counts(now)

    created = users_db.users.c.created_at
    new_users_today = await users_db.count_users(created >= today_start)
    new_users_this_week = await users_db.count_users(created >= week_start)
    new_users_this_month = await users_db.count_users(created >= month_start)

    active_today = set()
    active_week = set()

    active_today.update(await transactions_db.active_user_ids(today_start))
    active_week.update(await transactions_db.active_user_ids(week_start))

    active_today.update(await chat_db.active_user_ids(today_start))
    active_week.update(await chat_db.active_user_ids(week_start))

    total_transactions = await transactions_db.count_transactions(None)
    total_goals = await goals_db.count_goals(None)
    total_budgets = await budgets_db.count_budgets(None)
    total_chat_sessions = await chat_db.count_sessions()
    total_notifications = await notifications_db.count_all()

    return SystemStatsResponse(
        total_users=total_users,
        free_users=plan_counts["free"],
        plus_users=plan_counts["plus"],
        pro_users=plan_counts["pro"],
        paid_users=plan_counts["paid"],
        total_transactions=total_transactions,
        total_goals=total_goals,
        total_budgets=total_budgets,
        total_chat_sessions=total_chat_sessions,
        total_notifications=total_notifications,
        new_users_today=new_users_today,
        new_users_this_week=new_users_this_week,
        new_users_this_month=new_users_this_month,
        active_users_today=len(active_today),
        active_users_this_week=len(active_week),
        pending_upgrade_requests=await upgrade_requests_db.count_pending()
    )

@router.get("/stats/trends")
async def get_trends(days: int = Query(30), current_admin: dict = Depends(require_moderator_or_above)):
    """Sign-ups and active people per Yangon day over the last 30 or 90 days, with totals against the period before."""
    if days not in (30, 90):
        raise HTTPException(status_code=422, detail="days must be 30 or 90")
    return await trends_db.trends(days, datetime.now(UTC))


# ==================== NOTIFICATION BROADCAST ====================

@router.post("/broadcast-notification", response_model=BroadcastNotificationResponse)
async def broadcast_notification(
    broadcast_data: BroadcastNotificationRequest,
    current_admin: dict = Depends(require_admin_or_super)
):
    """Broadcast notification to users based on criteria"""
    # Ruling 23: a saved group goes only through the held send; here it would silently become `target_users`.
    if broadcast_data.group_id is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Use /api/admin/broadcasts/send for a saved group")
    broadcast_id = None
    try:
        notification_type = broadcast_data.notification_type.value

        # Nobody to reach: nothing is sent, so no broadcast is kept.
        if await users_db.count_users(*broadcast_service.audience_conditions(broadcast_data.target_users)) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No users found matching the criteria"
            )

        now = datetime.now(UTC)
        row = await broadcasts_db.insert({
            "title": broadcast_data.title,
            "message": broadcast_data.message,
            "notification_type": notification_type,
            "target": broadcast_data.target_users,
            "status": "sending",
            "send_at": now,
            "started_at": now,
            "created_by_id": current_admin["_id"],
            "created_by_email": current_admin["email"],
        })
        broadcast_id = row["id"]

        counts = await broadcast_service.deliver(
            broadcast_data.title, broadcast_data.message, notification_type, broadcast_data.target_users, now)

        if counts["total_users"] == 0:
            # The audience emptied between the count and the delivery.
            await broadcasts_db.mark_failed(broadcast_id, EMPTY_AUDIENCE_ERROR, datetime.now(UTC))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No users found matching the criteria"
            )

        # People already got it: a failure from here on is logged, never a 500 (a retry would send it twice).
        # A row whose mark_sent failed stays `sending`; the job's stuck sweep ends it.
        try:
            await broadcasts_db.mark_sent(broadcast_id, counts, datetime.now(UTC))
            await log_admin_action(
                admin_id=current_admin["_id"],
                admin_email=current_admin["email"],
                action="broadcast_notification",
                details=f"Sent '{broadcast_data.title}' to {broadcast_data.target_users} users ({counts['notifications_sent']} notifications, {counts['fcm_sent']} FCM sent)"
            )
        except Exception:  # noqa: BLE001
            logger.exception("Broadcast %s went out but its record could not be finished", broadcast_id)

        return BroadcastNotificationResponse(
            message=f"Broadcast notification sent successfully",
            total_users=counts["total_users"],
            notifications_sent=counts["notifications_sent"],
            fcm_sent=counts["fcm_sent"],
            fcm_failed=counts["fcm_failed"],
            broadcast_id=broadcast_id
        )

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error broadcasting notification: {str(e)}")
        import traceback
        traceback.print_exc()
        if broadcast_id:
            try:
                await broadcasts_db.mark_failed(broadcast_id, f"Sending broke ({type(e).__name__}); some people may have got it", datetime.now(UTC))
            except Exception as mark_error:
                logger.warning(f"Could not mark broadcast {broadcast_id} as failed: {mark_error}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to broadcast notification"
        )


@router.get("/broadcast-stats")
async def get_broadcast_stats(
    current_admin: dict = Depends(require_moderator_or_above)
):
    """Get statistics for potential broadcast reach"""
    try:
        now = datetime.now(UTC)
        # What a broadcast would reach: suspended people are left out of every count.
        reachable = users_db.not_suspended()
        has_fcm = users_db.HAS_DEVICE
        total_users = await users_db.count_users(reachable)
        reach = await _plan_counts(now, reachable)
        reach_with_push = await _plan_counts(now, reachable, has_fcm)

        users_with_fcm = await users_db.count_users(reachable, has_fcm)

        return {
            "total_users": total_users,
            "free_users": reach["free"],
            "plus_users": reach["plus"],
            "pro_users": reach["pro"],
            "paid_users": reach["paid"],
            "users_with_push_enabled": users_with_fcm,
            "free_with_push": reach_with_push["free"],
            "plus_with_push": reach_with_push["plus"],
            "pro_with_push": reach_with_push["pro"],
            "paid_with_push": reach_with_push["paid"]
        }

    except Exception as e:
        print(f"Error getting broadcast stats: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get broadcast statistics"
        )



# ==================== AI USAGE MONITORING ====================

@router.get("/ai-usage/stats", response_model=AIUsageStatsResponse)
async def get_ai_usage_stats(
    current_admin: dict = Depends(require_moderator_or_above),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None)
):
    """Get overall AI usage statistics"""
    try:
        stats = await ai_usage_db.overall_stats(start_date, end_date)
        unique_users = stats["unique_users"]

        return AIUsageStatsResponse(
            total_users=unique_users,
            total_requests=stats["total_requests"],
            total_tokens=stats["total_tokens"],
            total_cost_usd=round(stats["total_cost"], 4),
            cost_by_provider={p: round(v, 4) for p, v in stats["cost_by_provider"].items()},
            weekly_insights_requests=stats["weekly_insights"],
            monthly_insights_requests=stats["monthly_insights"],
            chat_requests=stats["chat_requests"],
            translation_requests=stats["translations"]
        )

    except Exception as e:
        print(f"Error getting AI usage stats: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get AI usage statistics"
        )


@router.get("/ai-usage/users", response_model=List[UserAIUsageStats])
async def get_users_ai_usage(
    current_admin: dict = Depends(require_moderator_or_above),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    sort_by: str = Query("total_cost", pattern="^(total_cost|total_tokens|total_requests)$"),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None)
):
    """Get AI usage statistics per user (optionally within [start_date, end_date])"""
    try:
        role = current_admin.get("role")
        results = await ai_usage_db.per_user_stats(start_date, end_date, sort_by, skip, limit,
                                                   email_view=lambda e: email_for(role, e))

        user_stats = [
            UserAIUsageStats(
                user_id=result["user_id"],
                book_id=result["book_id"],
                user_name=result["user_name"],
                user_email=result["user_email"],
                total_requests=result["total_requests"],
                total_input_tokens=result["total_input_tokens"],
                total_output_tokens=result["total_output_tokens"],
                total_tokens=result["total_tokens"],
                total_cost_usd=round(result["total_cost"], 4),
                weekly_insights_count=result["weekly_insights"],
                monthly_insights_count=result["monthly_insights"],
                chat_requests_count=result["chat_requests"],
                translation_count=result["translations"],
                cost_by_provider={p: round(v, 4) for p, v in result["cost_by_provider"].items()}
            )
            for result in results
        ]

        return user_stats

    except Exception as e:
        print(f"Error getting users AI usage: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get users AI usage"
        )


@router.get("/ai-usage/user/{user_id}", response_model=List[AIUsageResponse])
async def get_user_ai_usage_detail(
    user_id: str = Path(...),
    current_admin: dict = Depends(require_moderator_or_above),
    limit: int = Query(100, ge=1, le=500),
    feature_type: Optional[AIFeatureType] = Query(None)
):
    """Get detailed AI usage for a specific user"""
    try:
        usage_records = await ai_usage_db.user_detail(user_id, feature_type.value if feature_type else None, limit)
        return [_usage_response(record) for record in usage_records]

    except Exception as e:
        print(f"Error getting user AI usage detail: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get user AI usage detail"
        )


@router.get("/ai-usage/book/{book_id}", response_model=List[AIUsageResponse])
async def get_book_ai_usage_detail(
    book_id: str = Path(...),
    current_admin: dict = Depends(require_moderator_or_above),
    limit: int = Query(100, ge=1, le=500),
    feature_type: Optional[AIFeatureType] = Query(None)
):
    """Detailed AI usage of a family book's own AI work (its insights, their translations, its AI-made budgets): the
    rows recorded on its book_id. An unknown book lists nothing. A deleted family's rows have no book any more."""
    try:
        usage_records = await ai_usage_db.book_detail(book_id, feature_type.value if feature_type else None, limit)
        return [_usage_response(record) for record in usage_records]

    except Exception as e:
        print(f"Error getting book AI usage detail: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get book AI usage detail"
        )


def _usage_response(record: dict) -> AIUsageResponse:
    return AIUsageResponse(
        id=record["_id"],
        user_id=record["user_id"],
        book_id=record.get("book_id"),
        feature_type=AIFeatureType(record["feature_type"]),
        provider=AIProviderType(record["provider"]),
        model_name=record["model_name"],
        input_tokens=record["input_tokens"],
        output_tokens=record["output_tokens"],
        total_tokens=record["total_tokens"],
        estimated_cost_usd=record["estimated_cost_usd"],
        fallback_from=record.get("fallback_from"),
        served_model=record.get("served_model"),
        served_differs=served_differs(record["provider"], record["model_name"], record.get("served_model")),
        outcome=record.get("outcome"),
        cost_estimated=bool(record.get("cost_estimated")),
        created_at=record["created_at"]
    )


def _feature_stats(results: list, features: tuple, unique_totals: Dict[str, int]) -> Dict:
    """The per-feature and total stats of ai_usage_db.feature_stats' rows: requests, tokens, cost, unique_users (the
    distinct people) and unique_books (the distinct family books whose own spend it was); the total's two counts are
    `unique_totals` (ai_usage_db.feature_unique_totals: distinct over all the features together)."""
    blank = {"requests": 0, "tokens": 0, "cost": 0.0, "unique_users": 0, "unique_books": 0}
    stats = {f: dict(blank) for f in features}
    total = dict(blank)
    for result in results:
        feature = result["feature_type"]
        stats[feature] = {
            "requests": result["total_requests"],
            "tokens": result["total_tokens"],
            "cost": round(result["total_cost"], 4),
            "unique_users": result["unique_users"],
            "unique_books": result["unique_books"],
        }
        total["requests"] += result["total_requests"]
        total["tokens"] += result["total_tokens"]
        total["cost"] += result["total_cost"]
    total["unique_users"] = unique_totals["unique_users"]
    total["unique_books"] = unique_totals["unique_books"]
    total["cost"] = round(total["cost"], 4)
    stats["total"] = total
    return stats



@router.get("/ai-usage/stats/budgets", response_model=Dict)
async def get_budget_ai_usage_stats(
    current_admin: dict = Depends(require_moderator_or_above),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None)
):
    """Get AI usage statistics specifically for budget features"""
    try:
        features = ("budget_suggestion", "budget_auto_create")
        return _feature_stats(await ai_usage_db.feature_stats(features, start_date, end_date), features,
                              await ai_usage_db.feature_unique_totals(features, start_date, end_date))

    except Exception as e:
        print(f"Error getting budget AI usage stats: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get budget AI usage statistics"
        )



@router.get("/ai-usage/stats/transactions", response_model=Dict)
async def get_transaction_extraction_ai_usage_stats(
    current_admin: dict = Depends(require_moderator_or_above),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None)
):
    """Get AI usage statistics specifically for transaction extraction features"""
    try:
        features = ("transaction_text_extraction", "transaction_image_extraction", "transaction_audio_transcription")
        return _feature_stats(await ai_usage_db.feature_stats(features, start_date, end_date), features,
                              await ai_usage_db.feature_unique_totals(features, start_date, end_date))

    except Exception as e:
        print(f"Error getting transaction extraction AI usage stats: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get transaction extraction AI usage statistics"
        )


# ==================== ADMIN ACTION LOGS ====================

@router.get("/logs", response_model=List[AdminActionLog])
async def get_admin_logs(
    current_admin: dict = Depends(require_super_admin),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    admin_email: Optional[str] = Query(None, max_length=200),
    action: Optional[str] = Query(None, max_length=200),
    user_email: Optional[str] = Query(None, max_length=200),
    kind: Optional[Literal["changes", "sign_ins", "downloads"]] = Query(None),
):
    """Get admin action logs, newest first (super admin only). admin_email and action are exact, user_email is a
    case-insensitive part of the person's address; kind keeps changes, sign-ins or downloads (exports)."""
    logs = await admins_db.list_logs(
        skip, limit,
        (admin_email or "").strip() or None, (action or "").strip() or None, (user_email or "").strip() or None, kind)

    return [
        AdminActionLog(
            id=log["_id"],
            admin_id=log["admin_id"],
            admin_email=log["admin_email"],
            action=log["action"],
            target_user_id=log.get("target_user_id"),
            target_user_email=log.get("target_user_email"),
            details=log.get("details"),
            timestamp=log["timestamp"]
        )
        for log in logs
    ]


@router.get("/logs/filters")
async def get_admin_log_filters(current_admin: dict = Depends(require_super_admin)):
    """The actions and admin e-mails that appear in the log (for the filter menus)"""
    return await admins_db.log_filter_choices()


# ==================== FEEDBACK MANAGEMENT ====================

@router.get("/feedback/stats", response_model=FeedbackStatsResponse)
async def get_feedback_stats(
    current_admin: dict = Depends(require_moderator_or_above),
):
    """Aggregate statistics over ALL feedback (not just the current page)"""
    is_assignable = current_admin.get("role") in admins_db.ASSIGNABLE_ROLES
    stats = await feedback_db.stats(current_admin["_id"] if is_assignable else None)
    avg = stats.get("average_rating")
    return FeedbackStatsResponse(
        total=stats["total"],
        pending=stats["pending"],
        waiting=stats["waiting"],
        reviewed=stats["reviewed"],
        resolved=stats["resolved"],
        mine=stats["mine"],
        average_rating=round(float(avg), 2) if avg is not None else None,
    )


@router.get("/feedback", response_model=List[AdminFeedbackListResponse])
async def get_all_feedback(
    current_admin: dict = Depends(require_moderator_or_above),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    category: Optional[str] = None,
    status: Optional[str] = Query(None, pattern="^(pending|waiting|reviewed|resolved)$"),
    assigned: Optional[str] = Query(None),
):
    """Get all user feedback. assigned: "me" (the caller's; 403 for a moderator, who is never assigned), "none"
    (unassigned) or an admin id."""
    if assigned == "me":
        if current_admin.get("role") not in admins_db.ASSIGNABLE_ROLES:
            # (403: `status` is the query parameter here, not the module)
            raise HTTPException(status_code=403, detail="Moderators are never assigned feedback")
        assigned = current_admin["_id"]
    feedbacks = await feedback_db.list_feedback(category, status, skip, limit, assigned)
    return [feedback_row(fb, current_admin.get("role")) for fb in feedbacks]

@router.put("/feedback/{feedback_id}/status")
async def update_feedback_status(
    feedback_id: str = Path(...),
    status_update: str = Query(..., pattern="^(pending|waiting|reviewed|resolved)$"),
    current_admin: dict = Depends(require_admin_or_super)
):
    """Update feedback status"""
    row = await feedback_db.get_feedback(feedback_id)
    # Matched rows: setting the same status again is a no-op, not a 404
    if await feedback_db.set_status(feedback_id, status_update) == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback not found"
        )
    if row and row.get("status") != status_update:
        await log_admin_action(current_admin["_id"], current_admin["email"], "feedback_status_changed",
                               row.get("user_id"), row.get("user_email"), f"{row.get('status')} -> {status_update}")

    return {"message": "Feedback status updated"}

@router.delete("/feedback/{feedback_id}")
async def delete_feedback(
    feedback_id: str = Path(...),
    current_admin: dict = Depends(require_super_admin)
):
    """Delete feedback (Super Admin only)"""
    row = await feedback_db.get_feedback(feedback_id)
    if await feedback_db.delete_feedback(feedback_id) == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback not found"
        )
    if row:
        await log_admin_action(current_admin["_id"], current_admin["email"], "feedback_deleted",
                               row.get("user_id"), row.get("user_email"))

    return {"message": "Feedback deleted successfully"}
