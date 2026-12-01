"""Model-name validation and one-shot provider probes (SID 5.9, 5.10, 12.5).

The check command and the startup hook share this module so a model that
disappeared from the provider is caught before the worker answers with empty
handoffs. It never logs or returns the API key; provider errors are reported
verbatim so the operator can act on them.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ai.agent import AIConfigurationError
from ai.config import AISettings, fallback_configured

PROVIDERS = frozenset({"openrouter", "gemini", "sovereigneg"})
DEFAULT_PROBE_TIMEOUT_SECONDS = 20.0
TEXT_PROMPT = "Reply with exactly: OK"
TOOL_PROMPT = "Call the ping tool with value pong."

# Lowercase API ids only. Display names such as "Gemini 4 Hydrogen" are a
# common mistake and always fail on the wire, so they are rejected here.
_MODEL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]*$")

_PING_DECLARATION: dict[str, Any] = {
    "name": "ping",
    "description": "Return the value it receives.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "value": {
                "type": "STRING",
                "description": "Any short value.",
            }
        },
        "required": ["value"],
    },
}


@dataclass(frozen=True)
class ProviderTarget:
    """One provider/model pair plus the credentials it needs."""

    role: str
    provider: str
    model: str
    api_key: str
    base_url: str


@dataclass(frozen=True)
class ModelProbe:
    """Result of a text + tool-call probe for one model."""

    provider: str
    model: str
    ok: bool
    text_ok: bool
    tool_ok: bool
    latency_ms: int
    text_latency_ms: int | None = None
    tool_latency_ms: int | None = None
    error: str | None = None


def strip_models_prefix(model: str) -> str:
    """Accept ``models/gemini-x`` as well as ``gemini-x``."""

    name = model.strip()
    if name.startswith("models/"):
        return name[len("models/") :]
    return name


def validate_model_name(model: str) -> str | None:
    """Return a clear error for display-style names, or ``None`` when valid."""

    name = strip_models_prefix(model or "")
    if not name:
        return "model name is empty"
    if any(character.isupper() for character in name) or any(
        character.isspace() for character in name
    ):
        return (
            "model name must be a provider API id (lowercase, no spaces or "
            "capitals); use the provider's model list, e.g. "
            "gemini-3.5-flash-lite"
        )
    if not _MODEL_NAME_RE.match(name):
        return "model name contains unsupported characters"
    return None


def _credentials(
    settings: AISettings, provider: str
) -> tuple[str | None, str | None]:
    if provider == "gemini":
        return settings.gemini_api_key, settings.gemini_base_url
    if provider == "sovereigneg":
        base = settings.sovereigneg_base_url or "https://backend.sovereigneg.com/v1"
        return settings.sovereigneg_api_key, base
    return settings.openrouter_api_key, settings.openrouter_base_url


def _primary_model(settings: AISettings, provider: str) -> str | None:
    if provider == "gemini":
        return settings.gemini_model
    if provider == "sovereigneg":
        return settings.sovereigneg_model
    return settings.openrouter_model


def resolve_primary(settings: AISettings) -> ProviderTarget:
    """Resolve the configured primary provider, raising on missing values."""

    provider = (settings.ai_provider or "openrouter").strip().lower()
    if provider not in PROVIDERS:
        raise AIConfigurationError(
            "AI_PROVIDER must be 'openrouter', 'sovereigneg', or 'gemini'"
        )
    model = _primary_model(settings, provider)
    api_key, base_url = _credentials(settings, provider)
    if provider == "gemini":
        prefix = "GEMINI"
    elif provider == "sovereigneg":
        prefix = "SOVEREIGNEG"
    else:
        prefix = "OPENROUTER"
    missing = [
        name
        for name, value in (
            (f"{prefix}_API_KEY", api_key),
            (f"{prefix}_BASE_URL", base_url),
            (f"{prefix}_MODEL", model),
        )
        if value in (None, "")
    ]
    if missing:
        raise AIConfigurationError(
            "missing model check settings: " + ", ".join(missing)
        )
    return ProviderTarget(
        role="primary",
        provider=provider,
        model=str(model),
        api_key=str(api_key),
        base_url=str(base_url),
    )


def resolve_fallback(settings: AISettings) -> ProviderTarget | None:
    """Resolve the optional fallback target; ``None`` when the chain is off."""

    if not fallback_configured(settings):
        return None
    provider = str(settings.llm_fallback_provider).strip().lower()
    if provider not in PROVIDERS:
        raise AIConfigurationError(
            "LLM_FALLBACK_PROVIDER must be 'openrouter', 'sovereigneg', or 'gemini'"
        )
    model = str(settings.llm_fallback_model)
    api_key, base_url = _credentials(settings, provider)
    if provider == "gemini":
        prefix = "GEMINI"
    elif provider == "sovereigneg":
        prefix = "SOVEREIGNEG"
    else:
        prefix = "OPENROUTER"
    missing = [
        name
        for name, value in (
            (f"{prefix}_API_KEY", api_key),
            (f"{prefix}_BASE_URL", base_url),
        )
        if value in (None, "")
    ]
    if missing:
        raise AIConfigurationError(
            "missing fallback settings: " + ", ".join(missing)
        )
    return ProviderTarget(
        role="fallback",
        provider=provider,
        model=model,
        api_key=str(api_key),
        base_url=str(base_url),
    )


def _provider_error(response: httpx.Response) -> str:
    """Return a short provider message without headers or credentials."""

    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}: {response.text[:200]}"
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        message = error.get("message") or error.get("status") or ""
    elif error:
        message = str(error)
    else:
        message = ""
    detail = str(message or payload)[:300]
    return f"HTTP {response.status_code}: {detail}"


def _post(
    client: httpx.Client,
    target: ProviderTarget,
    *,
    timeout_seconds: float,
    payload: dict[str, Any],
) -> tuple[httpx.Response | None, str | None]:
    if target.provider == "gemini":
        url = (
            f"{target.base_url.rstrip('/')}/models/"
            f"{strip_models_prefix(target.model)}:generateContent"
        )
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": target.api_key,
        }
    else:
        url = f"{target.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {target.api_key}",
        }
    try:
        response = client.post(
            url,
            headers=headers,
            json=payload,
            timeout=timeout_seconds,
        )
    except httpx.TimeoutException:
        return None, "timeout"
    except httpx.HTTPError as error:
        return None, f"network error ({type(error).__name__})"
    if response.status_code != 200:
        return None, _provider_error(response)
    return response, None


def _text_payload(target: ProviderTarget) -> dict[str, Any]:
    if target.provider == "gemini":
        return {
            "contents": [
                {"role": "user", "parts": [{"text": TEXT_PROMPT}]}
            ],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 16},
        }
    return {
        "model": target.model,
        "messages": [{"role": "user", "content": TEXT_PROMPT}],
        "temperature": 0,
        "max_tokens": 16,
    }


def _tool_payload(target: ProviderTarget) -> dict[str, Any]:
    if target.provider == "gemini":
        return {
            "contents": [
                {"role": "user", "parts": [{"text": TOOL_PROMPT}]}
            ],
            "tools": [{"functionDeclarations": [_PING_DECLARATION]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
            "generationConfig": {"temperature": 0, "maxOutputTokens": 64},
        }
    return {
        "model": target.model,
        "messages": [{"role": "user", "content": TOOL_PROMPT}],
        "tools": [{"type": "function", "function": _PING_DECLARATION}],
        "tool_choice": {"type": "function", "function": {"name": "ping"}},
        "temperature": 0,
        "max_tokens": 64,
    }


def _response_text(target: ProviderTarget, payload: dict[str, Any]) -> str:
    if target.provider == "gemini":
        candidates = payload.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            return ""
        parts = candidates[0].get("content", {}).get("parts") or []
        return "".join(
            str(part.get("text") or "")
            for part in parts
            if isinstance(part, dict) and not part.get("thought")
        ).strip()
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return ""
    content = message.get("content") if isinstance(message, dict) else None
    return str(content or "").strip()


def _called_ping(target: ProviderTarget, payload: dict[str, Any]) -> bool:
    if target.provider == "gemini":
        candidates = payload.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            return False
        parts = candidates[0].get("content", {}).get("parts") or []
        return any(
            isinstance(part, dict)
            and isinstance(part.get("functionCall"), dict)
            and str(part["functionCall"].get("name") or "") == "ping"
            for part in parts
        )
    try:
        calls = payload["choices"][0]["message"].get("tool_calls") or []
    except (KeyError, IndexError, TypeError, AttributeError):
        return False
    if not isinstance(calls, list):
        return False
    for call in calls:
        if not isinstance(call, dict):
            continue
        function = call.get("function")
        if isinstance(function, dict) and str(function.get("name") or "") == "ping":
            return True
    return False


def _json(response: httpx.Response) -> dict[str, Any] | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def probe_target(
    target: ProviderTarget,
    *,
    timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
) -> ModelProbe:
    """Probe one model with a tiny text turn and a forced tool call."""

    name_error = validate_model_name(target.model)
    if name_error:
        return ModelProbe(
            provider=target.provider,
            model=target.model,
            ok=False,
            text_ok=False,
            tool_ok=False,
            latency_ms=0,
            error=name_error,
        )

    owns_client = client is None
    http = client or httpx.Client()
    started = time.perf_counter()
    try:
        text_started = time.perf_counter()
        text_response, text_error = _post(
            http,
            target,
            timeout_seconds=timeout_seconds,
            payload=_text_payload(target),
        )
        text_latency = int((time.perf_counter() - text_started) * 1000)
        if text_response is None:
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=False,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                error=text_error,
            )
        text_payload = _json(text_response)
        if text_payload is None:
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=False,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                error="malformed model response",
            )
        if text_payload.get("error"):
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=False,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                error=_provider_error(text_response),
            )
        if not _response_text(target, text_payload):
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=False,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                error="empty reply",
            )

        tool_started = time.perf_counter()
        tool_response, tool_error = _post(
            http,
            target,
            timeout_seconds=timeout_seconds,
            payload=_tool_payload(target),
        )
        tool_latency = int((time.perf_counter() - tool_started) * 1000)
        if tool_response is None:
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=True,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                tool_latency_ms=tool_latency,
                error=f"tool check: {tool_error}",
            )
        tool_payload = _json(tool_response)
        if tool_payload is None:
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=True,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                tool_latency_ms=tool_latency,
                error="tool check: malformed model response",
            )
        if tool_payload.get("error"):
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=True,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                tool_latency_ms=tool_latency,
                error=f"tool check: {_provider_error(tool_response)}",
            )
        if not _called_ping(target, tool_payload):
            return ModelProbe(
                provider=target.provider,
                model=target.model,
                ok=False,
                text_ok=True,
                tool_ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                text_latency_ms=text_latency,
                tool_latency_ms=tool_latency,
                error="tool check: model replied without calling the tool",
            )
        return ModelProbe(
            provider=target.provider,
            model=target.model,
            ok=True,
            text_ok=True,
            tool_ok=True,
            latency_ms=int((time.perf_counter() - started) * 1000),
            text_latency_ms=text_latency,
            tool_latency_ms=tool_latency,
        )
    finally:
        if owns_client:
            http.close()


def probe_configured_model(
    settings: AISettings,
    *,
    timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
) -> ModelProbe | None:
    """Probe the primary model, or return ``None`` when it is not configured."""

    try:
        target = resolve_primary(settings)
    except AIConfigurationError:
        return None
    return probe_target(
        target,
        timeout_seconds=timeout_seconds,
        client=client,
    )


def probe_fallback_model(
    settings: AISettings,
    *,
    timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
) -> ModelProbe | None:
    """Probe the fallback model, or ``None`` when the chain is off."""

    try:
        target = resolve_fallback(settings)
    except AIConfigurationError as error:
        provider = (settings.llm_fallback_provider or "").strip()
        model = (settings.llm_fallback_model or "").strip()
        return ModelProbe(
            provider=provider or "fallback",
            model=model or "fallback",
            ok=False,
            text_ok=False,
            tool_ok=False,
            latency_ms=0,
            error=str(error),
        )
    if target is None:
        return None
    return probe_target(
        target,
        timeout_seconds=timeout_seconds,
        client=client,
    )


__all__ = [
    "DEFAULT_PROBE_TIMEOUT_SECONDS",
    "ModelProbe",
    "ProviderTarget",
    "probe_configured_model",
    "probe_fallback_model",
    "probe_target",
    "resolve_fallback",
    "resolve_primary",
    "strip_models_prefix",
    "validate_model_name",
]
