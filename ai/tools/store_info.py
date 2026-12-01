"""``get_store_info`` tool (Part 6).

Returns store policy or FAQ text as data so the model can answer policy
questions without receiving the full knowledge block in every prompt.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import ToolResult
from ai.tools.payloads import source
from database.models import Faq, StorePolicy

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "get_store_info",
        "description": (
            "Return a store policy or FAQ answer by topic. Topic is a policy "
            "type (shipping, return, exchange, general) or an FAQ keyword. "
            "Returns the text as data only; never invent policy text."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
            },
            "required": ["topic"],
        },
    },
}


def get_store_info(session: Session, topic: str) -> ToolResult:
    """Look up a policy or FAQ by topic.

    Matches policy type first, then FAQ category, then FAQ question contains.
    """
    topic_clean = (topic or "").strip()
    if not topic_clean:
        return ToolResult(
            name="get_store_info",
            arguments={"topic": topic},
            source={"table": "none", "id": None, "updated_at": None},
            data={"found": False, "topic": topic},
        )

    # Try policy types first.
    policy = (
        session.query(StorePolicy)
        .filter(StorePolicy.policy_type == topic_clean, StorePolicy.is_active.is_(True))
        .first()
    )
    if policy:
        return ToolResult(
            name="get_store_info",
            arguments={"topic": topic},
            source=source("store_policies", [policy.id]),
            data={
                "found": True,
                "topic": topic,
                "type": "policy",
                "policy_type": policy.policy_type,
                "title": policy.title,
                "content": policy.content,
            },
        )

    # Try FAQ category exact match.
    faq = (
        session.query(Faq)
        .filter(Faq.category == topic_clean, Faq.is_active.is_(True))
        .first()
    )
    if faq:
        return ToolResult(
            name="get_store_info",
            arguments={"topic": topic},
            source=source("faqs", [faq.id]),
            data={
                "found": True,
                "topic": topic,
                "type": "faq",
                "category": faq.category,
                "question": faq.question,
                "answer": faq.answer,
            },
        )

    # Try FAQ question contains (case-insensitive).
    faq = (
        session.query(Faq)
        .filter(Faq.is_active.is_(True))
        .filter(Faq.question.ilike(f"%{topic_clean}%"))
        .first()
    )
    if faq:
        return ToolResult(
            name="get_store_info",
            arguments={"topic": topic},
            source=source("faqs", [faq.id]),
            data={
                "found": True,
                "topic": topic,
                "type": "faq",
                "category": faq.category,
                "question": faq.question,
                "answer": faq.answer,
            },
        )

    return ToolResult(
        name="get_store_info",
        arguments={"topic": topic},
        source={"table": "none", "id": None, "updated_at": None},
        data={"found": False, "topic": topic},
    )


def call(session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""
    topic = arguments.get("topic") or ""
    return get_store_info(session, topic)


__all__ = ["SCHEMA", "call", "get_store_info"]
