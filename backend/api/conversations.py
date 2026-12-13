"""Conversation and message APIs (SID Section 8, Phase 2).

Endpoints for staff to view and manage conversations. All routes require a
valid staff session (auth arrives in Phase 4; for now they are open).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.api.auth import get_current_user
from backend.conversations.delivery import (
    TELEGRAM_CHANNEL,
    register_delivery_failure,
    stored_message_status,
)
from backend.schemas.conversations import (
    AiRunSummary,
    AssignRequest,
    ConversationCreate,
    ConversationListItem,
    ConversationResponse,
    FeedbackRequest,
    FeedbackResponse,
    InternalNoteCreate,
    MessageCreate,
    MessageResponse,
    ResolveRequest,
    ReturnToAiRequest,
    SnoozeRequest,
    TagsRequest,
)
from database.models import (
    AiJob,
    AiReplyFeedback,
    AiRun,
    Conversation,
    Customer,
    HandoffEvent,
    Message,
    User,
)
from database.models.base import utcnow
from database.session import session_scope

router = APIRouter(prefix="/conversations", tags=["conversations"])

logger = logging.getLogger(__name__)


# ── dependencies ─────────────────────────────────────────────────────

def get_session() -> Session:
    with session_scope() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]


# ── conversation list ────────────────────────────────────────────────

@router.get("", response_model=list[ConversationListItem])
def list_conversations(
    session: SessionDep,
    user: CurrentUserDep,
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, le=100),
) -> list[ConversationListItem]:
    """List conversations with optional status filter and search.

    The list is polled by the Inbox, so it must not load full histories. Three
    aggregate subqueries fetch the last message id, the message count, and the
    last handoff id; the two follow-up queries fetch only those rows.
    """

    last_message_id = (
        select(func.max(Message.id))
        .where(Message.conversation_id == Conversation.id)
        # Internal notes are staff-only and must not become the list preview.
        .where(Message.is_internal.is_(False))
        .correlate(Conversation)
        .scalar_subquery()
    )
    message_count = (
        select(func.count(Message.id))
        .where(Message.conversation_id == Conversation.id)
        .correlate(Conversation)
        .scalar_subquery()
    )
    last_handoff_id = (
        select(func.max(HandoffEvent.id))
        .where(HandoffEvent.conversation_id == Conversation.id)
        .correlate(Conversation)
        .scalar_subquery()
    )

    statement = (
        select(
            Conversation,
            last_message_id.label("last_message_id"),
            message_count.label("message_count"),
            last_handoff_id.label("last_handoff_id"),
        )
        .options(joinedload(Conversation.customer))
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    )

    if status:
        statement = statement.where(Conversation.status == status)

    if search:
        like = f"%{search}%"
        statement = statement.where(
            Conversation.customer_id.in_(
                select(Customer.id).where(Customer.display_name.ilike(like))
            )
        )

    rows = session.execute(statement).all()

    message_ids = {
        row.last_message_id for row in rows if row.last_message_id is not None
    }
    handoff_ids = {
        row.last_handoff_id for row in rows if row.last_handoff_id is not None
    }
    messages = (
        {
            message.id: message
            for message in session.execute(
                select(Message).where(Message.id.in_(message_ids))
            ).scalars()
        }
        if message_ids
        else {}
    )
    handoffs = (
        {
            event.id: event
            for event in session.execute(
                select(HandoffEvent).where(HandoffEvent.id.in_(handoff_ids))
            ).scalars()
        }
        if handoff_ids
        else {}
    )

    out = []
    for c, last_id, count, handoff_id in rows:
        last = messages.get(last_id)
        handoff = handoffs.get(handoff_id)
        out.append(ConversationListItem(
            id=c.id,
            customer_id=c.customer_id,
            channel=c.channel,
            status=c.status,
            priority=c.priority,
            assigned_user_id=c.assigned_user_id,
            snoozed_until=c.snoozed_until,
            tags=list(c.tags or []),
            customer_name=c.customer.display_name if c.customer else None,
            last_message_preview=(last.content[:80] if last and last.content else None),
            handoff_reason=handoff.reason if handoff else None,
            started_at=c.started_at,
            updated_at=c.updated_at,
            last_customer_message_at=c.last_customer_message_at,
            message_count=count or 0,
        ))
    return out


# ── conversation detail ──────────────────────────────────────────────

@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: int = Path(ge=1),
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> ConversationResponse:
    """Get one conversation by ID."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    # Build the response from scalar columns only; ``model_validate`` would also
    # read ``conversation.ai_runs`` and load the full run history.
    resp = ConversationResponse(
        id=conversation.id,
        customer_id=conversation.customer_id,
        channel=conversation.channel,
        external_conversation_id=conversation.external_conversation_id,
        public_token=conversation.public_token,
        status=conversation.status,
        priority=conversation.priority,
        assigned_user_id=conversation.assigned_user_id,
        snoozed_until=conversation.snoozed_until,
        tags=list(conversation.tags or []),
        started_at=conversation.started_at,
        updated_at=conversation.updated_at,
        last_customer_message_at=conversation.last_customer_message_at,
        resolved_at=conversation.resolved_at,
    )

    handoff = session.execute(
        select(HandoffEvent)
        .where(HandoffEvent.conversation_id == conversation_id)
        .order_by(HandoffEvent.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    resp.handoff_reason = handoff.reason if handoff else None
    resp.customer_conversation_count = (
        session.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.customer_id == conversation.customer_id
            )
        )
        or 0
    )
    # WhatsApp 24-hour free-form window (SID 7.3).
    if conversation.channel == "whatsapp" and conversation.last_customer_message_at:
        expires = conversation.last_customer_message_at + timedelta(hours=24)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        # stored timestamps are naive UTC
        resp.window_expires_at = expires
        resp.can_reply_free_form = now < expires
    else:
        resp.can_reply_free_form = True
        resp.window_expires_at = None
    # recent ai runs (sources for the dashboard); newest first, capped in SQL
    recent = session.execute(
        select(AiRun)
        .where(AiRun.conversation_id == conversation_id)
        .order_by(AiRun.created_at.desc(), AiRun.id.desc())
        .limit(10)
    ).scalars().all()
    resp.ai_runs = [
        AiRunSummary(
            id=r.id,
            status=r.status,
            model=r.model,
            stage=r.stage,
            llm_called=r.llm_called,
            blocked_reason=r.blocked_reason,
            error=r.error,
            latency_ms=r.latency_ms,
            prompt_tokens=r.prompt_tokens,
            completion_tokens=r.completion_tokens,
            tool_calls=r.tool_calls,
            created_at=r.created_at,
        )
        for r in recent
    ]
    return resp


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
def list_messages(
    conversation_id: int = Path(ge=1),
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> list[MessageResponse]:
    """List all messages in a conversation."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    messages = session.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
    ).scalars().all()

    feedback_by_message = {
        row.message_id: row.rating
        for row in session.execute(
            select(AiReplyFeedback).where(
                AiReplyFeedback.staff_user_id == user.id,
                AiReplyFeedback.message_id.in_([m.id for m in messages]),
            )
        ).scalars()
    } if messages else {}

    out = []
    for message in messages:
        item = MessageResponse.model_validate(message)
        item.feedback_rating = feedback_by_message.get(message.id)
        out.append(item)
    return out


# ── create conversation + message (used by channel adapters) ─────────

@router.post("", response_model=ConversationResponse, status_code=201)
def create_conversation(
    payload: ConversationCreate,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> ConversationResponse:
    """Create a new conversation.

    Not in the SID's route list and unused by the UI; kept for channel adapters
    but staff-protected because it writes conversations.
    """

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
    user: CurrentUserDep = ...,
) -> MessageResponse:
    """Add a message to a conversation."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    if conversation.status == "RESOLVED":
        raise HTTPException(status_code=409, detail="conversation is resolved")

    # A human reply takes over the conversation (SID 4.2).
    if payload.sender_type == "human":
        conversation.status = "HUMAN_HANDLING"
        conversation.assigned_user_id = user.id
        conversation.updated_at = utcnow()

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
        # Internal notes go through the dedicated endpoint only; the generic
        # create path always stores customer-visible messages.
        is_internal=False,
    )
    session.add(message)
    session.commit()
    session.refresh(message)

    # An external channel reply is only "sent" after the send API succeeds.
    # The Inbox stays usable either way: a failure is stored on the message and
    # raises a staff alert instead of breaking the request.
    if (
        conversation.channel == TELEGRAM_CHANNEL
        and payload.sender_type in ("ai", "human")
    ):
        try:
            from backend.channels.telegram import deliver_telegram_message

            delivered = deliver_telegram_message(session, message.id)
        except Exception:  # noqa: BLE001 - a failed send must not fail the reply
            logger.exception(
                "Telegram delivery failed for message %d", message.id
            )
            delivered = False

        if not delivered:
            register_delivery_failure(
                session,
                conversation.id,
                reason=message.delivery_error,
            )
        session.refresh(message)

    return MessageResponse.model_validate(message)


@router.post(
    "/{conversation_id}/internal-notes",
    response_model=MessageResponse,
    status_code=201,
)
def create_internal_note(
    conversation_id: int = Path(ge=1),
    payload: InternalNoteCreate = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> MessageResponse:
    """Add a staff-only note to a conversation timeline.

    Notes never change conversation state, are never delivered to the
    customer, and are excluded from the chat poll and the list preview.
    """

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    if not payload.content.strip():
        raise HTTPException(status_code=422, detail="note content is empty")

    message = Message(
        conversation_id=conversation_id,
        sender_type="human",
        message_type="text",
        content=payload.content.strip(),
        message_status="sent",
        is_internal=True,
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
    current: CurrentUserDep = ...,
) -> dict[str, str]:
    """Assign a conversation to a staff user (sets HUMAN_HANDLING)."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    target_id = payload.user_id if payload.user_id else current.id
    target = session.get(User, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="user not found")

    conversation.assigned_user_id = target.id
    conversation.status = "HUMAN_HANDLING"
    conversation.updated_at = utcnow()
    session.add(Message(
        conversation_id=conversation_id,
        sender_type="system",
        message_type="text",
        content=f"{target.name} استلمت المحادثة",
        message_status="sent",
    ))
    session.commit()

    return {"status": "assigned"}


@router.post("/{conversation_id}/return-to-ai")
def return_to_ai(
    conversation_id: int = Path(ge=1),
    payload: ReturnToAiRequest = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> dict[str, str]:
    """Return a conversation to AI handling (clears assignee)."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    conversation.assigned_user_id = None
    conversation.status = "AI_HANDLING"
    conversation.updated_at = utcnow()
    session.add(Message(
        conversation_id=conversation_id,
        sender_type="system",
        message_type="text",
        content="المحادثة رجعت للـ AI",
        message_status="sent",
    ))

    # Re-enqueue any customer message that arrived while a human was handling
    # the conversation, so the AI resumes instead of staying silent.
    last_customer = session.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.sender_type == "customer",
        )
        .order_by(Message.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if last_customer is not None:
        # A job alone is not proof of an answer: a completed job may have been
        # discarded without a reply. Only a saved AI reply after the customer
        # message counts as answered.
        answered = session.execute(
            select(Message.id)
            .where(
                Message.conversation_id == conversation_id,
                Message.sender_type == "ai",
                Message.id > last_customer.id,
            )
            .limit(1)
        ).scalar_one_or_none()
        if answered is None:
            job = session.execute(
                select(AiJob).where(AiJob.message_id == last_customer.id)
            ).scalar_one_or_none()
            if job is None:
                session.add(AiJob(
                    message_id=last_customer.id,
                    conversation_id=conversation_id,
                ))
            elif job.status in ("completed", "failed"):
                # message_id is unique: revive the finished job instead of
                # inserting a duplicate. Active jobs are left untouched.
                job.status = "pending"
                job.error = None
                job.started_at = None
                job.finished_at = None

    session.commit()

    return {"status": "returned_to_ai"}


@router.post("/{conversation_id}/resolve")
def resolve_conversation(
    conversation_id: int = Path(ge=1),
    payload: ResolveRequest = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> dict[str, str]:
    """Resolve (close) a conversation."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    now = utcnow()
    conversation.status = "RESOLVED"
    conversation.resolved_at = now
    conversation.updated_at = now
    session.add(Message(
        conversation_id=conversation_id,
        sender_type="system",
        message_type="text",
        content="تم حل المحادثة",
        message_status="sent",
    ))
    session.commit()

    return {"status": "resolved"}


# ── staff productivity: snooze, tags, feedback, customer history ─────

@router.post("/{conversation_id}/snooze")
def snooze_conversation(
    conversation_id: int = Path(ge=1),
    payload: SnoozeRequest = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> dict[str, object]:
    """Park a conversation until a deadline (null clears the snooze)."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    deadline = payload.snoozed_until
    if deadline is not None:
        if deadline.tzinfo is not None:
            deadline = deadline.astimezone(timezone.utc).replace(tzinfo=None)
        if deadline <= utcnow():
            raise HTTPException(
                status_code=422, detail="snoozed_until must be in the future"
            )

    conversation.snoozed_until = deadline
    conversation.updated_at = utcnow()
    session.add(Message(
        conversation_id=conversation_id,
        sender_type="system",
        message_type="text",
        content=(
            "تم تأجيل المحادثة للمتابعة لاحقًا"
            if deadline is not None
            else "تم إلغاء تأجيل المحادثة"
        ),
        message_status="sent",
    ))
    session.commit()
    return {
        "status": "snoozed" if deadline is not None else "unsnoozed",
        "snoozed_until": deadline.isoformat() if deadline else None,
    }


@router.post("/{conversation_id}/tags")
def set_conversation_tags(
    conversation_id: int = Path(ge=1),
    payload: TagsRequest = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> dict[str, object]:
    """Replace a conversation's staff tags (trimmed, deduped, <=30 chars)."""

    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    cleaned: list[str] = []
    for raw in payload.tags:
        tag = raw.strip()
        if not tag:
            continue
        if len(tag) > 30:
            raise HTTPException(status_code=422, detail="tag too long")
        if tag not in cleaned:
            cleaned.append(tag)

    conversation.tags = cleaned
    conversation.updated_at = utcnow()
    session.commit()
    return {"tags": cleaned}


@router.post(
    "/{conversation_id}/messages/{message_id}/feedback",
    response_model=FeedbackResponse,
)
def rate_ai_reply(
    conversation_id: int = Path(ge=1),
    message_id: int = Path(ge=1),
    payload: FeedbackRequest = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> FeedbackResponse:
    """Record the current staff member's up/down rating of an AI reply."""

    message = session.get(Message, message_id)
    if (
        message is None
        or message.conversation_id != conversation_id
        or message.sender_type != "ai"
    ):
        raise HTTPException(status_code=404, detail="ai message not found")

    existing = session.scalar(
        select(AiReplyFeedback).where(
            AiReplyFeedback.message_id == message_id,
            AiReplyFeedback.staff_user_id == user.id,
        )
    )
    if existing is None:
        session.add(AiReplyFeedback(
            message_id=message_id,
            conversation_id=conversation_id,
            staff_user_id=user.id,
            rating=payload.rating,
        ))
    else:
        existing.rating = payload.rating
        existing.updated_at = utcnow()
    session.commit()
    return FeedbackResponse(message_id=message_id, rating=payload.rating)


@router.get(
    "/customers/{customer_id}/conversations",
    response_model=list[ConversationListItem],
)
def list_customer_conversations(
    customer_id: int = Path(ge=1),
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
    limit: int = Query(default=20, ge=1, le=50),
) -> list[ConversationListItem]:
    """A customer's conversation history for the context pane."""

    customer = session.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="customer not found")

    conversations = session.execute(
        select(Conversation)
        .where(Conversation.customer_id == customer_id)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    ).scalars().all()

    out = []
    for c in conversations:
        last = session.scalar(
            select(Message)
            .where(
                Message.conversation_id == c.id,
                Message.is_internal.is_(False),
            )
            .order_by(Message.id.desc())
            .limit(1)
        )
        handoff = session.scalar(
            select(HandoffEvent)
            .where(HandoffEvent.conversation_id == c.id)
            .order_by(HandoffEvent.id.desc())
            .limit(1)
        )
        count = session.scalar(
            select(func.count(Message.id)).where(
                Message.conversation_id == c.id
            )
        ) or 0
        out.append(ConversationListItem(
            id=c.id,
            customer_id=c.customer_id,
            channel=c.channel,
            status=c.status,
            priority=c.priority,
            assigned_user_id=c.assigned_user_id,
            snoozed_until=c.snoozed_until,
            tags=list(c.tags or []),
            customer_name=customer.display_name,
            last_message_preview=(
                last.content[:80] if last and last.content else None
            ),
            handoff_reason=handoff.reason if handoff else None,
            started_at=c.started_at,
            updated_at=c.updated_at,
            last_customer_message_at=c.last_customer_message_at,
            message_count=count,
        ))
    return out
