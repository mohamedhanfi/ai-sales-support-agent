"""Website live-chat endpoints (Phase 5, SID 7.2).

Token-based sessions: the widget holds a session token in its URL/header and
never uses staff cookies. Staff endpoints (``/api/conversations``) keep
requiring a staff session, so a token cannot read another session and a
cookie cannot act as a customer.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.conversations.delivery import stored_message_status
from database.models import AiJob, Conversation, Customer, Message
from database.models.base import utcnow
from database.session import session_scope

router = APIRouter(prefix="/chat", tags=["chat"])


# ── dependencies ─────────────────────────────────────────────────────


def get_session() -> Session:
    with session_scope() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


# ── schemas ──────────────────────────────────────────────────────────


class ChatSessionCreate(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)


class ChatSessionResponse(BaseModel):
    session_token: str
    conversation_id: int


class ChatMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class ChatMessageResponse(BaseModel):
    id: int
    sender_type: str
    content: str
    created_at: datetime


class ChatPollResponse(BaseModel):
    status: str
    messages: list[ChatMessageResponse]


# ── limits (Phase 5 values) ──────────────────────────────────────────

_MAX_MESSAGE_CHARS = settings.chat_max_message_chars or 2000
_MAX_MESSAGES_PER_HOUR = settings.chat_max_messages_per_hour or 30
_MAX_SESSIONS_PER_IP_PER_HOUR = settings.chat_sessions_per_ip_per_hour or 10

# In-memory IP counters (single process; MVP-grade).
_ip_session_counts: dict[str, list[datetime]] = {}


def _check_ip_limit(ip: str) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    window = now - timedelta(hours=1)
    bucket = [t for t in _ip_session_counts.get(ip, []) if t > window]
    _ip_session_counts[ip] = bucket
    if len(bucket) >= _MAX_SESSIONS_PER_IP_PER_HOUR:
        raise HTTPException(status_code=429, detail="too many sessions from this IP")
    bucket.append(now)
    _ip_session_counts[ip] = bucket


def _get_conversation(session: Session, token: str) -> Conversation:
    conversation = session.execute(
        select(Conversation).where(Conversation.public_token == token)
    ).scalar_one_or_none()
    if conversation is None or conversation.channel != "website":
        raise HTTPException(status_code=404, detail="session not found")
    return conversation


# ── endpoints ────────────────────────────────────────────────────────


@router.post("/sessions", response_model=ChatSessionResponse, status_code=201)
def create_session(
    payload: ChatSessionCreate,
    request: Request,
    session: SessionDep,
) -> ChatSessionResponse:
    ip = request.client.host if request.client else "unknown"
    _check_ip_limit(ip)

    name = (payload.display_name or "Guest").strip() or "Guest"
    customer = Customer(display_name=name)
    session.add(customer)
    session.flush()

    token = secrets.token_urlsafe(32)
    conversation = Conversation(
        customer_id=customer.id,
        channel="website",
        public_token=token,
        status="AI_HANDLING",
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)

    return ChatSessionResponse(session_token=token, conversation_id=conversation.id)


@router.post(
    "/sessions/{token}/messages",
    response_model=ChatMessageResponse,
    status_code=201,
)
def send_message(
    token: str = Path(min_length=16),
    payload: ChatMessageCreate = ...,
    session: SessionDep = ...,
) -> ChatMessageResponse:
    conversation = _get_conversation(session, token)

    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="message is empty")
    if len(content) > _MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail="message too long")

    # Per-session hourly limit.
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    recent = session.execute(
        select(func.count())
        .select_from(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.sender_type == "customer",
            Message.created_at >= since,
        )
    ).scalar_one()
    if recent >= _MAX_MESSAGES_PER_HOUR:
        raise HTTPException(status_code=429, detail="too many messages")

    if conversation.status == "RESOLVED":
        raise HTTPException(status_code=409, detail="conversation is resolved")

    message = Message(
        conversation_id=conversation.id,
        sender_type="customer",
        message_type="text",
        content=content,
        message_status="received",
    )
    session.add(message)
    conversation.last_customer_message_at = utcnow()
    conversation.updated_at = utcnow()
    session.flush()

    # Enqueue an AI job if the AI is handling this conversation.
    if conversation.status in ("AI_HANDLING", "NEEDS_ATTENTION"):
        session.add(AiJob(message_id=message.id, conversation_id=conversation.id))

    session.commit()
    session.refresh(message)
    return ChatMessageResponse(
        id=message.id,
        sender_type=message.sender_type,
        content=message.content,
        created_at=message.created_at,
    )


@router.get(
    "/sessions/{token}/messages",
    response_model=ChatPollResponse,
)
def poll_messages(
    token: str = Path(min_length=16),
    since: int = Query(default=0, ge=0),
    session: SessionDep = ...,
) -> ChatPollResponse:
    conversation = _get_conversation(session, token)

    rows = session.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.id > since,
        )
        .order_by(Message.id.asc())
    ).scalars().all()

    return ChatPollResponse(
        status=conversation.status,
        messages=[
            ChatMessageResponse(
                id=m.id,
                sender_type=m.sender_type,
                content=m.content,
                created_at=m.created_at,
            )
            for m in rows
        ],
    )
