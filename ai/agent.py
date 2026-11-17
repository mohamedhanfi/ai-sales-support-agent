"""Single-agent runner over OpenRouter (SID 5.1, 5.2, 5.9, 5.10).

The runner is deliberately replaceable: tests inject a scripted runner, while
production uses the OpenRouter chat-completions API through ``httpx``.

The agent is a direct tool-calling loop: no agent framework is involved. The
tools are plain functions and the loop only needs the OpenAI-compatible
tool-call format, so pulling a larger framework in would add dependencies
without adding behaviour (SID 12.1).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import httpx
from sqlalchemy.orm import Session

from ai.config import AISettings, ai_settings
from ai.contract import ToolCall
from ai.output_guard import PriceValue
from ai.tools import TOOL_SCHEMAS, ToolResult, execute_tool

MAX_TOOL_ROUNDS = 6

# Error kinds that are worth one retry (SID 5.9, 5.10). Everything else is a
# deterministic failure: retrying it would only burn a free-model request.
TRANSIENT_KINDS = frozenset(
    {"timeout", "rate_limit", "server_error", "connection", "empty_reply"}
)

logger = logging.getLogger(__name__)


class AIConfigurationError(RuntimeError):
    """A required Phase 3 setting is missing or invalid."""


class AgentError(RuntimeError):
    """The LLM call failed; the service decides whether to retry."""

    def __init__(
        self,
        kind: str,
        message: str = "",
        *,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message or kind)
        self.kind = kind
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.kind in TRANSIENT_KINDS

    def __str__(self) -> str:
        detail = super().__str__()
        return f"{self.kind}: {detail}" if detail != self.kind else self.kind


class DailyCapReached(AgentError):
    def __init__(self) -> None:
        super().__init__("daily_cap", "daily LLM call cap reached")


class DailyCallLimiter:
    """Process-local daily counter for LLM calls (SID 5.9)."""

    def __init__(self, max_calls: int) -> None:
        if max_calls <= 0:
            raise ValueError("max_calls must be positive")
        self.max_calls = max_calls
        self._day: date | None = None
        self._count = 0
        self._lock = threading.Lock()

    def consume(self) -> bool:
        today = datetime.now(timezone.utc).date()
        with self._lock:
            if self._day != today:
                self._day = today
                self._count = 0
            if self._count >= self.max_calls:
                return False
            self._count += 1
            return True

    @property
    def remaining(self) -> int:
        today = datetime.now(timezone.utc).date()
        with self._lock:
            used = self._count if self._day == today else 0
            return max(self.max_calls - used, 0)


_DEFAULT_LIMITERS: dict[int, DailyCallLimiter] = {}
_DEFAULT_LIMITERS_LOCK = threading.Lock()


def default_limiter(max_calls: int) -> DailyCallLimiter:
    """Return the shared process-local limiter for one cap value."""

    with _DEFAULT_LIMITERS_LOCK:
        limiter = _DEFAULT_LIMITERS.get(max_calls)
        if limiter is None:
            limiter = DailyCallLimiter(max_calls)
            _DEFAULT_LIMITERS[max_calls] = limiter
        return limiter


@dataclass
class AgentRun:
    """Internal result of one agent loop."""

    text: str
    tool_results: list[ToolResult] = field(default_factory=list)
    model: str | None = None
    latency_ms: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    handoff_reason: str | None = None

    @property
    def tool_calls(self) -> list[ToolCall]:
        return [
            ToolCall(
                tool=result.name,
                arguments=result.arguments,
                source=result.source,
            )
            for result in self.tool_results
        ]

    @property
    def prices(self) -> list[PriceValue]:
        prices: list[PriceValue] = []
        for result in self.tool_results:
            prices.extend(result.prices)
        return prices


class AgentRunner(Protocol):
    def run(self, messages: list[dict[str, object]], session: Session) -> AgentRun:
        """Run the agent until it returns text or a handoff request."""


def _retry_after(response: httpx.Response) -> float | None:
    """Read ``Retry-After`` as seconds, when the server provides it."""

    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(float(raw), 0.0)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max((when - datetime.now(timezone.utc)).total_seconds(), 0.0)


def _failed_tool_result(
    name: str,
    arguments: dict[str, Any],
    message: str,
) -> ToolResult:
    return ToolResult(
        name=name,
        arguments=arguments,
        source={"table": "none", "id": None, "updated_at": None},
        data={"error": message},
    )


def _log_tool_call(result: ToolResult, duration_ms: int) -> None:
    """Log one tool call without secrets or full customer text."""

    logger.info(
        "tool_call name=%s arguments=%s source=%s duration_ms=%d",
        result.name,
        json.dumps(result.arguments, ensure_ascii=False)[:500],
        json.dumps(result.source, ensure_ascii=False)[:300],
        duration_ms,
    )


class OpenRouterRunner:
    """OpenAI-compatible tool-calling loop against OpenRouter."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float,
        limiter: DailyCallLimiter,
        max_tool_rounds: int = MAX_TOOL_ROUNDS,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise AIConfigurationError("OPENROUTER_API_KEY is required")
        if not base_url:
            raise AIConfigurationError("OPENROUTER_BASE_URL is required")
        if not model:
            raise AIConfigurationError("OPENROUTER_MODEL is required")
        if timeout_seconds <= 0:
            raise AIConfigurationError("LLM_TIMEOUT_SECONDS must be positive")
        if max_tool_rounds <= 0:
            raise AIConfigurationError("LLM_MAX_TOOL_ROUNDS must be positive")

        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._timeout = timeout_seconds
        self._limiter = limiter
        self._max_tool_rounds = max_tool_rounds
        self._client = client or httpx.Client(timeout=timeout_seconds)

    @property
    def remaining_calls(self) -> int:
        return self._limiter.remaining

    def _post(self, conversation: list[dict[str, object]]) -> dict[str, Any]:
        try:
            response = self._client.post(
                self._url,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self._model,
                    "messages": conversation,
                    "tools": TOOL_SCHEMAS,
                    "tool_choice": "auto",
                    "temperature": 0.2,
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException as error:
            raise AgentError("timeout", "request timed out") from error
        except httpx.HTTPError as error:
            # Connection reset, DNS failure, TLS failure, ...
            raise AgentError("connection", str(error)) from error

        status = response.status_code
        if status == 429:
            raise AgentError(
                "rate_limit",
                "HTTP 429",
                retry_after=_retry_after(response),
            )
        if status >= 500:
            raise AgentError(
                "server_error",
                f"HTTP {status}",
                retry_after=_retry_after(response),
            )
        if status >= 400:
            raise AgentError("client_error", f"HTTP {status}")

        try:
            payload = response.json()
        except ValueError as error:
            raise AgentError("error", "malformed model response") from error
        if not isinstance(payload, dict):
            raise AgentError("error", "malformed model response")
        return payload

    def _tool_result(
        self,
        session: Session,
        call: dict[str, Any],
    ) -> tuple[ToolResult, str]:
        """Execute one tool call, converting bad input into a tool result."""

        call_id = str(call.get("id") or "")
        try:
            function = call["function"]
            name = str(function["name"])
            raw_arguments = function.get("arguments") or "{}"
        except (KeyError, TypeError):
            return (
                _failed_tool_result(
                    "invalid_tool_call",
                    {},
                    "tool call is missing its function name",
                ),
                call_id,
            )

        try:
            arguments = json.loads(raw_arguments)
        except (json.JSONDecodeError, TypeError):
            return (
                _failed_tool_result(
                    name,
                    {"raw": str(raw_arguments)[:300]},
                    "tool arguments are not valid JSON",
                ),
                call_id,
            )
        if not isinstance(arguments, dict):
            return (
                _failed_tool_result(
                    name,
                    {"raw": arguments},
                    "tool arguments must be a JSON object",
                ),
                call_id,
            )

        try:
            return execute_tool(session, name, arguments), call_id
        except (ValueError, KeyError, TypeError) as error:
            # Unknown tool name, missing/ill-typed argument, unknown handoff
            # reason: report it to the model so it can correct itself.
            return _failed_tool_result(name, arguments, str(error)), call_id

    def run(self, messages: list[dict[str, object]], session: Session) -> AgentRun:
        started = time.perf_counter()
        conversation = list(messages)
        tool_results: list[ToolResult] = []
        prompt_tokens = 0
        completion_tokens = 0
        model = self._model

        for round_index in range(self._max_tool_rounds):
            if not self._limiter.consume():
                raise DailyCapReached()

            logger.debug(
                "llm_call model=%s round=%d messages=%d",
                self._model,
                round_index + 1,
                len(conversation),
            )
            payload = self._post(conversation)

            usage = payload.get("usage") or {}
            if isinstance(usage, dict):
                prompt_tokens += int(usage.get("prompt_tokens") or 0)
                completion_tokens += int(usage.get("completion_tokens") or 0)
            model = payload.get("model") or model

            try:
                message = payload["choices"][0]["message"]
            except (KeyError, IndexError, TypeError) as error:
                raise AgentError("error", "malformed model response") from error
            if not isinstance(message, dict):
                raise AgentError("error", "malformed model response")

            calls = message.get("tool_calls") or []
            if calls:
                if not isinstance(calls, list):
                    raise AgentError("error", "malformed tool call")
                conversation.append(
                    {
                        "role": "assistant",
                        "content": message.get("content"),
                        "tool_calls": calls,
                    }
                )
                handoff_reason: str | None = None
                for call in calls:
                    if not isinstance(call, dict):
                        raise AgentError("error", "malformed tool call")
                    tool_started = time.perf_counter()
                    result, call_id = self._tool_result(session, call)
                    duration_ms = int(
                        (time.perf_counter() - tool_started) * 1000
                    )
                    _log_tool_call(result, duration_ms)
                    tool_results.append(result)
                    if result.name == "request_human_handoff":
                        handoff_reason = str(
                            result.data.get("reason") or handoff_reason or ""
                        ) or None

                    conversation.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": json.dumps(
                                result.to_dict(), ensure_ascii=False
                            ),
                        }
                    )

                if handoff_reason:
                    return AgentRun(
                        text=message.get("content") or "",
                        tool_results=tool_results,
                        model=model,
                        latency_ms=int(
                            (time.perf_counter() - started) * 1000
                        ),
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        handoff_reason=handoff_reason,
                    )
                continue

            text = message.get("content")
            return AgentRun(
                text=text if isinstance(text, str) else "",
                tool_results=tool_results,
                model=model,
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

        logger.warning(
            "tool_round_limit model=%s max_rounds=%d",
            self._model,
            self._max_tool_rounds,
        )
        raise AgentError(
            "max_tool_rounds",
            f"exceeded {self._max_tool_rounds} tool rounds",
        )


class GeminiRunner:
    """Google Gemini API runner (generateContent endpoint).

    Translates the OpenAI-style ``messages`` used internally into Gemini's
    ``contents`` format, and translates Gemini tool-calling responses back
    into ``ToolResult`` objects.
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float,
        max_tool_rounds: int = MAX_TOOL_ROUNDS,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise AIConfigurationError("GEMINI_API_KEY is required")
        if not base_url:
            raise AIConfigurationError("GEMINI_BASE_URL is required")
        if not model:
            raise AIConfigurationError("GEMINI_MODEL is required")
        if timeout_seconds <= 0:
            raise AIConfigurationError("LLM_TIMEOUT_SECONDS must be positive")
        if max_tool_rounds <= 0:
            raise AIConfigurationError("LLM_MAX_TOOL_ROUNDS must be positive")

        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._max_tool_rounds = max_tool_rounds
        self._url = f"{base_url.rstrip('/')}/models/{model}:generateContent?key={api_key}"
        self._client = client or httpx.Client(timeout=timeout_seconds)

    @property
    def remaining_calls(self) -> int:
        return 0  # Gemini cap is handled externally via LLM_MAX_CALLS_PER_DAY

    def _post(
        self,
        contents: list[dict[str, object]],
        tools: list[dict[str, Any]] | None,
        system_instruction: str | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": 0.2},
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t["function"]["name"],
                            "description": t["function"]["description"],
                            "parameters": t["function"]["parameters"],
                        }
                    ]
                    for t in tools
                }
            ]
            payload["toolConfig"] = {
                "functionCallingConfig": {"mode": "AUTO"}
            }

        try:
            response = self._client.post(
                self._url,
                headers={"Content-Type": "application/json"},
                json=payload,
                timeout=self._timeout,
            )
        except httpx.TimeoutException as error:
            raise AgentError("timeout", "request timed out") from error
        except httpx.HTTPError as error:
            raise AgentError("connection", str(error)) from error

        status = response.status_code
        if status == 429:
            raise AgentError("rate_limit", "HTTP 429")
        if status >= 500:
            raise AgentError("server_error", f"HTTP {status}")
        if status >= 400:
            raise AgentError("client_error", f"HTTP {status}")

        try:
            return response.json()
        except ValueError as error:
            raise AgentError("error", "malformed model response") from error

    @staticmethod
    def _to_gemini_contents(
        messages: list[dict[str, object]],
    ) -> tuple[list[dict[str, object]], str | None]:
        """Convert OpenAI-style messages to Gemini contents + system instruction."""

        contents: list[dict[str, object]] = []
        system_instruction: str | None = None

        for message in messages:
            role = str(message.get("role", "user"))
            content = message.get("content") or ""
            tool_calls = message.get("tool_calls")

            if role == "system":
                system_instruction = str(content)
                continue

            gemini_role = "model" if role == "assistant" else "user"
            parts: list[dict[str, object]] = [{"text": str(content)}]

            if tool_calls:
                # Turn assistant tool calls into Gemini functionCall parts.
                for call in tool_calls or []:
                    if not isinstance(call, dict):
                        continue
                    function = call.get("function") or {}
                    parts.append(
                        {
                            "functionCall": {
                                "name": str(function.get("name", "")),
                                "args": function.get("arguments") or {},
                            }
                        }
                    )

            contents.append({"role": gemini_role, "parts": parts})

        return contents, system_instruction

    @staticmethod
    def _extract_tool_calls(
        payload: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        """Extract text and tool calls from a Gemini response."""

        text = ""
        calls: list[dict[str, Any]] = []

        candidates = payload.get("candidates") or []
        if not candidates:
            return text, calls

        content = (candidates[0] or {}).get("content") or {}
        parts = content.get("parts") or []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if "functionCall" in part:
                fc = part["functionCall"]
                calls.append(
                    {
                        "id": f"call_{len(calls)}",
                        "function": {
                            "name": str(fc.get("name", "")),
                            "arguments": fc.get("args") or {},
                        },
                    }
                )
            elif "text" in part:
                text += str(part["text"])

        return text, calls

    def run(
        self, messages: list[dict[str, object]], session: Session
    ) -> AgentRun:
        started = time.perf_counter()
        contents, system_instruction = self._to_gemini_contents(messages)
        tool_results: list[ToolResult] = []
        prompt_tokens = 0
        completion_tokens = 0
        model = self._model

        for round_index in range(self._max_tool_rounds):
            payload = self._post(
                contents,
                TOOL_SCHEMAS if round_index == 0 else None,
                system_instruction if round_index == 0 else None,
            )

            usage = payload.get("usageMetadata") or {}
            if isinstance(usage, dict):
                prompt_tokens += int(usage.get("promptTokenCount") or 0)
                completion_tokens += int(usage.get("candidatesTokenCount") or 0)

            text, calls = self._extract_tool_calls(payload)
            model = payload.get("modelVersion") or model

            if calls:
                contents.append({"role": "model", "parts": [{"text": text}]})
                for call in calls:
                    tool_started = time.perf_counter()
                    result, call_id = self._tool_result(session, call)
                    duration_ms = int((time.perf_counter() - tool_started) * 1000)
                    _log_tool_call(result, duration_ms)
                    tool_results.append(result)

                    contents.append(
                        {
                            "role": "function",
                            "parts": [
                                {
                                    "functionResponse": {
                                        "name": result.name,
                                        "response": result.data,
                                    }
                                }
                            ],
                        }
                    )

                    if result.name == "request_human_handoff":
                        return AgentRun(
                            text="",
                            tool_results=tool_results,
                            model=model,
                            latency_ms=int((time.perf_counter() - started) * 1000),
                            prompt_tokens=prompt_tokens,
                            completion_tokens=completion_tokens,
                            handoff_reason=str(
                                result.data.get("reason") or ""
                            )
                            or None,
                        )
                continue

            return AgentRun(
                text=text,
                tool_results=tool_results,
                model=model,
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

        logger.warning(
            "tool_round_limit model=%s max_rounds=%d",
            self._model,
            self._max_tool_rounds,
        )
        raise AgentError(
            "max_tool_rounds",
            f"exceeded {self._max_tool_rounds} tool rounds",
        )


def build_runner(
    settings: AISettings | None = None,
    *,
    limiter: DailyCallLimiter | None = None,
) -> OpenRouterRunner | GeminiRunner:
    """Build the production runner for the configured provider."""

    active = settings or ai_settings
    provider = active.ai_provider or "openrouter"

    if provider == "gemini":
        missing = [
            name
            for name, value in (
                ("GEMINI_API_KEY", active.gemini_api_key),
                ("GEMINI_BASE_URL", active.gemini_base_url),
                ("GEMINI_MODEL", active.gemini_model),
                ("LLM_TIMEOUT_SECONDS", active.llm_timeout_seconds),
                ("LLM_MAX_CALLS_PER_DAY", active.llm_max_calls_per_day),
                ("LLM_MAX_TOOL_ROUNDS", active.llm_max_tool_rounds),
            )
            if value in (None, "")
        ]
        if missing:
            raise AIConfigurationError(
                "missing Phase 3 Gemini settings: " + ", ".join(missing)
            )
        return GeminiRunner(
            api_key=str(active.gemini_api_key),
            base_url=str(active.gemini_base_url),
            model=str(active.gemini_model),
            timeout_seconds=float(active.llm_timeout_seconds),
            max_tool_rounds=int(active.llm_max_tool_rounds),
            limiter=limiter
            or default_limiter(int(active.llm_max_calls_per_day)),
        )

    # Default: OpenRouter
    missing = [
        name
        for name, value in (
            ("OPENROUTER_API_KEY", active.openrouter_api_key),
            ("OPENROUTER_BASE_URL", active.openrouter_base_url),
            ("OPENROUTER_MODEL", active.openrouter_model),
            ("LLM_TIMEOUT_SECONDS", active.llm_timeout_seconds),
            ("LLM_MAX_CALLS_PER_DAY", active.llm_max_calls_per_day),
            ("LLM_MAX_TOOL_ROUNDS", active.llm_max_tool_rounds),
        )
        if value in (None, "")
    ]
    if missing:
        raise AIConfigurationError(
            "missing Phase 3 settings: " + ", ".join(missing)
        )

    return OpenRouterRunner(
        api_key=str(active.openrouter_api_key),
        base_url=str(active.openrouter_base_url),
        model=str(active.openrouter_model),
        timeout_seconds=float(active.llm_timeout_seconds),
        max_tool_rounds=int(active.llm_max_tool_rounds),
        limiter=limiter
        or default_limiter(int(active.llm_max_calls_per_day)),
    )


__all__ = [
    "AIConfigurationError",
    "AgentError",
    "AgentRun",
    "AgentRunner",
    "DailyCallLimiter",
    "DailyCapReached",
    "GeminiRunner",
    "MAX_TOOL_ROUNDS",
    "OpenRouterRunner",
    "TRANSIENT_KINDS",
    "build_runner",
    "default_limiter",
]
