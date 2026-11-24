"""Model-name validation and provider probe tests (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest

from ai.model_check import (
    ProviderTarget,
    probe_target,
    strip_models_prefix,
    validate_model_name,
)


def gemini_target(model: str = "gemini-3.5-flash-lite") -> ProviderTarget:
    return ProviderTarget(
        role="primary",
        provider="gemini",
        model=model,
        api_key="test-key",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )


def openrouter_target(model: str = "vendor/model:free") -> ProviderTarget:
    return ProviderTarget(
        role="primary",
        provider="openrouter",
        model=model,
        api_key="test-key",
        base_url="https://openrouter.example/api/v1",
    )


def gemini_text(text: str = "OK") -> dict:
    return {
        "candidates": [
            {"content": {"role": "model", "parts": [{"text": text}]}}
        ]
    }


def gemini_tool() -> dict:
    return {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {"functionCall": {"name": "ping", "args": {"value": "pong"}}}
                    ],
                }
            }
        ]
    }


def openrouter_text(text: str = "OK") -> dict:
    return {"choices": [{"message": {"content": text}}]}


def openrouter_tool() -> dict:
    return {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "ping",
                                "arguments": json.dumps({"value": "pong"}),
                            },
                        }
                    ],
                }
            }
        ]
    }


def client_with(responses: list[httpx.Response]) -> httpx.Client:
    queue = iter(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        return next(queue)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_validate_model_name_accepts_api_ids() -> None:
    assert validate_model_name("gemini-3.5-flash-lite") is None
    assert validate_model_name("models/gemini-3.5-flash-lite") is None
    assert validate_model_name("vendor/model:free") is None
    assert strip_models_prefix("models/gemini-3.5-flash-lite") == (
        "gemini-3.5-flash-lite"
    )


@pytest.mark.parametrize(
    "name",
    [
        "Gemini 4 Hydrogen",
        "Gemini-3.5-flash-lite",
        "gemini 3.5 flash lite",
        "",
        "gemini-3.5 flash",
        "gemini@3.5",
    ],
)
def test_validate_model_name_rejects_display_names(name: str) -> None:
    error = validate_model_name(name)
    assert error
    if name:
        assert "API id" in error or "unsupported" in error or "empty" in error


def test_probe_rejects_a_display_name_without_network_calls() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json=gemini_text())

    probe = probe_target(
        gemini_target("Gemini 4 Hydrogen"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    assert probe.ok is False
    assert "API id" in (probe.error or "")
    assert called is False


def test_gemini_probe_checks_text_and_tool_calling() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200,
            json=gemini_text() if len(seen) == 1 else gemini_tool(),
        )

    probe = probe_target(
        gemini_target(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    assert probe.ok is True
    assert probe.text_ok is True
    assert probe.tool_ok is True
    assert probe.text_latency_ms is not None
    assert probe.tool_latency_ms is not None
    assert probe.error is None
    assert seen[0].endswith(
        "/models/gemini-3.5-flash-lite:generateContent"
    )
    assert "key=" not in seen[0]


def test_openrouter_probe_checks_text_and_tool_calling() -> None:
    responses = [
        httpx.Response(200, json=openrouter_text()),
        httpx.Response(200, json=openrouter_tool()),
    ]
    probe = probe_target(
        openrouter_target(),
        client=client_with(responses),
    )

    assert probe.ok is True
    assert probe.provider == "openrouter"
    assert probe.model == "vendor/model:free"


def test_probe_reports_http_404_and_provider_message() -> None:
    response = httpx.Response(
        404, json={"error": {"message": "model no longer available"}}
    )
    probe = probe_target(
        gemini_target("gemini-retired"),
        client=client_with([response]),
    )

    assert probe.ok is False
    assert "HTTP 404" in (probe.error or "")
    assert "model no longer available" in (probe.error or "")


def test_probe_reports_http_429() -> None:
    probe = probe_target(
        gemini_target(),
        client=client_with([httpx.Response(429, json={"error": "quota"})]),
    )

    assert probe.ok is False
    assert "HTTP 429" in (probe.error or "")


def test_probe_reports_empty_text_reply() -> None:
    probe = probe_target(
        gemini_target(),
        client=client_with([httpx.Response(200, json=gemini_text(""))]),
    )

    assert probe.ok is False
    assert probe.error == "empty reply"


def test_probe_fails_when_the_tool_is_not_called() -> None:
    responses = [
        httpx.Response(200, json=gemini_text()),
        httpx.Response(200, json=gemini_text("لا أستطيع")),
    ]
    probe = probe_target(
        gemini_target(),
        client=client_with(responses),
    )

    assert probe.ok is False
    assert probe.text_ok is True
    assert probe.tool_ok is False
    assert "without calling the tool" in (probe.error or "")
