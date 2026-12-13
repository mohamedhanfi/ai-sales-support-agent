"""FastAPI application entry point."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

# Configure logging to ensure we see startup messages
logging.basicConfig(
    level=logging.INFO,
    format='%(levelname)s:     %(message)s'
)

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ai.config import ai_settings
from backend.api.analytics import router as analytics_router
from backend.api.auth import router as auth_router
from backend.api.chat import router as chat_router
from backend.api.conversations import router as conversations_router
from backend.api.dev import router as dev_router
from backend.api.health import router as health_router
from backend.channels.telegram import router as telegram_router
from backend.channels.telegram import start_telegram_polling
from backend.conversations.auto_resolve import run_auto_resolve_loop
from backend.conversations.runtime import check_worker_readiness, startup_maintenance
from backend.conversations.worker import run_worker_loop
from backend.core.config import Settings, settings
from backend.startup_llm import check_llm_startup
from database.session import session_scope

logger = logging.getLogger(__name__)

WORKER_POLL_SECONDS = 1.0
WORKER_STOP_TIMEOUT_SECONDS = 5.0
AUTO_RESOLVE_POLL_SECONDS = 300.0


def add_error_handlers(app: FastAPI) -> None:
    """Return a stable JSON error instead of leaking internals to a client.

    The full traceback goes to the server log; the response carries only a
    generic message. The path (never the query string) is logged so staff can
    find the failure without exposing chat tokens.
    """

    @app.exception_handler(Exception)
    async def unhandled_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception(
            "Unhandled error on %s %s", request.method, request.url.path
        )
        return JSONResponse(
            status_code=500, content={"detail": "Internal server error"}
        )


def _run_startup_maintenance(active: Settings) -> None:
    """Recover interrupted jobs and messages before the worker starts."""

    try:
        with session_scope() as session:
            jobs, messages = startup_maintenance(session, backend=active)
    except Exception:  # noqa: BLE001 - the API must still boot without a DB
        logger.exception("Startup maintenance failed")
        return
    if jobs or messages:
        logger.info(
            "Startup recovery: %d job(s) requeued, %d message(s) marked failed",
            jobs,
            messages,
        )


def _start_worker(app: FastAPI, active: Settings) -> None:
    readiness = check_worker_readiness(active, ai_settings)
    if not readiness.ready:
        logger.warning(
            "AI worker not started; missing settings: %s",
            ", ".join(readiness.missing),
        )
        return

    stop_event = threading.Event()
    thread = threading.Thread(
        target=run_worker_loop,
        kwargs={
            "stop_event": stop_event,
            "settings": ai_settings,
            "poll_seconds": WORKER_POLL_SECONDS,
        },
        name="ai-worker",
        daemon=True,
    )
    thread.start()
    app.state.worker_stop = stop_event
    app.state.worker_thread = thread
    logger.info("AI worker started")


def _stop_worker(app: FastAPI) -> None:
    stop_event = getattr(app.state, "worker_stop", None)
    thread = getattr(app.state, "worker_thread", None)
    if stop_event is None or thread is None:
        return
    stop_event.set()
    thread.join(timeout=WORKER_STOP_TIMEOUT_SECONDS)


def _start_auto_resolve(app: FastAPI, active: Settings) -> None:
    """Start the inactive-conversation loop when the window is configured."""

    hours = active.auto_resolve_hours
    if not hours or hours <= 0:
        return

    stop_event = threading.Event()
    thread = threading.Thread(
        target=run_auto_resolve_loop,
        kwargs={
            "stop_event": stop_event,
            "auto_resolve_hours": int(hours),
            "poll_seconds": AUTO_RESOLVE_POLL_SECONDS,
        },
        name="auto-resolve",
        daemon=True,
    )
    thread.start()
    app.state.auto_resolve_stop = stop_event
    app.state.auto_resolve_thread = thread
    logger.info("Auto-resolve loop started (%s hours)", hours)


def _stop_auto_resolve(app: FastAPI) -> None:
    stop_event = getattr(app.state, "auto_resolve_stop", None)
    thread = getattr(app.state, "auto_resolve_thread", None)
    if stop_event is None or thread is None:
        return
    stop_event.set()
    thread.join(timeout=WORKER_STOP_TIMEOUT_SECONDS)


def _start_telegram_polling(app: FastAPI, active: Settings) -> None:
    """Start Telegram polling thread when token is configured."""

    if not active.telegram_bot_token:
        logger.info("Telegram: no token configured, skipping polling")
        return

    stop_event = threading.Event()
    thread = threading.Thread(
        target=start_telegram_polling,
        kwargs={"stop_event": stop_event},
        name="telegram-polling",
        daemon=True,
    )
    thread.start()
    app.state.telegram_stop = stop_event
    app.state.telegram_thread = thread
    logger.info("Telegram polling started")


def _stop_telegram_polling(app: FastAPI) -> None:
    stop_event = getattr(app.state, "telegram_stop", None)
    thread = getattr(app.state, "telegram_thread", None)
    if stop_event is None or thread is None:
        return
    stop_event.set()
    thread.join(timeout=WORKER_STOP_TIMEOUT_SECONDS)


def create_app(active_settings: Settings | None = None) -> FastAPI:
    """Build the API. ``APP_ENV=development`` also mounts the playground API."""

    active = active_settings or settings

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        check_llm_startup(active.app_env, ai_settings)
        _run_startup_maintenance(active)
        _start_worker(app, active)
        _start_auto_resolve(app, active)
        _start_telegram_polling(app, active)
        try:
            yield
        finally:
            _stop_telegram_polling(app)
            _stop_auto_resolve(app)
            _stop_worker(app)

    app = FastAPI(
        title="AI Sales & Customer Operations Agent",
        lifespan=lifespan,
    )
    add_error_handlers(app)

    # Allow the configured origin plus any localhost/private-network origin so
    # the dashboard works when opened from another device on the LAN (dev only).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[active.frontend_origin],
        allow_origin_regex=(
            r"http://(localhost|127\.0\.0\.1|"
            r"192\.168\.\d{1,3}\.\d{1,3}|"
            r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
            r"172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})"
            r"(:\d+)?"
        ),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Content-Security-Policy", "frame-ancestors 'self'"
        )
        return response

    app.include_router(health_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(analytics_router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(conversations_router, prefix="/api")
    app.include_router(telegram_router, prefix="/api")
    if active.app_env == "development":
        app.include_router(dev_router, prefix="/api")

    return app


app = create_app()

__all__ = ["add_error_handlers", "app", "create_app"]
