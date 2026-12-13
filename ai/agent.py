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

from ai.config import AISettings, ai_settings, fallback_configured
from ai.contract import ToolCall
from ai.output_guard import PriceValue
from ai.tools import TOOL_SCHEMAS, ToolResult, execute_tool

MAX_TOOL_ROUNDS = 6

# Error kinds that are worth one retry (SID 5.9, 5.10). Everything else is a
# deterministic failure: retrying it would only burn a free-model request.
TRANSIENT_KINDS = frozenset(
    {"timeout", "rate_limit", "server_error", "connection", "empty_reply"}
)

# Error kinds that move the turn to the fallback model (SID 5.9). A 400 caused
# by our own request is deliberately absent: switching models would only hide
# the defect. ``malformed_tool_call`` is retried once on the primary first.
FALLBACK_KINDS = frozenset(
    {
        "timeout",
        "rate_limit",
        "server_error",
        "connection",
        "model_not_found",
        "empty_reply",
        "malformed_tool_call",
    }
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


class FallbackFailed(AgentError):
    """Both models failed; the service must not retry a third time."""

    def __init__(self, error: AgentError) -> None:
        super().__init__(error.kind, f"fallback failed: {error}")

    @property
    def retryable(self) -> bool:
        return False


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
    # True when the fallback model produced this run; primary_error keeps the
    # triggering kind for the run metadata.
    fallback_used: bool = False
    primary_error: str | None = None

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
    def run(
        self,
        messages: list[dict[str, object]],
        session: Session,
        *,
        allow_tools: bool = True,
    ) -> AgentRun:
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
        json.dumps(_json_safe(result.arguments), ensure_ascii=False)[:500],
        json.dumps(_json_safe(result.source), ensure_ascii=False)[:300],
        duration_ms,
    )


class _ToolLoop:
    """Shared tool-call execution and daily-cap accounting.

    Both providers run the same loop; only the wire format differs. Keeping the
    call parsing and execution here means a provider cannot silently skip the
    daily cap or lose the "report the error to the model" behaviour.
    """

    _limiter: DailyCallLimiter

    @property
    def remaining_calls(self) -> int:
        return self._limiter.remaining

    def _consume_call(self) -> None:
        if not self._limiter.consume():
            raise DailyCapReached()

    def _tool_result(
        self,
        session: Session,
        call: dict[str, Any],
    ) -> tuple[ToolResult, str]:
        """Execute one tool call, converting bad input into a tool result.

        Arguments arrive as a JSON string on the OpenAI-compatible wire and as
        an object on the Gemini wire; both are accepted.
        """

        call_id = str(call.get("id") or "")
        try:
            function = call["function"]
            name = str(function["name"])
            raw_arguments = function.get("arguments")
        except (KeyError, TypeError):
            return (
                _failed_tool_result(
                    "invalid_tool_call",
                    {},
                    "tool call is missing its function name",
                ),
                call_id,
            )

        if raw_arguments in (None, ""):
            arguments: Any = {}
        elif isinstance(raw_arguments, dict):
            arguments = raw_arguments
        else:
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


class OpenRouterRunner(_ToolLoop):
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

    def _post(
        self,
        conversation: list[dict[str, object]],
        *,
        allow_tools: bool = True,
    ) -> dict[str, Any]:
        try:
            body: dict[str, Any] = {
                "model": self._model,
                "messages": conversation,
                "temperature": 0.2,
            }
            if allow_tools:
                body["tools"] = TOOL_SCHEMAS
                body["tool_choice"] = "auto"
            response = self._client.post(
                self._url,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=self._timeout,
            )
        except httpx.TimeoutException as error:
            raise AgentError("timeout", "request timed out") from error
        except httpx.HTTPError as error:
            # Connection reset, DNS failure, TLS failure, ...
            raise AgentError("connection", str(error)) from error

        status = response.status_code
        if status == 404:
            raise AgentError("model_not_found", "HTTP 404")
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

    def run(
        self,
        messages: list[dict[str, object]],
        session: Session,
        *,
        allow_tools: bool = True,
    ) -> AgentRun:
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
            payload = self._post(conversation, allow_tools=allow_tools)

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
            if not allow_tools:
                calls = []
            if calls:
                if not isinstance(calls, list):
                    raise AgentError(
                        "malformed_tool_call", "malformed tool call"
                    )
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
                        raise AgentError(
                            "malformed_tool_call", "malformed tool call"
                        )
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


_GEMINI_TYPES = frozenset(
    {"STRING", "NUMBER", "INTEGER", "BOOLEAN", "ARRAY", "OBJECT"}
)
_GEMINI_SCHEMA_KEYS = (
    "description",
    "format",
    "enum",
    "title",
    "default",
    "example",
    "pattern",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "minItems",
    "maxItems",
)


def _gemini_schema(node: Any) -> dict[str, Any]:
    """Convert a JSON-Schema fragment to Gemini's ``Schema`` subset.

    Gemini accepts one type per schema, expressed as an uppercase enum, and
    marks nullability with ``nullable``; it rejects JSON-Schema union types such
    as ``["string", "null"]``. Unsupported keywords are dropped instead of being
    forwarded, because one unknown key rejects the whole request.
    """

    if not isinstance(node, dict):
        return {}

    result: dict[str, Any] = {}
    nullable = False
    node_type = node.get("type")
    if isinstance(node_type, list):
        non_null = [item for item in node_type if item != "null"]
        nullable = len(non_null) != len(node_type)
        node_type = non_null[0] if non_null else None
    if isinstance(node_type, str) and node_type.upper() in _GEMINI_TYPES:
        result["type"] = node_type.upper()

    for key in _GEMINI_SCHEMA_KEYS:
        if key in node:
            column = node[key]
            result[key] = (
                [str(value) for value in column]
                if key == "enum" and isinstance(column, list)
                else column
            )

    properties = node.get("properties")
    if isinstance(properties, dict):
        result["properties"] = {
            str(name): _gemini_schema(value) for name, value in properties.items()
        }
    items = node.get("items")
    if isinstance(items, dict):
        result["items"] = _gemini_schema(items)
    any_of = node.get("anyOf")
    if isinstance(any_of, list):
        result["anyOf"] = [_gemini_schema(value) for value in any_of]
    required = node.get("required")
    if isinstance(required, list):
        result["required"] = [str(value) for value in required]

    if nullable:
        result["nullable"] = True
    return result


def _gemini_tool_declarations() -> list[dict[str, Any]]:
    """Return the tool declarations Gemini expects, built from TOOL_SCHEMAS."""

    declarations: list[dict[str, Any]] = []
    for schema in TOOL_SCHEMAS:
        function = schema.get("function") or {}
        declarations.append(
            {
                "name": str(function.get("name") or ""),
                "description": str(function.get("description") or ""),
                "parameters": _gemini_schema(function.get("parameters") or {}),
            }
        )
    return declarations


def _json_safe(value: Any) -> Any:
    """Round-trip a tool payload so it is plain JSON for a function response."""

    try:
        return json.loads(
            json.dumps(value, ensure_ascii=False, default=str)
        )
    except (TypeError, ValueError):
        return {"error": "tool result is not JSON serializable"}


class GeminiRunner(_ToolLoop):
    """Google Gemini runner over the native ``generateContent`` endpoint.

    Gemini is not OpenAI-shaped, so this adapter does three translations:

    * OpenAI-style ``messages`` become ``contents`` + ``systemInstruction``;
    * JSON-Schema tool definitions become Gemini ``functionDeclarations``;
    * ``functionCall`` parts become tool executions, and the results go back as
      a ``user`` turn of ``functionResponse`` parts.

    Everything else (daily cap, tool-result error reporting, retry semantics)
    is shared with the OpenRouter runner.
    """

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
        self._limiter = limiter
        self._max_tool_rounds = max_tool_rounds
        # ``models/gemini-x`` and ``gemini-x`` are both accepted.
        model_name = model.split("/")[-1]
        self._url = (
            f"{base_url.rstrip('/')}/models/{model_name}:generateContent"
        )
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def _post(
        self,
        contents: list[dict[str, object]],
        declarations: list[dict[str, Any]],
        system_instruction: str | None,
        *,
        allow_tools: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": 0.2},
        }
        if allow_tools:
            payload["tools"] = [{"functionDeclarations": declarations}]
            payload["toolConfig"] = {
                "functionCallingConfig": {"mode": "AUTO"}
            }
        if system_instruction:
            payload["systemInstruction"] = {
                "parts": [{"text": system_instruction}]
            }

        try:
            response = self._client.post(
                self._url,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self._api_key,
                },
                json=payload,
                timeout=self._timeout,
            )
        except httpx.TimeoutException as error:
            raise AgentError("timeout", "request timed out") from error
        except httpx.HTTPError as error:
            raise AgentError("connection", str(error)) from error

        status = response.status_code
        if status == 404:
            raise AgentError("model_not_found", "HTTP 404")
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
        if payload.get("error"):
            error = payload["error"]
            message = (
                error.get("message") if isinstance(error, dict) else str(error)
            )
            raise AgentError("client_error", str(message or "model error"))
        return payload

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
            tool_calls = message.get("tool_calls") or []

            if role == "system":
                system_instruction = str(content)
                continue

            parts: list[dict[str, object]] = []
            if content:
                parts.append({"text": str(content)})

            if isinstance(tool_calls, list):
                for call in tool_calls:
                    if not isinstance(call, dict):
                        continue
                    function = call.get("function") or {}
                    arguments = function.get("arguments")
                    if isinstance(arguments, str):
                        try:
                            arguments = json.loads(arguments)
                        except (json.JSONDecodeError, TypeError):
                            arguments = {}
                    parts.append(
                        {
                            "functionCall": {
                                "name": str(function.get("name", "")),
                                "args": arguments if isinstance(arguments, dict) else {},
                            }
                        }
                    )

            if not parts:
                continue
            contents.append(
                {
                    "role": "model" if role == "assistant" else "user",
                    "parts": parts,
                }
            )

        # Gemini rejects requests whose contents end with a model turn
        # (HTTP 400 "Requests ending with a model turn are not supported").
        while contents and contents[-1]["role"] == "model":
            contents.pop()

        return contents, system_instruction

    @staticmethod
    def _extract_tool_calls(
        payload: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        """Extract visible text and tool calls from a Gemini response.

        Thought parts (Gemini 2.5 reasoning summaries) are skipped: they are not
        customer text and must never reach the reply.
        """

        text = ""
        calls: list[dict[str, Any]] = []

        candidates = payload.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            return text, calls

        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        for part in parts:
            if not isinstance(part, dict) or part.get("thought"):
                continue
            if "functionCall" in part:
                function_call = part["functionCall"] or {}
                arguments = function_call.get("args")
                calls.append(
                    {
                        "id": f"call_{len(calls)}",
                        "function": {
                            "name": str(function_call.get("name", "")),
                            "arguments": (
                                arguments if isinstance(arguments, dict) else {}
                            ),
                        },
                    }
                )
            elif "text" in part:
                text += str(part["text"])

        return text, calls

    @staticmethod
    def _raw_model_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the model content parts exactly as received.

        Gemini 3 attaches an opaque ``thoughtSignature`` to every
        ``functionCall`` part and rejects the follow-up request with HTTP 400
        when that part comes back without it. Rebuilding the model turn from
        the parsed call would drop the signature, so the parts are echoed back
        verbatim. Thought parts are included too: they carry their own
        signatures and never reach the customer text.
        """

        candidates = payload.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            return []
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        return [part for part in parts if isinstance(part, dict)]

    def run(
        self,
        messages: list[dict[str, object]],
        session: Session,
        *,
        allow_tools: bool = True,
    ) -> AgentRun:
        started = time.perf_counter()
        contents, system_instruction = self._to_gemini_contents(messages)
        declarations = _gemini_tool_declarations() if allow_tools else []
        tool_results: list[ToolResult] = []
        prompt_tokens = 0
        completion_tokens = 0
        model = self._model

        for round_index in range(self._max_tool_rounds):
            self._consume_call()

            logger.debug(
                "llm_call provider=gemini model=%s round=%d contents=%d",
                self._model,
                round_index + 1,
                len(contents),
            )
            payload = self._post(contents, declarations, system_instruction, allow_tools=allow_tools)

            usage = payload.get("usageMetadata") or {}
            if isinstance(usage, dict):
                prompt_tokens += int(usage.get("promptTokenCount") or 0)
                completion_tokens += int(
                    usage.get("candidatesTokenCount") or 0
                )
            model = payload.get("modelVersion") or model

            text, calls = self._extract_tool_calls(payload)
            if not allow_tools:
                calls = []

            if not calls:
                return AgentRun(
                    text=text,
                    tool_results=tool_results,
                    model=model,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                )

            # The model turn must carry the functionCall parts before the
            # functionResponse turn, or the next request is rejected. The parts
            # are echoed as received so Gemini 3 keeps its thought signatures.
            raw_parts = self._raw_model_parts(payload)
            if raw_parts:
                contents.append({"role": "model", "parts": raw_parts})
            else:
                model_parts: list[dict[str, object]] = []
                if text:
                    model_parts.append({"text": text})
                for call in calls:
                    function = call.get("function") or {}
                    model_parts.append(
                        {
                            "functionCall": {
                                "name": str(function.get("name", "")),
                                "args": function.get("arguments") or {},
                            }
                        }
                    )
                contents.append({"role": "model", "parts": model_parts})

            response_parts: list[dict[str, object]] = []
            handoff_reason: str | None = None
            for call in calls:
                tool_started = time.perf_counter()
                result, _call_id = self._tool_result(session, call)
                duration_ms = int(
                    (time.perf_counter() - tool_started) * 1000
                )
                _log_tool_call(result, duration_ms)
                tool_results.append(result)
                response_parts.append(
                    {
                        "functionResponse": {
                            "name": result.name,
                            "response": _json_safe(result.data),
                        }
                    }
                )
                if result.name == "request_human_handoff" and not handoff_reason:
                    handoff_reason = (
                        str(result.data.get("reason") or "") or None
                    )
            # Gemini uses "user" for tool results; "function" is not a valid
            # role on generateContent.
            contents.append({"role": "user", "parts": response_parts})

            if handoff_reason:
                return AgentRun(
                    text=text,
                    tool_results=tool_results,
                    model=model,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    handoff_reason=handoff_reason,
                )

        logger.warning(
            "tool_round_limit provider=gemini model=%s max_rounds=%d",
            self._model,
            self._max_tool_rounds,
        )
        raise AgentError(
            "max_tool_rounds",
            f"exceeded {self._max_tool_rounds} tool rounds",
        )


class FallbackRunner:
    """One optional fallback attempt when the primary model fails (SID 5.9).

    The wrapper is deliberately small: it does not retry the same model (the
    service already owns the transient retry when no fallback is configured),
    it never loops, and it never switches models for a 400 caused by our own
    request. ``malformed_tool_call`` is the one exception: it is retried once
    on the primary before the fallback is used.
    """

    def __init__(self, primary: AgentRunner, fallback: AgentRunner) -> None:
        self._primary = primary
        self._fallback = fallback

    @property
    def remaining_calls(self) -> int:
        return self._primary.remaining_calls  # type: ignore[attr-defined]

    @staticmethod
    def _call(
        runner: AgentRunner,
        messages: list[dict[str, object]],
        session: Session,
        *,
        allow_tools: bool = True,
    ) -> AgentRun:
        run = runner.run(messages, session, allow_tools=allow_tools)
        if not run.text.strip() and not run.handoff_reason:
            raise AgentError("empty_reply", "empty reply")
        return run

    def run(
        self,
        messages: list[dict[str, object]],
        session: Session,
        *,
        allow_tools: bool = True,
    ) -> AgentRun:
        try:
            try:
                run = self._call(
                    self._primary, messages, session, allow_tools=allow_tools
                )
            except AgentError as error:
                if error.kind != "malformed_tool_call":
                    raise
                # One same-model retry, then fall back if it is still malformed.
                run = self._call(
                    self._primary, messages, session, allow_tools=allow_tools
                )
            run.fallback_used = False
            return run
        except DailyCapReached:
            raise
        except AgentError as primary_error:
            if primary_error.kind not in FALLBACK_KINDS:
                raise
            try:
                run = self._call(
                    self._fallback, messages, session, allow_tools=allow_tools
                )
            except DailyCapReached:
                raise
            except AgentError as fallback_error:
                raise FallbackFailed(fallback_error) from fallback_error
            run.fallback_used = True
            run.primary_error = primary_error.kind
            return run


def _provider_missing(
    active: AISettings,
    provider: str,
    *,
    model: str | None,
) -> list[str]:
    if provider == "gemini":
        values = (
            ("GEMINI_API_KEY", active.gemini_api_key),
            ("GEMINI_BASE_URL", active.gemini_base_url),
            ("GEMINI_MODEL", model),
        )
    elif provider == "sovereigneg":
        values = (
            ("SOVEREIGNEG_API_KEY", active.sovereigneg_api_key),
            ("SOVEREIGNEG_BASE_URL", active.sovereigneg_base_url),
            ("SOVEREIGNEG_MODEL", model),
        )
    else:
        values = (
            ("OPENROUTER_API_KEY", active.openrouter_api_key),
            ("OPENROUTER_BASE_URL", active.openrouter_base_url),
            ("OPENROUTER_MODEL", model),
        )
    return [name for name, value in values if value in (None, "")]


def _shared_missing(active: AISettings) -> list[str]:
    values = (
        ("LLM_TIMEOUT_SECONDS", active.llm_timeout_seconds),
        ("LLM_MAX_CALLS_PER_DAY", active.llm_max_calls_per_day),
        ("LLM_MAX_TOOL_ROUNDS", active.llm_max_tool_rounds),
    )
    return [name for name, value in values if value in (None, "")]


def _build_provider_runner(
    provider: str,
    active: AISettings,
    limiter: DailyCallLimiter,
    *,
    model: str,
) -> OpenRouterRunner | GeminiRunner:
    timeout_seconds = float(active.llm_timeout_seconds)  # type: ignore[arg-type]
    max_tool_rounds = int(active.llm_max_tool_rounds)  # type: ignore[arg-type]
    if provider == "gemini":
        return GeminiRunner(
            api_key=str(active.gemini_api_key),
            base_url=str(active.gemini_base_url),
            model=model,
            timeout_seconds=timeout_seconds,
            max_tool_rounds=max_tool_rounds,
            limiter=limiter,
        )
    if provider == "sovereigneg":
        base_url = active.sovereigneg_base_url or "https://backend.sovereigneg.com/v1"
        return OpenRouterRunner(
            api_key=str(active.sovereigneg_api_key),
            base_url=str(base_url),
            model=model,
            timeout_seconds=timeout_seconds,
            max_tool_rounds=max_tool_rounds,
            limiter=limiter,
        )
    return OpenRouterRunner(
        api_key=str(active.openrouter_api_key),
        base_url=str(active.openrouter_base_url),
        model=model,
        timeout_seconds=timeout_seconds,
        max_tool_rounds=max_tool_rounds,
        limiter=limiter,
    )


def build_runner(
    settings: AISettings | None = None,
    *,
    limiter: DailyCallLimiter | None = None,
) -> AgentRunner:
    """Build the primary runner and, when configured, the fallback chain."""

    active = settings or ai_settings
    provider = (active.ai_provider or "openrouter").strip().lower()

    if provider not in {"openrouter", "gemini", "sovereigneg"}:
        raise AIConfigurationError(
            "AI_PROVIDER must be 'openrouter', 'sovereigneg', or 'gemini'"
        )

    if provider == "gemini":
        primary_model = active.gemini_model
    elif provider == "sovereigneg":
        primary_model = active.sovereigneg_model
    else:
        primary_model = active.openrouter_model
    missing = _provider_missing(active, provider, model=primary_model)
    missing.extend(_shared_missing(active))
    if missing:
        label = (
            "Phase 3 Gemini settings"
            if provider == "gemini"
            else "Phase 3 settings"
        )
        raise AIConfigurationError(f"missing {label}: " + ", ".join(missing))

    shared_limiter = limiter or default_limiter(
        int(active.llm_max_calls_per_day)  # type: ignore[arg-type]
    )
    primary = _build_provider_runner(
        provider,
        active,
        shared_limiter,
        model=str(primary_model),
    )

    if not fallback_configured(active):
        return primary

    fallback_provider = str(active.llm_fallback_provider).strip().lower()
    if fallback_provider not in {"openrouter", "gemini", "sovereigneg"}:
        raise AIConfigurationError(
            "LLM_FALLBACK_PROVIDER must be 'openrouter', 'sovereigneg', or 'gemini'"
        )
    fallback_model = str(active.llm_fallback_model)
    fallback_missing = _provider_missing(
        active, fallback_provider, model=fallback_model
    )
    if fallback_missing:
        raise AIConfigurationError(
            "missing fallback settings: " + ", ".join(fallback_missing)
        )
    fallback = _build_provider_runner(
        fallback_provider,
        active,
        shared_limiter,
        model=fallback_model,
    )
    return FallbackRunner(primary, fallback)


__all__ = [
    "AIConfigurationError",
    "AgentError",
    "AgentRun",
    "AgentRunner",
    "DailyCallLimiter",
    "DailyCapReached",
    "FALLBACK_KINDS",
    "FallbackFailed",
    "FallbackRunner",
    "GeminiRunner",
    "MAX_TOOL_ROUNDS",
    "OpenRouterRunner",
    "TRANSIENT_KINDS",
    "build_runner",
    "default_limiter",
]
