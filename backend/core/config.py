"""Application settings loaded from the root ``.env`` when present."""

from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Phase 0 settings.

    Only ``DATABASE_URL`` and ``FRONTEND_ORIGIN`` have defaults (values from
    ``.env.example``). Every other variable in ``.env.example`` is optional and
    must not be required at startup.
    """

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///database/storage/app.db"
    frontend_origin: str = "http://localhost:3000"

    # Development-only tools (the playground API) are mounted only when this is
    # exactly "development". Production is the safe default.
    app_env: str = "production"

    # Phase 1. No default on purpose: the knowledge importer must fail loudly
    # when the value is missing (SID 5.5 / Open Item 7).
    knowledge_context_max_chars: int | None = None

    # Phase 2. Decided when the phase starts; no invented defaults.
    auto_resolve_hours: int | None = None
    reopen_window_hours: int | None = None
    business_hours_text: str | None = None
    ai_job_max_attempts: int | None = None

    # Phase 1 seed script only. Never commit real values.
    seed_owner_email: str | None = None
    seed_owner_password: str | None = None
    seed_owner_name: str | None = None

    # Phase 4. Signs the staff session cookie (itsdangerous). No default:
    # auth is disabled with a 503 until the operator sets it.
    session_secret: str | None = None
    # Empty means "derive from APP_ENV": the cookie is Secure unless APP_ENV is
    # exactly "development" (where the demo is served over plain http).
    session_cookie_secure: bool | None = None

    # Phase 5 (website chat). Defaults chosen at phase start (SID 7.2).
    chat_max_message_chars: int = 2000
    chat_max_messages_per_hour: int = 30
    chat_sessions_per_ip_per_hour: int = 10
    widget_allowed_origins: str | None = None

    # Telegram channel. Bot token from @BotFather. Ingress is long polling.
    telegram_bot_token: str | None = None

    @field_validator(
        "auto_resolve_hours",
        "reopen_window_hours",
        "ai_job_max_attempts",
        "knowledge_context_max_chars",
        "session_cookie_secure",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value):
        if value == "":
            return None
        return value


settings = Settings()

__all__ = ["Settings", "settings"]
