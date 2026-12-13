"""Gemini runner tests (SID 5.10).

The native Gemini endpoint is not OpenAI-shaped, so these tests pin the three
places where a silent mistake would break production:

* the request must use ``x-goog-api-key`` and the native URL, not ``?key=``;
* ``functionDeclarations`` must be Gemini schemas (one uppercase type,
  ``nullable`` instead of union types);
* a tool round must send back both the model ``functionCall`` parts and a
  ``user`` turn of ``functionResponse`` parts, with tools still declared.
"""

import json
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.orm import Session

from ai.agent import (
    AIConfigurationError,
    AgentError,
    DailyCallLimiter,
    DailyCapReached,
    GeminiRunner,
    build_runner,
)
from ai.config import AISettings
from database.models import Product, ProductVariant
from database.search.normalize import normalize

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta"
    "/models/gemini-2.5-flash:generateContent"
)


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


def gemini_text(text: str, tokens: tuple[int, int] = (12, 4)) -> dict:
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": text}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": tokens[0],
            "candidatesTokenCount": tokens[1],
        },
        "modelVersion": "gemini-2.5-flash-001",
    }


def gemini_call(
    name: str,
    arguments: dict,
    *,
    text: str = "",
    tokens: tuple[int, int] = (7, 3),
) -> dict:
    parts: list[dict] = []
    if text:
        parts.append({"text": text})
    parts.append({"functionCall": {"name": name, "args": arguments}})
    return {
        "candidates": [{"content": {"role": "model", "parts": parts}}],
        "usageMetadata": {
            "promptTokenCount": tokens[0],
            "candidatesTokenCount": tokens[1],
        },
        "modelVersion": "gemini-2.5-flash-001",
    }


def runner_with(
    handler,
    *,
    max_calls: int = 10,
    max_tool_rounds: int = 6,
    model: str = "gemini-2.5-flash",
) -> GeminiRunner:
    return GeminiRunner(
        api_key="test-key",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model=model,
        timeout_seconds=5,
        max_tool_rounds=max_tool_rounds,
        limiter=DailyCallLimiter(max_calls),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_gemini_executes_tool_then_returns_text(session: Session) -> None:
    make_product(session)
    calls = iter(
        [
            gemini_call("find_products", {"query": "واي"}),
            gemini_text("سعره 1500 جنيه"),
        ]
    )
    seen: list[httpx.Request] = []
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json=next(calls))

    run = runner_with(handler).run(
        [
            {"role": "system", "content": "SYSTEM RULES"},
            {"role": "user", "content": "بكام؟"},
        ],
        session,
    )

    assert run.text == "سعره 1500 جنيه"
    assert run.tool_calls[0].tool == "find_products"
    assert run.prices[0].amount == Decimal("1500")
    assert run.prompt_tokens == 19
    assert run.completion_tokens == 7

    # Native endpoint, key in a header, never in the URL.
    assert str(seen[0].url) == GEMINI_URL
    assert "key=" not in str(seen[0].url)
    assert seen[0].headers["x-goog-api-key"] == "test-key"

    # The system instruction is not a content turn.
    assert payloads[0]["systemInstruction"]["parts"][0]["text"] == "SYSTEM RULES"
    assert all(
        content["role"] != "system" for content in payloads[0]["contents"]
    )

    # Second round: tool declarations and system instruction again, and both
    # the functionCall and functionResponse turns present.
    second = payloads[1]
    assert second["tools"][0]["functionDeclarations"]
    assert second["systemInstruction"]["parts"][0]["text"] == "SYSTEM RULES"
    roles = [content["role"] for content in second["contents"]]
    assert roles[-2:] == ["model", "user"]
    assert "functionCall" in second["contents"][-2]["parts"][0]
    response_part = second["contents"][-1]["parts"][0]
    assert "functionResponse" in response_part
    assert response_part["functionResponse"]["name"] == "find_products"


def test_gemini_tool_schemas_are_valid_for_gemini(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=gemini_text("تم"))

    payloads: list[dict] = []

    def capture(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return handler(request)

    runner_with(capture).run([{"role": "user", "content": "hi"}], session)

    declarations = {
        item["name"]: item["parameters"]
        for item in payloads[0]["tools"][0]["functionDeclarations"]
    }
    find_params = declarations["find_products"]
    for value in find_params.values():
        if not isinstance(value, dict):
            continue
        assert not isinstance(value.get("type"), list)

    assert find_params["properties"]["query"]["type"] == "STRING"
    assert find_params["properties"]["category_key"]["type"] == "STRING"
    assert find_params["properties"]["category_key"]["nullable"] is True
    # max_price accepts a string or a number upstream; Gemini gets one type.
    assert find_params["properties"]["max_price"]["type"] == "STRING"
    assert find_params["properties"]["offset"]["type"] == "INTEGER"
    assert find_params["required"] == ["query"]

    handoff = declarations["request_human_handoff"]
    assert handoff["properties"]["reason"]["enum"]
    assert all(
        isinstance(value, str) for value in handoff["properties"]["reason"]["enum"]
    )


def test_gemini_returns_handoff_request(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=gemini_call(
                "request_human_handoff", {"reason": "complaint"}
            ),
        )

    run = runner_with(handler).run(
        [{"role": "user", "content": "شكوى"}], session
    )

    assert run.handoff_reason == "complaint"
    assert run.tool_calls[0].tool == "request_human_handoff"


def test_gemini_skips_thought_parts(session: Session) -> None:
    payload = gemini_text("الرد النهائي")
    payload["candidates"][0]["content"]["parts"] = [
        {"text": "أفكر في السؤال", "thought": True},
        {"text": "الرد النهائي"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    run = runner_with(handler).run([{"role": "user", "content": "hi"}], session)

    assert run.text == "الرد النهائي"


def test_gemini_echoes_function_call_thought_signature(session: Session) -> None:
    make_product(session)
    signed = gemini_call("find_products", {"query": "واي"})
    signed["candidates"][0]["content"]["parts"][0]["thoughtSignature"] = "sig-123"
    calls = iter([signed, gemini_text("تم")])
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json=next(calls))

    runner_with(handler).run([{"role": "user", "content": "واي"}], session)

    # Gemini 3 rejects the follow-up request when the signature is dropped.
    model_turn = payloads[1]["contents"][-2]
    assert model_turn["role"] == "model"
    assert model_turn["parts"][0]["thoughtSignature"] == "sig-123"


def test_gemini_drops_trailing_model_turns(session: Session) -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json=gemini_text("تم"))

    runner_with(handler).run(
        [
            {"role": "system", "content": "SYSTEM RULES"},
            {"role": "user", "content": "بكام؟"},
            {"role": "assistant", "content": "سعره 1500 جنيه"},
            {"role": "assistant", "content": "[Staff] أهلاً بيك"},
        ],
        session,
    )

    # Gemini answers 400 when contents end with a model turn.
    roles = [content["role"] for content in payloads[0]["contents"]]
    assert roles == ["user"]


def test_gemini_keeps_user_turn_after_model_history(session: Session) -> None:
    contents, system_instruction = GeminiRunner._to_gemini_contents(
        [
            {"role": "system", "content": "RULES"},
            {"role": "assistant", "content": "رد قديم"},
            {"role": "user", "content": "سؤال جديد"},
            {"role": "assistant", "content": "رد الموظف"},
        ]
    )
    assert system_instruction == "RULES"
    assert [content["role"] for content in contents] == ["model", "user"]


def test_gemini_reports_unknown_tool_to_the_model(session: Session) -> None:
    calls = iter(
        [
            gemini_call("delete_everything", {}),
            gemini_text("المعلومة غير متاحة."),
        ]
    )
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json=next(calls))

    run = runner_with(handler).run([{"role": "user", "content": "hi"}], session)

    assert run.text == "المعلومة غير متاحة."
    assert "unknown tool" in str(run.tool_results[0].data["error"])
    response = payloads[1]["contents"][-1]["parts"][0]["functionResponse"]
    assert "unknown tool" in json.dumps(response, ensure_ascii=False)


def test_gemini_maps_timeout_to_agent_error(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "timeout"
    assert error.value.retryable


def test_gemini_maps_429_to_rate_limit_with_retry_after(
    session: Session,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"error": {"message": "quota"}},
            headers={"Retry-After": "2"},
        )

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "rate_limit"
    assert error.value.retry_after == pytest.approx(2.0)


def test_gemini_maps_404_to_model_not_found(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"error": {"message": "model not found"}}
        )

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "model_not_found"
    assert not error.value.retryable


def test_gemini_surfaces_api_error_payload(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"error": {"code": 400, "message": "bad schema"}}
        )

    with pytest.raises(AgentError) as error:
        runner_with(handler).run([{"role": "user", "content": "hi"}], session)
    assert error.value.kind == "client_error"
    assert "bad schema" in str(error.value)


def test_gemini_stops_at_max_tool_rounds(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=gemini_call("list_brands", {})
        )

    with pytest.raises(AgentError) as error:
        runner_with(handler, max_tool_rounds=2).run(
            [{"role": "user", "content": "hi"}], session
        )
    assert error.value.kind == "max_tool_rounds"


def test_gemini_honours_the_daily_cap(session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=gemini_call("list_brands", {}))

    runner = runner_with(handler, max_calls=1)
    assert runner.remaining_calls == 1

    with pytest.raises(DailyCapReached):
        runner.run([{"role": "user", "content": "hi"}], session)
    assert runner.remaining_calls == 0


def test_gemini_rejects_list_style_model_ids() -> None:
    runner = runner_with(
        lambda request: httpx.Response(200, json=gemini_text("ok")),
        model="models/gemini-2.5-flash",
    )
    assert runner._url == GEMINI_URL


def test_build_runner_returns_a_gemini_runner() -> None:
    runner = build_runner(
        AISettings(
            _env_file=None,
            ai_provider="gemini",
            gemini_api_key="test-key",
            gemini_base_url="https://generativelanguage.googleapis.com/v1beta",
            gemini_model="gemini-2.5-flash",
            llm_timeout_seconds=5,
            llm_max_calls_per_day=10,
            llm_max_tool_rounds=3,
        )
    )
    assert isinstance(runner, GeminiRunner)
    assert runner.remaining_calls == 10


def test_build_runner_requires_gemini_settings() -> None:
    with pytest.raises(AIConfigurationError) as error:
        build_runner(AISettings(_env_file=None, ai_provider="gemini"))
    message = str(error.value)
    assert "GEMINI_API_KEY" in message
    assert "GEMINI_MODEL" in message


def test_build_runner_rejects_unknown_providers() -> None:
    with pytest.raises(AIConfigurationError):
        build_runner(AISettings(_env_file=None, ai_provider="anthropic"))
