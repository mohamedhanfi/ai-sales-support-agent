"""Policies and FAQs injected into the agent context (SID 6.1)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base, utcnow


class StorePolicy(Base):
    __tablename__ = "store_policies"
    __table_args__ = (
        CheckConstraint(
            "policy_type IN ('shipping', 'return', 'exchange', 'general')",
            name="ck_store_policies_type",
        ),
        UniqueConstraint(
            "policy_type",
            "title",
            name="uq_store_policies_type_title",
        ),
        Index("ix_store_policies_policy_type", "policy_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_type: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class Faq(Base):
    __tablename__ = "faqs"
    __table_args__ = (Index("ix_faqs_category", "category"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


__all__ = ["Faq", "StorePolicy"]
