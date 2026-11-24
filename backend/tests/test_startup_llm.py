"""Startup LLM validation rules (SID 12.5)."""

from __future__ import annotations

import logging

import pytest

from ai.config import AISettings
from ai.model_check import ModelProbe
from backend.startup_llm import check_llm_startup


def settings(**overrides) -> AISettings:
    values = {"_env_file": None, "llm_startup_check": "on"}
    values.update(overrides)
    return AISettings(**values)


def probe(
    ok: bool,
    *,
    provider: str = "gemini",
    model: str = "gemini-3.5-flash-lite",
    error: str | None = None,
) -> ModelProbe:
    return ModelProbe(
        provider=provider,
        model=model,
        ok=ok,
        text_ok=ok,
        tool_ok=ok,
        latency_ms=12,
        error=None if ok else (error or "HTTP 500"),
    )


def fail_if_called(_settings: AISettings) -> ModelProbe | None:
    raise AssertionError("the probe should not run")


def test_startup_check_is_skipped_in_test_environment() -> None:
    check_llm_startup(
        "test",
        settings(),
        primary_probe=fail_if_called,
        fallback_probe=fail_if_called,
    )


def test_startup_check_is_skipped_when_off() -> None:
    check_llm_startup(
        "development",
        settings(llm_startup_check="off"),
        primary_probe=fail_if_called,
        fallback_probe=fail_if_called,
    )


def test_startup_is_silent_when_the_provider_is_not_configured() -> None:
    check_llm_startup(
        "development",
        settings(),
        primary_probe=lambda _settings: None,
        fallback_probe=fail_if_called,
    )


def test_healthy_primary_logs_and_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="backend.startup_llm"):
        check_llm_startup(
            "development",
            settings(),
            primary_probe=lambda _settings: probe(True),
            fallback_probe=fail_if_called,
        )

    assert "LLM startup check passed" in caplog.text


def test_failed_primary_with_a_working_fallback_warns_and_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="backend.startup_llm"):
        check_llm_startup(
            "development",
            settings(),
            primary_probe=lambda _settings: probe(
                False, error="HTTP 404: retired"
            ),
            fallback_probe=lambda _settings: probe(
                True, model="gemini-3.5-flash-lite"
            ),
        )

    warning = next(
        record
        for record in caplog.records
        if record.levelno == logging.WARNING
    )
    message = warning.getMessage()
    assert "Primary LLM" in message
    assert "fallback" in message
    assert "HTTP 404: retired" in message


def test_failed_primary_without_a_fallback_fails_loudly() -> None:
    with pytest.raises(RuntimeError) as error:
        check_llm_startup(
            "development",
            settings(),
            primary_probe=lambda _settings: probe(
                False, error="HTTP 400: unexpected model name format"
            ),
            fallback_probe=lambda _settings: None,
        )

    message = str(error.value)
    assert "LLM startup check failed" in message
    assert "unexpected model name format" in message
    assert "no fallback configured" in message


def test_both_models_failing_fails_loudly() -> None:
    with pytest.raises(RuntimeError) as error:
        check_llm_startup(
            "development",
            settings(),
            primary_probe=lambda _settings: probe(
                False, provider="gemini", error="HTTP 503"
            ),
            fallback_probe=lambda _settings: probe(
                False,
                provider="openrouter",
                model="vendor/model:free",
                error="HTTP 429",
            ),
        )

    message = str(error.value)
    assert "HTTP 503" in message
    assert "vendor/model:free" in message
    assert "HTTP 429" in message
