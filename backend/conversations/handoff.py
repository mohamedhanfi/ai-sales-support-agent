"""Handoff event creation (SID 4.3).

Creates a handoff event and assigns the automatic priority based on the
reason. The backend applies the state change; this module only builds the
event record.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.conversations.state_machine import REASON_PRIORITY
from database.models import HandoffEvent


@dataclass(frozen=True)
class HandoffDecision:
    """The outcome of a handoff request."""

    reason: str
    priority: str
    triggered_by: str


def priority_for_reason(reason: str) -> str:
    """Return the automatic priority for a handoff reason (SID 4.3)."""

    return REASON_PRIORITY.get(reason, "NORMAL")


def build_handoff_event(
    conversation_id: int,
    reason: str,
    triggered_by: str,
) -> HandoffEvent:
    """Build a ``HandoffEvent`` record with the automatic priority."""

    priority = priority_for_reason(reason)
    return HandoffEvent(
        conversation_id=conversation_id,
        reason=reason,
        priority=priority,
        triggered_by=triggered_by,
    )
