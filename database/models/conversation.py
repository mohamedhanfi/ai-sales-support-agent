"""Conversation state machine (SID 4.1, 4.2, 6.1)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base, utcnow

# Valid conversation states (SID 4.1).
STATES = ("AI_HANDLING", "NEEDS_ATTENTION", "HUMAN_HANDLING", "RESOLVED")

# Valid channels (SID 7.1).
CHANNELS = ("website", "whatsapp", "telegram")

# Valid conversation priorities (SID 4.3).
PRIORITIES = ("URGENT", "MEDIUM", "NORMAL")


class Conversation(Base):
    """One conversation between a customer and the store (AI or human)."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('AI_HANDLING', 'NEEDS_ATTENTION', 'HUMAN_HANDLING', 'RESOLVED')",
            name="ck_conversations_status",
        ),
        CheckConstraint(
            "channel IN ('website', 'whatsapp', 'telegram')",
            name="ck_conversations_channel",
        ),
        CheckConstraint(
            "priority IN ('URGENT', 'MEDIUM', 'NORMAL')",
            name="ck_conversations_priority",
        ),
        Index("ix_conversations_status", "status"),
        Index("ix_conversations_updated_at", "updated_at"),
        Index("ix_conversations_public_token", "public_token", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    external_conversation_id: Mapped[str | None] = mapped_column(
        String(120), nullable=True, index=True
    )
    public_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="AI_HANDLING")
    priority: Mapped[str | None] = mapped_column(String(20), nullable=True)
    assigned_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )
    last_customer_message_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Staff follow-up snooze: while set and in the future the conversation is
    # parked in the inbox; clearing it resumes normal handling.
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Free-form staff labels (VIP, payment follow-up...) shown as chips.
    tags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Code-driven product funnel state (SID 5.2 / 12.3). Owned by backend/.
    funnel_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    customer: Mapped["Customer"] = relationship(back_populates="conversations")
    assigned_user: Mapped["User | None"] = relationship(
        foreign_keys=[assigned_user_id]
    )
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )
    handoff_events: Mapped[list["HandoffEvent"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="HandoffEvent.created_at",
    )
    ai_runs: Mapped[list["AiRun"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AiRun.created_at",
    )
    ai_jobs: Mapped[list["AiJob"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AiJob.created_at",
    )


__all__ = ["Conversation", "STATES", "CHANNELS", "PRIORITIES"]
