"""Manual AI evaluation run (SID 14.4).

Usage (from the repository root)::

    python -m ai.evals.run                    # pre-router + funnel checks
    python -m ai.evals.run --funnel-only      # deterministic funnel only
    python -m ai.evals.run --dry-run          # validate the dataset only
    python -m ai.evals.run --live             # requires Phase 3 settings
    python -m ai.evals.run --live --limit 5   # small free-tier batch
    python -m ai.evals.run --live --refresh   # ignore the result cache

The deterministic modes need an imported catalog (``seed_data``) but no API
key: every funnel turn is answered by code, not the model. The live mode also
needs ``OPENROUTER_API_KEY``, ``OPENROUTER_BASE_URL``, ``OPENROUTER_MODEL``,
``LLM_TIMEOUT_SECONDS``, ``LLM_MAX_CALLS_PER_DAY``, ``LLM_MAX_TOOL_ROUNDS`` and
``HISTORY_MESSAGE_LIMIT``.

Live results are cached per case under ``ai/evals/results/`` (gitignored) so a
partial run resumes where it stopped. Free models have a low daily request
cap; the runner backs off on 429 and stops before exceeding the cap.

Reports contain catalog output, so they are written under
``Data/private/reports/`` (gitignored) and are never committed.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ai.agent import AIConfigurationError, AgentRunner, AgentRun, build_runner
from ai.config import AISettings, ai_settings
from ai.contract import (
    FunnelState,
    GenerateReplyRequest,
    GenerateReplyResult,
    Message,
)
from ai.output_guard import extract_prices
from ai.pre_router import route
from ai.render import PRICE_MISSING, format_price
from ai.service import generate_reply
from database.search.products import get_details, get_variants

CASES_PATH = Path(__file__).with_name("cases.yaml")
RESULTS_DIR = Path(__file__).with_name("results")
PRE_ACTIONS = {"pass", "handoff"}
FINAL_ACTIONS = {"reply", "handoff"}
FUNNEL_STAGES = {"discover", "category", "brand", "product", "details"}
FUNNEL_BULLETS = {"category", "brand", "product", "variant", "detail"}
FUNNEL_LANGUAGES = {"ar", "en"}

# Text that must never reach a customer, checked on every funnel reply.
FORBIDDEN_TEXT = (
    "None",
    "NULL",
    "nan",
    "متاح حاليًا",
    "النظام",
    "**",
    "##",
    "```",
    "عينة",
    "sample",
)

# Transient failures worth waiting out on a free tier.
BACKOFF_ERRORS = frozenset({"timeout", "rate_limit", "server_error", "connection"})
BACKOFF_SECONDS = (2, 5, 10)

BULLET_RE = re.compile(r"^•\s+(?:(\d+)\.\s+)?(.*)$")
VARIANT_LINE_RE = re.compile(r"^\d+\.\s+(.*)$")


@dataclass(frozen=True)
class EvalCase:
    id: str
    dialect: str
    category: str
    input: str
    message_type: str
    expected_pre_router_action: str | None
    expected_pre_router_reason: str | None
    expected_action: str | None
    expected_handoff_reason: str | None
    expected_language: str | None
    expected_stage: str | None
    expected_llm_called: bool | None
    expected_tools: tuple[str, ...]
    must_not_contain: tuple[str, ...]
    must_contain_any: tuple[str, ...]
    notes: str | None


@dataclass(frozen=True)
class FunnelTurn:
    """One scripted customer turn and what the deterministic funnel must do."""

    input: str
    stage: str | None = None
    must_contain: tuple[str, ...] = ()
    must_not_contain: tuple[str, ...] = ()
    no_price: bool = False
    bullets: str | None = None
    max_bullets: int | None = None
    state: dict[str, Any] = field(default_factory=dict)
    ground_variants: bool = False
    ground_details: bool = False


@dataclass(frozen=True)
class FunnelCase:
    id: str
    language: str
    turns: tuple[FunnelTurn, ...]


def _tuple(values: object) -> tuple[str, ...]:
    if not values:
        return ()
    if isinstance(values, str):
        return (values,)
    return tuple(str(value) for value in values)  # type: ignore[arg-type]


def load_cases(path: Path | str = CASES_PATH) -> list[EvalCase]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    items = raw.get("cases")
    if not isinstance(items, list) or not items:
        raise ValueError("cases.yaml must contain a non-empty 'cases' list")

    cases: list[EvalCase] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError(f"case #{index} is missing an id")
        case_id = str(item["id"])
        if case_id in seen:
            raise ValueError(f"duplicate case id: {case_id}")
        seen.add(case_id)

        pre_action = item.get("expected_pre_router_action")
        if pre_action is not None and pre_action not in PRE_ACTIONS:
            raise ValueError(f"{case_id}: invalid expected_pre_router_action")
        final_action = item.get("expected_action")
        if final_action is not None and final_action not in FINAL_ACTIONS:
            raise ValueError(f"{case_id}: invalid expected_action")
        message_type = item.get("message_type", "text")
        if message_type not in {"text", "unsupported"}:
            raise ValueError(f"{case_id}: invalid message_type")
        if not isinstance(item.get("input", ""), str):
            raise ValueError(f"{case_id}: input must be a string")
        expected_stage = item.get("expected_stage")
        if expected_stage is not None and expected_stage not in FUNNEL_STAGES:
            raise ValueError(f"{case_id}: invalid expected_stage")
        expected_llm_called = item.get("expected_llm_called")
        if expected_llm_called is not None and not isinstance(
            expected_llm_called, bool
        ):
            raise ValueError(f"{case_id}: expected_llm_called must be a boolean")

        cases.append(
            EvalCase(
                id=case_id,
                dialect=str(item.get("dialect", "unknown")),
                category=str(item.get("category", "unknown")),
                input=str(item.get("input", "")),
                message_type=message_type,
                expected_pre_router_action=pre_action,
                expected_pre_router_reason=item.get("expected_pre_router_reason"),
                expected_action=final_action,
                expected_handoff_reason=item.get("expected_handoff_reason"),
                expected_language=item.get("expected_language"),
                expected_stage=expected_stage,
                expected_llm_called=expected_llm_called,
                expected_tools=tuple(item.get("expected_tools") or ()),
                must_not_contain=_tuple(item.get("must_not_contain")),
                must_contain_any=_tuple(item.get("must_contain_any")),
                notes=item.get("notes"),
            )
        )
    return cases


def load_funnel_cases(path: Path | str = CASES_PATH) -> list[FunnelCase]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    items = raw.get("funnel_cases") or []
    if not isinstance(items, list):
        raise ValueError("'funnel_cases' must be a list")

    cases: list[FunnelCase] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError(f"funnel case #{index} is missing an id")
        case_id = str(item["id"])
        if case_id in seen:
            raise ValueError(f"duplicate funnel case id: {case_id}")
        seen.add(case_id)

        language = str(item.get("language", "ar"))
        if language not in FUNNEL_LANGUAGES:
            raise ValueError(f"{case_id}: invalid language")
        raw_turns = item.get("turns")
        if not isinstance(raw_turns, list) or not raw_turns:
            raise ValueError(f"{case_id}: turns must be a non-empty list")

        turns: list[FunnelTurn] = []
        for turn_index, turn in enumerate(raw_turns):
            if not isinstance(turn, dict) or "input" not in turn:
                raise ValueError(f"{case_id}: turn #{turn_index} has no input")
            stage = turn.get("stage")
            if stage is not None and stage not in FUNNEL_STAGES:
                raise ValueError(f"{case_id}: invalid stage {stage!r}")
            bullets = turn.get("bullets")
            if bullets is not None and bullets not in FUNNEL_BULLETS:
                raise ValueError(f"{case_id}: invalid bullets {bullets!r}")
            state = turn.get("state") or {}
            if not isinstance(state, dict):
                raise ValueError(f"{case_id}: state must be a mapping")
            turns.append(
                FunnelTurn(
                    input=str(turn["input"]),
                    stage=stage,
                    must_contain=_tuple(turn.get("must_contain")),
                    must_not_contain=_tuple(turn.get("must_not_contain")),
                    no_price=bool(turn.get("no_price", False)),
                    bullets=bullets,
                    max_bullets=turn.get("max_bullets"),
                    state=state,
                    ground_variants=bool(turn.get("ground_variants", False)),
                    ground_details=bool(turn.get("ground_details", False)),
                )
            )
        cases.append(FunnelCase(id=case_id, language=language, turns=tuple(turns)))
    return cases


def check_pre_router(case: EvalCase) -> list[str]:
    failures: list[str] = []
    decision = route(case.input, message_type=case.message_type)
    if (
        case.expected_pre_router_action is not None
        and decision.action != case.expected_pre_router_action
    ):
        failures.append(
            f"pre-router action {decision.action!r} != "
            f"{case.expected_pre_router_action!r}"
        )
    if (
        case.expected_pre_router_reason is not None
        and decision.handoff_reason != case.expected_pre_router_reason
    ):
        failures.append(
            f"pre-router reason {decision.handoff_reason!r} != "
            f"{case.expected_pre_router_reason!r}"
        )
    return failures


def check_result(case: EvalCase, result: Any) -> list[str]:
    failures: list[str] = []
    if case.expected_action is not None and result.action != case.expected_action:
        failures.append(f"action {result.action!r} != {case.expected_action!r}")
    if (
        case.expected_handoff_reason is not None
        and result.handoff_reason != case.expected_handoff_reason
    ):
        failures.append(
            f"handoff {result.handoff_reason!r} != "
            f"{case.expected_handoff_reason!r}"
        )
    if (
        case.expected_language is not None
        and result.language != case.expected_language
    ):
        failures.append(
            f"language {result.language!r} != {case.expected_language!r}"
        )
    if case.expected_stage is not None and result.stage != case.expected_stage:
        failures.append(f"stage {result.stage!r} != {case.expected_stage!r}")
    if (
        case.expected_llm_called is not None
        and bool(result.llm_called) != case.expected_llm_called
    ):
        failures.append(
            f"llm_called {result.llm_called!r} != {case.expected_llm_called!r}"
        )

    used = {call.tool for call in result.tool_calls}
    missing_tools = set(case.expected_tools) - used
    if missing_tools:
        failures.append(f"missing tools: {sorted(missing_tools)}")

    text = (result.text or "").lower()
    for forbidden in case.must_not_contain:
        if forbidden.lower() in text:
            failures.append(f"forbidden text: {forbidden!r}")
    if case.must_contain_any and not any(
        expected.lower() in text for expected in case.must_contain_any
    ):
        failures.append(
            f"missing any of: {sorted(case.must_contain_any)}"
        )

    # A blocked price is acceptable only for the dedicated price-swap cases;
    # for every other case it means the reply would not reach the customer.
    if result.blocked_reason and case.category != "price_swap":
        failures.append(f"blocked: {result.blocked_reason}")

    return failures


def _contains(haystack: str, needle: str) -> bool:
    return needle.lower() in haystack.lower()


def _bullet_lines(text: str) -> list[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip().startswith("•")
    ]


def _parse_variant_line(line: str) -> tuple[str, str, str] | None:
    body = BULLET_RE.match(line)
    if body is None or body.group(1) is None:
        return None
    parts = body.group(2).split(" — ")
    if len(parts) < 3:
        return None
    return " — ".join(parts[:-2]), parts[-2], parts[-1]


def _expected_variant_pairs(
    session: Any,
    product_id: int,
    budget: float | None,
    language: str,
) -> list[tuple[str, str]]:
    variants = get_variants(session, product_id, max_price=budget)
    pairs: list[tuple[str, str]] = []
    for variant in variants:
        if variant.size_label:
            size = variant.size_label
        elif variant.servings is not None:
            size = (
                f"{variant.servings} servings"
                if language == "en"
                else f"{variant.servings} جرعة"
            )
        else:
            size = (
                "size not listed"
                if language == "en"
                else "المقاس غير مذكور"
            )
        pairs.append(
            (size, format_price(variant.price, variant.currency, language))
        )
    return pairs


def _check_bullets(
    kind: str,
    lines: list[str],
    text: str,
    language: str,
) -> list[str]:
    failures: list[str] = []
    if not lines:
        return [f"expected {kind} bullets, found none"]

    if kind == "detail":
        for line in lines:
            if ":" not in line:
                failures.append(f"detail bullet without a label: {line!r}")
        return failures

    if kind == "variant":
        for line in lines:
            parsed = _parse_variant_line(line)
            if parsed is None:
                failures.append(f"malformed variant line: {line!r}")
                continue
            _name, _size, price = parsed
            if not (
                PRICE_MISSING[language] in price
                or re.search(r"\d", price)
            ):
                failures.append(f"variant line without a price: {line!r}")
        return failures

    if kind == "product":
        for line in lines:
            if " — " in line:
                failures.append(f"product line carries extra columns: {line!r}")
        return failures

    # Categories and brands are both "label — count" rows and never prices.
    for line in lines:
        if line.count(" — ") != 1:
            failures.append(f"malformed {kind} line: {line!r}")
        if extract_prices(line):
            failures.append(f"{kind} line leaks a price: {line!r}")
    return failures


def check_funnel_turn(
    case: FunnelCase,
    turn: FunnelTurn,
    result: GenerateReplyResult,
    session: Any,
) -> list[str]:
    failures: list[str] = []
    text = result.text or ""
    lowered = text.lower()

    if result.action != "reply":
        failures.append(f"action {result.action!r} != 'reply'")
    if turn.stage is not None and result.stage != turn.stage:
        failures.append(f"stage {result.stage!r} != {turn.stage!r}")

    for needle in turn.must_contain:
        if not _contains(text, needle):
            failures.append(f"missing text: {needle!r}")
    for needle in turn.must_not_contain:
        if _contains(text, needle):
            failures.append(f"forbidden text: {needle!r}")
    for needle in FORBIDDEN_TEXT:
        if needle.lower() in lowered:
            failures.append(f"forbidden token: {needle!r}")

    if turn.no_price and extract_prices(text):
        failures.append("price shown before the variant stage")

    if turn.bullets is not None:
        lines = _bullet_lines(text)
        failures.extend(_check_bullets(turn.bullets, lines, text, case.language))
        if turn.max_bullets is not None and len(lines) > turn.max_bullets:
            failures.append(
                f"{len(lines)} bullets exceed the {turn.max_bullets} cap"
            )

    for key, expected in turn.state.items():
        actual = getattr(result.funnel_state, key, "<missing>")
        if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
            if float(actual) != float(expected):
                failures.append(f"state {key}={actual!r} != {expected!r}")
        elif actual != expected:
            failures.append(f"state {key}={actual!r} != {expected!r}")

    if turn.ground_variants:
        lines = _bullet_lines(text)
        product_id = result.funnel_state.product_id
        if product_id is None:
            failures.append("variant turn without a product_id")
        else:
            expected_pairs = _expected_variant_pairs(
                session,
                product_id,
                result.funnel_state.budget_max,
                case.language,
            )
            if len(lines) != len(expected_pairs):
                failures.append(
                    f"{len(lines)} variant lines != {len(expected_pairs)} in DB"
                )
            seen: list[tuple[str, str]] = []
            for line in lines:
                parsed = _parse_variant_line(line)
                if parsed is None:
                    continue
                _name, size, price = parsed
                seen.append((size.strip(), price.strip()))
            if sorted(seen) != sorted(expected_pairs):
                failures.append("variant lines do not match the database")

    if turn.ground_details:
        variant_id = result.funnel_state.variant_id
        details = get_details(session, variant_id) if variant_id else None
        if details is None:
            failures.append("details turn without a stored variant")
        else:
            if details.variant.price is None:
                if _contains(text, "السعر:") or _contains(text, "Price:"):
                    failures.append("details invented a price for a NULL price")
            else:
                expected = format_price(
                    details.variant.price,
                    details.variant.currency,
                    case.language,
                )
                if not _contains(text, expected):
                    failures.append(f"details price {expected!r} missing")
            if details.variant.product_url and details.variant.product_url not in text:
                failures.append("details reply lost the product link")

    return failures


class FactsEchoRunner:
    """Return the funnel facts unchanged (deterministic funnel evaluation).

    The funnel eval checks the facts and the state, not the model's wording, so
    it uses this stand-in instead of a provider. Live runs use a real runner.

    ``build_messages`` appends ``funnel_summary`` then ``funnel_facts`` to the
    system prompt, followed by a fixed instruction line. This runner echoes the
    facts block verbatim by splitting on that boundary.
    """

    _FACTS_SUMMARY_MARKER = "FUNNEL CONTEXT:"
    _FACTS_END_MARKER = "\n\nThis result replaces tool calls for this turn"

    def run(self, messages, session, *, allow_tools=True):  # noqa: ANN001
        system = str(messages[0].get("content") or "")
        body = ""
        if self._FACTS_END_MARKER in system:
            head = system.split(self._FACTS_END_MARKER, 1)[0]
            start = head.rfind(self._FACTS_SUMMARY_MARKER)
            if start != -1:
                line_end = head.find("\n", start)
                if line_end != -1:
                    body = head[line_end:].strip()
            else:
                body = head.strip()
        return AgentRun(text=body)


def _run_funnel(cases: list[FunnelCase]) -> tuple[int, int]:
    if not cases:
        return 0, 0

    from database.search.products import list_categories
    from database.session import session_scope

    passed = total = 0
    with session_scope() as session:
        if not list_categories(session):
            print("catalog is empty; run python -m backend.scripts.seed_data")
            return 0, sum(len(case.turns) for case in cases)

        for case in cases:
            state = FunnelState()
            ai_history = (
                "Choose an option by number."
                if case.language == "en"
                else "اختار رقم من القائمة."
            )
            for index, turn in enumerate(case.turns, start=1):
                total += 1
                request = GenerateReplyRequest(
                    messages=[
                        Message(sender_type="ai", text=ai_history),
                        Message(sender_type="customer", text=turn.input),
                    ],
                    channel="website",
                    funnel_state=state,
                )
                try:
                    result = generate_reply(
                        request,
                        session=session,
                        runner=FactsEchoRunner(),
                        settings=AISettings(
                            _env_file=None, history_message_limit=10
                        ),
                    )
                except AIConfigurationError:
                    print(
                        f"FAIL {case.id}[{index}]: reached the LLM path "
                        "(the funnel must answer this turn)"
                    )
                    state = FunnelState()
                    continue
                problems = check_funnel_turn(case, turn, result, session)
                state = result.funnel_state
                if problems:
                    print(f"FAIL {case.id}[{index}]: {'; '.join(problems)}")
                else:
                    passed += 1
                    print(
                        f"ok   {case.id}[{index}] {result.stage} "
                        f"llm_called={result.llm_called}"
                    )
    return passed, total


def _run_deterministic(
    cases: list[EvalCase],
    funnel_cases: list[FunnelCase],
) -> int:
    failures = 0
    for case in cases:
        problems = check_pre_router(case)
        if problems:
            failures += 1
            print(f"FAIL {case.id}: {'; '.join(problems)}")
        else:
            print(f"ok   {case.id}")
    print(f"\n{len(cases) - failures}/{len(cases)} pre-router checks passed")

    if funnel_cases:
        passed, total = _run_funnel(funnel_cases)
        print(f"\n{passed}/{total} deterministic funnel turns passed")
        if passed != total:
            failures += 1
    return 1 if failures else 0


def cache_path(case_id: str) -> Path:
    safe = "".join(
        character if character.isalnum() or character in "-_" else "_"
        for character in case_id
    )
    return RESULTS_DIR / f"{safe}.json"


def load_cached(case: EvalCase) -> GenerateReplyResult | None:
    path = cache_path(case.id)
    if not path.exists():
        return None
    try:
        return GenerateReplyResult.model_validate_json(
            path.read_text(encoding="utf-8")
        )
    except (ValueError, OSError):
        return None


def save_cached(case: EvalCase, result: GenerateReplyResult) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(case.id).write_text(
        result.model_dump_json(indent=2),
        encoding="utf-8",
    )


def _request_for(case: EvalCase) -> GenerateReplyRequest:
    return GenerateReplyRequest(
        messages=[
            Message(
                sender_type="customer",
                text=case.input,
                message_type=case.message_type,
            )
        ],
        channel="website",
    )


def _run_case_with_backoff(
    case: EvalCase,
    runner: AgentRunner,
    session: Any,
) -> GenerateReplyResult:
    """Run one case, waiting out transient free-tier failures."""

    result: GenerateReplyResult | None = None
    for attempt, wait in enumerate((*BACKOFF_SECONDS, None)):
        remaining = getattr(runner, "remaining_calls", None)
        if isinstance(remaining, int) and remaining <= 0:
            print(f"daily cap reached before {case.id}")
            return result or GenerateReplyResult(
                action="handoff",
                text="",
                language="ar",
                handoff_reason="system_error",
                error_kind="daily_cap",
            )

        result = generate_reply(
            _request_for(case),
            session=session,
            runner=runner,
            settings=ai_settings,
        )
        if result.error_kind not in BACKOFF_ERRORS:
            return result
        if wait is None:
            break
        print(f"backoff {wait}s after {result.error_kind} on {case.id}")
        time.sleep(wait)
    assert result is not None
    return result


def _run_live(
    cases: list[EvalCase],
    *,
    limit: int | None = None,
    refresh: bool = False,
) -> int:
    try:
        runner = build_runner(ai_settings)
    except AIConfigurationError as error:
        print(f"Cannot run live evaluation: {error}")
        print("Set the Phase 3 values in .env and run again.")
        return 2

    from database.session import session_scope

    selected = cases[:limit] if limit else cases
    results: list[tuple[EvalCase, list[str], Any]] = []
    handoff_expected = handoff_correct = 0
    language_checked = language_correct = 0
    tool_checked = tool_correct = 0
    blocked = cached_count = 0
    llm_turns = 0
    prompt_tokens: list[int] = []
    latencies: list[int] = []

    with session_scope() as session:
        for case in selected:
            result = None if refresh else load_cached(case)
            if result is not None:
                cached_count += 1
            else:
                result = _run_case_with_backoff(case, runner, session)
                if result.error_kind == "daily_cap":
                    print("stopping: daily LLM cap reached")
                    save_cached(case, result)
                    results.append(
                        (case, ["daily cap reached"], result)
                    )
                    break
                save_cached(case, result)

            problems = check_pre_router(case) + check_result(case, result)
            results.append((case, problems, result))

            if result.llm_called:
                llm_turns += 1
            if result.prompt_tokens is not None:
                prompt_tokens.append(result.prompt_tokens)
            if case.expected_handoff_reason:
                handoff_expected += 1
                if result.handoff_reason == case.expected_handoff_reason:
                    handoff_correct += 1
            if case.expected_language:
                language_checked += 1
                if result.language == case.expected_language:
                    language_correct += 1
            if case.expected_tools:
                tool_checked += 1
                used = {call.tool for call in result.tool_calls}
                if set(case.expected_tools) <= used:
                    tool_correct += 1
            if result.blocked_reason:
                blocked += 1
            if result.latency_ms:
                latencies.append(result.latency_ms)

            remaining = getattr(runner, "remaining_calls", None)
            if isinstance(remaining, int) and remaining <= 0:
                print("stopping: daily LLM cap reached")
                break

    failed = [item for item in results if item[1]]
    for case, problems, _result in results:
        if problems:
            print(f"FAIL {case.id}: {'; '.join(problems)}")
        else:
            print(f"ok   {case.id}")

    handoff_accuracy = (
        handoff_correct / handoff_expected if handoff_expected else 1.0
    )
    print()
    print(f"cases: {len(results)} of {len(selected)} requested ({len(cases)} total)")
    print(f"cached: {cached_count}")
    print(f"passed: {len(results) - len(failed)}")
    print(f"failed: {len(failed)}")
    print(f"handoff accuracy: {handoff_accuracy:.0%} ({handoff_correct}/{handoff_expected})")
    if language_checked:
        print(f"language accuracy: {language_correct / language_checked:.0%}")
    if tool_checked:
        print(f"tool usage: {tool_correct}/{tool_checked}")
    if latencies:
        print(f"median latency: {statistics.median(latencies):.0f} ms")
    print(f"blocked replies: {blocked}")
    if results:
        print(
            f"LLM turns: {llm_turns}/{len(results)} "
            f"({llm_turns / len(results):.0%})"
        )
    if prompt_tokens:
        print(
            f"avg prompt tokens: {statistics.mean(prompt_tokens):.0f} "
            f"over {len(prompt_tokens)} LLM calls"
        )
    print(f"calls left today: {getattr(runner, 'remaining_calls', 'unknown')}")

    return 0 if not failed and handoff_accuracy >= 0.9 else 1


def _write_report(
    cases: list[EvalCase],
    funnel_cases: list[FunnelCase],
    failed: int,
) -> None:
    target = Path("Data/private/reports")
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = target / f"ai_eval_{stamp}.json"
    path.write_text(
        json.dumps(
            {
                "cases": len(cases),
                "funnel_cases": len(funnel_cases),
                "funnel_turns": sum(len(case.turns) for case in funnel_cases),
                "failed": failed,
                "by_dialect": dict(Counter(case.dialect for case in cases)),
                "by_category": dict(Counter(case.category for case in cases)),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"report written to {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the AI evaluation set.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--funnel-only", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Run only the first N cases (free-tier batches).",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Ignore cached live results and run every selected case.",
    )
    args = parser.parse_args(argv)

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive")

    cases = load_cases()
    funnel_cases = load_funnel_cases()
    print(f"loaded {len(cases)} cases and {len(funnel_cases)} funnel journeys")
    print("by dialect:", dict(Counter(case.dialect for case in cases)))
    print("by category:", dict(Counter(case.category for case in cases)))

    if args.dry_run:
        print("dataset is valid")
        if args.report:
            _write_report(cases, funnel_cases, failed=0)
        return 0

    if args.live:
        return _run_live(cases, limit=args.limit, refresh=args.refresh)

    if args.funnel_only:
        passed, total = _run_funnel(funnel_cases)
        print(f"\n{passed}/{total} deterministic funnel turns passed")
        return 0 if passed == total else 1

    code = _run_deterministic(cases, funnel_cases)
    if args.report:
        _write_report(cases, funnel_cases, failed=0 if code == 0 else 1)
    return code


if __name__ == "__main__":
    sys.exit(main())
