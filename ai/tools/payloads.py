"""Shared payload builders for the agent tools (SID 5.4).

Payloads stay compact: no ingredients in list results, warnings de-duplicated,
and a missing price stays ``None`` instead of being invented. Lists always
report ``total_matches``, ``returned``, ``truncated`` and ``next_offset`` so the
model cannot describe a truncated list as the complete catalog.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from ai.output_guard import PriceValue
from ai.tools.base import DEFAULT_LIMIT, HARD_LIMIT
from ai.tools.validation import optional_int
from database.search.products import ProductResult, VariantDetails


def json_value(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def source(table: str, ids: list[int], total: int | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "table": table,
        "id": ids[0] if len(ids) == 1 else ids,
        "updated_at": None,
    }
    if total is not None:
        payload["total_matches"] = total
    return payload


def bounded_limit(limit: object) -> int:
    """Return a valid page size: default 5, capped at the hard limit.

    The value is validated here as well as in the tool binding so the typed
    function is safe on its own: a boolean, a float or a zero is rejected
    instead of being truncated into a surprising page size.
    """

    value = optional_int(limit, "limit", minimum=1)
    if value is None:
        return DEFAULT_LIMIT
    return min(value, HARD_LIMIT)


def variant_payload(variant) -> dict[str, Any]:
    return {
        "variant_id": variant.variant_id,
        "size_label": variant.size_label,
        "servings": variant.servings,
        "price": json_value(variant.price),
        "currency": variant.currency,
        "flavors": list(variant.flavors),
        "product_url": variant.product_url,
    }


def product_payload(
    product: ProductResult, *, variants: bool = False
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "product_id": product.product_id,
        "name": product.name,
        "brand": product.brand,
        "brand_en": product.brand_en,
        "category_key": product.category_key,
        "subtypes": list(product.subtypes),
        "variant_count": len(product.variants),
    }
    if variants:
        payload["variants"] = [
            variant_payload(variant) for variant in product.variants
        ]
    return payload


def price_value(
    variant,
    *,
    product_id: int | None = None,
    product_name: str | None = None,
) -> PriceValue | None:
    """Structured price for one variant, or ``None`` when it has no price.

    ``product_name`` lets the output guard check that a quoted price belongs to
    the product written next to it. The amount stays a ``Decimal``; only the
    JSON payload is converted to a float.
    """

    if variant.price is None:
        return None
    return PriceValue(
        amount=variant.price,
        currency=variant.currency,
        product_id=product_id,
        variant_id=variant.variant_id,
        product_name=product_name,
    )


def prices_from_products(
    products: list[ProductResult],
) -> tuple[PriceValue, ...]:
    prices: list[PriceValue] = []
    for product in products:
        for variant in product.variants:
            price = price_value(
                variant,
                product_id=product.product_id,
                product_name=product.name,
            )
            if price is not None:
                prices.append(price)
    return tuple(prices)


def page_payload(
    items: list[dict[str, Any]],
    *,
    offset: int,
    limit: int,
    total: int,
) -> dict[str, Any]:
    returned = len(items)
    truncated = offset + returned < total
    return {
        "total_matches": total,
        "returned": returned,
        "offset": offset,
        "truncated": truncated,
        "next_offset": offset + returned if truncated else None,
        "items": items,
    }


def details_payload(details: VariantDetails) -> dict[str, Any]:
    """Flatten one variant's details, listing whichever fields are missing."""

    values = {
        "name": details.product.name,
        "brand": details.product.brand,
        "brand_en": details.product.brand_en,
        "category_key": details.product.category_key,
        "subtypes": list(details.product.subtypes),
        "size_label": details.variant.size_label,
        "servings": details.variant.servings,
        "price": json_value(details.variant.price),
        "currency": details.variant.currency,
        "flavors": list(details.variant.flavors),
        "description": details.description,
        "specifications": details.specifications,
        "suitable_for": details.suitable_for,
        "warnings": (
            [details.warnings] if details.warnings else []
        ),
        "ingredients": details.ingredients,
        "product_url": details.variant.product_url,
    }
    missing = [key for key, value in values.items() if value in (None, [], "")]
    return {
        "variant_id": details.variant.variant_id,
        "product_id": details.product.product_id,
        "missing_fields": missing,
        **values,
    }


__all__ = [
    "bounded_limit",
    "details_payload",
    "json_value",
    "page_payload",
    "price_value",
    "prices_from_products",
    "product_payload",
    "source",
    "variant_payload",
]
