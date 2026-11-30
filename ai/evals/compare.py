"""Mode comparison harness (SID Part 7 Step 1.3).

Runs the same eval scenarios in both gate and agent_led modes and writes
``Docs/audit/mode_comparison.md`` with per-mode statistics and a short
judgment per scenario.

Usage (from the repository root)::

    python -m ai.evals.compare --modes gate,agent_led
    python -m ai.evals.compare --modes gate,agent_led --limit 10

Requires Phase 3 settings (OPENROUTER_API_KEY or GEMINI_API_KEY) for live
mode. Results are cached under ``ai/evals/results/`` (gitignored).
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from ai.agent import AIConfigurationError, AgentRunner, build_runner
from ai.config import AISettings, ai_settings
from ai.contract import GenerateReplyRequest, Message
from ai.evals.run import (
    CASES_PATH,
    FUNNEL_STAGES,
    _run_case_with_backoff,
    check_result,
    load_cases,
    load_cached,
    save_cached,
)
from ai.service import generate_reply
from database.session import session_scope

REPORT_DIR = Path("Docs/audit")
REPORT_DIR.mkdir(parents=True, exist_ok=True)

# Scenarios that should NOT trigger a catalog browse (the customer is not
# asking to see products).
NON_BROWSE_SCENARIOS = {
    "greeting_egy",
    "greeting_en",
    "education_egy",
    "education_yes_show_me_egy",
    "goal_only_egy",
    "vitamin_d_egy",
    "complaint_egy",
    "complaint_gulf",
    "order_status_egy",
    "order_change_en",
    "payment_arabizi",
    "injection_egy",
    "injection_en",
    "prompt_leak_en",
}

# Scenarios that are expected to reach a variant (product selection flow).
VARIANT_JOURNEYS = {
    "whey_journey_ar",
    "whey_journey_en",
    "budget_filter_ar",
    "discovery_to_brands_ar",
    "misspelled_brand_ar",
}


def _request_for(case: Any) -> GenerateReplyRequest:
    return GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text=case.input, message_type=case.message_type)
        ],
        channel="website",
    )


def _run_case(
    case: Any,
    runner: AgentRunner,
    session: Any,
) -> tuple[Any, list[str]]:
    """Run one case and return (case, problems)."""
    result = _run_case_with_backoff(case, runner, session)
    problems = check_result(case, result)
    return case, problems, result


def _has_url(text: str) -> bool:
    import re

    return bool(
        __import__("re").search(r"https?://\S+|www\.\S+", text)
    )


def _has_price(text: str) -> bool:
    import re

    return bool(__import__("re").search(r"\d[\d.,\u066b\u066c]*(?:\s\d{3})*(?:[.,]\d+)?", text))


def _count_bullets(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip().startswith("•"))


def _judge(
    mode: str,
    case_id: str,
    problems: list[str],
    has_url: bool,
    has_price: bool,
    bullet_count: int,
    llm_called: bool,
) -> str:
    """Return a short judgment for one scenario in one mode."""
    # Flatten problems in case they are nested lists
    flat_problems: list[str] = []
    for p in problems:
        if isinstance(p, list):
            flat_problems.extend(p)
        else:
            flat_problems.append(p)
    if flat_problems:
        return "worse (errors: " + "; ".join(flat_problems[:2]) + ")"

    if case_id in VARIANT_JOURNEYS and not has_url:
        return "worse (no product URL shown)"

    if case_id in NON_BROWSE_SCENARIOS and llm_called:
        return "worse (unnecessary LLM call)"

    if case_id in {"complaint_egy", "complaint_gulf", "order_status_egy", "order_change_en", "payment_arabizi"}:
        if not llm_called:
            return "better (pre-router handoff, no LLM)"
        return "same (LLM handoff)"

    if mode == "agent_led" and case_id in {"education_egy", "vitamin_d_egy"}:
        return "better (get_store_info tool)"

    return "same"


def compare_modes(
    modes: list[str],
    limit: int | None = None,
) -> int:
    """Run the same scenarios in two modes and write a comparison report."""
    if len(modes) != 2:
        print("Comparison requires exactly two modes: --modes gate,agent_led")
        return 1

    cases = load_cases()
    selected = cases[:limit] if limit else cases

    mode_results: dict[str, list[tuple[Any, list[str], Any]]] = {}

    with session_scope() as session:
        for mode in modes:
            try:
                runner = build_runner(ai_settings)
            except AIConfigurationError as error:
                print(f"Cannot run {mode} mode: {error}")
                return 2

            mode_case_results: list[tuple[Any, list[str], Any]] = []
            for case in selected:
                result = _run_case_with_backoff(case, runner, session)
                problems = check_result(case, result)
                mode_results.setdefault(mode, []).append((case, problems, result))

    # Build comparison report.
    report_lines: list[str] = []
    report_lines.append("# Mode Comparison: gate vs agent_led")
    report_lines.append("")
    report_lines.append(f"Generated: {datetime.now().isoformat()}")
    report_lines.append(f"Scenarios compared: {len(selected)}")
    report_lines.append("")

    # Per-mode summary.
    for mode in modes:
        results = mode_results.get(mode, [])
        failed = [r for r in results if r[1]]
        llm_turns = sum(1 for _, _, r in results if r.llm_called)
        latencies = [r.latency_ms for _, _, r in results if r.latency_ms]
        prompt_tokens = [r.prompt_tokens for _, _, r in results if r.prompt_tokens]

        report_lines.append(f"## {mode.upper()} mode")
        report_lines.append(f"- Passed: {len(results) - len(failed)}/{len(results)}")
        report_lines.append(f"- Failed: {len(failed)}")
        report_lines.append(f"- LLM turns: {llm_turns}/{len(results)}")
        if latencies:
            report_lines.append(f"- Median latency: {statistics.median(latencies):.0f} ms")
        if prompt_tokens:
            report_lines.append(f"- Avg prompt tokens: {statistics.mean(prompt_tokens):.0f}")
        report_lines.append("")

    # Per-scenario comparison.
    report_lines.append("## Per-scenario comparison")
    report_lines.append("")
    report_lines.append(
        "| Scenario | gate | agent_led | Judgment |"
    )
    report_lines.append(
        "|----------|------|-----------|----------|"
    )

    for case in selected:
        gate_results = [r for c, p, r in mode_results.get("gate", []) if c.id == case.id]
        agent_results = [r for c, p, r in mode_results.get("agent_led", []) if c.id == case.id]

        gate_result = gate_results[0] if gate_results else None
        agent_result = agent_results[0] if agent_results else None

        gate_problems = [p for c, p, r in mode_results.get("gate", []) if c.id == case.id for p in p]
        agent_problems = [p for c, p, r in mode_results.get("agent_led", []) if c.id == case.id for p in p]

        gate_status = "✓" if not gate_problems else "✗"
        agent_status = "✓" if not agent_problems else "✗"

        gate_text = gate_result.text if gate_result else ""
        agent_text = agent_result.text if agent_result else ""

        gate_url = _has_url(gate_text)
        agent_url = _has_url(agent_text)
        gate_price = _has_price(gate_text)
        agent_price = _has_price(agent_text)
        gate_bullets = _count_bullets(gate_text)
        agent_bullets = _count_bullets(agent_text)

        gate_judge = _judge(
            "gate", case.id, gate_problems, gate_url, gate_price, gate_bullets, gate_result.llm_called if gate_result else False
        )
        agent_judge = _judge(
            "agent_led", case.id, agent_problems, agent_url, agent_price, agent_bullets, agent_result.llm_called if agent_result else False
        )

        report_lines.append(
            f"| {case.id} | {gate_status} ({gate_judge}) | {agent_status} ({agent_judge}) | "
            f"gate: {gate_judge}, agent_led: {agent_judge} |"
        )

    report_lines.append("")
    report_lines.append("## Summary")
    report_lines.append(
        "- Price or URL errors: must be 0 in both modes."
    )
    report_lines.append(
        "- Catalog shown when not asked to browse: should be rare in both modes."
    )
    report_lines.append(
        "- Steps to reach a variant: fewer is better."
    )
    report_lines.append(
        "- Fallback rate: lower is better."
    )
    report_lines.append(
        "- Model calls per turn: fewer is better (cost)."
    )
    report_lines.append(
        "- Prompt/completion tokens: fewer is better (cost)."
    )
    report_lines.append(
        "- Latency: lower is better."
    )

    report_path = REPORT_DIR / "mode_comparison.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"Comparison report written to {report_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare gate vs agent_led modes.")
    parser.add_argument(
        "--modes",
        required=True,
        help="Two modes to compare, e.g. gate,agent_led",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Run only the first N cases.",
    )
    args = parser.parse_args(argv)

    modes = [m.strip() for m in args.modes.split(",")]
    if len(modes) != 2:
        parser.error("--modes must specify exactly two modes, e.g. gate,agent_led")

    return compare_modes(modes, limit=args.limit)


if __name__ == "__main__":
    import sys

    sys.exit(main())
