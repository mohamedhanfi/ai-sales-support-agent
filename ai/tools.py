"""Agent tools (SID 5.4).

Tools are plain functions so they can be tested without an LLM or agent
framework. Product lookups go through ``database/``; nothing here imports
``backend/``.

Lists are paginated and always report ``total_matches``, ``returned``,
``truncated`` and ``next_offset``. The model must never describe a truncated
list as the complete catalog. Payloads stay compact: no ingredients in list
results, and each warning is de-duplicated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from ai.output_guard import PriceValue
from database.search.normalize import tokenize
from database.search.products import (
    ProductResult,
    VariantDetails,
    get_details as query_details,
    get_variants as query_variants,
    list_brands as query_brands,
    list_products as query_products,
    search_products_page as search_catalog,
)

DEFAULT_LIMIT = 5
HARD_LIMIT = 10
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
    "size_label",
    "servings",
    "price",
    "currency",
    "flavors",
    "description",
    "specifications",
    "suitable_for",
    "warnings",
    "ingredients",
    "product_url",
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


def _source(table: str, ids: list[int], total: int | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "table": table,
        "id": ids[0] if len(ids) == 1 else ids,
        "updated_at": None,
    }
    if total is not None:
        payload["total_matches"] = total
    return payload


def _limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), HARD_LIMIT))


def _variant_payload(variant) -> dict[str, Any]:
    return {
        "variant_id": variant.variant_id,
        "size_label": variant.size_label,
        "servings": variant.servings,
        "price": _json_value(variant.price),
        "currency": variant.currency,
        "flavors": list(variant.flavors),
        "product_url": variant.product_url,
    }


def _product_payload(product: ProductResult, *, variants: bool = False) -> dict[str, Any]:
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
            _variant_payload(variant) for variant in product.variants
        ]
    return payload


def _prices(products: list[ProductResult]) -> tuple[PriceValue, ...]:
    prices: list[PriceValue] = []
    for product in products:
        for variant in product.variants:
            if variant.price is None:
                continue
            prices.append(
                PriceValue(
                    amount=variant.price,
                    currency=variant.currency,
                    product_id=product.product_id,
                    variant_id=variant.variant_id,
                )
            )
    return tuple(prices)


def _page_payload(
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

    page_limit = _limit(limit)
    offset = max(0, int(offset))
    page = search_catalog(
        session,
        query,
        category_key=category_key,
        subtype=subtype,
        max_price=max_price,
        offset=offset,
        limit=page_limit,
    )
    window = list(page.items)
    token_count = len(tokenize(query))
    match_mode = (
        "all"
        if token_count and all(item.matched_tokens >= token_count for item in window)
        else "any"
    )
    total = page.total
    payload = _page_payload(
        [_product_payload(item) for item in window],
        offset=offset,
        limit=page_limit,
        total=total,
    )
    payload["match_mode"] = match_mode
    return ToolResult(
        name="find_products",
        arguments={
            "query": query,
            "category_key": category_key,
            "subtype": subtype,
            "max_price": max_price,
            "offset": offset,
            "limit": page_limit,
        },
        source=_source(
            "products", [item.product_id for item in window], total=total
        ),
        data=payload,
        prices=_prices(window),
    )


def list_brands(
    session: Session,
    *,
    category_key: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> ToolResult:
    page_limit = _limit(limit)
    offset = max(0, int(offset))
    brands = query_brands(session, category_key=category_key)
    window = brands[offset : offset + page_limit]
    items = [
        {
            "brand_key": brand.brand_key,
            "brand": brand.brand,
            "brand_en": brand.brand_en,
            "product_count": brand.product_count,
            "variant_count": brand.variant_count,
        }
        for brand in window
    ]
    payload = _page_payload(items, offset=offset, limit=page_limit, total=len(brands))
    return ToolResult(
        name="list_brands",
        arguments={
            "category_key": category_key,
            "offset": offset,
            "limit": page_limit,
        },
        source=_source("products", [], total=len(brands)),
        data=payload,
    )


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
    page_limit = _limit(limit)
    offset = max(0, int(offset))
    page = query_products(
        session,
        category_key=category_key,
        brand_key=brand_key,
        subtype=subtype,
        max_price=max_price,
        offset=offset,
        limit=page_limit,
    )
    payload = _page_payload(
        [_product_payload(item) for item in page.items],
        offset=offset,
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
            "offset": offset,
            "limit": page_limit,
        },
        source=_source(
            "products", [item.product_id for item in page.items], total=page.total
        ),
        data=payload,
        prices=_prices(list(page.items)),
    )


def get_variants(
    session: Session,
    product_id: int,
    *,
    max_price: str | float | None = None,
) -> ToolResult:
    product = next(
        (
            item
            for item in query_products(session, limit=HARD_LIMIT).items
            if item.product_id == product_id
        ),
        None,
    )
    from database.search.products import get_product

    product = get_product(session, product_id) or product
    if product is None:
        return ToolResult(
            name="get_variants",
            arguments={"product_id": product_id, "max_price": max_price},
            source=_source("product_variants", []),
            data={"found": False, "product_id": product_id},
        )

    variants = query_variants(session, product_id, max_price=max_price)
    prices = tuple(
        PriceValue(
            amount=variant.price,
            currency=variant.currency,
            product_id=product_id,
            variant_id=variant.variant_id,
        )
        for variant in variants
        if variant.price is not None
    )
    return ToolResult(
        name="get_variants",
        arguments={"product_id": product_id, "max_price": max_price},
        source=_source(
            "product_variants",
            [variant.variant_id for variant in variants],
            total=len(variants),
        ),
        data={
            "found": True,
            "product": _product_payload(product),
            "total_matches": len(variants),
            "returned": len(variants),
            "truncated": False,
            "next_offset": None,
            "variants": [_variant_payload(variant) for variant in variants],
        },
        prices=prices,
    )


def _details_payload(details: VariantDetails) -> dict[str, Any]:
    values = {
        "name": details.product.name,
        "brand": details.product.brand,
        "brand_en": details.product.brand_en,
        "category_key": details.product.category_key,
        "subtypes": list(details.product.subtypes),
        "size_label": details.variant.size_label,
        "servings": details.variant.servings,
        "price": _json_value(details.variant.price),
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
    payload = {
        "variant_id": details.variant.variant_id,
        "product_id": details.product.product_id,
        "missing_fields": missing,
        **values,
    }
    return payload


def get_details(session: Session, variant_id: int) -> ToolResult:
    details = query_details(session, variant_id)
    if details is None:
        return ToolResult(
            name="get_details",
            arguments={"variant_id": variant_id},
            source=_source("product_variants", [variant_id]),
            data={"found": False, "variant_id": variant_id},
        )
    prices = (
        (
            PriceValue(
                amount=details.variant.price,
                currency=details.variant.currency,
                product_id=details.product.product_id,
                variant_id=details.variant.variant_id,
            ),
        )
        if details.variant.price is not None
        else ()
    )
    return ToolResult(
        name="get_details",
        arguments={"variant_id": variant_id},
        source=_source("product_variants", [variant_id]),
        data={"found": True, "details": _details_payload(details)},
        prices=prices,
    )


def compare_variants(session: Session, variant_ids: list[int]) -> ToolResult:
    if not 2 <= len(variant_ids) <= 4:
        raise ValueError("compare_variants needs 2 to 4 variant ids")

    details = [
        item
        for item in (query_details(session, variant_id) for variant_id in variant_ids)
        if item is not None
    ]
    if len(details) < 2:
        return ToolResult(
            name="compare_variants",
            arguments={"variant_ids": variant_ids},
            source=_source("product_variants", variant_ids),
            data={"found": len(details), "variants": []},
        )

    payloads = [_details_payload(item) for item in details]
    fields = [
        key
        for key in DETAIL_FIELDS
        if any(payload.get(key) not in (None, [], "") for payload in payloads)
    ]
    prices: list[PriceValue] = []
    for item in details:
        if item.variant.price is None:
            continue
        prices.append(
            PriceValue(
                amount=item.variant.price,
                currency=item.variant.currency,
                product_id=item.product.product_id,
                variant_id=item.variant.variant_id,
            )
        )
    return ToolResult(
        name="compare_variants",
        arguments={"variant_ids": variant_ids},
        source=_source(
            "product_variants", [item.variant.variant_id for item in details]
        ),
        data={"fields": fields, "variants": payloads},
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
    if name == "find_products":
        return find_products(
            session,
            str(args.get("query", "")),
            category_key=args.get("category_key"),
            subtype=args.get("subtype"),
            max_price=args.get("max_price"),
            offset=int(args.get("offset", 0)),
            limit=args.get("limit"),
        )
    if name == "list_brands":
        return list_brands(
            session,
            category_key=args.get("category_key"),
            offset=int(args.get("offset", 0)),
            limit=args.get("limit"),
        )
    if name == "list_products":
        return list_products(
            session,
            category_key=args.get("category_key"),
            brand_key=args.get("brand_key"),
            subtype=args.get("subtype"),
            max_price=args.get("max_price"),
            offset=int(args.get("offset", 0)),
            limit=args.get("limit"),
        )
    if name == "get_variants":
        return get_variants(
            session,
            int(args["product_id"]),
            max_price=args.get("max_price"),
        )
    if name == "get_details":
        return get_details(session, int(args["variant_id"]))
    if name == "compare_variants":
        return compare_variants(
            session,
            [int(value) for value in args.get("variant_ids", [])],
        )
    if name == "request_human_handoff":
        return request_human_handoff(str(args["reason"]))
    raise ValueError(f"unknown tool: {name}")


_LIST_PARAMS = {
    "type": "object",
    "properties": {
        "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": HARD_LIMIT},
    },
}

# OpenAI/OpenRouter-compatible function schemas.
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "find_products",
            "description": (
                "Search the catalog by keywords (Arabic or English, synonyms "
                "expanded). Returns compact product rows with total_matches, "
                "returned, truncated and next_offset. If truncated is true the "
                "list is not complete: never describe it as the full catalog; "
                "call again with next_offset or narrow the query."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "category_key": {"type": ["string", "null"]},
                    "subtype": {"type": ["string", "null"]},
                    "max_price": {"type": ["string", "number", "null"]},
                    **_LIST_PARAMS["properties"],
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_brands",
            "description": (
                "List brands that have active products, optionally in one "
                "category. Paginated: check truncated before claiming the list "
                "is complete."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category_key": {"type": ["string", "null"]},
                    **_LIST_PARAMS["properties"],
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_products",
            "description": (
                "List products for a category, brand or subtype. Paginated with "
                "total_matches/returned/truncated/next_offset; a truncated list "
                "is never the complete catalog."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category_key": {"type": ["string", "null"]},
                    "brand_key": {"type": ["string", "null"]},
                    "subtype": {"type": ["string", "null"]},
                    "max_price": {"type": ["string", "number", "null"]},
                    **_LIST_PARAMS["properties"],
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_variants",
            "description": (
                "Return the sizes, flavors and prices of one product. Missing "
                "prices stay null; never fill them in."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "product_id": {"type": "integer"},
                    "max_price": {"type": ["string", "number", "null"]},
                },
                "required": ["product_id"],
            },
        },
    },
    {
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
                "properties": {"variant_id": {"type": "integer"}},
                "required": ["variant_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_variants",
            "description": (
                "Compare two to four variants using only the fields available "
                "for at least one of them."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "variant_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "minItems": 2,
                        "maxItems": 4,
                    }
                },
                "required": ["variant_ids"],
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
    "DEFAULT_LIMIT",
    "DETAIL_FIELDS",
    "HANDOFF_REASONS",
    "HARD_LIMIT",
    "TOOL_SCHEMAS",
    "ToolResult",
    "compare_variants",
    "execute_tool",
    "find_products",
    "get_details",
    "get_variants",
    "list_brands",
    "list_products",
    "request_human_handoff",
]
