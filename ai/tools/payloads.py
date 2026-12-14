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
from ai.render import format_price
from ai.tools.base import DEFAULT_LIMIT, HARD_LIMIT
from ai.tools.validation import optional_int
from database.search.products import ProductResult, VariantDetails


def _fmt_price(value: object, currency: str | None = None, language: str = "ar") -> str:
    """Render a catalog price the customer way (1,990 EGP, never 1990.0)."""

    return format_price(Decimal(str(value)), currency or None, language)  # type: ignore[arg-type]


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
    priced = [v for v in product.variants if v.price is not None]
    min_price = min((v.price for v in priced), default=None)
    max_price = max((v.price for v in priced), default=None)
    currency = (priced[0].currency if priced else (product.variants[0].currency if product.variants else None))
    rep = min(priced, key=lambda v: v.price) if priced else (product.variants[0] if product.variants else None)
    payload: dict[str, Any] = {
        "product_id": product.product_id,
        "name": product.name,
        "brand": product.brand,
        "brand_en": product.brand_en,
        "category_key": product.category_key,
        "subtypes": list(product.subtypes),
        "variant_count": len(product.variants),
        "min_price": json_value(min_price),
        "max_price": json_value(max_price),
        "currency": currency,
        "product_url": (rep.product_url if rep is not None else None),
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


def brand_block(
    *,
    block_id: str,
    brands: list[dict[str, Any]],
    offset: int,
    total: int,
    language: str = "ar",
) -> dict[str, Any]:
    """Build a customer-ready brand list block.

    One line per brand: ``• <brand> (<n> products)``. Page of 8 max.
    """
    page = brands[:8]
    shown = [
        {
            "n": index,
            "id": brand.get("brand_key", ""),
            "key": brand.get("brand_key", ""),
            "label": brand.get("brand") or brand.get("brand_en") or "",
            "product_count": brand.get("product_count", 0),
        }
        for index, brand in enumerate(page, start=offset + 1)
    ]
    lines = [
        f"• {item['label']} ({item['product_count']} منتج)"
        for item in shown
    ]
    if offset + len(page) < total:
        lines.append(f"المزيد متاح: {total - (offset + len(page))}")
    text = "\n".join(lines)
    return {
        "block_id": block_id,
        "block_text": text,
        "meta": {
            "total_matches": total,
            "returned": len(page),
            "truncated": offset + len(page) < total,
            "next_offset": offset + len(page) if offset + len(page) < total else None,
            "shown_items": shown,
        },
    }


def product_block(
    *,
    block_id: str,
    products: list[dict[str, Any]],
    offset: int,
    total: int,
    language: str = "ar",
) -> dict[str, Any]:
    """Build a customer-ready product list block.

    One line per product: ``• <product name> — <n> sizes``. Page of 5 max.
    """
    page = products[:5]
    shown = [
        {
            "n": index,
            "id": product.get("product_id", ""),
            "key": str(product.get("product_id", "")),
            "label": product.get("name", ""),
            "variant_count": product.get("variant_count", 0),
            "min_price": product.get("min_price"),
            "max_price": product.get("max_price"),
            "currency": product.get("currency") or "EGP",
            "product_url": product.get("product_url"),
        }
        for index, product in enumerate(page, start=offset + 1)
    ]
    lines = []
    for item in shown:
        price_part = ""
        if item["min_price"] is not None:
            if item["max_price"] is not None and item["max_price"] != item["min_price"]:
                price_part = (
                    f" — {_fmt_price(item['min_price'], None, language)}"
                    f"-{_fmt_price(item['max_price'], None, language)} {item['currency']}"
                )
            else:
                price_part = f" — {_fmt_price(item['min_price'], None, language)} {item['currency']}"
        lines.append(f"• {item['label']} — {item['variant_count']} مقاس{price_part}")
        if item["product_url"]:
            lines.append(f"  {item['product_url']}")
    if offset + len(page) < total:
        lines.append(f"المزيد متاح: {total - (offset + len(page))}")
    text = "\n".join(lines)
    return {
        "block_id": block_id,
        "block_text": text,
        "meta": {
            "total_matches": total,
            "returned": len(page),
            "truncated": offset + len(page) < total,
            "next_offset": offset + len(page) if offset + len(page) < total else None,
            "shown_items": shown,
        },
    }


def variant_block(
    *,
    block_id: str,
    variants: list[dict[str, Any]],
    product_name: str,
    offset: int,
    total: int,
    language: str = "ar",
) -> dict[str, Any]:
    """Build a customer-ready variant list block.

    One line per variant:
    ``• <size> — <servings if known> — <price> <currency>``.
    Missing price shows ``السعر غير متوفر``.
    """
    page = variants[:5]
    shown = [
        {
            "n": index,
            "id": variant.get("variant_id", ""),
            "key": str(variant.get("variant_id", "")),
            "label": variant.get("size_label") or "",
            "size_label": variant.get("size_label") or "",
            "servings": variant.get("servings"),
            "price": variant.get("price"),
            "currency": variant.get("currency") or "",
        }
        for index, variant in enumerate(page, start=offset + 1)
    ]
    price_missing = "السعر غير متوفر"
    lines = []
    for item in shown:
        size = item["size_label"] or ""
        servings = item["servings"]
        servings_text = f"{servings} جرعة" if servings else ""
        price = item["price"]
        currency = item["currency"]
        price_text = (
            _fmt_price(price, currency or None, language)
            if price is not None
            else price_missing
        )
        parts = [p for p in [size, servings_text, price_text] if p]
        lines.append(f"• {' — '.join(parts)}")
    if offset + len(page) < total:
        lines.append(f"المزيد متاح: {total - (offset + len(page))}")
    text = "\n".join(lines)
    return {
        "block_id": block_id,
        "block_text": text,
        "meta": {
            "total_matches": total,
            "returned": len(page),
            "truncated": offset + len(page) < total,
            "next_offset": offset + len(page) if offset + len(page) < total else None,
            "shown_items": shown,
        },
    }


def details_block(
    *,
    block_id: str,
    details: dict[str, Any],
    requested: tuple[str, ...] = (),
    language: str = "ar",
) -> dict[str, Any]:
    """Build a customer-ready details block.

    Only requested fields, skipping nulls, plus the product URL of the
    chosen variant.
    """
    field_labels = {
        "ar": {
            "size": "المقاس",
            "servings": "عدد الجرعات",
            "price": "السعر",
            "flavors": "النكهات",
            "description": "الوصف",
            "specifications": "المواصفات",
            "suitable_for": "مناسب لـ",
            "warnings": "تحذيرات",
            "ingredients": "المكونات",
        },
        "en": {
            "size": "Size",
            "servings": "Servings",
            "price": "Price",
            "flavors": "Flavor",
            "description": "Description",
            "specifications": "Specifications",
            "suitable_for": "Suitable for",
            "warnings": "Warnings",
            "ingredients": "Ingredients",
        },
    }
    labels = field_labels.get(language, field_labels["ar"])
    fields = list(requested) or [
        "size",
        "servings",
        "price",
        "flavors",
        "description",
        "specifications",
        "suitable_for",
        "warnings",
        "ingredients",
    ]
    lines = [f"تفاصيل {details.get('name', '')}:"]
    for field_name in fields:
        value = details.get(field_name)
        if value in (None, [], ""):
            continue
        if field_name == "price":
            lines.append(f"• {labels[field_name]}: {value}")
        elif field_name == "flavors" and isinstance(value, list):
            lines.append(f"• {labels[field_name]}: {', '.join(value)}")
        else:
            lines.append(f"• {labels[field_name]}: {value}")
    product_url = details.get("product_url")
    if product_url:
        lines.append(f"• الرابط: {product_url}")
    text = "\n".join(lines)
    return {
        "block_id": block_id,
        "block_text": text,
        "meta": {
            "total_matches": 1,
            "returned": 1,
            "truncated": False,
            "next_offset": None,
            "shown_items": [
                {
                    "n": 1,
                    "id": details.get("variant_id", ""),
                    "key": str(details.get("variant_id", "")),
                    "label": details.get("name", ""),
                }
            ],
        },
    }


__all__ = [
    "bounded_limit",
    "brand_block",
    "details_block",
    "details_payload",
    "json_value",
    "page_payload",
    "price_value",
    "prices_from_products",
    "product_block",
    "product_payload",
    "source",
    "variant_block",
    "variant_payload",
]
