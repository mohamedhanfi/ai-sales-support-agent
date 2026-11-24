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
from ai.output_guard import PriceValue, check_reply, required_facts
from ai.pre_router import route
from ai.prompts import build_funnel_summary, build_knowledge_context, build_messages
from ai.text import sanitize_markdown

RETRY_ATTEMPTS = 2
MAX_RETRY_WAIT_SECONDS = 2.0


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


def _result_for_failure(
    language: Language,
    state: FunnelState,
    *,
    stage: str,
    error_kind: str | None = None,
    blocked_reason: str | None = None,
    model: str | None = None,
    tool_calls: list[ToolCall] | None = None,
    latency_ms: int | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    llm_called: bool = True,
    fallback_used: bool = False,
    primary_error: str | None = None,
) -> GenerateReplyResult:
    """Return a handoff that sends the customer nothing.

    The agent writes every reply (SID 5.2). When the run fails, hits the daily
    cap or is blocked, no canned text is sent: the error is recorded for the
    dashboard and a human takes over.
    """

    return GenerateReplyResult(
        action="handoff",
        text="",
        language=language,
        handoff_reason="system_error",
        blocked_reason=blocked_reason,
        error_kind=error_kind,
        tool_calls=tool_calls or [],
        model=model,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        stage=stage,
        llm_called=llm_called,
        fallback_used=fallback_used,
        primary_error=primary_error,
        funnel_state=state,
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

    # 2. Deterministic funnel. It supplies the catalog facts; the agent writes
    #    every customer-visible reply (SID 5.2).
    language = _reply_language(request, decision.language)
    turn = resolve(session, latest.text, state, language) if session else None
    facts = ""
    funnel_prices: list[PriceValue] = []
    stage = state.stage
    next_state = state
    if turn is not None:
        facts = sanitize_markdown(turn.reply)
        funnel_prices = list(turn.prices)
        stage = turn.stage
        next_state = turn.state
        language = turn.language

    # 3. Agent.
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
        funnel_facts=facts,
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
            return _result_for_failure(
                language,
                next_state,
                stage=stage,
                error_kind=error.kind,
                llm_called=False,
            )
        except AgentError as error:
            last_error = error
            if not error.retryable or attempt + 1 >= RETRY_ATTEMPTS:
                return _result_for_failure(
                    language,
                    next_state,
                    stage=stage,
                    error_kind=error.kind,
                )
            if error.retry_after:
                time.sleep(min(error.retry_after, MAX_RETRY_WAIT_SECONDS))

    if run is None:
        raise last_error or AgentError("error", "agent produced no result")

    text = sanitize_markdown(run.text)

    if run.handoff_reason:
        if turn is None:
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
            stage=stage,
            llm_called=True,
            fallback_used=run.fallback_used,
            primary_error=run.primary_error,
            funnel_state=next_state,
        )

    # 4. Output guard: the funnel facts must survive and prices must be
    #    grounded. Conversational facts (a budget question) may be rephrased.
    guard = check_reply(
        text,
        [*funnel_prices, *run.prices],
        required_facts=required_facts(facts),
    )
    if turn is None:
        language = detect_language(text) if text else language
    if not guard.ok:
        return _result_for_failure(
            language,
            next_state,
            stage=stage,
            blocked_reason=guard.blocked_reason,
            model=run.model,
            tool_calls=run.tool_calls,
            latency_ms=run.latency_ms,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
            fallback_used=run.fallback_used,
            primary_error=run.primary_error,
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
        stage=stage,
        llm_called=True,
        fallback_used=run.fallback_used,
        primary_error=run.primary_error,
        funnel_state=next_state,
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
