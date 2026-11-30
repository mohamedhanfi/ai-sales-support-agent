import json
import logging
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.orm import Session

from ai.agent import (
    AIConfigurationError,
    AgentError,
    DailyCallLimiter,
    DailyCapReached,
    OpenRouterRunner,
    _log_tool_call,
    build_runner,
    default_limiter,
)
from ai.config import AISettings
from ai.tools import ToolResult
from database.models import Product, ProductVariant
from database.search.normalize import normalize


def make_product(session: Session) -> Product:
    product = Product(
        external_product_key="brand-a:whey",
        name="واي بروتين",
        name_norm=normalize("واي بروتين"),
        brand="Brand A",
        brand_key="brand_a",
        brand_norm=normalize("Brand A"),
        category_key="whey_protein",
        category_norm=normalize("whey protein"),
        subtypes=["whey"],
        variants=[
            ProductVariant(
                external_variant_key="v1",
                size_label="2 kg",
                price=Decimal("1500"),
                currency="EGP",
                flavors=[],
                product_url="https://example.com/p1",
            )
        ],
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product


def response(payload: dict) -> httpx.Response:
    return httpx.Response(200, json=payload)


def text_response(text: str, *, tokens: tuple[int, int] = (10, 5)) -> dict:
    return {
        "model": "test-model",
        "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
        "choices": [{"message": {"content": text}}],
    }


def raw_tool_response(
    name: str,
    raw_arguments: str,
    call_id: str = "call_1",
) -> dict:
    return {
        "model": "test-model",
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": raw_arguments,
                            },
                        }
                    ],
                }
            }
        ],
    }


def tool_response(name: str, arguments: dict, call_id: str = "call_1") -> dict:
    return raw_tool_response(name, json.dumps(arguments), call_id)


def runner_with(
    handler,
    *,
    max_calls: int = 10,
    max_tool_rounds: int = 6,
) -> OpenRouterRunner:
    return OpenRouterRunner(
        api_key="test-key",
        base_url="https://example.com/api/v1",
        model="test-model",
        timeout_seconds=5,
        max_tool_rounds=max_tool_rounds,
        limiter=DailyCallLimiter(max_calls),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_runner_executes_tool_then_returns_text(session: Session) -> None:
    make_product(session)
    calls = iter(
        [
            tool_response("find_products", {"query": "واي"}),
            text_response("سعره 1500 جنيه"),
        ]
    )
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return response(next(calls))

    run = runner_with(handler).run([{"role": "user", "content": "بكام؟"}], session)

    assert run.text == "سعره 1500 جنيه"
    assert run.tool_calls[0].tool == "find_products"
    assert run.prices[0].amount == Decimal("1500")
    assert run.prompt_tokens == 17
    assert run.completion_tokens == 8
    assert any(message["role"] == "tool" for message in seen[1]["messages"])


def test_runner_returns_handoff_request(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response(
            tool_response("request_human_handoff", {"reason": "complaint"})
        )

    run = runner_with(handler).run([{"role": "user", "content": "شكوى"}], session)

    assert run.handoff_reason == "complaint"
    assert run.tool_calls[0].tool == "request_human_handoff"


def test_runner_maps_timeout_to_agent_error(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "timeout"
    assert error.value.retryable


def test_runner_maps_5xx_to_transient_server_error(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "server_error"
    assert error.value.retryable


def test_runner_maps_429_to_rate_limit_with_retry_after(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"error": "slow down"},
            headers={"Retry-After": "1.5"},
        )

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "rate_limit"
    assert error.value.retry_after == pytest.approx(1.5)
    assert error.value.retryable


def test_runner_maps_404_to_model_not_found(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model not found"})

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "model_not_found"
    assert not error.value.retryable


def test_runner_marks_a_malformed_tool_call(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response(
            {
                "model": "test-model",
                "choices": [
                    {"message": {"content": None, "tool_calls": [1]}}
                ],
            }
        )

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "malformed_tool_call"
    assert not error.value.retryable


def test_runner_treats_other_4xx_as_non_retryable(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad request"})

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "client_error"
    assert not error.value.retryable


def test_runner_reports_unknown_tool_name_to_the_model(
    session: Session,
) -> None:
    calls = iter(
        [
            tool_response("delete_everything", {}),
            text_response("المعلومة غير متاحة."),
        ]
    )
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return response(next(calls))

    run = runner_with(handler).run([{"role": "user", "content": "hi"}], session)

    assert run.text == "المعلومة غير متاحة."
    error_tool = run.tool_results[0]
    assert error_tool.name == "delete_everything"
    assert "unknown tool" in str(error_tool.data["error"])
    tool_message = seen[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert "unknown tool" in tool_message["content"]


def test_runner_reports_invalid_json_arguments_to_the_model(
    session: Session,
) -> None:
    calls = iter(
        [
            raw_tool_response("find_products", "{not valid json"),
            text_response("جرب تاني."),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return response(next(calls))

    run = runner_with(handler).run([{"role": "user", "content": "hi"}], session)

    assert run.text == "جرب تاني."
    assert "not valid JSON" in str(run.tool_results[0].data["error"])


def test_runner_reports_ill_typed_arguments_to_the_model(
    session: Session,
) -> None:
    calls = iter(
        [
            tool_response("compare_variants", {"variant_ids": ["a", "b"]}),
            text_response("مش قادر أقارن."),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return response(next(calls))

    run = runner_with(handler).run([{"role": "user", "content": "hi"}], session)

    assert run.text == "مش قادر أقارن."
    assert run.tool_results[0].data.get("error")


def test_runner_stops_at_max_tool_rounds(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response(tool_response("find_products", {"query": "واي"}))

    with pytest.raises(AgentError) as error:
        runner_with(handler, max_tool_rounds=2).run(
            [{"role": "user", "content": "بكام؟"}],
            session,
        )
    assert error.value.kind == "max_tool_rounds"
    assert not error.value.retryable


def test_runner_logs_every_tool_call(
    session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    make_product(session)
    calls = iter(
        [
            tool_response("find_products", {"query": "واي"}),
            text_response("سعره 1500 جنيه"),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return response(next(calls))

    with caplog.at_level(logging.INFO, logger="ai.agent"):
        runner_with(handler).run([{"role": "user", "content": "بكام؟"}], session)

    record = next(
        record for record in caplog.records if "tool_call" in record.getMessage()
    )
    message = record.getMessage()
    assert "name=find_products" in message
    assert "source=" in message
    assert "duration_ms=" in message


def test_tool_call_logging_handles_decimal_arguments(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Regression: a validated max_price is a Decimal, and json.dumps used to
    # raise TypeError, turning the whole reply into a 500.
    result = ToolResult(
        name="find_products",
        arguments={"max_price": Decimal("2000")},
        source={"table": "products", "id": [1], "updated_at": None},
        data={},
    )

    with caplog.at_level(logging.INFO, logger="ai.agent"):
        _log_tool_call(result, 3)

    message = caplog.records[-1].getMessage()
    assert "name=find_products" in message
    assert "max_price" in message
    assert "2000" in message


def test_runner_daily_cap_blocks_second_call(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response(tool_response("find_products", {"query": "واي"}))

    with pytest.raises(DailyCapReached):
        runner_with(handler, max_calls=1).run(
            [{"role": "user", "content": "بكام؟"}],
            session,
        )


def test_daily_limiter_counts_within_the_day() -> None:
    limiter = DailyCallLimiter(2)
    assert limiter.consume()
    assert limiter.consume()
    assert not limiter.consume()
    assert limiter.remaining == 0


def test_default_limiter_is_shared_per_cap() -> None:
    assert default_limiter(7) is default_limiter(7)


def test_build_runner_requires_phase_3_settings() -> None:
    with pytest.raises(AIConfigurationError) as error:
        build_runner(AISettings(_env_file=None))
    message = str(error.value)
    assert "OPENROUTER_API_KEY" in message
    assert "HISTORY_MESSAGE_LIMIT" not in message
    assert "LLM_TIMEOUT_SECONDS" in message
    assert "LLM_MAX_TOOL_ROUNDS" in message


def test_build_runner_uses_configured_tool_rounds() -> None:
    runner = build_runner(
        AISettings(
            _env_file=None,
            openrouter_api_key="test-key",
            openrouter_base_url="https://example.com/api/v1",
            openrouter_model="test-model",
            llm_timeout_seconds=5,
            llm_max_calls_per_day=10,
            llm_max_tool_rounds=3,
        )
    )
    assert runner.remaining_calls == 10

