"""Fallback runner and service behaviour (mocked providers)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.orm import Session

from ai.agent import (
    AgentError,
    AgentRun,
    DailyCallLimiter,
    FallbackFailed,
    FallbackRunner,
    GeminiRunner,
    OpenRouterRunner,
    build_runner,
)
from ai.config import AISettings
from ai.contract import GenerateReplyRequest, Message
from ai.service import generate_reply


class FakeRunner:
    def __init__(self, outcomes: list[AgentRun | AgentError]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def run(self, messages, session, *, allow_tools=True):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def fallback_run() -> AgentRun:
    return AgentRun(
        text="رد من النموذج البديل", model="fallback-model"
    )


def settings(**overrides) -> AISettings:
    values = {
        "_env_file": None,
        "ai_provider": "gemini",
        "gemini_api_key": "test-key",
        "gemini_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "gemini_model": "gemini-3.5-flash-lite",
        "llm_timeout_seconds": 5,
        "llm_max_calls_per_day": 10,
        "llm_max_tool_rounds": 3,
        "history_message_limit": 10,
    }
    values.update(overrides)
    return AISettings(**values)


@pytest.mark.parametrize(
    "kind",
    [
        "rate_limit",
        "server_error",
        "timeout",
        "connection",
        "model_not_found",
        "empty_reply",
    ],
)
def test_each_eligible_error_uses_the_fallback_once(kind: str) -> None:
    primary_outcome = (
        AgentRun(text="") if kind == "empty_reply" else AgentError(kind)
    )
    primary = FakeRunner([primary_outcome])
    fallback = FakeRunner([fallback_run()])

    run = FallbackRunner(primary, fallback).run([], None)  # type: ignore[arg-type]

    assert run.fallback_used is True
    assert run.primary_error == kind
    assert primary.calls == 1
    assert fallback.calls == 1


def test_malformed_tool_call_is_retried_once_then_uses_the_fallback() -> None:
    primary = FakeRunner(
        [
            AgentError("malformed_tool_call"),
            AgentError("malformed_tool_call"),
        ]
    )
    fallback = FakeRunner([fallback_run()])

    run = FallbackRunner(primary, fallback).run([], None)  # type: ignore[arg-type]

    assert primary.calls == 2
    assert fallback.calls == 1
    assert run.fallback_used is True
    assert run.primary_error == "malformed_tool_call"


def test_malformed_tool_call_recovers_on_the_primary_retry() -> None:
    primary = FakeRunner(
        [AgentError("malformed_tool_call"), AgentRun(text="تم")]
    )
    fallback = FakeRunner([fallback_run()])

    run = FallbackRunner(primary, fallback).run([], None)  # type: ignore[arg-type]

    assert primary.calls == 2
    assert fallback.calls == 0
    assert run.fallback_used is False


def test_a_400_does_not_switch_models() -> None:
    primary = FakeRunner([AgentError("client_error")])
    fallback = FakeRunner([fallback_run()])

    with pytest.raises(AgentError) as error:
        FallbackRunner(primary, fallback).run([], None)  # type: ignore[arg-type]

    assert error.value.kind == "client_error"
    assert fallback.calls == 0


def test_both_models_failing_raises_a_non_retryable_error() -> None:
    primary = FakeRunner([AgentError("server_error")])
    fallback = FakeRunner([AgentError("server_error")])

    with pytest.raises(FallbackFailed) as error:
        FallbackRunner(primary, fallback).run([], None)  # type: ignore[arg-type]

    assert error.value.kind == "server_error"
    assert error.value.retryable is False
    assert fallback.calls == 1


def test_fallback_chain_is_off_when_the_variables_are_unset() -> None:
    runner = build_runner(settings())
    assert isinstance(runner, GeminiRunner)
    assert not isinstance(runner, FallbackRunner)


def test_fallback_chain_is_built_when_both_variables_are_set() -> None:
    runner = build_runner(
        settings(
            llm_fallback_provider="gemini",
            llm_fallback_model="gemini-3.5-flash-lite",
        )
    )
    assert isinstance(runner, FallbackRunner)


def test_the_daily_cap_counts_primary_and_fallback_calls() -> None:
    def rate_limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "slow down"})

    def answered(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "fallback-model",
                "choices": [{"message": {"content": "رد بديل"}}],
            },
        )

    limiter = DailyCallLimiter(2)
    primary = OpenRouterRunner(
        api_key="test-key",
        base_url="https://example.com/api/v1",
        model="primary-model",
        timeout_seconds=5,
        limiter=limiter,
        client=httpx.Client(transport=httpx.MockTransport(rate_limited)),
    )
    fallback = OpenRouterRunner(
        api_key="test-key",
        base_url="https://example.com/api/v1",
        model="fallback-model",
        timeout_seconds=5,
        limiter=limiter,
        client=httpx.Client(transport=httpx.MockTransport(answered)),
    )

    run = FallbackRunner(primary, fallback).run(
        [{"role": "user", "content": "hi"}],
        None,  # type: ignore[arg-type]
    )

    assert run.text == "رد بديل"
    assert run.fallback_used is True
    assert limiter.remaining == 0


def test_service_keeps_the_empty_handoff_when_both_models_fail(
    session: Session,
) -> None:
    class FailingRunner:
        def run(self, messages, session, *, allow_tools=True):
            raise FallbackFailed(AgentError("server_error", "HTTP 500"))

    result = generate_reply(
        GenerateReplyRequest(
            messages=[Message(sender_type="customer", text="الشحن بكام؟")],
            channel="website",
        ),
        session=session,
        runner=FailingRunner(),
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.error_kind == "server_error"
    assert result.text == ""
    assert result.llm_called is True


def test_service_carries_the_fallback_flag(session: Session) -> None:
    class FallbackFlagRunner:
        def run(self, messages, session, *, allow_tools=True):
            return AgentRun(
                text="الشحن متاح لكل المحافظات.",
                model="fallback-model",
                fallback_used=True,
                primary_error="rate_limit",
            )

    result = generate_reply(
        GenerateReplyRequest(
            messages=[Message(sender_type="customer", text="الشحن بكام؟")],
            channel="website",
        ),
        session=session,
        runner=FallbackFlagRunner(),
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.model == "fallback-model"
    assert result.fallback_used is True
    assert result.primary_error == "rate_limit"
