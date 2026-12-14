"""Stable AI contract (SID 12.3).

``backend/`` depends on this shape only. Keeping it in its own module avoids a
circular import between the service and the prompt builders.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SenderType = Literal["customer", "ai", "human", "system"]
Channel = Literal["website", "whatsapp", "telegram"]
Language = Literal["ar", "en"]
Action = Literal["reply", "handoff"]
MessageType = Literal["text", "unsupported"]
FunnelStage = Literal["discover", "category", "brand", "budget", "product", "details"]


class FunnelState(BaseModel):
    """Code-driven product funnel state saved per conversation (SID 12.3).

    Part 6 additions: ``last_shown`` records what the customer last saw so
    ``الثاني`` / ``ده`` / ``عرض الباقي`` can resolve to a concrete item.
    ``selected`` records the brand/product/variant the customer chose.
    """

    stage: FunnelStage = "discover"
    category_key: str | None = None
    subtype: str | None = None
    brand_key: str | None = None
    product_id: int | None = None
    variant_id: int | None = None
    goal: str | None = None
    budget_max: float | None = None
    brand_offset: int = 0
    product_offset: int = 0
    last_options: list[dict[str, Any]] = Field(default_factory=list)
    # Part 6: state written by tools, not by the model.
    last_shown: dict[str, Any] | None = None
    selected: dict[str, Any] | None = None


class Message(BaseModel):
    """One conversation message passed to the agent."""

    sender_type: SenderType
    text: str
    message_type: MessageType = "text"


class ActivePolicy(BaseModel):
    """An active store policy injected into the agent context."""

    policy_type: str
    title: str
    content: str


class ActiveFaq(BaseModel):
    """An active FAQ injected into the agent context."""

    question: str
    answer: str
    category: str | None = None


class GenerateReplyRequest(BaseModel):
    """Input of ``generate_reply``."""

    messages: list[Message]
    policies: list[ActivePolicy] = Field(default_factory=list)
    faqs: list[ActiveFaq] = Field(default_factory=list)
    channel: Channel
    conversation_id: int | None = Field(
        default=None, description="For logging only; not used by the agent."
    )
    funnel_state: FunnelState | None = None


class ToolCall(BaseModel):
    """A tool call made during the run, with its source."""

    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    source: dict[str, Any] = Field(default_factory=dict)


class GenerateReplyResult(BaseModel):
    """Output of ``generate_reply``."""

    action: Action
    text: str = ""
    language: Language
    handoff_reason: str | None = None
    blocked_reason: str | None = None
    error_kind: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    model: str | None = None
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    stage: FunnelStage = "discover"
    llm_called: bool = False
    fallback_used: bool = False
    primary_error: str | None = None
    funnel_state: FunnelState = Field(default_factory=FunnelState)
    blocks_used: list[str] = Field(default_factory=list)
    auto_appended_blocks: list[str] = Field(default_factory=list)
    unknown_markers: list[str] = Field(default_factory=list)


__all__ = [
    "Action",
    "ActiveFaq",
    "ActivePolicy",
    "Channel",
    "FunnelStage",
    "FunnelState",
    "GenerateReplyRequest",
    "GenerateReplyResult",
    "Language",
    "Message",
    "MessageType",
    "SenderType",
    "ToolCall",
]
