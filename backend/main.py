"""FastAPI application entry point."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai.config import ai_settings
from backend.api.auth import router as auth_router
from backend.api.chat import router as chat_router
from backend.api.conversations import router as conversations_router
from backend.api.dev import router as dev_router
from backend.api.health import router as health_router
from backend.conversations.runtime import check_worker_readiness, startup_maintenance
from backend.conversations.worker import run_worker_loop
from backend.core.config import Settings, settings
from backend.startup_llm import check_llm_startup
from database.session import session_scope

logger = logging.getLogger(__name__)

WORKER_POLL_SECONDS = 1.0
WORKER_STOP_TIMEOUT_SECONDS = 5.0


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


def create_app(active_settings: Settings | None = None) -> FastAPI:
    """Build the API. ``APP_ENV=development`` also mounts the playground API."""

    active = active_settings or settings

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        check_llm_startup(active.app_env, ai_settings)
        _run_startup_maintenance(active)
        _start_worker(app, active)
        try:
            yield
        finally:
            _stop_worker(app)

    app = FastAPI(
        title="AI Sales & Customer Operations Agent",
        lifespan=lifespan,
    )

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
    app.include_router(chat_router, prefix="/api")
    app.include_router(conversations_router, prefix="/api")
    if active.app_env == "development":
        app.include_router(dev_router, prefix="/api")

    return app


app = create_app()

__all__ = ["app", "create_app"]
