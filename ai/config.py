"""Phase 3 settings (SID 12.5).

Supports two LLM providers: OpenRouter and Google Gemini.
Only one provider's variables are required at a time; the service fails
loudly when the selected provider's values are missing.

Values are intentionally optional here: the service fails loudly with a clear
configuration error when a required value is missing. Do not invent defaults
for values the SID marks as decided when the phase starts.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]


class AISettings(BaseSettings):
    """Phase 3 AI settings.

    ``ai_provider`` selects which provider to use: ``openrouter`` or ``gemini``.
    Only the selected provider's credentials are required.
    """

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Provider selection ---
    ai_provider: str = "openrouter"

    # --- OpenRouter ---
    openrouter_api_key: str | None = None
    openrouter_base_url: str | None = None
    openrouter_model: str | None = None

    # --- Google Gemini ---
    gemini_api_key: str | None = None
    gemini_base_url: str | None = None
    gemini_model: str | None = None

    # --- Shared ---
    llm_timeout_seconds: float | None = None
    llm_max_calls_per_day: int | None = None
    history_message_limit: int | None = None
    llm_max_tool_rounds: int | None = None

    @field_validator(
        "llm_timeout_seconds",
        "llm_max_calls_per_day",
        "history_message_limit",
        "llm_max_tool_rounds",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value):
        if value == "":
            return None
        return value


ai_settings = AISettings()

__all__ = ["AISettings", "REPO_ROOT", "ai_settings"]
