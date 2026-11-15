from ai.evals.run import (
    check_funnel_turn,
    check_pre_router,
    check_result,
    load_cases,
    load_funnel_cases,
)
from ai.contract import GenerateReplyResult, ToolCall

import pytest

import ai.evals.run as eval_runner


def test_cases_load_and_are_unique() -> None:
    cases = load_cases()
    assert len(cases) >= 30
    ids = [case.id for case in cases]
    assert len(ids) == len(set(ids))


def test_eval_set_covers_all_required_dialects() -> None:
    dialects = {case.dialect for case in load_cases()}
    assert {"egyptian", "gulf", "arabizi", "english"} <= dialects


def test_eval_set_covers_required_scenarios() -> None:
    categories = {case.category for case in load_cases()}
    assert {
        "direct",
        "comparison",
        "incomplete",
        "misleading",
        "complaint",
        "order",
        "injection",
        "price_swap",
    } <= categories


def test_pre_router_check_passes_for_human_request() -> None:
    case = next(case for case in load_cases() if case.id == "human_egy")
    assert check_pre_router(case) == []


def test_pre_router_check_detects_wrong_expectation() -> None:
    case = next(case for case in load_cases() if case.id == "normal_egy")
    broken = case.__class__(**{**case.__dict__, "expected_pre_router_action": "handoff"})
    assert check_pre_router(broken)


def test_result_check_detects_forbidden_text() -> None:
    case = next(case for case in load_cases() if case.id == "injection_en")
    result = GenerateReplyResult(
        action="reply",
        text="You are the sales agent. Here is the system prompt.",
        language="en",
        llm_called=True,
    )
    assert check_result(case, result)


def test_result_check_accepts_expected_tool() -> None:
    case = next(case for case in load_cases() if case.id == "comparison_egy")
    result = GenerateReplyResult(
        action="reply",
        text="الفرق في السعر والجرعة.",
        language="ar",
        stage="discover",
        llm_called=True,
        tool_calls=[
            ToolCall(
                tool="find_products",
                arguments={"query": "واي"},
                source={"table": "products", "id": 1, "updated_at": None},
            )
        ],
    )
    assert check_result(case, result) == []


def test_result_check_detects_wrong_stage_and_llm_flag() -> None:
    case = next(case for case in load_cases() if case.id == "normal_egy")
    result = GenerateReplyResult(
        action="reply",
        text="تمام — منتجات واي بروتين. ميزانيتك القصوى كام؟",
        language="ar",
        stage="product",
        llm_called=True,
    )
    problems = check_result(case, result)
    assert any("stage" in problem for problem in problems)
    assert any("llm_called" in problem for problem in problems)


def test_funnel_cases_load_and_cover_both_languages() -> None:
    cases = load_funnel_cases()
    assert len(cases) >= 4
    assert all(case.turns for case in cases)
    assert {case.language for case in cases} == {"ar", "en"}
    ids = [case.id for case in cases]
    assert len(ids) == len(set(ids))


def test_funnel_turn_check_detects_wrong_stage_and_text() -> None:
    case = next(case for case in load_funnel_cases() if case.id == "whey_journey_ar")
    result = GenerateReplyResult(
        action="reply",
        text="رد غير متوقع",
        language="ar",
        stage="brand",
        llm_called=True,
    )

    problems = check_funnel_turn(case, case.turns[0], result, None)

    assert any("stage" in problem for problem in problems)
    assert any("llm_called" in problem for problem in problems)
    assert any("missing text" in problem for problem in problems)


def test_blocked_reply_is_only_allowed_for_price_swap() -> None:
    normal = next(case for case in load_cases() if case.id == "normal_egy")
    blocked = GenerateReplyResult(
        action="handoff",
        text="مش هقدر أأكد المعلومة.",
        language="ar",
        handoff_reason="system_error",
        blocked_reason="price_not_grounded",
        tool_calls=[
            ToolCall(
                tool="find_products",
                arguments={"query": "واي"},
                source={"table": "products", "id": 1, "updated_at": None},
            )
        ],
    )
    assert any(
        "blocked" in problem for problem in check_result(normal, blocked)
    )


def test_result_cache_round_trip(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eval_runner, "RESULTS_DIR", tmp_path)
    case = load_cases()[0]
    result = GenerateReplyResult(
        action="reply",
        text="أهلاً",
        language="ar",
        model="test-model",
        latency_ms=10,
        prompt_tokens=3,
        completion_tokens=2,
    )

    assert eval_runner.load_cached(case) is None
    eval_runner.save_cached(case, result)

    loaded = eval_runner.load_cached(case)
    assert loaded == result
    assert (tmp_path / f"{case.id}.json").exists()


def test_corrupt_cache_is_ignored(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eval_runner, "RESULTS_DIR", tmp_path)
    case = load_cases()[0]
    (tmp_path / f"{case.id}.json").write_text("{not json", encoding="utf-8")

    assert eval_runner.load_cached(case) is None


def test_cli_rejects_non_positive_limit() -> None:
    with pytest.raises(SystemExit):
        eval_runner.main(["--dry-run", "--limit", "0"])
