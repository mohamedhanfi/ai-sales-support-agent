"""FastAPI application entry point."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.conversations import router as conversations_router
from backend.api.health import router as health_router
from backend.core.config import settings

app = FastAPI(title="AI Sales & Customer Operations Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")

__all__ = ["app"]
