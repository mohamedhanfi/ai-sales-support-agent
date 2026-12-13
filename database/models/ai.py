"""AI run and job records (SID 6.1, 4.4)."""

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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base, utcnow

# Valid AI run statuses (SID 6.1).
AI_RUN_STATUSES = ("ok", "error", "timeout", "blocked", "discarded")

# Valid AI job statuses (SID 4.4).
AI_JOB_STATUSES = ("pending", "processing", "completed", "failed")


class AiRun(Base):
    """A single execution of the AI service for one trigger message."""

    __tablename__ = "ai_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ok', 'error', 'timeout', 'blocked', 'discarded')",
            name="ck_ai_runs_status",
        ),
        Index("ix_ai_runs_conversation_id", "conversation_id"),
        Index("ix_ai_runs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    trigger_message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    tool_calls: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The output-guard reason when the reply was blocked (SID 5.9, 9).
    blocked_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Staff review workflow for blocked replies: pending|reviewed|action_needed.
    review_status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False
    )
    latency_ms: Mapped[int | None] = mapped_column(nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(nullable=True)
    # Funnel diagnostics (SID 6.1). `stage` is the funnel stage of the reply.
    stage: Mapped[str | None] = mapped_column(String(20), nullable=True)
    llm_called: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    conversation: Mapped["Conversation"] = relationship(back_populates="ai_runs")


class AiReplyFeedback(Base):
    """One staff member's up/down rating of a single AI reply."""

    __tablename__ = "ai_reply_feedback"
    __table_args__ = (
        CheckConstraint(
            "rating IN ('up', 'down')",
            name="ck_ai_reply_feedback_rating",
        ),
        UniqueConstraint(
            "message_id", "staff_user_id", name="uq_ai_reply_feedback_message_staff"
        ),
        Index("ix_ai_reply_feedback_conversation_id", "conversation_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    staff_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class AiJob(Base):
    """One queued AI processing job for one customer message (SID 4.4)."""

    __tablename__ = "ai_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_ai_jobs_status",
        ),
        Index("ix_ai_jobs_status_created_at", "status", "created_at"),
        Index("ix_ai_jobs_message_id", "message_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    message: Mapped["Message"] = relationship()
    conversation: Mapped["Conversation"] = relationship(back_populates="ai_jobs")


__all__ = [
    "AiRun",
    "AiJob",
    "AiReplyFeedback",
    "AI_RUN_STATUSES",
    "AI_JOB_STATUSES",
]
