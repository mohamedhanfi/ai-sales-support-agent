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

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.conversations.delivery import stored_message_status
from backend.conversations.state_machine import transition
from database.models import AiJob, Conversation, Customer, Message
from database.models.base import utcnow
from database.session import session_scope

router = APIRouter(prefix="/chat", tags=["chat"])


# ── dependencies ─────────────────────────────────────────────────────


def get_session() -> Session:
    with session_scope() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]

# The widget sends its token in a header, never in the URL (SID 7.2). Keeping it
# out of the address bar also keeps it out of access logs, history, and
# `Referer` headers.
ChatToken = Annotated[str, Header(alias="X-Chat-Token", min_length=16)]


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
    # Set only when the reply belongs to a new conversation (the previous one
    # was resolved outside the reopen window). The widget stores it.
    session_token: str | None = None


class ChatPollResponse(BaseModel):
    status: str
    # True when the conversation is resolved and the reopen window has passed,
    # so the next message will start a new conversation. The widget rotates its
    # token immediately instead of showing the stale history.
    expired: bool = False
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
        raise HTTPException(status_code=401, detail="session not found")
    return conversation


def _new_website_conversation(
    session: Session, customer_id: int
) -> tuple[Conversation, str]:
    """Create a fresh website conversation and return it with its token."""

    token = secrets.token_urlsafe(32)
    conversation = Conversation(
        customer_id=customer_id,
        channel="website",
        public_token=token,
        status="AI_HANDLING",
    )
    session.add(conversation)
    session.flush()
    return conversation, token


def _resolved_reference(conversation: Conversation) -> datetime:
    """Moment the reopen window is measured from (SID 4.2)."""

    return (
        conversation.resolved_at
        or conversation.last_customer_message_at
        or conversation.updated_at
        or utcnow()
    )


def _within_reopen_window(
    conversation: Conversation, *, window_hours: int | None
) -> bool:
    if not window_hours or window_hours <= 0:
        return False
    reference = _resolved_reference(conversation)
    return utcnow() - reference <= timedelta(hours=window_hours)


def _handle_resolved(
    session: Session,
    conversation: Conversation,
    *,
    window_hours: int | None,
) -> tuple[Conversation, str | None]:
    """Apply SID 4.2 for a message on a ``RESOLVED`` conversation.

    Inside ``REOPEN_WINDOW_HOURS`` the same conversation is reopened; after the
    window a new conversation is created and its token is returned to the
    widget. Returns ``(conversation, new_token)`` where ``new_token`` is ``None``
    unless a new conversation was created.
    """

    within_window = _within_reopen_window(
        conversation, window_hours=window_hours
    )
    decision = transition(
        "RESOLVED",
        "reopen_within_window" if within_window else "reopen_after_window",
    )
    if decision.action == "reopen_same_conversation":
        conversation.status = decision.next_state or "AI_HANDLING"
        conversation.resolved_at = None
        conversation.assigned_user_id = None
        conversation.updated_at = utcnow()
        return conversation, None

    return _new_website_conversation(session, conversation.customer_id)


# ── endpoints ────────────────────────────────────────────────────────


@router.post("/sessions", response_model=ChatSessionResponse, status_code=201)
def create_session(
    payload: ChatSessionCreate,
    request: Request,
    response: Response,
    session: SessionDep,
) -> ChatSessionResponse:
    ip = request.client.host if request.client else "unknown"
    _check_ip_limit(ip)

    name = (payload.display_name or "Guest").strip() or "Guest"
    customer = Customer(display_name=name)
    session.add(customer)
    session.flush()

    conversation, token = _new_website_conversation(session, customer.id)
    session.commit()
    session.refresh(conversation)
    response.headers["Cache-Control"] = "no-store"

    return ChatSessionResponse(session_token=token, conversation_id=conversation.id)


@router.post(
    "/messages",
    response_model=ChatMessageResponse,
    status_code=201,
)
def send_message(
    payload: ChatMessageCreate,
    response: Response,
    session: SessionDep,
    token: ChatToken,
) -> ChatMessageResponse:
    conversation = _get_conversation(session, token)

    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="message is empty")
    if len(content) > _MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail="message too long")

    # SID 4.2: reopen the same conversation inside the window; after it, start
    # a new conversation for the same customer and hand its token back.
    new_token: str | None = None
    if conversation.status == "RESOLVED":
        conversation, new_token = _handle_resolved(
            session,
            conversation,
            window_hours=settings.reopen_window_hours,
        )

    # Per-session hourly limit (on the conversation that receives the message).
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

    # Enqueue an AI job only while the AI owns the conversation. Handed-off
    # conversations (NEEDS_ATTENTION / HUMAN_HANDLING) still store the customer
    # message for staff, but must not trigger a model call.
    if conversation.status == "AI_HANDLING":
        session.add(AiJob(message_id=message.id, conversation_id=conversation.id))

    session.commit()
    session.refresh(message)
    response.headers["Cache-Control"] = "no-store"
    return ChatMessageResponse(
        id=message.id,
        sender_type=message.sender_type,
        content=message.content,
        created_at=message.created_at,
        session_token=new_token,
    )


@router.get(
    "/messages",
    response_model=ChatPollResponse,
)
def poll_messages(
    response: Response,
    session: SessionDep,
    token: ChatToken,
    since: int = Query(default=0, ge=0),
) -> ChatPollResponse:
    conversation = _get_conversation(session, token)

    rows = session.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.id > since,
            # SID 7.2: chat responses expose customer-visible messages only.
            Message.sender_type.in_(("customer", "ai", "human")),
            # Staff internal notes must never reach the customer widget.
            Message.is_internal.is_(False),
        )
        .order_by(Message.id.asc())
    ).scalars().all()

    response.headers["Cache-Control"] = "no-store"
    return ChatPollResponse(
        status=conversation.status,
        expired=(
            conversation.status == "RESOLVED"
            and not _within_reopen_window(
                conversation, window_hours=settings.reopen_window_hours
            )
        ),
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
