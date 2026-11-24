"""One-shot LLM validation at API startup (SID 5.9, 5.10, 12.5).

The check runs once outside ``APP_ENV=test``. A healthy primary continues
silently; a failed primary with a working fallback logs one clear warning and
continues; a failed primary without a usable fallback fails startup loudly with
the provider's message. ``LLM_STARTUP_CHECK=off`` skips the network calls for
offline development.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from ai.config import AISettings
from ai.model_check import (
    ModelProbe,
    probe_configured_model,
    probe_fallback_model,
)

logger = logging.getLogger(__name__)

Probe = Callable[[AISettings], ModelProbe | None]


def check_llm_startup(
    app_env: str,
    settings: AISettings,
    *,
    primary_probe: Probe = probe_configured_model,
    fallback_probe: Probe = probe_fallback_model,
) -> None:
    """Apply the startup rules; raise when no model can answer."""

    if app_env == "test":
        return
    if (settings.llm_startup_check or "on").strip().lower() == "off":
        logger.info("LLM startup check skipped (LLM_STARTUP_CHECK=off)")
        return

    primary = primary_probe(settings)
    if primary is None:
        logger.info(
            "LLM startup check skipped; the primary provider is not configured"
        )
        return
    if primary.ok:
        logger.info(
            "LLM startup check passed: provider=%s model=%s latency_ms=%d",
            primary.provider,
            primary.model,
            primary.latency_ms,
        )
        return

    fallback = fallback_probe(settings)
    if fallback is not None and fallback.ok:
        logger.warning(
            "Primary LLM %s/%s failed (%s); fallback %s/%s answered, "
            "continuing",
            primary.provider,
            primary.model,
            primary.error,
            fallback.provider,
            fallback.model,
        )
        return

    if fallback is None:
        fallback_detail = (
            "no fallback configured "
            "(LLM_FALLBACK_PROVIDER/LLM_FALLBACK_MODEL)"
        )
    else:
        fallback_detail = (
            f"fallback {fallback.provider}/{fallback.model} also failed: "
            f"{fallback.error}"
        )
    raise RuntimeError(
        "LLM startup check failed: "
        f"primary {primary.provider}/{primary.model}: {primary.error}; "
        f"{fallback_detail}"
    )


__all__ = ["check_llm_startup"]
