"""Agent tools (SID 5.4).

Tools are plain functions so they can be tested without an LLM or agent
framework. Product lookups go through ``database/``; nothing here imports
``backend/``.

Each tool lives in its own module next to its schema and its argument binding
(``find_products.py``, ``list_brands.py``, ...). Shared types live in
``base.py``, shared payload builders in ``payloads.py``, and ``registry.py``
assembles the schemas the model sees and dispatches a call back to the module
that owns it.

The package re-exports the tool functions and the shared types, so callers use
plain ``from ai.tools import TOOL_SCHEMAS, ToolResult, execute_tool``.

Lists are paginated and always report ``total_matches``, ``returned``,
``truncated`` and ``next_offset``. The model must never describe a truncated
list as the complete catalog. Payloads stay compact: no ingredients in list
results, and each warning is de-duplicated.
"""

from ai.tools.base import (
    BRAND_HARD_LIMIT,
    DEFAULT_LIMIT,
    DETAIL_FIELDS,
    HANDOFF_REASONS,
    HARD_LIMIT,
    VARIANT_HARD_LIMIT,
    ToolResult,
)
from ai.tools.compare_variants import compare_variants
from ai.tools.find_products import find_products
from ai.tools.get_details import get_details
from ai.tools.get_variants import get_variants
from ai.tools.human_handoff import request_human_handoff
from ai.tools.list_brands import list_brands
from ai.tools.list_products import list_products
from ai.tools.registry import TOOL_SCHEMAS, execute_tool
from ai.tools.store_info import get_store_info
from ai.tools.validation import ToolArgumentError

__all__ = [
    "BRAND_HARD_LIMIT",
    "DEFAULT_LIMIT",
    "DETAIL_FIELDS",
    "HANDOFF_REASONS",
    "HARD_LIMIT",
    "TOOL_SCHEMAS",
    "ToolArgumentError",
    "ToolResult",
    "VARIANT_HARD_LIMIT",
    "compare_variants",
    "execute_tool",
    "find_products",
    "get_details",
    "get_store_info",
    "get_variants",
    "list_brands",
    "list_products",
    "request_human_handoff",
]
