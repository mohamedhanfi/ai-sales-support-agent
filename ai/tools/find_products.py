"""``find_products`` tool (SID 5.4).

Keyword search with synonym expansion and all-token ranking. The result is
paginated and never claims a truncated list is the complete catalog.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import HARD_LIMIT, ToolResult
from ai.tools.payloads import (
    bounded_limit,
    page_payload,
    prices_from_products,
    product_block,
    product_payload,
    source,
)
from ai.tools.validation import (
    MAX_FILTER_LENGTH,
    MAX_QUERY_LENGTH,
    optional_int,
    optional_price,
    optional_text,
    require_text,
)
from database.search.products import search_products_page as search_catalog

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "find_products",
        "description": (
            "Search the catalog by keywords (Arabic or English, synonyms "
            "expanded). Returns compact product rows with total_matches, "
            "returned, truncated and next_offset. Use limit (default 5, "
            f"maximum {HARD_LIMIT}) for the page size. If truncated is true "
            "the list is not complete: never describe it as the full catalog; "
            "call again with next_offset or narrow the query."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category_key": {"type": ["string", "null"]},
                "subtype": {"type": ["string", "null"]},
                "max_price": {"type": ["string", "number", "null"]},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": HARD_LIMIT},
            },
            "required": ["query"],
        },
    },
}


def find_products(
    session: Session,
    query: str,
    *,
    category_key: str | None = None,
    subtype: str | None = None,
    max_price: str | float | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> ToolResult:
    """Search by keywords with synonym expansion and all-token ranking."""

    cleaned_query = require_text(query, "query", max_length=MAX_QUERY_LENGTH) or ""
    page_limit = bounded_limit(limit)
    page_offset = optional_int(offset, "offset", minimum=0) or 0
    page = search_catalog(
        session,
        cleaned_query,
        category_key=category_key,
        subtype=subtype,
        max_price=max_price,
        offset=page_offset,
        limit=page_limit,
    )
    window = list(page.items)
    # The search layer compares every match against every query concept; a
    # page alone cannot answer that (one page can be all-token while the rest
    # are not, or the reverse).
    match_mode = "all" if page.matched_all_tokens else "any"
    total = page.total
    payload = page_payload(
        [product_payload(item) for item in window],
        offset=page_offset,
        limit=page_limit,
        total=total,
    )
    payload["match_mode"] = match_mode
    payload["unmatched_tokens"] = list(page.unmatched_tokens)
    return ToolResult(
        name="find_products",
        arguments={
            "query": cleaned_query,
            "category_key": category_key,
            "subtype": subtype,
            "max_price": max_price,
            "offset": page_offset,
            "limit": page_limit,
        },
        source=source("products", [item.product_id for item in window], total=total),
        data=payload,
        prices=prices_from_products(window),
        block=product_block(
            block_id="find_products",
            products=[product_payload(item) for item in window],
            offset=page_offset,
            total=total,
        ),
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    return find_products(
        session,
        require_text(
            arguments.get("query"), "query", max_length=MAX_QUERY_LENGTH
        )
        or "",
        category_key=optional_text(
            arguments.get("category_key"),
            "category_key",
            max_length=MAX_FILTER_LENGTH,
        ),
        subtype=optional_text(
            arguments.get("subtype"), "subtype", max_length=MAX_FILTER_LENGTH
        ),
        max_price=optional_price(arguments.get("max_price")),
        offset=optional_int(arguments.get("offset"), "offset", minimum=0) or 0,
        limit=optional_int(arguments.get("limit"), "limit", minimum=1),
    )


__all__ = ["SCHEMA", "call", "find_products"]
