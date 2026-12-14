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
    AgentRun,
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
from ai.composer import compose_reply
from ai.funnel import _budget_from_text, resolve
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


def _handoff_acknowledgement(reason: str | None, language: Language) -> str:
    """Short, safe customer-facing text when a model handoff has empty text."""

    arabic = {
        "complaint": "آسف إن المنتج وصلك تالف. حوّلت محادثتك لموظف يتابع معاك.",
        "health_referral": "دي معلومة صحية محتاجة رأي مختص. حوّلت محادثتك لموظف يتابع معاك.",
        "customer_request": "تمام، حوّلت محادثتك لموظف يتابع معاك.",
        "needs_authority": "طلبك أو الدفع محتاج موظف. حوّلتك لموظف يتابع معاك.",
        "missing_information": "معلومات ناقصة لمتابعة طلبك، حوّلت محادثتك لموظف.",
    }
    english = {
        "complaint": "Sorry your product arrived damaged. I've passed your chat to a team member to follow up.",
        "health_referral": "This needs a specialist's advice. I've passed your chat to a team member to follow up.",
        "customer_request": "Sure, I've passed your chat to a team member to follow up.",
        "needs_authority": "I can help with products, but your request needs a team member. I've passed your chat on.",
        "missing_information": "I need a bit more information to follow up, so I've passed your chat to a team member.",
    }
    table = arabic if language == "ar" else english
    return table.get(reason or "", "حوّلت محادثتك لموظف يتابع معاك." if language == "ar" else "I've passed your chat to a team member to follow up.")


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


_PRICE_REPAIR_INSTRUCTION = (
    "PRICE GROUNDING REPAIR: the previous reply quoted a product price without "
    "tool data. Call get_variants for the product you are discussing and quote "
    "only the prices it returns. Never quote a price from memory or from the "
    "conversation history. If the customer only stated a budget, repeat that "
    "budget as a constraint, not as a product price."
)


def _with_price_repair(messages: list[dict[str, object]]) -> list[dict[str, object]]:
    """Return a copy of ``messages`` with the one-shot repair instruction."""

    repaired = [dict(message) for message in messages]
    if repaired and repaired[0].get("role") == "system":
        repaired[0] = {
            **repaired[0],
            "content": f"{repaired[0].get('content', '')}\n\n{_PRICE_REPAIR_INSTRUCTION}",
        }
    else:
        repaired.insert(0, {"role": "system", "content": _PRICE_REPAIR_INSTRUCTION})
    return repaired


def _compose_and_check(
    run: AgentRun,
    *,
    facts: str,
    funnel_prices: list[PriceValue],
    customer_budget: float | None,
):
    """Compose one run's reply and return ``(text, composed, guard)``."""

    tool_result_dicts = [
        {
            "name": result.name,
            "block": result.block,
        }
        for result in run.tool_results
    ]
    composed = compose_reply(run.text, tool_result_dicts)
    text = sanitize_markdown(composed.text)
    tool_product_names = tuple(
        {
            str(call.source.get("id", ""))
            for call in run.tool_results
            if call.source.get("table") == "products"
        }
        | {
            price.product_name
            for price in run.prices
            if price.product_name
        }
    )
    guard = check_reply(
        text,
        [*funnel_prices, *run.prices],
        required_facts=required_facts(facts),
        blocks=[
            result.block
            for result in run.tool_results
            if result.block
        ],
        tool_product_names=tool_product_names,
        handoff_called=run.handoff_reason is not None,
        customer_budget=customer_budget,
    )
    return text, composed, guard


def _result_for_blocked(
    language: Language,
    state: FunnelState,
    *,
    stage: str,
    blocked_reason: str | None,
    model: str | None = None,
    tool_calls: list[ToolCall] | None = None,
    latency_ms: int | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    fallback_used: bool = False,
    primary_error: str | None = None,
) -> GenerateReplyResult:
    """Hand off a blocked reply with an approved customer-facing line.

    The blocked model text is never sent. The customer still gets the same
    short acknowledgement as any other model handoff, so a guard block is not
    an unexplained silence.
    """

    result = _result_for_failure(
        language,
        state,
        stage=stage,
        blocked_reason=blocked_reason,
        model=model,
        tool_calls=tool_calls,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        fallback_used=fallback_used,
        primary_error=primary_error,
    )
    return result.model_copy(
        update={"text": _handoff_acknowledgement("system_error", language)}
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

    # 1. Deterministic pre-router (runs first in BOTH modes).
    decision = route(latest.text, message_type=latest.message_type)
    if decision.action == "handoff":
        return _result_for_handoff(
            decision.language,
            decision.handoff_reason or "system_error",
            decision.text,
            state=state,
        )

    active = settings or ai_settings
    limit = history_limit if history_limit is not None else active.history_message_limit
    if limit is None or limit <= 0:
        raise AIConfigurationError(
            "HISTORY_MESSAGE_LIMIT is required and must be positive"
        )

    # 2. Agent-led mode: the model decides what to do; code writes every fact.
    if active.agent_mode == "agent_led":
        return _run_agent_led(
            session=session,
            request=request,
            state=state,
            decision=decision,
            settings=active,
            history_limit=limit,
            runner=runner,
            knowledge_max_chars=knowledge_max_chars,
        )

    # 3. Gate mode (default): deterministic funnel first, then agent fallback.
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
    else:
        # Persist a stated budget even when the turn defers to the LLM, so
        # the funnel summary, the guard's budget echo and later funnel turns
        # all inherit it instead of losing the customer's number.
        deferred_budget = _budget_from_text(latest.text)
        if deferred_budget is not None:
            next_state = state.model_copy(deep=True)
            next_state.budget_max = float(deferred_budget)

    # 4. Agent fallback (gate mode only).
    if session is None:
        raise AIConfigurationError(
            "a database session is required when the request reaches the agent"
        )

    # Gate mode: when the funnel already produced a catalog result for this
    # turn, the model must relay it, not call tools or substitute its own list.
    allow_tools = turn is None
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
        funnel_summary=build_funnel_summary(next_state),
        funnel_facts=facts,
    )

    last_error: AgentError | None = None
    run = None
    for attempt in range(RETRY_ATTEMPTS):
        try:
            run = active_runner.run(messages, session, allow_tools=allow_tools)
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
            if turn is not None and facts and (
                error.kind == "max_tool_rounds"
                or (
                    error.kind == "empty_reply"
                    and attempt + 1 >= RETRY_ATTEMPTS
                )
            ):
                # The funnel already rendered authoritative facts for this turn;
                # an empty/roaming model reply must not become a silent system
                # handoff when safe code-rendered text exists (E2E D-01).
                return GenerateReplyResult(
                    action="reply",
                    text=facts,
                    language=language,
                    error_kind=error.kind,
                    tool_calls=run.tool_calls if run is not None else [],
                    model=run.model if run is not None else None,
                    latency_ms=run.latency_ms if run is not None else None,
                    prompt_tokens=run.prompt_tokens if run is not None else None,
                    completion_tokens=run.completion_tokens if run is not None else None,
                    stage=stage,
                    llm_called=True,
                    fallback_used=run.fallback_used if run is not None else False,
                    primary_error=run.primary_error if run is not None else None,
                    funnel_state=next_state,
                )
            if error.kind == "max_tool_rounds" and turn is None:
                # The model roamed tools without producing a reply. Land the
                # customer on the deterministic stage menu instead of a
                # silent system handoff; retrying only loops the tools again.
                fallback_turn = (
                    resolve(session, "", state, language) if session else None
                )
                if fallback_turn is not None and fallback_turn.reply.strip():
                    return GenerateReplyResult(
                        action="reply",
                        text=sanitize_markdown(fallback_turn.reply),
                        language=fallback_turn.language,
                        error_kind=error.kind,
                        tool_calls=run.tool_calls if run is not None else [],
                        model=run.model if run is not None else None,
                        latency_ms=run.latency_ms if run is not None else None,
                        stage=fallback_turn.stage,
                        llm_called=True,
                        fallback_used=run.fallback_used if run is not None else False,
                        primary_error=run.primary_error if run is not None else None,
                        funnel_state=fallback_turn.state,
                    )
                return _result_for_failure(
                    language,
                    next_state,
                    stage=stage,
                    error_kind=error.kind,
                )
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

    # Compose the reply: replace [[block:<id>]] markers with block text and
    # auto-append unreferenced display-tool blocks (agent_led mode).
    text, composed, guard = _compose_and_check(
        run,
        facts=facts,
        funnel_prices=funnel_prices,
        customer_budget=next_state.budget_max,
    )

    if run.handoff_reason:
        if turn is None:
            language = detect_language(text) if text else language
        if not text.strip():
            text = _handoff_acknowledgement(run.handoff_reason, language)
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
            blocks_used=composed.blocks_used,
            auto_appended_blocks=composed.auto_appended,
            unknown_markers=composed.unknown_markers,
        )

    if turn is None:
        language = detect_language(text) if text else language

    # Output guard: the funnel facts must survive and prices must be
    # grounded. Model's-own-words checks (Part 6): no URLs, prices,
    # Markdown, availability claims, handoff claims without tool, or
    # product/brand names not in tool results.
    repaired = False
    while not guard.ok:
        funnel_turn = turn is not None
        facts_turn = funnel_turn and bool(facts)
        # A price block on a funnel turn is rescued with the code-rendered
        # facts only when the run has no price-bearing tool result. When the
        # model did get real prices from tools, an ungrounded number is a
        # fabrication next to valid data, so it keeps the safe handoff.
        price_rescue = (
            guard.blocked_reason == "price_not_grounded"
            and facts_turn
            and not run.prices
        )
        if (
            (guard.blocked_reason == "facts_not_preserved" and facts_turn)
            or price_rescue
        ):
            # The funnel already rendered the catalog facts; the model failed to
            # preserve them (or quoted a price not in the data). Relay the
            # code-rendered text instead of handing off, but keep the block
            # reason in the run record.
            return GenerateReplyResult(
                action="reply",
                text=facts,
                language=language,
                blocked_reason=guard.blocked_reason,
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
                blocks_used=composed.blocks_used,
                auto_appended_blocks=composed.auto_appended,
                unknown_markers=composed.unknown_markers,
            )

        # One deterministic repair for a deferred turn that quoted a price with
        # no price-bearing tool result this turn. The repair asks the model to
        # ground the price with get_variants; the guard still decides.
        if (
            guard.blocked_reason == "price_not_grounded"
            and turn is None
            and not repaired
        ):
            repaired = True
            try:
                candidate = active_runner.run(
                    _with_price_repair(messages),
                    session,
                    allow_tools=True,
                )
            except (AgentError, DailyCapReached):
                break
            if not candidate.text.strip() and not candidate.handoff_reason:
                break
            run = candidate
            text, composed, guard = _compose_and_check(
                run,
                facts=facts,
                funnel_prices=funnel_prices,
                customer_budget=next_state.budget_max,
            )
            if run.handoff_reason:
                if not text.strip():
                    text = _handoff_acknowledgement(run.handoff_reason, language)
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
                    blocks_used=composed.blocks_used,
                    auto_appended_blocks=composed.auto_appended,
                    unknown_markers=composed.unknown_markers,
                )
            language = detect_language(text) if text else language
            continue

        if turn is None and session is not None:
            # A deferred turn whose ungrounded price could not be repaired
            # lands on the deterministic stage menu (code-rendered facts)
            # instead of a silent handoff; the block stays recorded. Only
            # when the menu actually lists options to offer.
            fallback_turn = resolve(session, "", state, language)
            if (
                fallback_turn is not None
                and fallback_turn.reply.strip()
                and fallback_turn.state.last_options
            ):
                return GenerateReplyResult(
                    action="reply",
                    text=sanitize_markdown(fallback_turn.reply),
                    language=fallback_turn.language,
                    blocked_reason=guard.blocked_reason,
                    tool_calls=run.tool_calls,
                    model=run.model,
                    latency_ms=run.latency_ms,
                    prompt_tokens=run.prompt_tokens,
                    completion_tokens=run.completion_tokens,
                    stage=fallback_turn.stage,
                    llm_called=True,
                    fallback_used=run.fallback_used,
                    primary_error=run.primary_error,
                    funnel_state=fallback_turn.state,
                )

        return _result_for_blocked(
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
        blocks_used=composed.blocks_used,
        auto_appended_blocks=composed.auto_appended,
        unknown_markers=composed.unknown_markers,
    )


def _run_agent_led(
    *,
    session: Session,
    request: GenerateReplyRequest,
    state: FunnelState,
    decision,
    settings: AISettings,
    history_limit: int,
    runner: AgentRunner | None = None,
    knowledge_max_chars: int | None = None,
) -> GenerateReplyResult:
    """Agent-led mode: the model decides whether to chat, ask, teach, or show
    products; code writes every fact (names, prices, sizes, URLs).

    Fallback (SID 5.2 / Part 6 Section 6):
    * Browse request → deterministic funnel (templates).
    * Anything else → safe handoff with reason ``system_error``.
    """

    from ai.funnel import resolve

    language = _reply_language(request, decision.language)

    # Try the deterministic funnel first for browse requests.
    turn = resolve(session, request.messages[-1].text, state, language) if session else None
    if turn is not None:
        facts = sanitize_markdown(turn.reply)
        funnel_prices = list(turn.prices)
        stage = turn.stage
        next_state = turn.state
        language = turn.language
        return GenerateReplyResult(
            action="reply",
            text=facts,
            language=language,
            tool_calls=[],
            model=None,
            latency_ms=None,
            prompt_tokens=None,
            completion_tokens=None,
            stage=stage,
            llm_called=False,
            fallback_used=False,
            primary_error=None,
            funnel_state=next_state,
            blocks_used=[],
            auto_appended_blocks=[],
        )

    # Not a browse request: run the agent with tools.
    if session is None:
        raise AIConfigurationError(
            "a database session is required when the request reaches the agent"
        )

    active_runner = runner or build_runner(settings, limiter=None)
    knowledge = build_knowledge_context(
        request.policies,
        request.faqs,
        max_chars=knowledge_max_chars,
    )
    messages = build_messages(
        request,
        history_limit=history_limit,
        knowledge_context=knowledge,
        funnel_summary=build_funnel_summary(state),
        funnel_facts="",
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
                state,
                stage=state.stage,
                error_kind=error.kind,
                llm_called=False,
            )
        except AgentError as error:
            last_error = error
            if not error.retryable or attempt + 1 >= RETRY_ATTEMPTS:
                return _result_for_failure(
                    language,
                    state,
                    stage=state.stage,
                    error_kind=error.kind,
                )
            if error.retry_after:
                time.sleep(min(error.retry_after, MAX_RETRY_WAIT_SECONDS))

    if run is None:
        raise last_error or AgentError("error", "agent produced no result")

    # Compose the reply.
    tool_result_dicts = [
        {
            "name": result.name,
            "block": result.block,
        }
        for result in run.tool_results
    ]
    composed = compose_reply(run.text, tool_result_dicts)
    text = sanitize_markdown(composed.text)

    if run.handoff_reason:
        if not text.strip():
            text = _handoff_acknowledgement(run.handoff_reason, language)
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
            fallback_used=run.fallback_used,
            primary_error=run.primary_error,
            funnel_state=state,
            blocks_used=composed.blocks_used,
            auto_appended_blocks=composed.auto_appended,
            unknown_markers=composed.unknown_markers,
        )

    # Output guard.
    tool_product_names = tuple(
        {
            str(call.source.get("id", ""))
            for call in run.tool_results
            if call.source.get("table") == "products"
        }
        | {
            price.product_name
            for price in run.prices
            if price.product_name
        }
    )
    guard = check_reply(
        text,
        run.prices,
        required_facts=(),
        blocks=[
            result.block
            for result in run.tool_results
            if result.block
        ],
        tool_product_names=tool_product_names,
        handoff_called=run.handoff_reason is not None,
    )
    if not guard.ok:
        return _result_for_failure(
            language,
            state,
            stage=state.stage,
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
        stage=state.stage,
        llm_called=True,
        fallback_used=run.fallback_used,
        primary_error=run.primary_error,
        funnel_state=state,
        blocks_used=composed.blocks_used,
        auto_appended_blocks=composed.auto_appended,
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
