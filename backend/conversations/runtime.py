"""Worker startup rules (SID 4.4, 12.5).

The AI worker starts with the API process only when every value it needs is
configured. Otherwise the app logs one clear warning naming the missing
variables and keeps serving the API; no job is consumed.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from ai.config import AISettings, ai_settings
from backend.conversations.delivery import fail_interrupted_queued_messages
from backend.conversations.jobs import recover_stuck_jobs
from backend.core.config import Settings, settings as backend_settings

# Phase 2 values the worker and startup recovery use.
PHASE2_REQUIREMENTS = (
    ("AUTO_RESOLVE_HOURS", "auto_resolve_hours"),
    ("REOPEN_WINDOW_HOURS", "reopen_window_hours"),
    ("BUSINESS_HOURS_TEXT", "business_hours_text"),
    ("AI_JOB_MAX_ATTEMPTS", "ai_job_max_attempts"),
)

# Phase 3 shared values (used by both providers).
PHASE3_SHARED_REQUIREMENTS = (
    ("LLM_TIMEOUT_SECONDS", "llm_timeout_seconds"),
    ("LLM_MAX_CALLS_PER_DAY", "llm_max_calls_per_day"),
    ("LLM_MAX_TOOL_ROUNDS", "llm_max_tool_rounds"),
    ("HISTORY_MESSAGE_LIMIT", "history_message_limit"),
)

# Phase 3 OpenRouter values.
PHASE3_OPENROUTER_REQUIREMENTS = (
    ("OPENROUTER_API_KEY", "openrouter_api_key"),
    ("OPENROUTER_BASE_URL", "openrouter_base_url"),
    ("OPENROUTER_MODEL", "openrouter_model"),
)

# Phase 3 SovereignEG values (OpenAI-compatible; Egypt-hosted).
PHASE3_SOVEREIGNEG_REQUIREMENTS = (
    ("SOVEREIGNEG_API_KEY", "sovereigneg_api_key"),
    ("SOVEREIGNEG_MODEL", "sovereigneg_model"),
)

# Phase 3 Google Gemini values.
PHASE3_GEMINI_REQUIREMENTS = (
    ("GEMINI_API_KEY", "gemini_api_key"),
    ("GEMINI_BASE_URL", "gemini_base_url"),
    ("GEMINI_MODEL", "gemini_model"),
)


@dataclass(frozen=True)
class WorkerReadiness:
    """Whether the API should start the worker, and why not."""

    missing: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return not self.missing


def missing_worker_settings(
    backend: Settings | None = None,
    ai: AISettings | None = None,
) -> list[str]:
    """Return the names of unset variables required by the worker."""

    backend_values = backend or backend_settings
    ai_values = ai or ai_settings
    missing: list[str] = []
    for name, attribute in PHASE2_REQUIREMENTS:
        if getattr(backend_values, attribute, None) in (None, ""):
            missing.append(name)
    for name, attribute in PHASE3_SHARED_REQUIREMENTS:
        if getattr(ai_values, attribute, None) in (None, ""):
            missing.append(name)
    provider = ai_values.ai_provider or "openrouter"
    if provider == "gemini":
        for name, attribute in PHASE3_GEMINI_REQUIREMENTS:
            if getattr(ai_values, attribute, None) in (None, ""):
                missing.append(name)
    elif provider == "sovereigneg":
        for name, attribute in PHASE3_SOVEREIGNEG_REQUIREMENTS:
            if getattr(ai_values, attribute, None) in (None, ""):
                missing.append(name)
    else:
        for name, attribute in PHASE3_OPENROUTER_REQUIREMENTS:
            if getattr(ai_values, attribute, None) in (None, ""):
                missing.append(name)
    return missing


def check_worker_readiness(
    backend: Settings | None = None,
    ai: AISettings | None = None,
) -> WorkerReadiness:
    return WorkerReadiness(missing=tuple(missing_worker_settings(backend, ai)))


def startup_maintenance(
    session: Session,
    *,
    backend: Settings | None = None,
) -> tuple[int, int]:
    """Run the startup recovery rules and return ``(jobs, messages)``.

    * stuck ``processing`` jobs return to ``pending`` (or ``failed`` when they
      exhausted ``AI_JOB_MAX_ATTEMPTS``);
    * unfinished external-channel messages (Telegram/WhatsApp) left by a
      restart become ``failed`` so staff can see them in the Inbox.
    """

    active = backend or backend_settings
    recovered = 0
    if active.ai_job_max_attempts:
        recovered = recover_stuck_jobs(
            session,
            max_attempts=int(active.ai_job_max_attempts),
        )
    failed_messages = fail_interrupted_queued_messages(session)
    return recovered, failed_messages


__all__ = [
    "PHASE2_REQUIREMENTS",
    "PHASE3_SHARED_REQUIREMENTS",
    "PHASE3_OPENROUTER_REQUIREMENTS",
    "PHASE3_SOVEREIGNEG_REQUIREMENTS",
    "PHASE3_GEMINI_REQUIREMENTS",
    "WorkerReadiness",
    "check_worker_readiness",
    "missing_worker_settings",
    "startup_maintenance",
]
