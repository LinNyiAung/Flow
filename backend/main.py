import asyncio
import hashlib
import json
import os
from contextlib import aclosing
from datetime import datetime, time, timedelta, tzinfo, UTC
from typing import Awaitable, Callable, List, Optional

from fastapi import FastAPI, HTTPException, Request, status, Depends, Query, Path
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DBAPIError
from starlette.background import BackgroundTask

from finite_utils import SafeJSONResponse, json_safe

from firebase_service import initialize_firebase
from utils import ensure_paid, get_current_user, get_book_balance, get_token_expiry
from families.book import Book, get_book, require_admin, require_writable
from families.service import owner_plan
from notification_preferences_models import NotificationPreferences, NotificationPreferencesResponse, NotificationPreferencesUpdate
from scheduler import start_scheduler
from pdf_generator import generate_financial_report_pdf
from report_models import CategoryBreakdown, FinancialReport, GoalProgress, ReportPeriod, ReportRequest
import insight_schedule
from insight_models import InsightResponse
from models import (
    CategoryResponse, CurrencyCode, TransactionType,
)
from chat_models import (
    AIProvider, ChatRequest, ChatResponse, ChatMessage, MessageRole,
)

from notification_models import FcmTokenRemove, FcmTokenUpdate, NotificationResponse, NotificationType, parse_notification_type
from notification_service import (
    analyze_unusual_spending,
    notify_budget_started,
    shown_label,
    translate,
)

from database import initialize_admin, initialize_categories
from sql.categories import get_categories_doc, load_index as load_category_index
from sql import books as books_db
from sql import devices as devices_db
from sql import users as users_db
from sql.db import transaction as db_transaction
from sql import notification_prefs as prefs_db
from sql import notifications as notifications_db
from sql import chat as chat_db
from sql import families as families_db
from sql import insights as insights_db
from ai_chatbot import financial_chatbot, ChatServiceError, LookingUp
from config import settings
from security_headers import SECURITY_HEADERS, SecurityHeaders

from transaction_routes import router as transaction_router
from account_routes import router as account_router
from repeat_routes import router as repeat_router
from goal_routes import router as goal_router
from auth_routes import router as auth_router, verify_email_validation_answer
from budget_routes import router as budget_router
from custom_insight_routes import router as custom_insight_router
from report_routes import router as report_router
from users_bulk_routes import router as users_bulk_router
from deleted_users_routes import router as deleted_users_router
from admin_routes import router as admin_router
from feedback_routes import router as feedback_router
from family_routes import router as family_router
from move_routes import moves_router
from opening_routes import router as opening_router

# NEW: App version routers
from app_version_routes import admin_router as app_version_admin_router
from app_version_routes import user_router as app_version_user_router

# AI provider switching: admin API and the settings cache it feeds
from ai_admin_routes import router as ai_admin_router
from ai_providers import settings as ai_provider_settings
from ai_providers.errors import redact

# Plans and AI quotas: admin API and the limits cache it feeds
from plans_admin_routes import requests_router as upgrade_requests_admin_router
from assign_routes import router as assign_router
from feedback_admin_routes import router as feedback_admin_router
from renew_routes import router as renew_router
from groups_routes import router as groups_router
from plans_admin_routes import router as plans_admin_router
from plan_schedules_routes import router as plan_schedules_router
from plans_routes import plan_error_handler, router as plans_router
import app_control
import currency_list
import tunables
import text_overrides
from text_admin_routes import router as text_admin_router
from persona_admin_routes import router as persona_admin_router
from tunables_routes import admin_router as tunables_admin_router
from user_admin_routes import admin_router as user_admin_router
from admin_notes_routes import router as admin_notes_router
from admin_tags_routes import router as admin_tags_router
from category_admin_routes import router as category_admin_router
from money_routes import router as money_router
from broadcast_routes import router as broadcast_router
from jobs_routes import router as jobs_router
from health_routes import router as health_router
from mail_routes import router as mail_router
from alerts_routes import router as alerts_router
from attention_routes import router as attention_router
from growth_routes import router as growth_router
from currency_routes import public_router as currency_public_router
from currency_admin_routes import router as currency_admin_router
from family_admin_routes import router as family_admin_router
from app_control_routes import admin_router as app_control_admin_router, public_router as app_control_public_router
from plans import periods, quota
from plans import store as plan_store
from plans.access import COST_CAP, LIMIT_REACHED, PlanError, effective_plan, user_language
from tz_utils import as_utc
from user_zones import book_zone, user_zone

# SafeJSONResponse: a stray NaN/inf in a response body is sanitised instead of a 500.
# The schema and its pages (/docs, /redoc) are only for development: no openapi_url turns all three off.
app = FastAPI(title="Toe Pwar API", version="1.0.0", default_response_class=SafeJSONResponse,
              openapi_url="/openapi.json" if settings.API_DOCS else None)

app.include_router(transaction_router)
app.include_router(account_router)
app.include_router(repeat_router)
app.include_router(auth_router)
app.include_router(goal_router)
app.include_router(budget_router)
app.include_router(custom_insight_router)
app.include_router(report_router)
app.include_router(users_bulk_router)  # before admin_router: /users/export.csv would be taken by /users/{user_id}
app.include_router(admin_router)
app.include_router(deleted_users_router)
app.include_router(feedback_router)
app.include_router(family_router)
app.include_router(moves_router)
app.include_router(opening_router)

# NEW: Register app version routes
app.include_router(app_version_admin_router)
app.include_router(app_version_user_router)
app.include_router(ai_admin_router)
app.include_router(plans_admin_router)
app.include_router(plan_schedules_router)
app.include_router(upgrade_requests_admin_router)
app.include_router(assign_router)
app.include_router(feedback_admin_router)
app.include_router(renew_router)
app.include_router(groups_router)
app.include_router(plans_router)
app.include_router(app_control_admin_router)
app.include_router(app_control_public_router)
app.include_router(currency_public_router)
app.include_router(currency_admin_router)
app.include_router(family_admin_router)
app.include_router(text_admin_router)
app.include_router(persona_admin_router)
app.include_router(tunables_admin_router)
app.include_router(user_admin_router)
app.include_router(admin_notes_router)
app.include_router(admin_tags_router)
app.include_router(category_admin_router)
app.include_router(money_router)
app.include_router(broadcast_router)
app.include_router(jobs_router)
app.include_router(mail_router)
app.include_router(health_router)
app.include_router(alerts_router)
app.include_router(attention_router)
app.include_router(growth_router)

# The images of the account emails and of the verification page (backend/static/email/ only). Emails link them as
# {PUBLIC_BASE_URL}/static/email/<file>; the proxy forwards every path of the API's host here. Outside /api/, so the
# maintenance gate never blocks them.
app.mount("/static/email",
          StaticFiles(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "email")),
          name="static-email")


@app.on_event("startup")
async def startup_db_client():
    await initialize_categories()
    await initialize_admin()

    # Admin-panel AI settings: load once, then refresh every minute. A database blip must not stop the API
    # from booting; until a load succeeds the server's environment / built-in settings apply (the refresh retries).
    try:
        await ai_provider_settings.load_panel()
    except Exception as e:
        print(f"⚠️ Could not load the AI provider settings at startup ({type(e).__name__}); will retry")
    app.state.ai_settings_refresh = ai_provider_settings.start_refresh_loop()

    # Plan limits, cost caps and upgrade contact: same pattern. Until a load succeeds the catalogue defaults apply.
    try:
        await plan_store.load()
    except Exception as e:
        print(f"⚠️ Could not load the plan limits at startup ({type(e).__name__}); will retry")
    app.state.plans_refresh = plan_store.start_refresh_loop()

    # App control (switches, maintenance): same pattern. Until a load succeeds nothing is paused.
    try:
        await app_control.load()
    except Exception as e:
        print(f"⚠️ Could not load the app control settings at startup ({type(e).__name__}); will retry")
    app.state.app_control_refresh = app_control.start_refresh_loop()

    # The currency list: same pattern. Until a load succeeds the built-in list (usd, mmk, thb) answers.
    # Loaded before the tunables: their per-currency amounts are parsed against this list.
    try:
        await currency_list.load()
    except Exception as e:
        print(f"⚠️ Could not load currencies at startup ({type(e).__name__}); will retry")
    app.state.currency_refresh = currency_list.start_refresh_loop(60)

    # Tunable numbers and times: same pattern. Until a load succeeds the defaults apply.
    try:
        await tunables.load()
    except Exception as e:
        print(f"⚠️ Could not load the tunable settings at startup ({type(e).__name__}); will retry")
    app.state.tunables_refresh = tunables.start_refresh_loop()

    # Admin overrides of the server texts: same pattern. Until a load succeeds the code defaults apply.
    try:
        await text_overrides.load()
    except Exception as e:
        print(f"⚠️ Could not load the text overrides at startup ({type(e).__name__}); will retry")
    app.state.text_overrides_refresh = text_overrides.start_refresh_loop()

    # Job records: runs still `running` from before this start were cut by the restart (marked before the scheduler
    # starts, so no run of this process is touched); then this start is noted with its commit and migration.
    started_at = datetime.now(UTC)
    try:
        from sql import job_runs as job_runs_db
        interrupted = await job_runs_db.mark_interrupted(started_at)
        if interrupted:
            print(f"⚠️ {interrupted} scheduled job run(s) were cut by the restart; marked interrupted")
    except Exception as e:
        print(f"⚠️ Could not mark interrupted job runs at startup ({type(e).__name__})")
    import server_info
    await server_info.record_start(started_at)

    try:
        from scheduler import start_scheduler
        app.state.scheduler = start_scheduler()
        print("✅ Notification scheduler started successfully (Async Mode)")
    except Exception as e:
        print(f"⚠️ Failed to start notification scheduler: {e}")


@app.on_event("shutdown")
async def shutdown_db_client():
    if hasattr(app.state, "ai_settings_refresh"):
        app.state.ai_settings_refresh.cancel()
    if hasattr(app.state, "plans_refresh"):
        app.state.plans_refresh.cancel()
    if hasattr(app.state, "app_control_refresh"):
        app.state.app_control_refresh.cancel()
    if hasattr(app.state, "tunables_refresh"):
        app.state.tunables_refresh.cancel()
    if hasattr(app.state, "text_overrides_refresh"):
        app.state.text_overrides_refresh.cancel()
    if hasattr(app.state, "currency_refresh"):
        app.state.currency_refresh.cancel()
    if hasattr(app.state, "scheduler"):
        app.state.scheduler.shutdown()
        print("🛑 Scheduler shut down successfully")
    try:  # runs this shutdown cut report back as `interrupted`, then the record writes land before the engine goes
        import job_events  # (anything left `running` is marked interrupted by the next start)
        await asyncio.wait_for(job_events.settle(), 5)
    except Exception as e:
        print(f"⚠️ Job records still being written at shutdown were left ({type(e).__name__})")
    from sql.db import dispose_engine
    await dispose_engine()


try:
    initialize_firebase()
except Exception as e:
    print(f"⚠️  Failed to initialize Firebase: {e}")

# Added before CORSMiddleware: the last-added middleware is the outermost, so CORS wraps the gate (CORS headers on its
# 503, and preflights are answered by CORS before reaching it).
app.add_middleware(app_control.MaintenanceGate)

app.add_middleware(
    CORSMiddleware,
    # See CORS_ALLOWED_ORIGINS in config.py (default "*"). Auth uses the Authorization
    # header, not cookies, so credentials are never needed cross-origin; with
    # allow_credentials=False a wildcard is sent as a literal "*" instead of reflecting
    # the caller's origin with Access-Control-Allow-Credentials: true.
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    # Lets the web app read the PDF filename from a cross-origin download response.
    expose_headers=["Content-Disposition", "X-Truncated"],
)


class RejectNulCharacters:
    """
    400 for a request whose path or query contains a NUL character (%00). PostgreSQL text
    can't hold NUL, and many routes turn any exception into a 500, so this is rejected up
    front instead of reaching the database (see database_input_error_handler for bodies).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and ("\x00" in scope.get("path", "") or b"%00" in scope.get("query_string", b"")):
            response = JSONResponse(status_code=status.HTTP_400_BAD_REQUEST,
                                    content={"detail": "The request contains a value that isn't allowed."})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


app.add_middleware(RejectNulCharacters)
app.add_middleware(SecurityHeaders)  # last added, so outermost: the answers of the middleware above carry them too


# ==================== ERROR HANDLERS ====================

@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    """Starlette's own plain 500, with the security headers: this answer is made outside every middleware. The error
    is still raised after it, so the server logs the traceback as before."""
    return PlainTextResponse("Internal Server Error", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                             headers=SECURITY_HEADERS)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    Same 422 body as FastAPI's default handler ({"detail": [errors...]}), but JSON-safe.

    The default handler echoes each error's "input": a body containing the JSON literals
    NaN / Infinity (which Python's json parser accepts) made that echo unencodable
    (JSONResponse uses allow_nan=False), turning the 422 into a 500. Non-finite floats
    are rendered as the strings "NaN" / "Infinity" / "-Infinity" and any other
    non-serialisable value is stringified.
    """
    # The verification link opened in a browser but cut off (email or token missing): the "invalid" page, not JSON.
    # Every other caller of that route gets the usual 422 below, plus Vary: Accept.
    page, extra_headers = verify_email_validation_answer(request)
    if page is not None:
        return page
    errors = exc.errors()
    try:
        detail = json_safe(jsonable_encoder(errors))
    except Exception:
        detail = json_safe(errors)
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": detail},
                        headers=extra_headers or None)


def _pg_sqlstate(exc: BaseException) -> Optional[str]:
    """SQLSTATE of a PostgreSQL error, looking through SQLAlchemy's wrapper and causes."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        for attr in ("sqlstate", "pgcode"):
            code = getattr(exc, attr, None)
            if isinstance(code, str) and len(code) == 5:
                return code
        exc = getattr(exc, "orig", None) or exc.__cause__ or exc.__context__
    return None


# A plan check refused the request (feature locked, allowance used up, cost cap): 403 / 429 with a stable code.
app.add_exception_handler(PlanError, plan_error_handler)


@app.exception_handler(currency_list.CurrencyNotAvailable)
async def currency_not_available_handler(request: Request, exc: currency_list.CurrencyNotAvailable):
    """An account would have been opened in a switched-off currency: the same 422 as the routes' own refusal, in the
    signed-in person's language (English when signed out)."""
    from app_control_routes import _signed_in_user
    from plans.access import user_language
    user = await _signed_in_user(request.headers.get("authorization"))
    language = user_language(user) if user else "en"
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": currency_list.refusal(language)})


@app.exception_handler(DBAPIError)
async def database_input_error_handler(request: Request, exc: DBAPIError):
    """
    A value the database refuses to store is a bad request, not a server error:
    SQLSTATE class 22 (data exception, e.g. a NUL character in a path or text field, a
    number too large for its column) and 23514 (a CHECK constraint, e.g. a non-positive
    amount that slipped past validation) -> 400. Everything else stays a 500.
    """
    code = _pg_sqlstate(exc)
    if code and (code.startswith("22") or code == "23514"):
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST,
                            content={"detail": "The request contains a value that isn't allowed."})
    print(f"❌ Database error on {request.method} {request.url.path}: {type(exc).__name__} (SQLSTATE {code})")
    return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content={"detail": "Internal Server Error"})


# ==================== CATEGORIES & DASHBOARD ====================

@app.get("/api/categories/{transaction_type}", response_model=List[CategoryResponse])
async def get_categories(transaction_type: TransactionType):
    """Get categories for transaction type"""
    categories_doc = await get_categories_doc(transaction_type.value)
    if not categories_doc:
        return []

    return [
        CategoryResponse(
            main_category=cat["main_category"],
            sub_categories=cat["sub_categories"],
            id=cat["id"], name_my=cat["name_my"], icon=cat["icon"], subs=cat["subs"],
        )
        for cat in categories_doc["categories"]
    ]


@app.get("/api/dashboard/balance")
async def get_balance(
    currency: Optional[CurrencyCode] = None,
    book: Book = Depends(get_book)
):
    """
    Get the request's book's balance including goal allocations.
    If currency is specified, returns balance for that currency only.
    Otherwise returns balances for all currencies.
    """
    return await get_book_balance(book.id, currency)


# ==================== AI CHATBOT ====================

async def save_chat_session(user_id: str, user_message: str, ai_response: str, book_id: str):
    """
    Append one user/assistant exchange to the person's server-stored chat history about book `book_id` (their personal
    book or their family's). Chat history is stored and read per (person, book): private to each person, per book.

    The server copy is the source of truth: client-supplied history is never written
    back (it may be stale, truncated or edited), only the new exchange is appended and
    the stored list is trimmed to MAX_CHAT_HISTORY.
    """
    try:
        current_time = datetime.now(UTC)
        new_messages = [
            {"role": "user", "content": user_message, "timestamp": current_time},
            {"role": "assistant", "content": ai_response, "timestamp": current_time},
        ]

        await chat_db.append_exchange(user_id, new_messages, settings.MAX_CHAT_HISTORY, current_time, book_id)
    except Exception as e:
        print(f"Error saving chat session: {e}")


def _invalidate_ai_caches(book_id: str) -> None:
    """Drop the chatbot's cached vector store for the book (it rebuilds lazily)."""
    if financial_chatbot is None:
        return
    try:
        financial_chatbot.refresh_book_data(book_id)
    except Exception as e:
        print(f"⚠️ Failed to invalidate AI cache for book {book_id}: {e}")


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


async def _reserve_chat(user: dict, mode: str):
    """Reserve one chat use -> (reservation, mode_used, advanced_exhausted). Raises PlanError (chat locked, used up,
    or the cost cap reached), which the app-level handler turns into a 403 / 429.

    Advanced is answered only for a Pro user with Advanced allowance left; it reserves chat and chat_advanced together.
    When Advanced is used up the message is answered as Standard and flagged advanced_exhausted. Anyone else asking
    for Advanced (Free, Plus, or a Pro plan whose Advanced the owner locked) is simply answered as Standard.
    """
    advanced_exhausted = False
    if mode == "advanced" and effective_plan(user) == "pro":
        try:
            return await quota.reserve(user, "chat", also=("chat_advanced",)), "advanced", False
        except PlanError as e:
            if e.feature != "chat_advanced":
                raise  # chat itself is locked or used up, or the cost cap: Standard would be refused too
            advanced_exhausted = e.code == LIMIT_REACHED
    return await quota.reserve(user, "chat"), "standard", advanced_exhausted


async def _give_back(reservation: "quota.Reservation") -> None:
    """Release a chat use that was not kept (a no-op once committed or released). Never raises: a failed release is
    logged, so it can't break the stream or hide the original error."""
    try:
        await reservation.release()
    except Exception as e:  # noqa: BLE001
        print(f"❌ Could not give back a chat use for user {reservation.user_id}: {type(e).__name__}: {redact(str(e))}")


@app.post("/api/chat/stream")
async def stream_chat_with_ai(
    chat_request: ChatRequest,
    book: Book = Depends(get_book)
):
    """
    Stream chat response from AI (Server-Sent Events, media type text/event-stream).

    The answer is about the request's book (its data, its AI-staleness flag); the allowance, the AI cost (so the cost
    cap) and the prompt's profile (name, language, default currency) are the person's. Chat history is stored per
    person and book (chat_sessions.book_id = book.id): a family chat is private to the person asking.

    Frames (each `data: <json>\\n\\n`):
      - meta (always first, once): {"chunk": "", "done": false, "mode_used": "standard"|"advanced",
                                    "advanced_exhausted": bool, "timestamp": ...}
      - looking_up (before each round of look-ups while no chunk has gone out, so none, one or more, and never after a
                                   chunk; older apps see an empty chunk):
                                   {"chunk": "", "done": false, "looking_up": {"date_from": "2026-06-01"|null,
                                    "date_to": "2026-06-30"|null}, "timestamp": ...}: the round's one period, never what
                                    is searched for. Not a chunk of the answer: leaving after it gives the use back.
      - chunk: {"chunk": "...", "done": false, "timestamp": ...}
      - final: {"chunk": "", "done": true, "full_response": "...", "timestamp": ...}
      - error: {"error": "<user-friendly message>", "done": true, "timestamp": ...}
    On error the exchange is NOT saved to chat history.

    Each message uses one chat (and, answered as Advanced, one chat_advanced) allowance. It is reserved before the
    stream starts, so a refusal is a normal 403 / 429 with the plan-error body. The use is kept when the answer
    completes, or when the client disconnects after the first chunk of the answer was sent. It is given back when the
    AI fails (before or after the first chunk: the error frame) or the client leaves before the first chunk.

    The answer comes from the "chat" feature's provider chain, or "chat_advanced" for an Advanced answer (admin
    panel / server settings); the runner records the usage. `ai_provider` in the body (sent by old apps) is
    validated and ignored.
    """
    current_user = book.person
    app_control.require_on("chat", user_language(current_user))  # before the stream, so the client gets a JSON 403
    user_id = current_user["_id"]  # the person: allowance and chat history
    book_id = book.id  # the book the answer is about

    # Clearing the ai_data_stale flag with a conditional update first means a data
    # change that lands after this point re-sets the flag and is picked up next time.
    try:
        if await books_db.claim_ai_data_fresh(book_id):
            _invalidate_ai_caches(book_id)
            print(f"🔄 AI data was stale for book {book_id}; invalidated cached vector stores")
    except Exception as e:
        print(f"⚠️ Failed to refresh stale AI data: {e}")

    chat_history = None
    if chat_request.chat_history:
        # Used only as prompt context; never persisted.
        chat_history = [{"role": msg.role.value, "content": msg.content, "timestamp": msg.timestamp} for msg in chat_request.chat_history]

    response_style = chat_request.response_style.value if chat_request.response_style else "normal"

    # Last step before the response: nothing may raise between the reservation and handing it to the stream.
    reservation, mode_used, advanced_exhausted = await _reserve_chat(current_user, chat_request.mode)
    feature = "chat_advanced" if mode_used == "advanced" else "chat"

    # What the stream got to: whether a chunk of the answer reached the client, and whether the AI failed.
    progress = {"first_sent": False, "failed": False}

    async def settle():
        """Keep or give back the use, once (later calls do nothing): a failed AI request never counts; an answer that
        reached the client counts, even if the client then left; a stream that ended before any answer gives it back."""
        if reservation.committed or reservation.released:
            return
        if progress["first_sent"] and not progress["failed"]:
            reservation.commit()
        else:
            await _give_back(reservation)

    async def generate_stream():
        full_response = ""
        error_message = None

        try:
            yield _sse({"chunk": "", "done": False, "mode_used": mode_used, "advanced_exhausted": advanced_exhausted,
                        "timestamp": datetime.now(UTC).isoformat()})
            try:
                # aclosing: a client disconnect closes the chatbot's stream, and through it the provider's.
                async with aclosing(financial_chatbot.stream_chat(
                    book_id=book_id,
                    message=chat_request.message,
                    chat_history=chat_history,
                    response_style=response_style,
                    feature=feature,
                    person_id=user_id,  # the asker: profile, and the AI usage the runner records
                )) as stream:
                    async for chunk_text, info in stream:  # usage is already tracked by the provider runner
                        if isinstance(info, LookingUp):
                            if not full_response:  # once the answer shows, the app has no place for it
                                yield _sse({"chunk": "", "done": False, "looking_up": {
                                    "date_from": info.date_from.isoformat() if info.date_from else None,
                                    "date_to": info.date_to.isoformat() if info.date_to else None,
                                }, "timestamp": datetime.now(UTC).isoformat()})
                        elif chunk_text:
                            full_response += chunk_text
                            yield _sse({"chunk": chunk_text, "done": False, "timestamp": datetime.now(UTC).isoformat()})
                            progress["first_sent"] = True  # resumed only once that chunk was sent
                            await asyncio.sleep(0.01)
            except ChatServiceError as e:
                error_message = e.message_for(user_language(current_user))
            except Exception as e:
                print(f"❌ Chat stream error for user {user_id}: {type(e).__name__}: {redact(str(e))}")
                error_message = ChatServiceError.default_message(user_language(current_user))

            if error_message:
                # A failed AI request, before or after the first chunk: nothing saved, the use given back.
                progress["failed"] = True
                await settle()
                yield _sse({"error": error_message, "done": True, "timestamp": datetime.now(UTC).isoformat()})
                return

            if full_response:
                # Saved BEFORE the "done" frame: the client may disconnect as soon as it
                # sees done:true, which would cancel anything after the yield.
                await save_chat_session(user_id, chat_request.message, full_response, book_id)

            await settle()  # the answer completed: the use is kept
            yield _sse({"chunk": "", "done": True, "full_response": full_response, "timestamp": datetime.now(UTC).isoformat()})
        finally:
            # Closed or cancelled early (the client left): kept if an answer chunk had reached the client, otherwise
            # given back. Shielded so a cancelled request still completes a release.
            if not (reservation.committed or reservation.released):
                await asyncio.shield(settle())

    async def settle_unstarted():
        # Also run after the response ends: a client gone before the stream started never runs generate_stream's
        # finally. A no-op once the stream settled the use itself.
        # Relies on ASGI spec 2.3 disconnect handling (uvicorn 0.54 reports 2.3): Starlette then listens for the
        # disconnect, cancels the stream and still runs this background task. On a server reporting spec >= 2.4
        # Starlette neither listens for disconnects nor runs `background` after a ClientDisconnect, so a stream whose
        # client left before any chunk would run to completion and commit its use. Revisit this when the server or
        # Starlette changes (re-run the e2e disconnect-before-first-chunk check).
        await settle()

    return StreamingResponse(
        generate_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
        background=BackgroundTask(settle_unstarted),
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat_with_ai(
    chat_request: ChatRequest,
    current_user: dict = Depends(get_current_user)
):
    """Chat with AI about financial data (deprecated - use /stream). Makes no AI call, so it uses no allowance."""
    app_control.require_on("chat", user_language(current_user))
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="This endpoint is deprecated. Please use /api/chat/stream instead."
    )


@app.get("/api/chat/history", response_model=List[ChatMessage])
async def get_chat_history(
    book: Book = Depends(get_book),
    limit: int = Query(default=20, ge=1, le=50)
):
    """The caller's own chat history about the request's book: personal, or (X-Book: family) their own family-mode
    questions only, never another member's."""
    try:
        messages = await chat_db.history(book.person["_id"], limit, book.id)

        return [
            ChatMessage(
                role=MessageRole(msg["role"]),
                content=msg["content"],
                timestamp=msg.get("timestamp")
            )
            for msg in messages
        ]
    except Exception as e:
        print(f"Chat history error: {str(e)}")
        return []


@app.delete("/api/chat/history")
async def clear_chat_history(book: Book = Depends(get_book)):
    """Clear the caller's own chat history about the request's book (Family mode: only their own family-mode history;
    their personal history and other members' are kept)."""
    try:
        deleted = await chat_db.clear(book.person["_id"], book.id)
        return {
            "message": f"Cleared {deleted} chat sessions",
            "deleted_count": deleted
        }
    except Exception as e:
        print(f"Clear chat history error: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="An error occurred while clearing chat history")


@app.post("/api/chat/refresh-data")
async def refresh_ai_data(
    ai_provider: AIProvider = Query(default=AIProvider.OPENAI),
    book: Book = Depends(get_book)
):
    """Manually refresh the request's book's AI data. `ai_provider` (sent by old apps) is validated and ignored: one
    chatbot."""
    try:
        if financial_chatbot:
            financial_chatbot.refresh_book_data(book.id)
        return {"message": "AI data refreshed successfully"}
    except Exception as e:
        print(f"Refresh AI data error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while refreshing AI data"
        )


# ==================== AI INSIGHTS ====================


async def _generate_insight(book_id: str, insight_type: str):
    """One insight of the book on the insight_weekly / insight_monthly provider chain (the admin AI settings decide).
    Its AI spend is the book's (insights_service: a personal book's person, or the family book itself). Its week or
    month is the book's (book_zone: a family's insight is once per book, on its owner's clock)."""
    from insights_service import generate_weekly_insight, generate_monthly_insight

    tz = await book_zone(book_id)
    if insight_type == "monthly":
        return await generate_monthly_insight(book_id, tz=tz)
    return await generate_weekly_insight(book_id, tz=tz)


def _is_new_real_insight(insight: Optional[dict]) -> bool:
    """A freshly generated, non-placeholder insight: the only result that uses an allowance. A welcome
    placeholder, an older insight returned for a quiet period (is_reused) and an empty result do not."""
    return (_insight_has_content(insight) and not insight.get("is_placeholder")
            and not insight.get("is_reused"))


async def _insight_plan_user(book: Book) -> dict:
    """The user whose plan gates the weekly / monthly insights of `book` (and their translation).

    A personal book: the person (whose allowance generating or translating one also uses). A family book (ruling R10):
    the person asking with the family owner's effective plan, used only for the plan gates (the lock, translation,
    next_insight_at). Family insights never reserve or count against anyone's allowance (_generate_for,
    _translation_kwargs), are generated only while the owner's plan is paid, and a read-only family only shows what is
    stored (_read_only_family_insight).
    """
    if not book.is_family:
        return book.person
    return {**book.person, "subscription_type": await owner_plan(book.family["id"]),
            "subscription_expires_at": None}


async def _require_owner_under_cost_cap(book: Book, feature: str) -> None:
    """A family book's on-demand AI work (its insights and their translation) reserves nothing (R10) but stops at the
    owner's monthly AI cost cap, counting the owner's spend plus the book's own (R16), as the scheduled jobs do
    (insights_service._skip_user): PlanError plan_cost_cap (429)
    in the asker's language. The upgrade hint only when the asker is the owner (a member's upgrade wouldn't lift it).
    No owner account: nothing to check (such a family is read-only, refused before this)."""
    owner = await families_db.owner_user(book.family["id"])
    if owner is not None:
        await quota.require_under_cost_cap(owner, feature, lang=user_language(book.person),
                                           upgrade_hint=owner["_id"] == book.person["_id"], book_id=book.id)


async def _generate_for(book: Book, plan_user: dict, insight_type: str):
    """One on-demand insight of `book`. A personal book: _generate_counted on the person. A family book: never counted
    (R10); refused with family_read_only when the owner's plan isn't paid, plan_feature_locked when the owner's plan
    locks the insight type, and plan_cost_cap while the owner is over their monthly AI cost cap. The AI cost is
    recorded under the book. Refused first (FeaturePaused) while the reports switch is paused."""
    app_control.require_on("reports", user_language(book.person))
    if not book.is_family:
        return await _generate_counted(plan_user, insight_type, book.id)
    require_writable(book)
    quota.require_unlocked(plan_user, f"insight_{insight_type}")
    await _require_owner_under_cost_cap(book, f"insight_{insight_type}")
    return await _generate_insight(book.id, insight_type)


def _translation_kwargs(book: Book) -> dict:
    """_ensure_myanmar_translation options for `book`: a family insight's translation is never counted (R10), stops at
    the owner's cost cap, and its AI cost is recorded under the book."""
    if not book.is_family:
        return {}
    return {"counted": False, "cost_book_id": book.id,
            "before_call": lambda: _require_owner_under_cost_cap(book, "insight_translation")}


async def _read_only_family_insight(book: Book, insight_type: str, language: Optional[str]) -> InsightResponse:
    """GET /api/insights for a read-only family (R10): the stored insight (the latest real one rather than a welcome
    placeholder), never a new one; with nothing stored, family_read_only. English only (the owner's plan has lapsed)."""
    from insights_service import latest_valid_insight, _latest_real_insight

    insight = await latest_valid_insight(book.id, insight_type)
    if insight and insight.get("is_placeholder"):
        insight = await _latest_real_insight(book.id, insight_type) or insight
    if not _insight_has_content(insight):
        require_writable(book)  # raises family_read_only
    return _insight_response(insight, translation_locked=language == "mm", plan_translates=False)


async def _generate_counted(user: dict, insight_type: str, book_id: str):
    """One on-demand insight of book `book_id`, reserved on `user`'s plan first (a locked insight type, the hidden cost
    cap or a used-up allowance raise PlanError, which no handler may swallow) and counted only when the result is a new
    real insight.

    An included insight reserves nothing but is still refused at the cost cap. A placeholder, an older insight
    reused for a quiet period, an empty result or any failure gives the reservation back.
    """
    reservation = await quota.reserve(user, f"insight_{insight_type}")
    try:
        insight = await _generate_insight(book_id, insight_type)
    except BaseException:
        await quota.give_back(reservation)
        raise
    if _is_new_real_insight(insight):
        reservation.commit()
    else:
        await quota.give_back(reservation)
    return insight


def _translation_locked(user: dict) -> bool:
    """True when the user's plan does not include insight translation: Free never gets one (whatever the owner sets for
    it), and any plan whose insight_translation limit the owner locked."""
    plan = effective_plan(user)
    return plan == "free" or plan_store.limits(plan)["insight_translation"].mode == "locked"


def _needs_translation_call(insight: dict) -> bool:
    """True when showing the insight in Myanmar needs an AI call: no stored translation and not a welcome placeholder."""
    from insights_service import _is_placeholder_text

    if insight.get("content_mm"):
        return False
    flag = insight.get("is_placeholder")
    return not (flag or (flag is None and _is_placeholder_text(insight["content"])))


async def _ensure_myanmar_translation(insight: dict, user: dict, *, counted: bool = True,
                                      cost_book_id: Optional[str] = None,
                                      before_call: Optional[Callable[[], Awaitable[None]]] = None) -> dict:
    """Translate (and cache) content_mm if missing. Placeholders never hit the paid API and a stored translation costs
    nothing; only a real translation call is reserved on the user's plan (the cost cap applies) and counted.

    counted False (a family insight, R10): nothing is reserved or counted; `before_call` (awaited only when an AI call
    is needed) may refuse it instead (the owner's cost cap). cost_book_id: a family book, when the call's AI usage is
    the book's own (ai_usage.book_id) rather than the user's (the default)."""
    if not _needs_translation_call(insight):
        if insight.get("content_mm"):
            return insight
        # A welcome placeholder: the canned translation, no AI call and nothing to reserve.
        reservation = None
    elif counted:
        reservation = await quota.reserve(user, "insight_translation")  # PlanError: locked, cost cap, used up
    else:
        if before_call is not None:
            await before_call()  # PlanError: e.g. the family owner's cost cap
        reservation = None

    from insights_service import translate_insight_to_myanmar

    try:
        myanmar_content = await translate_insight_to_myanmar(
            insight["content"],
            user_id=None if cost_book_id else user["_id"],
            book_id=cost_book_id,
            # None (legacy docs without the flag) falls back to text detection
            is_placeholder=insight.get("is_placeholder"),
            names_from=insight.get("book_id"),
        )
        await insights_db.set_translation(insight["_id"], myanmar_content)
    except BaseException:
        if reservation:
            await quota.give_back(reservation)
        raise
    if reservation:
        reservation.commit()
    insight["content_mm"] = myanmar_content
    return insight


async def _translate_if_possible(insight: dict, user: dict, **options):
    """Myanmar for a Plus/Pro user: (insight, None) when translated or already stored. A plan refusal of the translation
    itself (the hidden cost cap, a used-up counted allowance) must not hide the English insight, which exists and costs
    nothing to show: it returns (insight, the limit error's detail) and the insight keeps its content_mm empty.
    `options`: see _ensure_myanmar_translation (_translation_kwargs)."""
    from insights_service import InsightAIError

    if app_control.is_paused("translation") and _needs_translation_call(insight):
        return insight, app_control.paused_detail("translation", user_language(user))
    try:
        return await _ensure_myanmar_translation(insight, user, **options), None
    except PlanError as e:
        return insight, e.detail()
    except InsightAIError as e:
        # No usable translation (every provider failed, or each changed a figure: insights_service
        # translation_problem). The English insight exists: show it, with a note, rather than failing the page.
        print(f"⚠️ Myanmar translation unavailable, showing English: {type(e).__name__}")
        return insight, {"code": "translation_failed", "feature": "insight_translation", "resets_at": None,
                         "upgrade_available": False,
                         "message": translate("insight_translation_failed_msg", user_language(user))}


def _insight_http_error(e: Exception, action: str) -> HTTPException:
    """
    Map an insight generation/translation failure to a client-safe HTTP error (never the
    raw exception text): the AI providers can't answer (out of credit, rate limited, down) -> 503;
    anything else -> 500. Never 429: that status is for the person's own allowance (PlanError).
    """
    from insights_service import InsightAIError, is_billing_error, is_rate_limit_error

    if is_billing_error(e):
        # Not transient and not the user's fault: make it obvious in the server logs.
        print(f"❌ AI provider refused for billing / out of credit while trying to {action}: {type(e).__name__}")
    if isinstance(e, InsightAIError) or is_billing_error(e) or is_rate_limit_error(e):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"The AI service is temporarily unavailable, so we couldn't {action}. Please try again later.",
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"Failed to {action}. Please try again later.",
    )


def _insight_has_content(insight: Optional[dict]) -> bool:
    content = (insight or {}).get("content")
    return isinstance(content, str) and bool(content.strip())


def _next_insight_at(user: dict, insight_type: str, book_tz: tzinfo) -> Optional[datetime]:
    """When the next insight of `insight_type` arrives for this user (UTC), or None when the type is locked for them.

    Plus and Pro: the book's next scheduled run on its clock `book_tz` (user_zones.book_zone; insight_schedule reads the
    same cron fields as the local-time jobs). A Free user's
    monthly insight is made on demand once a month, so the next one can be made at the start of next month (in their
    zone). The scheduler skips Free users, so there is no scheduled weekly insight to announce for them."""
    if quota.is_locked(user, f"insight_{insight_type}"):
        return None
    if effective_plan(user) == "free":
        return insight_schedule.next_on_demand_insight_at(user_zone(user)) if insight_type == "monthly" else None
    return insight_schedule.next_scheduled_insight_at(insight_type, book_tz)


def _insight_response(insight: dict, translation_locked: bool = False, plan_translates: bool = True,
                      translation_unavailable: Optional[dict] = None,
                      next_insight_at: Optional[datetime] = None) -> InsightResponse:
    """translation_locked: Myanmar was requested but the plan has no translation (reported to the app).
    translation_unavailable: Myanmar was requested, the plan has translation, but the translation was refused (cost cap,
    used-up allowance): the limit error's detail, else None. The English insight is still returned.
    next_insight_at: see _next_insight_at.
    plan_translates False: the plan has no translation at all, so a Myanmar text stored earlier (for example while the
    user was on Plus) is not handed out."""
    if not _insight_has_content(insight):
        # Never build a response from a legacy/empty document (content=None -> 500).
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Couldn't load your insight right now. Please try again later.",
        )
    return InsightResponse(
        id=insight["_id"],
        book_id=insight["book_id"],
        content=insight["content"],
        content_mm=insight.get("content_mm") if plan_translates else None,
        generated_at=insight["generated_at"],
        expires_at=insight.get("expires_at"),
        translation_locked=translation_locked,
        translation_unavailable=translation_unavailable,
        next_insight_at=next_insight_at,
        period_start=None if insight.get("is_placeholder") else (insight.get("week_start") or insight.get("month_start")),
        period_end=None if insight.get("is_placeholder") else (insight.get("week_end") or insight.get("month_end")),
        is_period_to_date=bool(insight.get("is_period_to_date")),
        is_placeholder=bool(insight.get("is_placeholder")),
    )


async def _free_monthly_insight(user: dict, latest: Optional[dict], book_id: str) -> dict:
    """The monthly insight a Free user sees: generated on demand, once per calendar month (the user's zone).

    - A real (non-placeholder) monthly insight generated this month, by this on-demand call or by the scheduler while
      the user was on a paid plan, is shown and nothing is counted.
    - Otherwise one insight is generated, covering the same period the scheduled monthly job would cover if it ran now
      (generate_monthly_insight is the job's own function). A real insight counts as the month's use; a welcome
      placeholder (no data yet) and an older insight reused for a quiet month do not.
    - A stored placeholder with still no data is not regenerated: the latest older real insight is shown if there is one.
    - If generation fails, the latest older insight is shown and nothing is counted; with nothing stored the error
      is surfaced, as for Plus and Pro.
    - If the month's use is gone or the hidden cost cap is reached, the latest older real insight is shown (200, nothing
      counted); with none stored the 429 PlanError is raised. An owner-locked insight is still a 403.
    `latest` is the newest stored insight. `book_id`: the user's personal book.
    """
    from insights_service import _latest_real_insight, book_has_insight_data

    tz = user_zone(user)
    real = await _latest_real_insight(book_id, "monthly")
    this_month = periods.period_start("month", datetime.now(UTC), tz)
    if (real and real.get("generated_at")
            and periods.period_start("month", as_utc(real["generated_at"]), tz) == this_month):
        return real
    if latest and latest.get("is_placeholder") and not await book_has_insight_data(book_id, "monthly", tz):
        return real or latest

    if app_control.is_paused("reports"):
        # Nothing new is made while reports are paused: an older stored insight is still shown; with none, the
        # FeaturePaused reaches the client.
        fallback = real or latest
        if _insight_has_content(fallback):
            return fallback
        app_control.require_on("reports", user_language(user))

    error: Optional[Exception] = None
    generated = None
    try:
        generated = await _generate_counted(user, "monthly", book_id)
    except PlanError as e:
        # Blocked from generating this month's insight (the month's use is gone, the hidden cost cap): an older real
        # insight costs nothing to show, so it is returned instead of the 429. With none stored the refusal stands.
        # A locked insight (the owner locked it for Free) stays a 403.
        if e.code in (LIMIT_REACHED, COST_CAP) and real:
            return real
        raise
    except Exception as e:  # AI down, rate limited, unusable answer: fall back to what is stored
        error = e
        print(f"⚠️ Generating the monthly insight for book {book_id} failed "
              f"({type(e).__name__}: {redact(str(e))}); falling back to the stored insight")
    if _insight_has_content(generated):
        return generated
    fallback = real or latest
    if _insight_has_content(fallback):
        return fallback
    # Nothing stored to show: surface the failure (503 / 500) as for any first generation.
    if error is not None:
        raise error
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Couldn't generate your monthly insight right now. Please try again later.",
    )


@app.get("/api/insights", response_model=InsightResponse)
async def get_insights(
    language: Optional[str] = Query(default="en", pattern="^(en|mm)$"),
    ai_provider: AIProvider = Query(default=AIProvider.OPENAI),
    insight_type: Optional[str] = Query(default="weekly", pattern="^(weekly|monthly)$"),
    book: Book = Depends(get_book)
):
    """Get latest AI-generated financial insights of the request's book.

    `ai_provider` (sent by old apps) is validated and ignored: the newest insight of any provider is shown.

    By plan: weekly insights are locked for Free (403). A Free user's monthly insight is generated on demand, once a
    month (see _free_monthly_insight). `language` is the display language asked for by this request (not the profile's):
    Myanmar is translated once and stored for Plus and Pro; Free is never translated and gets English with
    translation_locked true.

    A family book (R10): the owner's plan gates the insight and its translation (_insight_plan_user), nothing is ever
    counted against anyone, and a read-only family only shows what is stored (_read_only_family_insight).
    """
    if book.read_only:
        return await _read_only_family_insight(book, insight_type, language)
    plan_user = await _insight_plan_user(book)  # the person, or (family) the person with the owner's plan
    book_id = book.id
    if insight_type == "weekly":
        quota.require_unlocked(plan_user, "insight_weekly")  # outside the handlers below: a PlanError passes through
    plan_translates = not _translation_locked(plan_user)
    translation_locked = language == "mm" and not plan_translates
    try:
        from insights_service import latest_valid_insight, book_has_insight_data, _latest_real_insight

        # Legacy insights with content None / "" are treated as missing (skipped here).
        latest_insight = await latest_valid_insight(book_id, insight_type)

        if not book.is_family and effective_plan(plan_user) == "free" and insight_type == "monthly":
            # Free is never translated: English only, whatever language was asked for (no translation call).
            latest_insight = await _free_monthly_insight(plan_user, latest_insight, book_id)
            next_at = _next_insight_at(plan_user, insight_type, await book_zone(book_id))
            return _insight_response(latest_insight, translation_locked, plan_translates=False, next_insight_at=next_at)

        # A stored "welcome" placeholder is replaced once the user has real data (incl.
        # transactions in the current, incomplete period). If they don't, but they have
        # older REAL insights (e.g. a legacy placeholder stored over them after a quiet
        # week), the latest real insight is shown instead of the welcome text.
        if latest_insight and latest_insight.get("is_placeholder"):
            try:
                if await book_has_insight_data(book_id, insight_type, await book_zone(book_id)):
                    print(f"🔄 Replacing placeholder {insight_type} insight for book {book_id} (book now has data)")
                    regenerated = None
                    try:
                        regenerated = await _generate_for(book, plan_user, insight_type)
                    except Exception as gen_error:
                        # AI down / rate limited / the cost cap reached (a PlanError): something stored is still
                        # worth showing, and nothing was generated.
                        print(f"⚠️ Regenerating {insight_type} insight for book {book_id} failed "
                              f"({type(gen_error).__name__}: {gen_error}); falling back to the stored insight")
                    if _insight_has_content(regenerated):
                        latest_insight = regenerated
                    else:
                        latest_real = await _latest_real_insight(book_id, insight_type)
                        if latest_real:
                            latest_insight = latest_real
                        # else: keep showing the stored placeholder
                else:
                    latest_real = await _latest_real_insight(book_id, insight_type)
                    if latest_real:
                        latest_insight = latest_real
            except Exception as refresh_error:
                print(f"⚠️ Placeholder refresh failed for book {book_id} "
                      f"({type(refresh_error).__name__}: {refresh_error}); showing the stored placeholder")

        if not latest_insight:
            # Nothing stored at all: generation errors are surfaced (503/500).
            print(f"🔄 No {insight_type} insight found, generating the first one for book {book_id}")
            latest_insight = await _generate_for(book, plan_user, insight_type)
            if not _insight_has_content(latest_insight):
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"Couldn't generate your {insight_type} insight right now. Please try again later.",
                )

        translation_unavailable = None
        if language == "mm" and plan_translates:
            latest_insight, translation_unavailable = await _translate_if_possible(
                latest_insight, plan_user, **_translation_kwargs(book))

        return _insight_response(latest_insight, translation_locked, plan_translates, translation_unavailable,
                                 _next_insight_at(plan_user, insight_type, await book_zone(book_id)))

    except (HTTPException, PlanError):
        raise
    except Exception as e:
        print(f"❌ Error getting insights: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        raise _insight_http_error(e, "get your insights")

@app.delete("/api/insights")
async def delete_insights(
    ai_provider: Optional[AIProvider] = Query(default=None),
    insight_type: Optional[str] = Query(default=None, pattern="^(weekly|monthly)$"),
    book: Book = Depends(get_book)
):
    """Delete the request's book's cached insights (not in a read-only family; a family's are shared, so only its
    owner and admins delete them: 403 not_allowed for a member).

    `ai_provider` (sent by old apps) is validated and ignored: reads show the newest insight of any
    provider, so clearing only one provider's rows would leave another provider's insight on screen.
    """
    require_writable(book)
    require_admin(book)
    try:
        deleted = await insights_db.delete_for_user(book.id, None, insight_type)

        type_msg = f" {insight_type}" if insight_type else ""
        return {"message": f"Deleted {deleted}{type_msg} insights", "deleted_count": deleted}
    except Exception as e:
        print(f"Error deleting insights: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to delete insights")


@app.post("/api/insights/regenerate", response_model=InsightResponse)
async def regenerate_insights(
    language: Optional[str] = Query(default="en", pattern="^(en|mm)$"),
    ai_provider: AIProvider = Query(default=AIProvider.OPENAI),
    insight_type: Optional[str] = Query(default="weekly", pattern="^(weekly|monthly)$"),
    book: Book = Depends(get_book)
):
    """Force regenerate the request's book's insights (admin/testing purpose). `ai_provider` (sent by old apps) is
    validated and ignored.

    Locked for Free (403, whatever the type; the person's own plan): regenerating is a paid-plan action. Plus and Pro
    are refused at the hidden cost cap. `language` is the display language of this request (see GET /api/insights).
    A family book (R10): family_read_only while the owner's plan isn't paid; the person asking must still be on Plus or
    Pro; the owner's plan gates the type and the translation; nothing is counted against anyone. The family's insights
    are shared, so only its owner and admins regenerate them (403 not_allowed for a member).
    """
    # Outside the handlers below: an HTTPException / PlanError passes through
    app_control.require_on("reports", user_language(book.person))
    require_writable(book)  # a read-only family never generates
    require_admin(book)
    ensure_paid(book.person)  # feature None: the refusal reads "only on Plus and Pro" (Free does include a monthly insight)
    plan_user = await _insight_plan_user(book)
    plan_translates = not _translation_locked(plan_user)
    translation_locked = language == "mm" and not plan_translates
    try:
        print(f"🔄 Force regenerating {insight_type} insights for book {book.id}")

        new_insight = await _generate_for(book, plan_user, insight_type)

        if not _insight_has_content(new_insight):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Couldn't regenerate your {insight_type} insight right now. Please try again later.",
            )

        translation_unavailable = None
        if language == "mm" and plan_translates:
            new_insight, translation_unavailable = await _translate_if_possible(
                new_insight, plan_user, **_translation_kwargs(book))

        print(f"✅ {insight_type.title()} insights regenerated successfully ({new_insight.get('ai_provider')})")
        return _insight_response(new_insight, translation_locked, plan_translates, translation_unavailable,
                                 _next_insight_at(plan_user, insight_type, await book_zone(book.id)))
    except (HTTPException, PlanError):
        raise
    except Exception as e:
        print(f"❌ Error regenerating insights: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        raise _insight_http_error(e, "regenerate your insights")


@app.post("/api/insights/translate-myanmar")
async def translate_insights_to_myanmar(
    ai_provider: AIProvider = Query(default=AIProvider.OPENAI),
    insight_type: Optional[str] = Query(default="weekly", pattern="^(weekly|monthly)$"),
    book: Book = Depends(get_book)
):
    """Translate the request's book's latest weekly or monthly insight to Myanmar.

    `ai_provider` (sent by old apps) is validated and ignored: the newest insight of any provider is
    translated on the insight_translation provider chain. Locked for Free (403); Plus and Pro are refused at the hidden
    cost cap when a translation call is needed.

    A family book (R10): family_read_only while the owner's plan isn't paid; otherwise the owner's plan decides whether
    translation is included, and nothing is counted against anyone.
    """
    # Outside the handlers below: an HTTPException / PlanError passes through
    app_control.require_on("translation", user_language(book.person))
    require_writable(book)
    plan_user = await _insight_plan_user(book)  # the person, or (family) the person with the owner's plan
    ensure_paid(plan_user, "insight_translation")
    quota.require_unlocked(plan_user, "insight_translation")
    try:
        from insights_service import latest_valid_insight

        # Legacy insights without content can't be translated: skipped.
        insight = await latest_valid_insight(book.id, insight_type)

        if not insight:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No {insight_type} insights found to translate")

        if insight.get("content_mm"):
            return {"message": "Myanmar translation already exists", "already_translated": True}

        print(f"🔄 Translating {insight_type} insights to Myanmar for book {book.id}")
        await _ensure_myanmar_translation(insight, plan_user, **_translation_kwargs(book))

        return {"message": "Translation completed successfully", "already_translated": False}

    except (HTTPException, PlanError):
        raise
    except Exception as e:
        print(f"❌ Translation error: {type(e).__name__}: {e}")
        raise _insight_http_error(e, "translate your insights")




@app.post("/api/insights/generate-weekly")
async def manually_generate_weekly_insights(
    book: Book = Depends(get_book)
):
    """Manually trigger weekly insights generation for the request's book (once, on the insight_weekly chain).

    Locked for Free (403; the person's own plan); Plus and Pro are refused at the hidden cost cap. A family book (R10):
    family_read_only while the owner's plan isn't paid; the owner's plan gates the type; nothing is counted."""
    # Outside the handlers below: an HTTPException / PlanError passes through (and the handlers below would turn a
    # FeaturePaused from _generate_for into an "error" outcome, so the switch is checked here first)
    app_control.require_on("reports", user_language(book.person))
    require_writable(book)
    ensure_paid(book.person, "insight_weekly")
    plan_user = await _insight_plan_user(book)
    if book.is_family:
        quota.require_unlocked(plan_user, "insight_weekly")
    try:
        from insights_service import is_rate_limit_error

        # Same shape as before ({provider: outcome}), keyed by the provider that answered, or by the
        # feature's main provider when nothing was generated.
        provider = ai_provider_settings.resolve("insight_weekly").main.provider
        try:
            insight = await _generate_for(book, plan_user, "weekly")
            outcome = "success" if insight else "failed"
            provider = (insight or {}).get("ai_provider") or provider
        except PlanError:
            raise
        except Exception as e:
            print(f"❌ Manual weekly insight failed: {type(e).__name__}: {redact(str(e))}")
            # No raw exception text in the response.
            outcome = "rate_limited" if is_rate_limit_error(e) else "error"
        results = {provider: outcome}

        return {
            "message": "Weekly insights generation completed",
            "results": results
        }

    except PlanError:
        raise
    except Exception as e:
        print(f"Error in manual weekly generation: {redact(str(e))}")
        raise _insight_http_error(e, "generate weekly insights")



# ==================== NOTIFICATIONS ====================


@app.post("/api/auth/update-fcm-token")
async def update_fcm_token(
    payload: FcmTokenUpdate,
    current_user: dict = Depends(get_current_user),
    session_expires_at: datetime = Depends(get_token_expiry),
):
    """Register this device's FCM token for the current user (body: {"fcm_token": "...", "previous_token": "..."}).

    The device gets the user's pushes until the sign-in token this request was made with expires."""
    try:
        user_id = current_user["_id"]
        # A device token belongs to exactly one account: registering moves it from any other user, so a shared
        # device never receives another account's pushes.
        released = await devices_db.register(user_id, payload.fcm_token, payload.previous_token, session_expires_at,
                                             datetime.now(UTC))
        if released:
            print(f"🔁 FCM token detached from {released} other user(s)")
        return {"message": "FCM token updated successfully"}
    except Exception as e:
        print(f"Error updating FCM token: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update FCM token")


@app.delete("/api/auth/fcm-token")
async def delete_fcm_token(payload: FcmTokenRemove, current_user: dict = Depends(get_current_user)):
    """Unregister this device on logout (body: {"fcm_token": "..."}): removes the token's row only if it is the
    current user's, and answers 200 either way, so a retry is harmless."""
    try:
        await devices_db.remove(current_user["_id"], payload.fcm_token)
        return {"message": "FCM token removed successfully"}
    except Exception as e:
        print(f"Error removing FCM token: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to remove FCM token")


def _preferences_response(prefs_doc: dict, user: dict) -> NotificationPreferencesResponse:
    at = user.get("daily_reminder_time")
    return NotificationPreferencesResponse(
        user_id=prefs_doc["user_id"],
        preferences=NotificationPreferences(**prefs_doc["preferences"]),
        updated_at=prefs_doc["updated_at"],
        daily_reminder_time=at.strftime("%H:%M") if at is not None else None
    )


@app.get("/api/notifications/preferences", response_model=NotificationPreferencesResponse)
async def get_notification_preferences(current_user: dict = Depends(get_current_user)):
    """Get user's notification preferences"""
    try:
        prefs_doc = await prefs_db.get_or_create(
            current_user["_id"], NotificationPreferences().dict(), datetime.now(UTC)
        )

        return _preferences_response(prefs_doc, current_user)
    except Exception as e:
        print(f"Error getting notification preferences: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to get notification preferences")


@app.put("/api/notifications/preferences", response_model=NotificationPreferencesResponse)
async def update_notification_preferences(
    update_data: NotificationPreferencesUpdate,
    current_user: dict = Depends(get_current_user)
):
    """Update user's notification preferences, and the time of their daily reminder when it is sent (null: off)"""
    try:
        now = datetime.now(UTC)
        async with db_transaction():  # both or neither
            # One atomic upsert: the changes are merged into the stored map in the database,
            # so two quick toggles can't overwrite each other.
            updated_doc = await prefs_db.merge(
                current_user["_id"], NotificationPreferences().dict(), dict(update_data.preferences), now
            )
            if "daily_reminder_time" in update_data.model_fields_set:
                at = update_data.daily_reminder_time
                await users_db.set_daily_reminder(current_user["_id"], time.fromisoformat(at) if at else None, now)

        return _preferences_response(updated_doc, await users_db.get_user(current_user["_id"]) or current_user)
    except Exception as e:
        print(f"Error updating notification preferences: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update notification preferences")


@app.post("/api/notifications/preferences/reset")
async def reset_notification_preferences(current_user: dict = Depends(get_current_user)):
    """Reset notification preferences to default (all enabled, and no daily reminder)"""
    try:
        now = datetime.now(UTC)
        default_prefs = NotificationPreferences()

        async with db_transaction():
            await prefs_db.reset(current_user["_id"], default_prefs.dict(), now)
            await users_db.set_daily_reminder(current_user["_id"], None, now)

        return {"message": "Notification preferences reset to default", "preferences": default_prefs.dict(),
                "daily_reminder_time": None}
    except Exception as e:
        print(f"Error resetting notification preferences: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to reset notification preferences")

@app.get("/api/notifications", response_model=List[NotificationResponse])
async def get_notifications(
    current_user: dict = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=100),
    unread_only: bool = Query(default=False)
):
    """Get user notifications"""
    try:
        notifications = await notifications_db.list_for_user(current_user["_id"], unread_only, limit)

        # A category-keyed notice stores a category id (its dedupe key); clients get the current English name as its label
        index = None
        if any(n.get("category_id") for n in notifications):
            index = await load_category_index()

        results = []
        for n in notifications:
            try:
                results.append(NotificationResponse(
                    id=n["_id"],
                    user_id=n["user_id"],
                    # Unknown/legacy types are mapped to a generic system type instead of 500ing
                    type=parse_notification_type(n.get("type")),
                    title=n.get("title") or "",
                    message=n.get("message") or "",
                    subject_id=n.get("subject_id"),
                    label=shown_label(index, n) if index is not None else n.get("label"),
                    category_id=n.get("category_id"),
                    currency=n.get("currency"),
                    created_at=n["created_at"],
                    is_read=bool(n.get("is_read", False)),
                    extra={"book": "family"} if n.get("book_kind") == "family" else None,
                ))
            except Exception as item_error:
                # One malformed document must not break the whole list
                print(f"⚠️ Skipping malformed notification {n.get('_id')}: {item_error}")
        return results
    except Exception as e:
        print(f"Error fetching notifications: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to fetch notifications")


@app.post("/api/notifications/{notification_id}/mark-read")
async def mark_notification_read(
    notification_id: str = Path(...),
    current_user: dict = Depends(get_current_user)
):
    """Mark a notification as read (idempotent: already-read returns 200)"""
    try:
        if await notifications_db.mark_read(current_user["_id"], notification_id) == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")

        return {"message": "Notification marked as read"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error marking notification read: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to mark notification as read")


@app.post("/api/notifications/mark-all-read")
async def mark_all_notifications_read(current_user: dict = Depends(get_current_user)):
    """Mark all notifications as read"""
    try:
        count = await notifications_db.mark_all_read(current_user["_id"])

        return {"message": f"Marked {count} notifications as read", "count": count}
    except Exception as e:
        print(f"Error marking all notifications read: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to mark notifications as read")


@app.delete("/api/notifications/{notification_id}")
async def delete_notification(
    notification_id: str = Path(...),
    current_user: dict = Depends(get_current_user)
):
    """Delete a notification"""
    try:
        if await notifications_db.delete_notification(current_user["_id"], notification_id) == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")

        return {"message": "Notification deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error deleting notification: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to delete notification")


@app.get("/api/notifications/unread-count")
async def get_unread_count(current_user: dict = Depends(get_current_user)):
    """Get count of unread notifications"""
    try:
        count = await notifications_db.unread_count(current_user["_id"])

        return {"unread_count": count}
    except Exception as e:
        print(f"Error getting unread count: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to get unread count")


@app.post("/api/notifications/analyze-spending")
async def analyze_spending_patterns(book: Book = Depends(get_book)):
    """Manually trigger unusual spending analysis of the request's book"""
    try:
        await analyze_unusual_spending(book.id)
        return {"message": "Spending analysis completed"}
    except Exception as e:
        print(f"Error analyzing spending: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to analyze spending"
        )



# ==================== ROOT ====================

@app.get("/")
async def root():
    return {"message": "Toe Pwar API with AI Assistant is running"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)