"""Tests for the conversation state machine (SID Section 4.2)."""

from backend.conversations.state_machine import (
    REASON_PRIORITY,
    STATES,
    Action,
    Event,
    State,
    transition,
)


def test_first_customer_message_creates_conversation_and_runs_ai() -> None:
    result = transition(None, "first_customer_message")
    assert result.next_state == "AI_HANDLING"
    assert result.action == "create_conversation_and_run_ai"


def test_reopen_after_window_creates_new_conversation() -> None:
    result = transition("RESOLVED", "reopen_after_window")
    assert result.next_state == "AI_HANDLING"
    assert result.action == "create_new_conversation"


def test_reopen_within_window_reopens_same_conversation() -> None:
    result = transition("RESOLVED", "reopen_within_window")
    assert result.next_state == "AI_HANDLING"
    assert result.action == "reopen_same_conversation"


def test_ai_handling_customer_message_stays_ai_handling() -> None:
    result = transition("AI_HANDLING", "customer_message")
    assert result.next_state == "AI_HANDLING"
    assert result.action == "run_ai"


def test_ai_handling_handoff_moves_to_needs_attention() -> None:
    result = transition(
        "AI_HANDLING", "handoff_triggered", handoff_reason="complaint"
    )
    assert result.next_state == "NEEDS_ATTENTION"
    assert result.action == "handoff_and_notify"
    assert result.reason == "complaint"
    assert result.priority == "URGENT"


def test_needs_attention_customer_message_saves_only() -> None:
    result = transition("NEEDS_ATTENTION", "customer_message")
    assert result.next_state == "NEEDS_ATTENTION"
    assert result.action == "save_only"


def test_needs_attention_staff_assign_moves_to_human_handling() -> None:
    result = transition("NEEDS_ATTENTION", "staff_assign_or_reply")
    assert result.next_state == "HUMAN_HANDLING"
    assert result.action == "set_assignee"


def test_human_handling_customer_message_saves_only() -> None:
    result = transition("HUMAN_HANDLING", "customer_message")
    assert result.next_state == "HUMAN_HANDLING"
    assert result.action == "save_only"


def test_human_handling_return_to_ai_moves_back() -> None:
    result = transition("HUMAN_HANDLING", "staff_return_to_ai")
    assert result.next_state == "AI_HANDLING"
    assert result.action == "clear_assignee_add_system"


def test_staff_resolve_from_active_states_moves_to_resolved() -> None:
    for state in ("AI_HANDLING", "NEEDS_ATTENTION", "HUMAN_HANDLING"):
        result = transition(state, "staff_resolve")
        assert result.next_state == "RESOLVED"
        assert result.action == "set_resolved"


def test_staff_resolve_from_resolved_is_noop() -> None:
    result = transition("RESOLVED", "staff_resolve")
    assert result.next_state == "RESOLVED"
    assert result.action == "save_only"


def test_auto_resolve_from_ai_handling_moves_to_resolved() -> None:
    result = transition("AI_HANDLING", "auto_resolve")
    assert result.next_state == "RESOLVED"
    assert result.action == "set_resolved"


def test_handoff_priority_per_reason() -> None:
    assert REASON_PRIORITY["complaint"] == "URGENT"
    assert REASON_PRIORITY["customer_request"] == "MEDIUM"
    assert REASON_PRIORITY["health_referral"] == "MEDIUM"
    assert REASON_PRIORITY["missing_information"] == "NORMAL"
    assert REASON_PRIORITY["needs_authority"] == "NORMAL"
    assert REASON_PRIORITY["system_error"] == "NORMAL"


def test_unknown_event_is_noop() -> None:
    result = transition("AI_HANDLING", "unknown_event")  # type: ignore[arg-type]
    assert result.next_state == "AI_HANDLING"
    assert result.action == "save_only"
