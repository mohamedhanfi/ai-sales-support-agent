"""Shared types and constants for the agent tools (SID 5.4).

Tools are plain functions so they can be tested without an LLM or agent
framework. Every tool lives in its own module next to its schema and its
argument binding; this module holds only what they all share.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ai.output_guard import PriceValue

DEFAULT_LIMIT = 5
# Mirrors ``database.search.products.MAX_LIMIT``; a test keeps them in sync so
# the database can never silently return fewer rows than the tool promised.
HARD_LIMIT = 15
# Brands are a short list; the funnel pages through them separately, so the
# tool keeps its own smaller cap instead of following HARD_LIMIT.
BRAND_HARD_LIMIT = 10
# Variants per product are few (max 4 in the real catalog); the cap only stops
# a pathological product from producing an oversized tool response.
VARIANT_HARD_LIMIT = 30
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
    """One tool call and its structured output.

    ``block`` is customer-ready text written by code from the database
    (SID 5.4 / Part 6). The model must never retype names, prices or URLs
    from it; it only places ``[[block:<id>]]`` markers where the block
    belongs.
    """

    name: str
    arguments: dict[str, Any]
    source: dict[str, Any]
    data: dict[str, Any]
    prices: tuple[PriceValue, ...] = field(default_factory=tuple)
    block: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.name,
            "arguments": self.arguments,
            "source": self.source,
            "data": self.data,
        }


__all__ = [
    "BRAND_HARD_LIMIT",
    "DEFAULT_LIMIT",
    "DETAIL_FIELDS",
    "HANDOFF_REASONS",
    "HARD_LIMIT",
    "VARIANT_HARD_LIMIT",
    "ToolResult",
]
