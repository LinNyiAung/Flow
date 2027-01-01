"""A save sent again with the same key is stored once.

An app may send a save with a key it made for it, in the Idempotency-Key header, and send the same save again with the
same key when it doesn't know whether the first one arrived. The key belongs to the person: nobody else's key matters.

- The same request (route, book and content) again: answered with what the first one stored, as it is now, under today's
  access rules. Nothing is written, and nothing that follows a save (alerts, notifications, AI data) runs again.
- The key with a different request, or what it stored is gone since (or the person may no longer read it): 409
  already_saved. Nothing is written.
- A save that was refused or failed leaves no key: it can be corrected and sent again with the same one.
- No header: the save is written, as if there were no keys.

How a route uses it: `once: SaveOnce = Depends(save_once)`, then `return await once.answer(body, book_id, write, again)`.
`write()` does the save; it makes the ids of what it stores first and gives `once.claim(<name>=<id>)` to the money lock
(utils.get_book_money_lock) or to `claimed()`, which take the key as the first statement of the write's own transaction.
So the key is stored exactly when the thing is, and a second request sent at the same moment waits there for the first
one's end. `again(ids)` reads what those ids name for the answer, or gives None when it is gone.

The key is taken before any row lock on a book or a family. It holds a share lock on the person's row (its foreign key),
and deleting an account locks that row first and the family and books after it, so the two can't deadlock.
"""
import hashlib
import json
import re
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Optional, TypeVar

from fastapi import Depends, Header, HTTPException, Request
from pydantic import BaseModel

from notification_service import translate
from plans.access import user_language
from sql import saved_requests as saved_requests_db
from sql.db import transaction
from utils import get_current_user

_KEY = re.compile(r"[A-Za-z0-9_-]{16,64}")
_KEY_HELP = "The Idempotency-Key header must be 16 to 64 characters of A-Z, a-z, 0-9, - and _."

T = TypeVar("T")
Claim = Callable[[], Awaitable[None]]


class Repeated(Exception):
    """The key was taken by the same request while this one was on its way: undo this one, answer from `ids`."""

    def __init__(self, ids: Dict[str, Any]):
        super().__init__("this save is stored already")
        self.ids = ids


class SaveOnce:
    """One request and its key (None: no header)."""

    def __init__(self, person: dict, key: Optional[str], route: str):
        self._person, self._key, self._route = person, key, route
        self._hash = ""

    async def answer(self, body: BaseModel, book_id: Optional[str], write: Callable[[], Awaitable[T]],
                     again: Callable[[Dict[str, Any]], Awaitable[Optional[T]]]) -> T:
        """The route's answer: from `write()`, or from `again(ids)` for a save that is stored already. `book_id`: the
        book the request names, None for a route that doesn't read X-Book."""
        if self._key is None:
            return await write()
        self._hash = _request_hash(self._route, book_id, body)
        ids = await self._stored()
        if ids is None:
            try:
                return await write()
            except Repeated as repeated:
                ids = repeated.ids
            except HTTPException:
                # Refused, maybe only for what the same save, stored since the look above, has changed: a split entry no
                # longer has the amount its parts add up to.
                ids = await self._stored()
                if ids is None:
                    raise
        answer = await again(ids)
        if answer is None:
            self._refuse()
        return answer

    def claim(self, **ids: Any) -> Optional[Claim]:
        """What takes the key for a write that stores `ids`, to be awaited as the first statement of the write's
        transaction; None without a key."""
        if self._key is None:
            return None

        async def take() -> None:
            if await saved_requests_db.claim(self._person["_id"], self._key, self._hash, ids):
                return
            stored = await self._stored()
            if stored is None:
                self._refuse()
            raise Repeated(stored)
        return take

    async def _stored(self) -> Optional[Dict[str, Any]]:
        """The ids the person's save with this key stored, None when there is none; 409 when it was another request."""
        row = await saved_requests_db.get_saved(self._person["_id"], self._key)
        if row is None:
            return None
        if row["request_hash"] != self._hash:
            self._refuse()
        return row["result"]

    def _refuse(self):
        raise HTTPException(status_code=409, detail={
            "code": "already_saved", "message": translate("already_saved_msg", user_language(self._person))})


def _request_hash(route: str, book_id: Optional[str], body: BaseModel) -> str:
    """The same for the same route, book and content however the JSON was written: the parsed body, its keys sorted and
    the fields left at their default left out (sent or not, they mean the same)."""
    content = [route, book_id, body.model_dump(mode="json", exclude_defaults=True)]
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


async def save_once(request: Request, current_user: dict = Depends(get_current_user),
                    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")) -> SaveOnce:
    """The request's key (see the module docstring); 400 when it is malformed."""
    if idempotency_key is not None and not _KEY.fullmatch(idempotency_key):
        raise HTTPException(status_code=400, detail=_KEY_HELP)
    return SaveOnce(current_user, idempotency_key, f"{request.method} {request.url.path}")


@asynccontextmanager
async def claimed(claim: Optional[Claim]) -> AsyncIterator[None]:
    """One transaction whose first statement takes the key (`claim` from SaveOnce.claim; None: there is no key)."""
    async with transaction():
        if claim is not None:
            await claim()
        yield
