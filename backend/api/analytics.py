"""Staff analytics over real conversation/AI-run data (no demo numbers).

Endpoints aggregate conversations, messages, handoff events and AI runs
that the system already records, so the dashboard shows operational truth:
where handoffs come from, what the guard blocked, and which questions the
assistant could not answer from available knowledge.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.api.auth import get_current_user
from backend.schemas.analytics import (
    AnalyticsSummary,
    BlockedReplyItem,
    BlockedReviewRequest,
    KnowledgeGapItem,
    ReasonCount,
)
from database.models import (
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

router = APIRouter(prefix="/analytics", tags=["analytics"])


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]


def _since(days: int):
    return utcnow() - timedelta(days=days)


@router.get("/summary", response_model=AnalyticsSummary)
def summary(
    session: SessionDep,
    user: CurrentUserDep,
    range_days: int = Query(default=30, ge=1, le=365),
) -> AnalyticsSummary:
    since = _since(range_days)

    by_status_rows = session.execute(
        select(Conversation.status, func.count(Conversation.id))
        .where(Conversation.started_at >= since)
        .group_by(Conversation.status)
    ).all()
    by_status = {status: count for status, count in by_status_rows}

    reason_rows = session.execute(
        select(HandoffEvent.reason, func.count(HandoffEvent.id))
        .where(HandoffEvent.created_at >= since)
        .group_by(HandoffEvent.reason)
        .order_by(func.count(HandoffEvent.id).desc())
    ).all()

    sender_rows = session.execute(
        select(Message.sender_type, func.count(Message.id))
        .where(Message.created_at >= since, Message.is_internal.is_(False))
        .group_by(Message.sender_type)
    ).all()

    needs_attention_now = (
        session.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.status == "NEEDS_ATTENTION"
            )
        )
        or 0
    )
    urgent_waiting = (
        session.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.status == "NEEDS_ATTENTION",
                Conversation.priority == "URGENT",
            )
        )
        or 0
    )
    resolved_in_range = (
        session.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.resolved_at >= since
            )
        )
        or 0
    )
    ai_runs_total = (
        session.scalar(
            select(func.count(AiRun.id)).where(AiRun.created_at >= since)
        )
        or 0
    )
    blocked_total = (
        session.scalar(
            select(func.count(AiRun.id)).where(
                AiRun.created_at >= since,
                AiRun.blocked_reason.is_not(None),
            )
        )
        or 0
    )
    avg_latency = session.scalar(
        select(func.avg(AiRun.latency_ms)).where(
            AiRun.created_at >= since,
            AiRun.latency_ms.is_not(None),
        )
    )
    previous_since = since - timedelta(days=range_days)
    blocked_previous_total = (
        session.scalar(
            select(func.count(AiRun.id)).where(
                AiRun.created_at >= previous_since,
                AiRun.created_at < since,
                AiRun.blocked_reason.is_not(None),
            )
        )
        or 0
    )
    feedback_rows = session.execute(
        select(AiReplyFeedback.rating, func.count(AiReplyFeedback.id))
        .where(AiReplyFeedback.created_at >= since)
        .group_by(AiReplyFeedback.rating)
    ).all()
    feedback_counts = {rating: count for rating, count in feedback_rows}

    return AnalyticsSummary(
        range_days=range_days,
        conversations_total=sum(by_status.values()),
        by_status=by_status,
        needs_attention_now=needs_attention_now,
        urgent_waiting=urgent_waiting,
        resolved_in_range=resolved_in_range,
        handoffs_by_reason=[
            ReasonCount(reason=reason, count=count) for reason, count in reason_rows
        ],
        messages_by_sender={sender: count for sender, count in sender_rows},
        ai_runs_total=ai_runs_total,
        blocked_total=blocked_total,
        blocked_previous_total=blocked_previous_total,
        feedback_up=feedback_counts.get("up", 0),
        feedback_down=feedback_counts.get("down", 0),
        avg_ai_latency_ms=float(avg_latency) if avg_latency is not None else None,
    )


@router.get("/blocked-replies", response_model=list[BlockedReplyItem])
def blocked_replies(
    session: SessionDep,
    user: CurrentUserDep,
    range_days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=30, ge=1, le=200),
) -> list[BlockedReplyItem]:
    """Recent AI replies the output guard blocked, newest first."""

    since = _since(range_days)
    rows = session.execute(
        select(AiRun, Conversation, Customer, Message)
        .join(Conversation, AiRun.conversation_id == Conversation.id)
        .join(Customer, Conversation.customer_id == Customer.id)
        .outerjoin(Message, AiRun.trigger_message_id == Message.id)
        .where(AiRun.created_at >= since, AiRun.blocked_reason.is_not(None))
        .order_by(AiRun.created_at.desc(), AiRun.id.desc())
        .limit(limit)
    ).all()

    return [
        BlockedReplyItem(
            id=run.id,
            conversation_id=conversation.id,
            customer_name=customer.display_name if customer else None,
            status=run.status,
            blocked_reason=run.blocked_reason,
            stage=run.stage,
            trigger_preview=(
                trigger.content[:120] if trigger and trigger.content else None
            ),
            review_status=run.review_status or "pending",
            created_at=run.created_at,
        )
        for run, conversation, customer, trigger in rows
    ]


@router.get("/knowledge-gaps", response_model=list[KnowledgeGapItem])
def knowledge_gaps(
    session: SessionDep,
    user: CurrentUserDep,
    range_days: int = Query(default=30, ge=1, le=365),
) -> list[KnowledgeGapItem]:
    """Handoffs caused by missing information, with customer examples.

    These are the questions to turn into new policy/FAQ entries.
    """

    since = _since(range_days)
    count = (
        session.scalar(
            select(func.count(HandoffEvent.id)).where(
                HandoffEvent.created_at >= since,
                HandoffEvent.reason == "missing_information",
            )
        )
        or 0
    )
    if count == 0:
        return []

    conversation_ids = session.scalars(
        select(HandoffEvent.conversation_id)
        .where(
            HandoffEvent.created_at >= since,
            HandoffEvent.reason == "missing_information",
        )
        .order_by(HandoffEvent.created_at.desc())
        .limit(25)
    ).all()

    examples: list[str] = []
    seen: set[int] = set()
    for conversation_id in conversation_ids:
        if conversation_id in seen:
            continue
        seen.add(conversation_id)
        last_customer = session.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.sender_type == "customer",
                Message.is_internal.is_(False),
            )
            .order_by(Message.id.desc())
            .limit(1)
        )
        if last_customer is not None and last_customer.content:
            examples.append(last_customer.content[:160])
        if len(examples) >= 5:
            break

    return [
        KnowledgeGapItem(
            reason="missing_information", count=count, examples=examples
        )
    ]


@router.post("/blocked-replies/{run_id}/review")
def review_blocked_reply(
    run_id: int = Path(ge=1),
    payload: BlockedReviewRequest = ...,
    session: SessionDep = ...,
    user: CurrentUserDep = ...,
) -> dict[str, object]:
    """Mark a blocked reply as reviewed or action-needed."""

    run = session.get(AiRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="ai run not found")

    run.review_status = payload.status
    session.commit()
    return {"id": run.id, "review_status": run.review_status}
