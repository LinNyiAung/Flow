"""The in-flight sign-in secrets: verification links (and, later, reset codes and lockouts).

Only hashes are stored, never a token or code. Using one is a single-use DELETE ... RETURNING plus the account update,
in one transaction(): a second request with the same secret waits on the row lock, finds nothing, and changes nothing.
"""
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.sql import func

from sql.db import execute, fetch_one, transaction, write_returning
from sql.tables import email_verifications, users


async def set_verification(user_id: str, token_hash: str, expires_at: datetime) -> None:
    """Make the person's verification link (a new one replaces the old: one link out per person)."""
    stmt = pg_insert(email_verifications).values(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
    await execute(stmt.on_conflict_do_update(
        index_elements=[email_verifications.c.user_id],
        set_={"token_hash": stmt.excluded.token_hash, "expires_at": stmt.excluded.expires_at,
              "created_at": func.now()}))


async def get_verification(user_id: str) -> Optional[Dict[str, Any]]:
    """The person's verification row (user_id, token_hash, expires_at, created_at), or None."""
    return await fetch_one(select(email_verifications).where(email_verifications.c.user_id == user_id))


async def use_verification(user_id: str, token_hash: str, now: datetime) -> bool:
    """Single use: delete the link if it is still this one, and only then verify the person. True when it verified."""
    async with transaction():
        gone = await write_returning(
            delete(email_verifications)
            .where(email_verifications.c.user_id == user_id, email_verifications.c.token_hash == token_hash)
            .returning(email_verifications.c.user_id))
        if gone is None:
            return False
        await execute(update(users).where(users.c.id == user_id).values(is_verified=True, verified_at=now))
        return True
