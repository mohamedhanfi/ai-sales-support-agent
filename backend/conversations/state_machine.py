"""Conversation state machine (SID Section 4.2).

Pure logic: given a current state and an event, decide the next state and the
action to take. No database writes here — the caller (backend layer) persists.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# Valid states (SID 4.1).
State = Literal["AI_HANDLING", "NEEDS_ATTENTION", "HUMAN_HANDLING", "RESOLVED"]
STATES: tuple[State, ...] = (
    "AI_HANDLING",
    "NEEDS_ATTENTION",
    "HUMAN_HANDLING",
    "RESOLVED",
)

# Valid events.
Event = Literal[
    "first_customer_message",
    "customer_message",
    "handoff_triggered",
    "staff_assign_or_reply",
    "staff_return_to_ai",
    "staff_resolve",
    "auto_resolve",
    "reopen_within_window",
    "reopen_after_window",
]

# Valid actions returned by the machine.
Action = Literal[
    "create_conversation_and_run_ai",
    "run_ai",
    "discard_ai_reply",
    "handoff_and_notify",
    "save_only",
    "set_assignee",
    "clear_assignee_add_system",
    "set_resolved",
    "reopen_same_conversation",
    "create_new_conversation",
]


@dataclass(frozen=True)
class TransitionResult:
    """Outcome of one state transition."""

    next_state: State | None
    action: Action
    reason: str | None = None
    priority: str | None = None


# Priority assignment per handoff reason (SID 4.3).
REASON_PRIORITY: dict[str, str] = {
    "complaint": "URGENT",
    "customer_request": "MEDIUM",
    "health_referral": "MEDIUM",
    "repeated_misunderstanding": "MEDIUM",
    "missing_information": "NORMAL",
    "needs_authority": "NORMAL",
    "unsupported_message": "NORMAL",
    "system_error": "NORMAL",
}


def transition(
    current_state: State | None,
    event: Event,
    *,
    handoff_reason: str | None = None,
) -> TransitionResult:
    """Return ``(next_state, action, reason, priority)`` for one event.

    Rules follow SID Section 4.2 exactly.
    """

    # ── no conversation yet ──────────────────────────────────────────
    if current_state is None:
        if event in ("first_customer_message", "reopen_after_window"):
            return TransitionResult(
                next_state="AI_HANDLING",
                action="create_conversation_and_run_ai",
            )
        if event == "reopen_within_window":
            return TransitionResult(
                next_state="AI_HANDLING",
                action="reopen_same_conversation",
            )
        # Any other event with no conversation is a no-op.
        return TransitionResult(next_state=None, action="save_only")

    # ── AI_HANDLING ──────────────────────────────────────────────────
    if current_state == "AI_HANDLING":
        if event == "customer_message":
            return TransitionResult(
                next_state="AI_HANDLING",
                action="run_ai",
            )
        if event == "handoff_triggered":
            reason = handoff_reason or "system_error"
            priority = REASON_PRIORITY.get(reason, "NORMAL")
            return TransitionResult(
                next_state="NEEDS_ATTENTION",
                action="handoff_and_notify",
                reason=reason,
                priority=priority,
            )
        if event == "staff_resolve":
            return TransitionResult(
                next_state="RESOLVED",
                action="set_resolved",
            )
        if event == "auto_resolve":
            return TransitionResult(
                next_state="RESOLVED",
                action="set_resolved",
            )

    # ── NEEDS_ATTENTION ──────────────────────────────────────────────
    if current_state == "NEEDS_ATTENTION":
        if event == "customer_message":
            return TransitionResult(
                next_state="NEEDS_ATTENTION",
                action="save_only",
            )
        if event == "staff_assign_or_reply":
            return TransitionResult(
                next_state="HUMAN_HANDLING",
                action="set_assignee",
            )
        if event == "staff_resolve":
            return TransitionResult(
                next_state="RESOLVED",
                action="set_resolved",
            )

    # ── HUMAN_HANDLING ───────────────────────────────────────────────
    if current_state == "HUMAN_HANDLING":
        if event == "customer_message":
            return TransitionResult(
                next_state="HUMAN_HANDLING",
                action="save_only",
            )
        if event == "staff_return_to_ai":
            return TransitionResult(
                next_state="AI_HANDLING",
                action="clear_assignee_add_system",
            )
        if event == "staff_resolve":
            return TransitionResult(
                next_state="RESOLVED",
                action="set_resolved",
            )

    # ── RESOLVED ─────────────────────────────────────────────────────
    if current_state == "RESOLVED":
        if event == "reopen_within_window":
            return TransitionResult(
                next_state="AI_HANDLING",
                action="reopen_same_conversation",
            )
        if event == "reopen_after_window":
            return TransitionResult(
                next_state="AI_HANDLING",
                action="create_new_conversation",
            )

    # Unknown event for this state: no change.
    return TransitionResult(next_state=current_state, action="save_only")
