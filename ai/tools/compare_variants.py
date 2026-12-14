"""``compare_variants`` tool (SID 5.4).

Compares two to four distinct variants using only the fields available for at
least one of them. The result keeps the requested order, names every requested
id that no longer exists, and states whether the comparison is complete,
partial, or too small to compare. Prices always keep their product and variant
ids so the output guard can check them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import DETAIL_FIELDS, ToolResult
from ai.tools.payloads import _fmt_price, details_payload, price_value, source
from ai.tools.validation import require_id_list
from database.search.products import get_details as query_details

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "compare_variants",
        "description": (
            "Compare two to four distinct variant ids. The result keeps the "
            "requested order and returns status (complete, partial or "
            "insufficient), found, missing_variant_ids, the fields present in "
            "at least one variant, and each variant's own values. A partial "
            "result is not a full comparison: say which variant is missing. "
            "With fewer than two found variants, do not compare."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "variant_ids": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 1},
                    "minItems": 2,
                    "maxItems": 4,
                    "uniqueItems": True,
                }
            },
            "required": ["variant_ids"],
        },
    },
}


def compare_variants(session: Session, variant_ids: list[int]) -> ToolResult:
    variant_ids = require_id_list(variant_ids, "variant_ids")

    found_by_id = {}
    missing: list[int] = []
    for variant_id in variant_ids:
        details = query_details(session, variant_id)
        if details is None:
            missing.append(variant_id)
        else:
            found_by_id[variant_id] = details

    # Keep the order the model asked for, not the database order.
    details = [
        found_by_id[variant_id]
        for variant_id in variant_ids
        if variant_id in found_by_id
    ]
    payloads = [details_payload(item) for item in details]
    prices = tuple(
        price
        for item in details
        if (
            price := price_value(
                item.variant,
                product_id=item.product.product_id,
                product_name=item.product.name,
            )
        )
        is not None
    )

    if len(details) < 2:
        status = "insufficient"
    elif missing:
        status = "partial"
    else:
        status = "complete"

    # Fewer than two found variants is not a comparison: keep the fields empty
    # so the model cannot present it as one, but still return the variant that
    # was found.
    fields = (
        [
            key
            for key in DETAIL_FIELDS
            if any(payload.get(key) not in (None, [], "") for payload in payloads)
        ]
        if len(details) >= 2
        else []
    )
    lines = [f"مقارنة {len(details)} منتج:"]
    for item in details:
        vp = item.variant
        price = vp.price
        currency = vp.currency or ""
        price_text = (
            _fmt_price(price, currency or None)
            if price is not None
            else "السعر غير متوفر"
        )
        size = vp.size_label or ""
        flavors = "، ".join(vp.flavors) if vp.flavors else ""
        parts = [p for p in [size, price_text, flavors] if p]
        lines.append(f"• {item.product.name} — {' — '.join(parts)}")
    if missing:
        lines.append(f"لم يُوجد: {', '.join(str(m) for m in missing)}")
    text = "\n".join(lines)
    return ToolResult(
        name="compare_variants",
        arguments={"variant_ids": variant_ids},
        source=source(
            "product_variants", [item.variant.variant_id for item in details]
        ),
        data={
            "status": status,
            "requested": len(variant_ids),
            "found": len(details),
            "missing_variant_ids": missing,
            "fields": fields,
            "variants": payloads,
        },
        prices=prices,
        block={
            "block_id": "compare_variants",
            "block_text": text,
            "meta": {
                "total_matches": len(details),
                "returned": len(details),
                "truncated": False,
                "next_offset": None,
                "shown_items": [
                    {
                        "n": index + 1,
                        "id": item.variant.variant_id,
                        "key": str(item.variant.variant_id),
                        "label": item.product.name,
                    }
                    for index, item in enumerate(details)
                ],
            },
        },
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    return compare_variants(
        session,
        require_id_list(arguments.get("variant_ids"), "variant_ids"),
    )


__all__ = ["SCHEMA", "call", "compare_variants"]
