"""Conversation messages (SID 6.1)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base, utcnow

# Valid sender types (SID 6.1).
SENDER_TYPES = ("customer", "ai", "human", "system")

# Valid message types (SID 6.1).
MESSAGE_TYPES = ("text", "unsupported")

# Valid message statuses (SID 6.1).
MESSAGE_STATUSES = ("received", "queued", "sending", "sent", "failed")


class Message(Base):
    """One message inside a conversation."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "sender_type IN ('customer', 'ai', 'human', 'system')",
            name="ck_messages_sender_type",
        ),
        CheckConstraint(
            "message_type IN ('text', 'unsupported')",
            name="ck_messages_message_type",
        ),
        CheckConstraint(
            "message_status IN ('received', 'queued', 'sending', 'sent', 'failed')",
            name="ck_messages_message_status",
        ),
        Index("ix_messages_conversation_id", "conversation_id"),
        Index("ix_messages_external_message_id", "external_message_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    external_message_id: Mapped[str | None] = mapped_column(
        String(120), nullable=True, unique=True
    )
    sender_type: Mapped[str] = mapped_column(String(20), nullable=False)
    message_type: Mapped[str] = mapped_column(String(20), default="text")
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_status: Mapped[str] = mapped_column(String(20), default="received")
    delivery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Internal staff notes live in the same timeline but must never be
    # delivered to the customer (chat polling filters them out).
    is_internal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


__all__ = ["Message", "SENDER_TYPES", "MESSAGE_TYPES", "MESSAGE_STATUSES"]
