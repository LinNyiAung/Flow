"""GET /api/opening: what the app asks for when it is opened, in one answer instead of 14 requests.

{"parts": {"<path?query>": <the body GET of that address answers>}}, always for the personal book (X-Book is ignored).
The keys are the addresses the app itself asks for, so it can answer its own requests from them. The live server has one
small CPU: one request costs one sign-in check, one pass through the middleware and one database connection.

Each part is made by its own route's function and turned into JSON the way that route does it (its response model), so
the two can't drift apart. A part whose own address would not answer 200 is left out: the app then asks that address and
gets the real answer. During maintenance that is every part but /api/auth/me and /api/app/config (testers get them all).
"""
import json
import logging
from datetime import datetime, time, timedelta
from typing import Any, Awaitable, Callable, Dict, List, NamedTuple, Optional
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.routing import RouteContext, iter_route_contexts, serialize_response
from pydantic import TypeAdapter

import app_control
from app_control_routes import config_for
from auth_routes import build_user_response
from families import service as family_service
from families.book import Book
from goal_models import GoalStatus
from models import CurrencyCode, TransactionType
from sql import families as families_db
from sql.db import shared_reads
from tz_utils import is_valid_zone_name, local_today, utc_now, zone_for
from user_zones import TIMEZONE_HEADER, user_zone
from utils import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["opening"])

_CURRENCY = TypeAdapter(CurrencyCode)  # refuses a currency the list doesn't have, as the balance's route does

_CATEGORIES = "/api/categories/{transaction_type}"


class Part(NamedTuple):
    path: str
    query: Dict[str, Any]
    answer: Callable[[Callable], Awaitable[Any]]  # what the part's route returns, given that route's function
    template: Optional[str] = None  # the route's path when it isn't the address itself (it has a parameter)

    @property
    def route_path(self) -> str:
        return self.template or self.path

    @property
    def key(self) -> str:
        return self.path + ("?" + urlencode(self.query, quote_via=quote) if self.query else "")


def _parts(request: Request, user: dict, lang: str) -> List[Part]:
    """The app's requests at opening. Every parameter a route declares with Query() is given: called directly, its
    default would be the Query object."""
    book = Book.personal(user)
    # Today on the phone, which picks the dates it asks for: its own zone even when that one isn't the person's saved
    # one (user_zones.remember_timezone takes a new zone at most once a day).
    header = request.headers.get(TIMEZONE_HEADER)
    today = local_today(zone_for(header) if is_valid_zone_name(header) else user_zone(user))
    week_start, today_start = (datetime.combine(d, time.min) for d in (today - timedelta(days=6), today))
    currency = build_user_response(user).default_currency  # the one the app reads in /api/auth/me

    return [
        Part("/api/auth/me", {}, lambda get: get(current_user=user)),
        Part("/api/app/config", {"lang": lang}, lambda get: config_for(user, lang)),  # the person is known already
        Part("/api/plan", {}, lambda get: get(current_user=user)),
        # Without the write (the expired invites, marked after the block, see opening): it would take a second connection.
        Part("/api/family", {}, lambda get: family_service.overview(user, expire_invites=False)),
        Part("/api/transactions", {"limit": 30, "skip": 0}, lambda get: get(book=book, limit=30, skip=0)),
        # The dates as the app writes them: a local midnight with milliseconds (Dart's toIso8601String), and a day.
        Part("/api/transactions",
             {"limit": 10000, "skip": 0, "transaction_type": "outflow",
              "start_date": week_start.isoformat(timespec="milliseconds"), "end_date": today.isoformat()},
             lambda get: get(book=book, limit=10000, skip=0, transaction_type=TransactionType.OUTFLOW,
                             start_date=week_start, end_date=today_start)),
        Part("/api/dashboard/balance", {"currency": currency},
             lambda get: get(book=book, currency=_CURRENCY.validate_python(currency))),
        Part("/api/goals/summary", {}, lambda get: get(book=book)),
        Part("/api/goals", {"status_filter": "active"}, lambda get: get(book=book, status_filter=GoalStatus.ACTIVE)),
        Part("/api/notifications/unread-count", {}, lambda get: get(current_user=user)),
        Part("/api/budgets", {"active_only": "true"}, lambda get: get(book=book, active_only=True)),
        Part("/api/chat/history", {"limit": 50}, lambda get: get(book=book, limit=50)),
        Part("/api/accounts", {}, lambda get: get(user=user)),
        Part("/api/categories/inflow", {}, lambda get: get(TransactionType.INFLOW), _CATEGORIES),
        Part("/api/categories/outflow", {}, lambda get: get(TransactionType.OUTFLOW), _CATEGORIES),
    ]


_routes: Dict[str, RouteContext] = {}  # the parts' own GET routes by path, filled by the first opening


def _route(app: FastAPI, path: str) -> RouteContext:
    """The app's own GET route of this path. Looked up in the app: some of them live in main, which imports us."""
    if path not in _routes:
        _routes[path] = next(r for r in iter_route_contexts(app.routes) if r.path == path and "GET" in (r.methods or ()))
    return _routes[path]


async def _body(route: RouteContext, answer: Any) -> bytes:
    """The body FastAPI answers for this route when its function returned `answer`."""
    content = await serialize_response(field=route.response_field, response_content=answer)
    return route.response_class(content).body


@router.get("/opening")
async def opening(request: Request, lang: str = Query("en"), user: dict = Depends(get_current_user)) -> Response:
    """See the module docstring. A sign-in that isn't valid or a suspended account is refused as GET /api/auth/me does
    (the same dependency)."""
    parts = _parts(request, user, "my" if lang == "my" else "en")
    if app_control.maintenance_on() and not app_control.is_tester(user["email"]):
        parts = [p for p in parts if app_control.open_in_maintenance("GET", p.path)]
    answers: Dict[str, Any] = {}
    async with shared_reads():  # nothing in it may write: see shared_reads
        for part in parts:
            try:
                answers[part.key] = await part.answer(_route(request.app, part.route_path).endpoint)
            except Exception:  # noqa: BLE001 - one part never costs the others
                logger.exception("Opening: %s left out", part.path)

    bodies: List[bytes] = []
    for part in parts:
        if part.key in answers:
            try:
                body = await _body(_route(request.app, part.route_path), answers[part.key])
            except Exception:  # noqa: BLE001
                logger.exception("Opening: %s left out", part.path)
                continue
            bodies.append(json.dumps(part.key).encode() + b":" + body)

    family = (answers.get("/api/family") or {}).get("family")
    if family:
        try:
            await families_db.expire_due(utc_now(), family_id=family["id"])
        except Exception:  # noqa: BLE001 - the answer is right without it; the next read of the family marks them
            logger.exception("Opening: the expired invites could not be marked")
    return Response(b'{"parts":{' + b",".join(bodies) + b"}}", media_type="application/json")
