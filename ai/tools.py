"""Agent tools (SID 5.4).

Tools are plain functions so they can be tested without an LLM or agent framework.
Product lookups go through ``database/``; nothing here imports ``backend/``.

Every result carries its source (table, id, updated_at) and, when relevant,
structured prices (product id, optional variant id, amount, currency). The
model never sees a preformatted price string as the only source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ai.output_guard import PriceValue
from database.models import Product
from database.search.products import search_products as search_catalog

HANDOFF_REASONS = frozenset(
    {
        "customer_request",
        "complaint",
        "health_referral",
        "missing_information",
        "repeated_misunderstanding",
        "needs_authority",
        "unsupported_message",
        "system_error",
    }
)

DETAIL_FIELDS = (
    "name",
    "brand",
    "category",
    "description",
    "ingredients",
    "specifications",
    "available_sizes",
    "price",
    "price_min",
    "price_max",
    "currency",
    "flavor",
    "suitable_for",
    "warnings",
    "product_url",
    "is_active",
    "source_updated_at",
)


@dataclass(frozen=True)
class ToolResult:
    """One tool call and its structured output."""

    name: str
    arguments: dict[str, Any]
    source: dict[str, Any]
    data: dict[str, Any]
    prices: tuple[PriceValue, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.name,
            "arguments": self.arguments,
            "source": self.source,
            "data": self.data,
        }


def _json_value(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _source(table: str, ids: list[int], updated_at: object = None) -> dict[str, Any]:
    return {
        "table": table,
        "id": ids[0] if len(ids) == 1 else ids,
        "updated_at": _json_value(updated_at),
    }


def _product_prices(product: Product) -> list[PriceValue]:
    prices: list[PriceValue] = []
    if product.price is not None:
        prices.append(
            PriceValue(
                amount=product.price,
                currency=product.currency,
                product_id=product.id,
            )
        )
    elif product.price_min is not None and product.price_max is not None:
        prices.append(
            PriceValue(
                amount=product.price_min,
                currency=product.currency,
                product_id=product.id,
            )
        )
        if product.price_max != product.price_min:
            prices.append(
                PriceValue(
                    amount=product.price_max,
                    currency=product.currency,
                    product_id=product.id,
                )
            )

    for variant in product.variants:
        if variant.price is not None:
            prices.append(
                PriceValue(
                    amount=variant.price,
                    currency=variant.currency,
                    product_id=product.id,
                    variant_id=variant.id,
                )
            )
    return prices


def _product_details(product: Product) -> dict[str, Any]:
    missing = [name for name in DETAIL_FIELDS if getattr(product, name) is None]
    payload: dict[str, Any] = {
        "product_id": product.id,
        "external_product_key": product.external_product_key,
        "missing_fields": missing,
        "variants": [
            {
                "variant_id": variant.id,
                "option_name": variant.option_name,
                "option_value": variant.option_value,
                "price": _json_value(variant.price),
                "currency": variant.currency,
                "sku": variant.sku,
                "flavor": variant.flavor,
                "product_url": variant.product_url,
            }
            for variant in product.variants
        ],
    }
    for name in DETAIL_FIELDS:
        payload[name] = _json_value(getattr(product, name))
    return payload


def search_products(
    session: Session,
    keywords: str,
    *,
    category: str | None = None,
    max_price: str | None = None,
    flavor: str | None = None,
    limit: int = 5,
) -> ToolResult:
    """Search the catalog and return compact product rows."""

    matches = search_catalog(
        session,
        keywords,
        category=category,
        max_price=max_price,
        flavor=flavor,
        limit=limit,
    )
    prices: list[PriceValue] = []
    rows: list[dict[str, Any]] = []
    for match in matches:
        rows.append(
            {
                "product_id": match.product_id,
                "name": match.name,
                "brand": match.brand,
                "price": _json_value(match.price),
                "price_min": _json_value(match.price_min),
                "price_max": _json_value(match.price_max),
                "currency": match.currency,
                "product_url": match.product_url,
                "variants": [
                    {
                        "variant_id": variant.variant_id,
                        "option_name": variant.option_name,
                        "option_value": variant.option_value,
                        "price": _json_value(variant.price),
                        "currency": variant.currency,
                        "flavor": variant.flavor,
                        "product_url": variant.product_url,
                    }
                    for variant in match.variants
                ],
            }
        )
        if match.price is not None:
            prices.append(
                PriceValue(
                    amount=match.price,
                    currency=match.currency,
                    product_id=match.product_id,
                )
            )
        elif match.price_min is not None and match.price_max is not None:
            prices.append(
                PriceValue(
                    amount=match.price_min,
                    currency=match.currency,
                    product_id=match.product_id,
                )
            )
            if match.price_max != match.price_min:
                prices.append(
                    PriceValue(
                        amount=match.price_max,
                        currency=match.currency,
                        product_id=match.product_id,
                    )
                )

        for variant in match.variants:
            if variant.price is None:
                continue
            prices.append(
                PriceValue(
                    amount=variant.price,
                    currency=variant.currency,
                    product_id=match.product_id,
                    variant_id=variant.variant_id,
                )
            )

    return ToolResult(
        name="search_products",
        arguments={
            "keywords": keywords,
            "category": category,
            "max_price": max_price,
            "flavor": flavor,
            "limit": limit,
        },
        source=_source("products", [row["product_id"] for row in rows]),
        data={"count": len(rows), "products": rows},
        prices=tuple(prices),
    )


def get_product_details(session: Session, product_id: int) -> ToolResult:
    """Return the full product record, with missing fields marked."""

    product = session.execute(
        select(Product)
        .where(Product.id == product_id)
        .options(selectinload(Product.variants))
    ).scalar_one_or_none()

    if product is None:
        return ToolResult(
            name="get_product_details",
            arguments={"product_id": product_id},
            source=_source("products", [product_id]),
            data={"found": False, "product_id": product_id},
        )

    return ToolResult(
        name="get_product_details",
        arguments={"product_id": product_id},
        source=_source("products", [product.id], product.source_updated_at),
        data={"found": True, "product": _product_details(product)},
        prices=tuple(_product_prices(product)),
    )


def compare_products(session: Session, product_ids: list[int]) -> ToolResult:
    """Return aligned details for two to four products."""

    if not 2 <= len(product_ids) <= 4:
        raise ValueError("compare_products needs 2 to 4 product ids")

    products = session.execute(
        select(Product)
        .where(Product.id.in_(product_ids))
        .options(selectinload(Product.variants))
    ).scalars().all()
    by_id = {product.id: product for product in products}
    ordered = [by_id[product_id] for product_id in product_ids if product_id in by_id]

    if len(ordered) < 2:
        return ToolResult(
            name="compare_products",
            arguments={"product_ids": product_ids},
            source=_source("products", product_ids),
            data={"found": len(ordered), "products": []},
        )

    details = [_product_details(product) for product in ordered]
    aligned_fields = [
        name
        for name in DETAIL_FIELDS
        if any(detail.get(name) is not None for detail in details)
    ]
    prices: list[PriceValue] = []
    for product in ordered:
        prices.extend(_product_prices(product))

    return ToolResult(
        name="compare_products",
        arguments={"product_ids": product_ids},
        source=_source("products", [product.id for product in ordered]),
        data={
            "fields": aligned_fields,
            "products": details,
        },
        prices=tuple(prices),
    )


def request_human_handoff(reason: str) -> ToolResult:
    """Record a handoff request in the run result.

    The tool does not change conversation state; the backend executes the
    handoff (SID 12.2 rule 3).
    """

    if reason not in HANDOFF_REASONS:
        raise ValueError(f"unknown handoff reason: {reason}")
    return ToolResult(
        name="request_human_handoff",
        arguments={"reason": reason},
        source={"table": "none", "id": None, "updated_at": None},
        data={"requested": True, "reason": reason},
    )


def execute_tool(
    session: Session,
    name: str,
    arguments: dict[str, Any] | None = None,
) -> ToolResult:
    """Dispatch one tool call from the model."""

    args = arguments or {}
    if name == "search_products":
        return search_products(
            session,
            str(args.get("keywords", "")),
            category=args.get("category"),
            max_price=args.get("max_price"),
            flavor=args.get("flavor"),
            limit=int(args.get("limit", 5)),
        )
    if name == "get_product_details":
        return get_product_details(session, int(args["product_id"]))
    if name == "compare_products":
        return compare_products(
            session,
            [int(value) for value in args.get("product_ids", [])],
        )
    if name == "request_human_handoff":
        return request_human_handoff(str(args["reason"]))
    raise ValueError(f"unknown tool: {name}")


# OpenAI/OpenRouter-compatible function schemas.
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_products",
            "description": (
                "Search the store catalog by keywords. Use Arabic or English "
                "keywords; the search expands known synonyms. Returns only "
                "products that exist in the catalog. Each product includes its "
                "variants; when the customer names a size or flavor, use that "
                "variant's price and product_url."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keywords": {"type": "string"},
                    "category": {"type": ["string", "null"]},
                    "max_price": {"type": ["string", "null"]},
                    "flavor": {"type": ["string", "null"]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["keywords"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_product_details",
            "description": (
                "Get the full record of one product by id. Missing fields are "
                "returned in missing_fields; never invent them."
            ),
            "parameters": {
                "type": "object",
                "properties": {"product_id": {"type": "integer"}},
                "required": ["product_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_products",
            "description": (
                "Compare two to four products using only the fields that are "
                "available for at least one of them."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "product_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "minItems": 2,
                        "maxItems": 4,
                    }
                },
                "required": ["product_ids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_human_handoff",
            "description": (
                "Ask the backend to transfer the conversation to a human. Use "
                "it for complaints, order changes/status, payment issues, or "
                "anything that needs staff authority."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "enum": sorted(HANDOFF_REASONS),
                    }
                },
                "required": ["reason"],
            },
        },
    },
]


__all__ = [
    "DETAIL_FIELDS",
    "HANDOFF_REASONS",
    "TOOL_SCHEMAS",
    "ToolResult",
    "compare_products",
    "execute_tool",
    "get_product_details",
    "request_human_handoff",
    "search_products",
]
