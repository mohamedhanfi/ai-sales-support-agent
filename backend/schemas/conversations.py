"""Pydantic schemas for conversation APIs (SID Section 8, Phase 2)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ConversationStatus = Literal[
    "AI_HANDLING", "NEEDS_ATTENTION", "HUMAN_HANDLING", "RESOLVED"
]
SenderType = Literal["customer", "ai", "human", "system"]
MessageType = Literal["text", "unsupported"]
MessageStatus = Literal["received", "queued", "sending", "sent", "failed"]
HandoffReason = Literal[
    "customer_request",
    "complaint",
    "health_referral",
    "missing_information",
    "repeated_misunderstanding",
    "needs_authority",
    "unsupported_message",
    "system_error",
]

# ── Conversation schemas ─────────────────────────────────────────────

class ConversationBase(BaseModel):
    channel: str
    external_conversation_id: str | None = None
    public_token: str | None = None
    status: ConversationStatus = "AI_HANDLING"
    priority: str | None = None
    assigned_user_id: int | None = None
    snoozed_until: datetime | None = None
    tags: list[str] = []


class ConversationCreate(ConversationBase):
    customer_id: int


class AiRunSummary(BaseModel):
    id: int
    status: str
    model: str | None = None
    stage: str | None = None
    llm_called: bool = False
    blocked_reason: str | None = None
    error: str | None = None
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    tool_calls: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationResponse(ConversationBase):
    id: int
    customer_id: int
    started_at: datetime
    updated_at: datetime
    last_customer_message_at: datetime | None = None
    resolved_at: datetime | None = None
    handoff_reason: HandoffReason | None = None
    customer_conversation_count: int = 0
    can_reply_free_form: bool = True
    window_expires_at: datetime | None = None
    ai_runs: list[AiRunSummary] = []

    model_config = {"from_attributes": True}


# ── Message schemas ──────────────────────────────────────────────────

class MessageBase(BaseModel):
    external_message_id: str | None = None
    sender_type: SenderType
    message_type: MessageType = "text"
    content: str | None = None
    message_status: MessageStatus = "received"
    delivery_error: str | None = None
    is_internal: bool = False


class MessageCreate(MessageBase):
    conversation_id: int | None = None


class InternalNoteCreate(BaseModel):
    """Staff-only note on a conversation; never delivered to the customer."""

    content: str = Field(min_length=1, max_length=4000)


class MessageResponse(MessageBase):
    id: int
    conversation_id: int
    created_at: datetime
    feedback_rating: str | None = None

    model_config = {"from_attributes": True}


# ── Action request schemas ───────────────────────────────────────────

class AssignRequest(BaseModel):
    user_id: int


class ReturnToAiRequest(BaseModel):
    pass


class ResolveRequest(BaseModel):
    pass


class SnoozeRequest(BaseModel):
    """Set a snooze deadline, or null to clear it."""

    snoozed_until: datetime | None = None


class TagsRequest(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=10)


class FeedbackRequest(BaseModel):
    rating: Literal["up", "down"]


class FeedbackResponse(BaseModel):
    message_id: int
    rating: str


# ── Conversation list item (for list endpoint) ───────────────────────

class ConversationListItem(BaseModel):
    id: int
    customer_id: int
    channel: str
    status: ConversationStatus
    priority: str | None = None
    assigned_user_id: int | None = None
    snoozed_until: datetime | None = None
    tags: list[str] = []
    customer_name: str | None = None
    last_message_preview: str | None = None
    handoff_reason: HandoffReason | None = None
    started_at: datetime
    updated_at: datetime
    last_customer_message_at: datetime | None = None
    message_count: int = 0

    model_config = {"from_attributes": True}
