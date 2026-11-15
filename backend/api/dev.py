"""Development playground API (Phase 3 follow-up).

Mounted only when ``APP_ENV=development``. It is a debugging tool: it does not
persist anything, does not touch conversations, and has no auth. Remove or
disable it before any deployment (SID 12.5).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ai.agent import AIConfigurationError
from ai.contract import FunnelState, GenerateReplyRequest, Message as AIMessage
from ai.service import generate_reply
from backend.api.conversations import get_session
from backend.conversations.worker import load_knowledge

router = APIRouter(prefix="/dev", tags=["dev"])

DevSender = Literal["customer", "ai"]


class DevMessage(BaseModel):
    sender: DevSender
    text: str = Field(min_length=1, max_length=4000)


class DevReplyRequest(BaseModel):
    messages: list[DevMessage] = Field(min_length=1, max_length=50)
    funnel_state: FunnelState | None = None


@router.post("/reply")
def dev_reply(
    payload: DevReplyRequest,
    session: Session = Depends(get_session),
) -> dict:
    """Run one reply through the real AI pipeline without persistence."""

    if not any(message.sender == "customer" for message in payload.messages):
        raise HTTPException(
            status_code=422,
            detail="messages must contain at least one customer message",
        )

    policies, faqs = load_knowledge(session)
    request = GenerateReplyRequest(
        messages=[
            AIMessage(sender_type=message.sender, text=message.text)
            for message in payload.messages
        ],
        policies=policies,
        faqs=faqs,
        channel="website",
        funnel_state=payload.funnel_state,
    )

    try:
        result = generate_reply(request, session=session)
    except AIConfigurationError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return result.model_dump()


__all__ = ["DevReplyRequest", "router"]
