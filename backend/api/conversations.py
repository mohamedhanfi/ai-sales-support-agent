"""Conversation and message APIs (SID Section 8, Phase 2).

Endpoints for staff to view and manage conversations. All routes require a
valid staff session (auth arrives in Phase 4; for now they are open).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from backend.conversations.delivery import stored_message_status
from backend.schemas.conversations import (
    AssignRequest,
    ConversationCreate,
    ConversationListItem,
    ConversationResponse,
    HumanReplyCreate,
    MessageCreate,
    MessageResponse,
    ResolveRequest,
    ReturnToAiRequest,
)
from database.models import (
    Conversation,
    Customer,
    Message,
)
from database.models.base import utcnow
from database.session import session_scope

router = APIRouter(prefix="/conversations", tags=["conversations"])


# ── dependencies ─────────────────────────────────────────────────────

def get_session() -> Session:
    with session_scope() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


# ── conversation list ────────────────────────────────────────────────

@router.get("", response_model=list[ConversationListItem])
def list_conversations(
    session: SessionDep,
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, le=100),
) -> list[ConversationListItem]:
    """List conversations with optional status filter and search."""

    statement = select(Conversation).options(
        joinedload(Conversation.messages)
    )

    if status:
        statement = statement.where(Conversation.status == status)

    if search:
        like = f"%{search}%"
        statement = statement.join(Customer).where(
            Customer.display_name.ilike(like)
        )

    statement = statement.order_by(Conversation.updated_at.desc()).limit(limit)

    rows = session.execute(statement).scalars().all()

    return [
        ConversationListItem(
            id=c.id,
            channel=c.channel,
            status=c.status,
            priority=c.priority,
            assigned_user_id=c.assigned_user_id,
            started_at=c.started_at,
            updated_at=c.updated_at,
            last_customer_message_at=c.last_customer_message_at,
            message_count=len(c.messages),
        )
        for c in rows
    ]


# ── conversation detail ──────────────────────────────────────────────

@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: int = Path(ge=1),
    session: SessionDep = ...,
) -> ConversationResponse:
    """Get one conversation by ID."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    return ConversationResponse.model_validate(conversation)


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
def list_messages(
    conversation_id: int = Path(ge=1),
    session: SessionDep = ...,
) -> list[MessageResponse]:
    """List all messages in a conversation."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    return [
        MessageResponse.model_validate(m)
        for m in conversation.messages
    ]


# ── create conversation + message (used by channel adapters) ─────────

@router.post("", response_model=ConversationResponse, status_code=201)
def create_conversation(
    payload: ConversationCreate,
    session: SessionDep = ...,
) -> ConversationResponse:
    """Create a new conversation (used internally by channel adapters)."""

    customer = session.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="customer not found")

    conversation = Conversation(
        customer_id=payload.customer_id,
        channel=payload.channel,
        external_conversation_id=payload.external_conversation_id,
        public_token=payload.public_token,
        status=payload.status,
        priority=payload.priority,
        assigned_user_id=payload.assigned_user_id,
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)

    return ConversationResponse.model_validate(conversation)


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageResponse,
    status_code=201,
)
def create_message(
    conversation_id: int = Path(ge=1),
    payload: MessageCreate = ...,
    session: SessionDep = ...,
) -> MessageResponse:
    """Add a message to a conversation."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    message = Message(
        conversation_id=conversation_id,
        external_message_id=payload.external_message_id,
        sender_type=payload.sender_type,
        message_type=payload.message_type,
        content=payload.content,
        message_status=stored_message_status(
            conversation.channel,
            payload.sender_type,
            requested=payload.message_status,
        ),
        delivery_error=payload.delivery_error,
    )
    session.add(message)
    session.commit()
    session.refresh(message)

    return MessageResponse.model_validate(message)


# ── staff actions ────────────────────────────────────────────────────

@router.post("/{conversation_id}/assign")
def assign_conversation(
    conversation_id: int = Path(ge=1),
    payload: AssignRequest = ...,
    session: SessionDep = ...,
) -> dict[str, str]:
    """Assign a conversation to a staff user (sets HUMAN_HANDLING)."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    user = session.get(User, payload.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")

    conversation.assigned_user_id = payload.user_id
    conversation.status = "HUMAN_HANDLING"
    conversation.updated_at = utcnow()
    session.commit()

    return {"status": "assigned"}


@router.post("/{conversation_id}/return-to-ai")
def return_to_ai(
    conversation_id: int = Path(ge=1),
    payload: ReturnToAiRequest = ...,
    session: SessionDep = ...,
) -> dict[str, str]:
    """Return a conversation to AI handling (clears assignee)."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    conversation.assigned_user_id = None
    conversation.status = "AI_HANDLING"
    conversation.updated_at = utcnow()
    session.commit()

    return {"status": "returned_to_ai"}


@router.post("/{conversation_id}/resolve")
def resolve_conversation(
    conversation_id: int = Path(ge=1),
    payload: ResolveRequest = ...,
    session: SessionDep = ...,
) -> dict[str, str]:
    """Resolve (close) a conversation."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    now = utcnow()
    conversation.status = "RESOLVED"
    conversation.resolved_at = now
    conversation.updated_at = now
    session.commit()

    return {"status": "resolved"}
