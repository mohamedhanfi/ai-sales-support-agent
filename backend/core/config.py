"""Application settings loaded from the root ``.env`` when present."""

from __future__ import annotations

from pathlib import Path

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


settings = Settings()

__all__ = ["Settings", "settings"]
