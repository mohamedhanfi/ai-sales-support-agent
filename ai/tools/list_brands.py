"""``list_brands`` tool (SID 5.4).

Pagination happens in SQL (``list_brands_page``) so a large catalog never loads
every group into memory. Brands are capped tighter than products: the funnel
shows them in short pages, and a huge brand list is not useful in one reply.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import BRAND_HARD_LIMIT, DEFAULT_LIMIT, ToolResult
from ai.tools.payloads import brand_block, page_payload, source
from ai.tools.validation import optional_int, optional_text
from database.search.products import list_brands_page as query_brands_page

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "list_brands",
        "description": (
            "List brands that have active products, optionally in one "
            "category. Paginated: check truncated before claiming the list "
            f"is complete. Limit defaults to 5 and is capped at "
            f"{BRAND_HARD_LIMIT}; use next_offset for more."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "category_key": {"type": ["string", "null"]},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": BRAND_HARD_LIMIT,
                },
            },
        },
    },
}


def list_brands(
    session: Session,
    *,
    category_key: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> ToolResult:
    requested_limit = optional_int(limit, "limit", minimum=1)
    page_limit = (
        DEFAULT_LIMIT
        if requested_limit is None
        else min(requested_limit, BRAND_HARD_LIMIT)
    )
    page_offset = optional_int(offset, "offset", minimum=0) or 0
    page = query_brands_page(
        session,
        category_key=category_key,
        offset=page_offset,
        limit=page_limit,
    )
    items = [
        {
            "brand_key": brand.brand_key,
            "brand": brand.brand,
            "brand_en": brand.brand_en,
            "product_count": brand.product_count,
            "variant_count": brand.variant_count,
        }
        for brand in page.items
    ]
    payload = page_payload(
        items, offset=page_offset, limit=page_limit, total=page.total
    )
    return ToolResult(
        name="list_brands",
        arguments={
            "category_key": category_key,
            "offset": page_offset,
            "limit": page_limit,
        },
        source=source("products", [], total=page.total),
        data=payload,
        block=brand_block(
            block_id="list_brands",
            brands=items,
            offset=page_offset,
            total=page.total,
        ),
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    return list_brands(
        session,
        category_key=optional_text(arguments.get("category_key"), "category_key"),
        offset=optional_int(arguments.get("offset"), "offset", minimum=0) or 0,
        limit=optional_int(arguments.get("limit"), "limit", minimum=1),
    )


__all__ = ["SCHEMA", "call", "list_brands"]
