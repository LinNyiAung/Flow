"""Refusals of the accounts API: HTTPException(status, {"code", "message"}) with the message in the caller's language
(the account_<code>_msg keys of notification_service.NOTIFICATION_TRANSLATIONS). Move refusals reuse
families.book.refuse."""
from typing import Any, Mapping

from fastapi import HTTPException

from notification_service import translate
from plans.access import user_language


def refuse(user: Mapping[str, Any], status: int, code: str):
    """Raise the account refusal `code` (HTTP `status`, message account_<code>_msg in the user's language)."""
    raise HTTPException(status_code=status,
                        detail={"code": code, "message": translate(f"account_{code}_msg", user_language(user))})