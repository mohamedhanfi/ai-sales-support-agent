"""Tool registry: model-facing schemas and the dispatcher (SID 5.4).

Each tool module owns its schema, its typed function and its argument binding,
so the three can never drift apart. The registry only orders them and maps a
model-supplied name to the matching binding.

Order matters: it is the order the model sees in every request.
"""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from ai.tools.base import ToolResult
from ai.tools.compare_variants import SCHEMA as _COMPARE_VARIANTS_SCHEMA
from ai.tools.compare_variants import call as _compare_variants
from ai.tools.find_products import SCHEMA as _FIND_PRODUCTS_SCHEMA
from ai.tools.find_products import call as _find_products
from ai.tools.get_details import SCHEMA as _GET_DETAILS_SCHEMA
from ai.tools.get_details import call as _get_details
from ai.tools.get_variants import SCHEMA as _GET_VARIANTS_SCHEMA
from ai.tools.get_variants import call as _get_variants
from ai.tools.human_handoff import SCHEMA as _HANDOFF_SCHEMA
from ai.tools.human_handoff import call as _human_handoff
from ai.tools.list_brands import SCHEMA as _LIST_BRANDS_SCHEMA
from ai.tools.list_brands import call as _list_brands
from ai.tools.list_products import SCHEMA as _LIST_PRODUCTS_SCHEMA
from ai.tools.list_products import call as _list_products
from ai.tools.store_info import SCHEMA as _STORE_INFO_SCHEMA
from ai.tools.store_info import call as _store_info
from ai.tools.validation import ToolArgumentError, require_arguments

ToolCall = Callable[[Session, dict[str, Any]], ToolResult]

_TOOLS: tuple[tuple[dict[str, Any], ToolCall], ...] = (
    (_FIND_PRODUCTS_SCHEMA, _find_products),
    (_LIST_BRANDS_SCHEMA, _list_brands),
    (_LIST_PRODUCTS_SCHEMA, _list_products),
    (_GET_VARIANTS_SCHEMA, _get_variants),
    (_GET_DETAILS_SCHEMA, _get_details),
    (_COMPARE_VARIANTS_SCHEMA, _compare_variants),
    (_STORE_INFO_SCHEMA, _store_info),
    (_HANDOFF_SCHEMA, _human_handoff),
)

# OpenAI/OpenRouter-compatible function schemas.
TOOL_SCHEMAS: list[dict[str, Any]] = [schema for schema, _call in _TOOLS]

# Built from the same pairs, so a schema can never exist without a binding.
_DISPATCH: dict[str, ToolCall] = {
    schema["function"]["name"]: call for schema, call in _TOOLS
}


def execute_tool(
    session: Session,
    name: str,
    arguments: dict[str, Any] | None = None,
) -> ToolResult:
    """Dispatch one tool call from the model.

    A bad name or a non-mapping argument list fails the same way for every
    tool, so the agent can report one clear message back to the model.
    """

    if not isinstance(name, str) or not name:
        raise ToolArgumentError("tool name must be a non-empty string")
    try:
        call = _DISPATCH[name]
    except KeyError:
        available = ", ".join(sorted(_DISPATCH))
        raise ToolArgumentError(
            f"unknown tool: {name}. Available tools: {available}"
        ) from None
    return call(session, require_arguments(arguments))


__all__ = ["TOOL_SCHEMAS", "execute_tool"]
