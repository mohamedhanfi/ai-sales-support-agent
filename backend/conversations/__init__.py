"""Conversation backend layer (SID 4, 4.4).

Handles conversation state transitions, the ai_jobs queue, deduplication,
handoff events, and auto-resolve jobs.
"""

from backend.conversations.auto_resolve import resolve_inactive
from backend.conversations.dedupe import is_duplicate
from backend.conversations.handoff import (
    HandoffDecision,
    build_handoff_event,
    priority_for_reason,
)
from backend.conversations.jobs import (
    JobBatch,
    complete_jobs,
    fail_jobs,
    get_conversation_and_messages,
    recover_stuck_jobs,
    take_next_job,
    utcnow,
)
from backend.conversations.state_machine import (
    Action,
    Event,
    REASON_PRIORITY,
    State,
    STATES,
    TransitionResult,
    transition,
)

__all__ = [
    "Action",
    "Event",
    "HandoffDecision",
    "JobBatch",
    "REASON_PRIORITY",
    "State",
    "STATES",
    "TransitionResult",
    "build_handoff_event",
    "complete_jobs",
    "fail_jobs",
    "get_conversation_and_messages",
    "is_duplicate",
    "priority_for_reason",
    "recover_stuck_jobs",
    "resolve_inactive",
    "take_next_job",
    "transition",
    "utcnow",
]
