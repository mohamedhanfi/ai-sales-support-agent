"""``get_details`` tool (SID 5.4).

Returns one variant's description, specifications, suitable-for, warnings,
ingredients and link. Missing fields are listed in ``missing_fields``; the tool
never invents them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import ToolResult
from ai.tools.payloads import details_block, details_payload, price_value, source
from ai.tools.validation import require_int
from database.search.products import get_details as query_details

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "get_details",
        "description": (
            "Return one variant's description, specifications, suitable-for, "
            "warnings, ingredients and link. Missing fields are listed in "
            "missing_fields; never invent them."
        ),
        "parameters": {
            "type": "object",
            "properties": {"variant_id": {"type": "integer", "minimum": 1}},
            "required": ["variant_id"],
        },
    },
}


def get_details(session: Session, variant_id: int) -> ToolResult:
    variant_id = require_int(variant_id, "variant_id", minimum=1)
    details = query_details(session, variant_id)
    if details is None:
        return ToolResult(
            name="get_details",
            arguments={"variant_id": variant_id},
            source=source("product_variants", [variant_id]),
            data={"found": False, "variant_id": variant_id},
        )
    prices = (
        (
            price_value(
                details.variant,
                product_id=details.product.product_id,
                product_name=details.product.name,
            ),
        )
        if details.variant.price is not None
        else ()
    )
    return ToolResult(
        name="get_details",
        arguments={"variant_id": variant_id},
        source=source("product_variants", [variant_id]),
        data={"found": True, "details": details_payload(details)},
        prices=prices,
        block=details_block(
            block_id="get_details",
            details=details_payload(details),
        ),
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    return get_details(
        session, require_int(arguments.get("variant_id"), "variant_id", minimum=1)
    )


__all__ = ["SCHEMA", "call", "get_details"]
