"""AI service contract (SID Section 12.3).

The backend depends on this module only. The real agent, tools, pre-router and
output guard are implemented in Phase 3.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SenderType = Literal["customer", "ai", "human", "system"]
Channel = Literal["website", "whatsapp"]
Language = Literal["ar", "en"]
Action = Literal["reply", "handoff"]


class Message(BaseModel):
    """One conversation message passed to the agent."""

    sender_type: SenderType
    text: str


class ActivePolicy(BaseModel):
    """An active store policy injected into the agent context."""

    policy_type: str
    title: str
    content: str


class ActiveFaq(BaseModel):
    """An active FAQ injected into the agent context."""

    question: str
    answer: str


class GenerateReplyRequest(BaseModel):
    """Input of ``generate_reply``."""

    messages: list[Message]
    policies: list[ActivePolicy] = Field(default_factory=list)
    faqs: list[ActiveFaq] = Field(default_factory=list)
    channel: Channel
    conversation_id: int | None = Field(
        default=None, description="For logging only; not used by the agent."
    )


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
    tool_calls: list[ToolCall] = Field(default_factory=list)
    model: str | None = None
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


def generate_reply(request: GenerateReplyRequest) -> GenerateReplyResult:
    """Produce the assistant reply for one customer message.

    Implemented in Phase 3.
    """
    raise NotImplementedError("Implemented in Phase 3")


__all__ = [
    "Action",
    "ActiveFaq",
    "ActivePolicy",
    "Channel",
    "GenerateReplyRequest",
    "GenerateReplyResult",
    "Language",
    "Message",
    "SenderType",
    "ToolCall",
    "generate_reply",
]
