"""Handoff events (SID 4.3)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base, utcnow

# Valid handoff reasons (SID 4.3).
HANDOFF_REASONS = (
    "customer_request",
    "complaint",
    "health_referral",
    "missing_information",
    "repeated_misunderstanding",
    "needs_authority",
    "unsupported_message",
    "system_error",
)

# Valid handoff priorities (SID 4.3).
HANDOFF_PRIORITIES = ("URGENT", "MEDIUM", "NORMAL")

# Valid triggered_by values.
TRIGGERED_BY_VALUES = ("customer", "ai", "system")


class HandoffEvent(Base):
    """A record that a conversation was handed off to a human."""

    __tablename__ = "handoff_events"
    __table_args__ = (
        CheckConstraint(
            "reason IN ('customer_request', 'complaint', 'health_referral', "
            "'missing_information', 'repeated_misunderstanding', 'needs_authority', "
            "'unsupported_message', 'system_error')",
            name="ck_handoff_events_reason",
        ),
        CheckConstraint(
            "priority IN ('URGENT', 'MEDIUM', 'NORMAL')",
            name="ck_handoff_events_priority",
        ),
        CheckConstraint(
            "triggered_by IN ('customer', 'ai', 'system')",
            name="ck_handoff_events_triggered_by",
        ),
        Index("ix_handoff_events_conversation_id", "conversation_id"),
        Index("ix_handoff_events_reason", "reason"),
        Index("ix_handoff_events_priority", "priority"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(40), nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    triggered_by: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    handled_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="handoff_events")
    handled_by_user: Mapped["User | None"] = relationship(
        foreign_keys=[handled_by_user_id]
    )


__all__ = ["HandoffEvent", "HANDOFF_REASONS", "HANDOFF_PRIORITIES", "TRIGGERED_BY_VALUES"]
