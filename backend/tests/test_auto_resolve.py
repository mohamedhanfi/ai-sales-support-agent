"""Auto-resolve of inactive conversations (SID 4.2, 4.4)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from backend.conversations.auto_resolve import resolve_inactive
from database.models import Conversation, Customer
from database.models.base import utcnow


def _add(
    session: Session,
    *,
    status: str,
    inactive_hours: float,
) -> Conversation:
    customer = Customer(display_name="Customer")
    session.add(customer)
    session.flush()
    conversation = Conversation(
        customer_id=customer.id,
        channel="website",
        status=status,
        started_at=utcnow() - timedelta(hours=inactive_hours),
        last_customer_message_at=utcnow() - timedelta(hours=inactive_hours),
    )
    session.add(conversation)
    session.flush()
    return conversation


def test_resolves_only_inactive_ai_conversations(session: Session) -> None:
    stale = _add(session, status="AI_HANDLING", inactive_hours=3)
    fresh = _add(session, status="AI_HANDLING", inactive_hours=1)
    waiting = _add(session, status="NEEDS_ATTENTION", inactive_hours=48)
    human = _add(session, status="HUMAN_HANDLING", inactive_hours=48)
    session.commit()

    resolved = resolve_inactive(session, auto_resolve_hours=2)

    assert resolved == 1
    session.expire_all()
    assert session.get(Conversation, stale.id).status == "RESOLVED"
    assert session.get(Conversation, stale.id).resolved_at is not None
    assert session.get(Conversation, fresh.id).status == "AI_HANDLING"
    # Handed-off conversations wait for a staff member (SID 4.2).
    assert session.get(Conversation, waiting.id).status == "NEEDS_ATTENTION"
    assert session.get(Conversation, human.id).status == "HUMAN_HANDLING"


def test_never_messaged_session_uses_its_start_time(session: Session) -> None:
    abandoned = _add(session, status="AI_HANDLING", inactive_hours=3)
    abandoned.last_customer_message_at = None
    session.commit()

    assert resolve_inactive(session, auto_resolve_hours=2) == 1
    session.expire_all()
    assert session.get(Conversation, abandoned.id).status == "RESOLVED"


def test_zero_hours_disables_auto_resolve(session: Session) -> None:
    stale = _add(session, status="AI_HANDLING", inactive_hours=99)
    session.commit()

    assert resolve_inactive(session, auto_resolve_hours=0) == 0
    session.expire_all()
    assert session.get(Conversation, stale.id).status == "AI_HANDLING"
