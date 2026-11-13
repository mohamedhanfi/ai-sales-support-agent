"""AI service entry point (SID 5.2, 12.3).

Pipeline: ``pre-router -> agent (LLM + tools) -> output guard``.

The service is pure with respect to conversation state: it never writes
messages, never changes a status, and never calls the backend. Handoff is
returned to the caller, which applies it (SID 12.2 rules 3-4).
"""

from __future__ import annotations

import time

from sqlalchemy.orm import Session

from ai.agent import (
    AIConfigurationError,
    AgentError,
    AgentRunner,
    DailyCallLimiter,
    DailyCapReached,
    build_runner,
)
from ai.config import AISettings, ai_settings
from ai.contract import (
    Action,
    ActiveFaq,
    ActivePolicy,
    Channel,
    GenerateReplyRequest,
    GenerateReplyResult,
    Language,
    Message,
    MessageType,
    SenderType,
    ToolCall,
)
from ai.language import detect_language
from ai.output_guard import check_reply
from ai.pre_router import load_rules, route
from ai.prompts import build_knowledge_context, build_messages

RETRY_ATTEMPTS = 2
MAX_RETRY_WAIT_SECONDS = 2.0


def _fallback(language: Language, key: str) -> str:
    replies = load_rules().replies.get(key, {})
    return replies.get(language) or replies.get("ar", "")


def _latest_customer(messages: list[Message]) -> Message | None:
    for message in reversed(messages):
        if message.sender_type == "customer":
            return message
    return None


def _result_for_handoff(
    language: Language,
    reason: str,
    text: str = "",
    *,
    blocked_reason: str | None = None,
    error_kind: str | None = None,
) -> GenerateReplyResult:
    return GenerateReplyResult(
        action="handoff",
        text=text,
        language=language,
        handoff_reason=reason,
        blocked_reason=blocked_reason,
        error_kind=error_kind,
    )


def generate_reply(
    request: GenerateReplyRequest,
    *,
    session: Session | None = None,
    runner: AgentRunner | None = None,
    settings: AISettings | None = None,
    limiter: DailyCallLimiter | None = None,
    history_limit: int | None = None,
    knowledge_max_chars: int | None = None,
) -> GenerateReplyResult:
    """Produce the assistant reply for one customer message.

    ``session`` is required when the request reaches the LLM so the product
    tools can query ``database/``. ``runner`` and ``settings`` are injectable
    for tests and for recorded evaluation runs.
    """

    if not request.messages:
        raise ValueError("request.messages must not be empty")

    latest = _latest_customer(request.messages)
    if latest is None:
        raise ValueError("request must contain at least one customer message")

    # 1. Deterministic pre-router.
    decision = route(latest.text, message_type=latest.message_type)
    if decision.action == "handoff":
        return _result_for_handoff(
            decision.language,
            decision.handoff_reason or "system_error",
            decision.text,
        )

    # 2. Agent.
    if session is None:
        raise AIConfigurationError(
            "a database session is required when the request reaches the agent"
        )

    active = settings or ai_settings
    limit = history_limit if history_limit is not None else active.history_message_limit
    if limit is None or limit <= 0:
        raise AIConfigurationError(
            "HISTORY_MESSAGE_LIMIT is required and must be positive"
        )

    active_runner = runner or build_runner(active, limiter=limiter)
    knowledge = build_knowledge_context(
        request.policies,
        request.faqs,
        max_chars=knowledge_max_chars,
    )
    messages = build_messages(
        request,
        history_limit=limit,
        knowledge_context=knowledge,
    )

    last_error: AgentError | None = None
    run = None
    for attempt in range(RETRY_ATTEMPTS):
        try:
            run = active_runner.run(messages, session)
            if not run.text.strip() and not run.handoff_reason:
                raise AgentError("empty_reply", "empty reply")
            break
        except DailyCapReached as error:
            return _result_for_handoff(
                decision.language,
                "system_error",
                _fallback(decision.language, "system_error"),
                error_kind=error.kind,
            )
        except AgentError as error:
            last_error = error
            if not error.retryable or attempt + 1 >= RETRY_ATTEMPTS:
                return _result_for_handoff(
                    decision.language,
                    "system_error",
                    _fallback(decision.language, "system_error"),
                    error_kind=error.kind,
                )
            # One retry for transient failures (SID 5.9). Honour Retry-After
            # within a small bound so a single slow call cannot stall the
            # worker for long.
            if error.retry_after:
                time.sleep(min(error.retry_after, MAX_RETRY_WAIT_SECONDS))

    if run is None:
        # Defensive: the loop either returns or sets ``run``.
        raise last_error or AgentError("error", "agent produced no result")

    if run.handoff_reason:
        language = detect_language(run.text) if run.text else decision.language
        return GenerateReplyResult(
            action="handoff",
            text=run.text,
            language=language,
            handoff_reason=run.handoff_reason,
            tool_calls=run.tool_calls,
            model=run.model,
            latency_ms=run.latency_ms,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
        )

    # 3. Output guard.
    guard = check_reply(run.text, run.prices)
    language = detect_language(run.text) if run.text else decision.language
    if not guard.ok:
        return GenerateReplyResult(
            action="handoff",
            text=_fallback(language, "blocked"),
            language=language,
            handoff_reason="system_error",
            blocked_reason=guard.blocked_reason,
            tool_calls=run.tool_calls,
            model=run.model,
            latency_ms=run.latency_ms,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
        )

    return GenerateReplyResult(
        action="reply",
        text=run.text,
        language=language,
        tool_calls=run.tool_calls,
        model=run.model,
        latency_ms=run.latency_ms,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
    )


__all__ = [
    "Action",
    "ActiveFaq",
    "ActivePolicy",
    "Channel",
    "GenerateReplyRequest",
    "GenerateReplyResult",
    "Language",
    "Message",
    "MessageType",
    "SenderType",
    "ToolCall",
    "generate_reply",
]
