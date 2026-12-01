"""``get_variants`` tool (SID 5.4).

Returns the sizes, flavors and prices of one active product. The product and
its active variants come from one query (``get_product``); nothing loads the
catalog into memory. A budget filter applies to variants, and a missing price
stays null. The list is paginated because a single product could in principle
carry many variants; the default returns all of them so normal replies are
unchanged.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import VARIANT_HARD_LIMIT, ToolResult
from ai.tools.payloads import (
    price_value,
    product_payload,
    source,
    variant_block,
    variant_payload,
)
from ai.tools.validation import optional_int, optional_price, require_int
from database.search.products import get_product

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "get_variants",
        "description": (
            "Return the sizes, flavors and prices of one product. Missing "
            "prices stay null; never fill them in. Returns every variant by "
            "default; pass limit/offset to page through a product with many "
            f"variants (maximum {VARIANT_HARD_LIMIT}) and check truncated."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "product_id": {"type": "integer", "minimum": 1},
                "max_price": {"type": ["string", "number", "null"]},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": VARIANT_HARD_LIMIT,
                },
            },
            "required": ["product_id"],
        },
    },
}


def get_variants(
    session: Session,
    product_id: int,
    *,
    max_price: str | float | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> ToolResult:
    product_id = require_int(product_id, "product_id", minimum=1)
    product = get_product(session, product_id)
    if product is None:
        return ToolResult(
            name="get_variants",
            arguments={
                "product_id": product_id,
                "max_price": max_price,
                "offset": offset,
                "limit": limit,
            },
            source=source("product_variants", []),
            data={"found": False, "product_id": product_id},
        )

    budget = optional_price(max_price) if max_price is not None else None
    variants = [
        variant
        for variant in product.variants
        if budget is None or (variant.price is not None and variant.price <= budget)
    ]
    total = len(variants)
    page_offset = optional_int(offset, "offset", minimum=0) or 0
    requested_limit = optional_int(limit, "limit", minimum=1)
    if requested_limit is None:
        page_limit = min(total, VARIANT_HARD_LIMIT)
    else:
        page_limit = min(requested_limit, VARIANT_HARD_LIMIT)
    window = variants[page_offset : page_offset + page_limit]
    truncated = page_offset + len(window) < total

    prices = tuple(
        price
        for variant in window
        if (
            price := price_value(
                variant,
                product_id=product.product_id,
                product_name=product.name,
            )
        )
        is not None
    )
    return ToolResult(
        name="get_variants",
        arguments={
            "product_id": product_id,
            "max_price": max_price,
            "offset": page_offset,
            "limit": limit,
        },
        source=source(
            "product_variants",
            [variant.variant_id for variant in window],
            total=total,
        ),
        data={
            "found": True,
            "product": product_payload(product),
            "total_matches": total,
            "returned": len(window),
            "offset": page_offset,
            "truncated": truncated,
            "next_offset": page_offset + len(window) if truncated else None,
            "variants": [variant_payload(variant) for variant in window],
        },
        prices=prices,
        block=variant_block(
            block_id="get_variants",
            variants=[variant_payload(variant) for variant in window],
            product_name=product.name,
            offset=page_offset,
            total=total,
        ),
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    product_id = require_int(
        arguments.get("product_id"), "product_id", minimum=1
    )
    return get_variants(
        session,
        product_id,
        max_price=optional_price(arguments.get("max_price")),
        offset=optional_int(arguments.get("offset"), "offset", minimum=0) or 0,
        limit=optional_int(arguments.get("limit"), "limit", minimum=1),
    )


__all__ = ["SCHEMA", "call", "get_variants"]
