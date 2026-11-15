"""AI service entry point (SID 5.2, 12.3).

Pipeline: ``pre-router -> deterministic funnel -> agent (LLM + tools) -> guard``.

The funnel answers ordinary catalog journeys without an LLM. Only unknown or
reasoning-heavy questions reach the model. The service is pure with respect to
conversation state: it never writes messages and never changes a status; the
backend persists ``funnel_state`` and applies handoff.
"""

from __future__ import annotations

import re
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
    FunnelState,
    GenerateReplyRequest,
    GenerateReplyResult,
    Language,
    Message,
    MessageType,
    SenderType,
    ToolCall,
)
from ai.funnel import resolve
from ai.language import detect_language
from ai.output_guard import check_reply
from ai.pre_router import load_rules, route
from ai.prompts import build_funnel_summary, build_knowledge_context, build_messages
from ai.text import sanitize_markdown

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


_LETTER_RE = re.compile(r"[A-Za-z\u0600-\u06ff]")


def _reply_language(request: GenerateReplyRequest, decision_language: Language) -> Language:
    """Keep the conversation language when the customer only sends a number.

    A bare ``1`` carries no language signal, so it is answered in the language
    of the last AI/staff message instead of resetting an English thread to
    Arabic.
    """

    latest = _latest_customer(request.messages)
    if latest is not None and _LETTER_RE.search(latest.text or ""):
        return decision_language
    for message in reversed(request.messages):
        if message.sender_type in ("ai", "human") and message.text:
            return detect_language(message.text)  # type: ignore[arg-type]
    return decision_language


def _result_for_handoff(
    language: Language,
    reason: str,
    text: str = "",
    *,
    blocked_reason: str | None = None,
    error_kind: str | None = None,
    state: FunnelState | None = None,
) -> GenerateReplyResult:
    active = state or FunnelState()
    return GenerateReplyResult(
        action="handoff",
        text=text,
        language=language,
        handoff_reason=reason,
        blocked_reason=blocked_reason,
        error_kind=error_kind,
        stage=active.stage,
        llm_called=False,
        funnel_state=active,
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

    ``session`` is required when the request reaches the funnel or the LLM so
    catalog tools can query ``database/``. ``runner`` and ``settings`` are
    injectable for tests and recorded evaluation runs.
    """

    if not request.messages:
        raise ValueError("request.messages must not be empty")

    latest = _latest_customer(request.messages)
    if latest is None:
        raise ValueError("request must contain at least one customer message")

    state = request.funnel_state or FunnelState()

    # 1. Deterministic pre-router.
    decision = route(latest.text, message_type=latest.message_type)
    if decision.action == "handoff":
        return _result_for_handoff(
            decision.language,
            decision.handoff_reason or "system_error",
            decision.text,
            state=state,
        )

    # 2. Deterministic funnel (no LLM).
    language = _reply_language(request, decision.language)
    turn = resolve(session, latest.text, state, language) if session else None
    if turn is not None:
        text = sanitize_markdown(turn.reply)
        guard = check_reply(text, turn.prices)
        if not guard.ok:
            return _result_for_handoff(
                turn.language,
                "system_error",
                _fallback(turn.language, "blocked"),
                blocked_reason=guard.blocked_reason,
                state=turn.state,
            )
        return GenerateReplyResult(
            action="reply",
            text=text,
            language=turn.language,
            stage=turn.stage,
            llm_called=False,
            funnel_state=turn.state,
        )

    # 3. Agent fallback.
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
        funnel_summary=build_funnel_summary(state),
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
                language,
                "system_error",
                _fallback(language, "system_error"),
                error_kind=error.kind,
                state=state,
            )
        except AgentError as error:
            last_error = error
            if not error.retryable or attempt + 1 >= RETRY_ATTEMPTS:
                return _result_for_handoff(
                    language,
                    "system_error",
                    _fallback(language, "system_error"),
                    error_kind=error.kind,
                    state=state,
                )
            if error.retry_after:
                time.sleep(min(error.retry_after, MAX_RETRY_WAIT_SECONDS))

    if run is None:
        raise last_error or AgentError("error", "agent produced no result")

    text = sanitize_markdown(run.text)

    if run.handoff_reason:
        language = detect_language(text) if text else language
        return GenerateReplyResult(
            action="handoff",
            text=text,
            language=language,
            handoff_reason=run.handoff_reason,
            tool_calls=run.tool_calls,
            model=run.model,
            latency_ms=run.latency_ms,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
            stage=state.stage,
            llm_called=True,
            funnel_state=state,
        )

    # 4. Output guard.
    guard = check_reply(text, run.prices)
    language = detect_language(text) if text else language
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
            stage=state.stage,
            llm_called=True,
            funnel_state=state,
        )

    return GenerateReplyResult(
        action="reply",
        text=text,
        language=language,
        tool_calls=run.tool_calls,
        model=run.model,
        latency_ms=run.latency_ms,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        stage=state.stage,
        llm_called=True,
        funnel_state=state,
    )


__all__ = [
    "Action",
    "ActiveFaq",
    "ActivePolicy",
    "Channel",
    "FunnelState",
    "GenerateReplyRequest",
    "GenerateReplyResult",
    "Language",
    "Message",
    "MessageType",
    "SenderType",
    "ToolCall",
    "generate_reply",
]
