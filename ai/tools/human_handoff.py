"""``request_human_handoff`` tool (SID 5.4, 5.6).

The tool only records the request in the run result; the backend executes the
handoff (SID 12.2 rule 3). It never changes conversation state and performs no
medical decision-making: the model only chooses the reason.

The store sells supplements, not medical care, so the description names the
cases that must reach a person. All health questions share ``health_referral``
so the backend priority table and the database check constraint keep working.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.tools.base import HANDOFF_REASONS, ToolResult
from ai.tools.validation import MAX_REASON_LENGTH, ToolArgumentError, require_text

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "request_human_handoff",
        "description": (
            "Ask the backend to transfer the conversation to a human. Use it "
            "for complaints or product issues (complaint), order changes, "
            "order status, payment issues, or anything needing staff "
            "authority (needs_authority), and for an explicit request for a "
            "human (customer_request). Use health_referral for any health "
            "question: side effects or an adverse reaction, medication "
            "interactions, pregnancy or breastfeeding, a chronic disease or "
            "medical condition, or a medical question the product data does "
            "not answer. It records a request; it does not change state."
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
}


def request_human_handoff(reason: str) -> ToolResult:
    """Record a handoff request in the run result."""

    if reason not in HANDOFF_REASONS:
        raise ToolArgumentError(f"unknown handoff reason: {reason}")
    return ToolResult(
        name="request_human_handoff",
        arguments={"reason": reason},
        source={"table": "none", "id": None, "updated_at": None},
        data={"requested": True, "reason": reason},
    )


def call(_session: Session, arguments: dict[str, Any]) -> ToolResult:
    """Bind raw model arguments to the typed function."""

    reason = require_text(
        arguments.get("reason"), "reason", max_length=MAX_REASON_LENGTH
    )
    return request_human_handoff(reason or "")


__all__ = ["SCHEMA", "call", "request_human_handoff"]
