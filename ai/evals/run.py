"""Manual AI evaluation run (SID 14.4).

Usage (from the repository root)::

    python -m ai.evals.run                    # deterministic pre-router checks
    python -m ai.evals.run --dry-run          # validate the dataset only
    python -m ai.evals.run --live             # requires Phase 3 settings
    python -m ai.evals.run --live --limit 5   # small free-tier batch
    python -m ai.evals.run --live --refresh   # ignore the result cache

The live mode needs ``OPENROUTER_API_KEY``, ``OPENROUTER_BASE_URL``,
``OPENROUTER_MODEL``, ``LLM_TIMEOUT_SECONDS``, ``LLM_MAX_CALLS_PER_DAY``,
``LLM_MAX_TOOL_ROUNDS`` and ``HISTORY_MESSAGE_LIMIT``. It also expects the
product catalog to be imported.

Live results are cached per case under ``ai/evals/results/`` (gitignored) so a
partial run resumes where it stopped. Free models have a low daily request
cap; the runner backs off on 429 and stops before exceeding the cap.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ai.agent import AIConfigurationError, AgentRunner, build_runner
from ai.config import ai_settings
from ai.contract import GenerateReplyRequest, GenerateReplyResult, Message
from ai.pre_router import route
from ai.service import generate_reply

CASES_PATH = Path(__file__).with_name("cases.yaml")
RESULTS_DIR = Path(__file__).with_name("results")
PRE_ACTIONS = {"pass", "handoff"}
FINAL_ACTIONS = {"reply", "handoff"}

# Transient failures worth waiting out on a free tier.
BACKOFF_ERRORS = frozenset({"timeout", "rate_limit", "server_error", "connection"})
BACKOFF_SECONDS = (2, 5, 10)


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
    expected_tools: tuple[str, ...]
    must_not_contain: tuple[str, ...]
    must_contain_any: tuple[str, ...]
    notes: str | None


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
                expected_tools=tuple(item.get("expected_tools") or ()),
                must_not_contain=tuple(item.get("must_not_contain") or ()),
                must_contain_any=tuple(item.get("must_contain_any") or ()),
                notes=item.get("notes"),
            )
        )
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


def _run_deterministic(cases: list[EvalCase]) -> int:
    failures = 0
    for case in cases:
        problems = check_pre_router(case)
        if problems:
            failures += 1
            print(f"FAIL {case.id}: {'; '.join(problems)}")
        else:
            print(f"ok   {case.id}")
    print(f"\n{len(cases) - failures}/{len(cases)} deterministic checks passed")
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
    print(f"calls left today: {getattr(runner, 'remaining_calls', 'unknown')}")

    return 0 if not failed and handoff_accuracy >= 0.9 else 1


def _write_report(cases: list[EvalCase], failed: int) -> None:
    target = Path("Data/private/reports")
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = target / f"ai_eval_{stamp}.json"
    path.write_text(
        json.dumps(
            {
                "cases": len(cases),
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
    print(f"loaded {len(cases)} cases")
    print("by dialect:", dict(Counter(case.dialect for case in cases)))
    print("by category:", dict(Counter(case.category for case in cases)))

    if args.dry_run:
        print("dataset is valid")
        if args.report:
            _write_report(cases, failed=0)
        return 0

    if args.live:
        return _run_live(cases, limit=args.limit, refresh=args.refresh)

    code = _run_deterministic(cases)
    if args.report:
        _write_report(cases, failed=0 if code == 0 else 1)
    return code


if __name__ == "__main__":
    sys.exit(main())
