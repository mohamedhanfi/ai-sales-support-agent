"""Response schemas for the staff analytics API (real operational data)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class ReasonCount(BaseModel):
    reason: str
    count: int


class AnalyticsSummary(BaseModel):
    range_days: int
    conversations_total: int
    by_status: dict[str, int]
    needs_attention_now: int
    urgent_waiting: int
    resolved_in_range: int
    handoffs_by_reason: list[ReasonCount]
    messages_by_sender: dict[str, int]
    ai_runs_total: int
    blocked_total: int
    avg_ai_latency_ms: float | None = None


class BlockedReplyItem(BaseModel):
    id: int
    conversation_id: int
    customer_name: str | None = None
    status: str
    blocked_reason: str | None = None
    stage: str | None = None
    trigger_preview: str | None = None
    created_at: datetime


class KnowledgeGapItem(BaseModel):
    reason: str
    count: int
    examples: list[str] = []
