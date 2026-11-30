"""``list_products`` tool (SID 5.4).

Lists products for a category, brand or subtype. Paginated with
total_matches/returned/truncated/next_offset; a truncated list is never the
complete catalog.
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
    optional_int,
    optional_price,
    optional_text,
)
from database.search.products import list_products as query_products

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "list_products",
        "description": (
            "List products for a category, brand or subtype. Paginated with "
            "total_matches/returned/truncated/next_offset; a truncated list "
            f"is never the complete catalog. Limit defaults to 5, maximum "
            f"{HARD_LIMIT}; use next_offset to continue."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "category_key": {"type": ["string", "null"]},
                "brand_key": {"type": ["string", "null"]},
                "subtype": {"type": ["string", "null"]},
                "max_price": {"type": ["string", "number", "null"]},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": HARD_LIMIT},
            },
        },
    },
}


def list_products(
    session: Session,
    *,
    category_key: str | None = None,
    brand_key: str | None = None,
    subtype: str | None = None,
    max_price: str | float | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> ToolResult:
    page_limit = bounded_limit(limit)
    page_offset = optional_int(offset, "offset", minimum=0) or 0
    page = query_products(
        session,
        category_key=category_key,
        brand_key=brand_key,
        subtype=subtype,
        max_price=max_price,
        offset=page_offset,
        limit=page_limit,
    )
    payload = page_payload(
        [product_payload(item) for item in page.items],
        offset=page_offset,
        limit=page_limit,
        total=page.total,
    )
    return ToolResult(
        name="list_products",
        arguments={
            "category_key": category_key,
            "brand_key": brand_key,
            "subtype": subtype,
            "max_price": max_price,
            "offset": page_offset,
            "limit": page_limit,
        },
        source=source(
            "products", [item.product_id for item in page.items], total=page.total
        ),
        data=payload,
        prices=prices_from_products(list(page.items)),
        block=product_block(
            block_id="list_products",
            products=[product_payload(item) for item in page.items],
            offset=page_offset,
            total=page.total,
        ),
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    return list_products(
        session,
        category_key=optional_text(
            arguments.get("category_key"),
            "category_key",
            max_length=MAX_FILTER_LENGTH,
        ),
        brand_key=optional_text(
            arguments.get("brand_key"),
            "brand_key",
            max_length=MAX_FILTER_LENGTH,
        ),
        subtype=optional_text(
            arguments.get("subtype"), "subtype", max_length=MAX_FILTER_LENGTH
        ),
        max_price=optional_price(arguments.get("max_price")),
        offset=optional_int(arguments.get("offset"), "offset", minimum=0) or 0,
        limit=optional_int(arguments.get("limit"), "limit", minimum=1),
    )


__all__ = ["SCHEMA", "call", "list_products"]
