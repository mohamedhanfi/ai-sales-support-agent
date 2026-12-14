"""AI worker for the conversation queue (SID 4.4, 5.7, 12.2).

The worker is the only place that turns an AI result into stored state:

1. take one batch of pending jobs (coalesced per conversation);
2. build the AI request from history, active policies and active FAQs;
3. call ``generate_reply`` off the request path;
4. re-read the conversation state in one transaction;
5. discard the reply if the state is no longer ``AI_HANDLING``;
6. otherwise save the AI message, the funnel state, write ``ai_runs`` (with
   ``stage`` and ``llm_called``), apply handoff, and mark the jobs completed.

Telegram, WhatsApp and the website share the same handoff rule (SID 4.3): a
handoff moves the conversation to ``NEEDS_ATTENTION`` so staff can take it from
the Inbox, and the reply is delivered back on the original channel.

The channel send step is Phase 5/6. Website replies are ``sent`` as soon as they
are saved (the widget polls the database); Telegram replies are delivered right
after commit and become ``failed`` with a staff alert when the send API fails;
WhatsApp replies stay ``queued`` until the adapter sends them.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.config import AISettings, ai_settings
from ai.contract import (
    ActiveFaq,
    ActivePolicy,
    FunnelState,
    GenerateReplyRequest,
    GenerateReplyResult,
    Message as AIMessage,
)
from ai.service import generate_reply
from backend.conversations.delivery import (
    TELEGRAM_CHANNEL,
    register_delivery_failure,
    stored_message_status,
)
from backend.conversations.handoff import build_handoff_event
from backend.conversations.jobs import (
    JobBatch,
    mark_jobs_completed,
    mark_jobs_failed,
    take_next_job,
)
from database.models import AiJob, AiRun, Conversation, Faq, Message, StorePolicy
from database.models.base import utcnow

Generate = Callable[..., GenerateReplyResult]

logger = logging.getLogger(__name__)


@dataclass
class WorkerOutcome:
    """What happened for one batch (useful for logs and tests)."""

    conversation_id: int
    status: str
    reply_saved: bool
    handoff_reason: str | None = None


def _stored_funnel_state(conversation: Conversation) -> FunnelState:
    """Read the saved funnel state, ignoring anything unreadable."""

    if not conversation.funnel_state:
        return FunnelState()
    try:
        return FunnelState.model_validate(conversation.funnel_state)
    except ValueError:
        return FunnelState()


def _history(
    session: Session,
    conversation_id: int,
    *,
    limit: int,
    through_message_id: int,
) -> list[AIMessage]:
    # Cut at the trigger message: newer staff/system rows would otherwise end
    # the history with an assistant turn, which Gemini rejects with HTTP 400.
    rows = session.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.id <= through_message_id,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(limit)
    ).scalars().all()
    ordered = list(reversed(rows))
    return [
        AIMessage(
            sender_type=row.sender_type,
            text=row.content or "",
            message_type=row.message_type,
        )
        for row in ordered
    ]


def load_knowledge(
    session: Session,
) -> tuple[list[ActivePolicy], list[ActiveFaq]]:
    policies = session.execute(
        select(StorePolicy).where(StorePolicy.is_active.is_(True))
    ).scalars().all()
    faqs = session.execute(
        select(Faq).where(Faq.is_active.is_(True))
    ).scalars().all()
    return (
        [
            ActivePolicy(
                policy_type=policy.policy_type,
                title=policy.title,
                content=policy.content,
            )
            for policy in policies
        ],
        [
            ActiveFaq(
                question=faq.question,
                answer=faq.answer,
                category=faq.category,
            )
            for faq in faqs
        ],
    )


def _run_status(result: GenerateReplyResult) -> str:
    if result.blocked_reason:
        return "blocked"
    if result.handoff_reason == "system_error" and result.model is None:
        return "error"
    return "ok"


def _run_metadata(result: GenerateReplyResult) -> str:
    """Serialize tool calls plus fallback metadata into the existing column.

    ``ai_runs.tool_calls`` is the only JSON metadata on a run. Older rows are
    bare lists, so readers accept both shapes. No migration is needed.
    """

    return json.dumps(
        {
            "tool_calls": [call.model_dump() for call in result.tool_calls],
            "fallback_used": result.fallback_used,
            "primary_error": result.primary_error,
        },
        ensure_ascii=False,
    )


def _write_run(
    session: Session,
    *,
    conversation_id: int,
    trigger_message_id: int,
    result: GenerateReplyResult,
    status: str,
    error: str | None = None,
) -> AiRun:
    run = AiRun(
        conversation_id=conversation_id,
        trigger_message_id=trigger_message_id,
        model=result.model,
        tool_calls=_run_metadata(result),
        status=status,
        error=error,
        blocked_reason=result.blocked_reason,
        latency_ms=result.latency_ms,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        stage=result.stage,
        llm_called=result.llm_called,
    )
    session.add(run)
    return run


def process_batch(
    session: Session,
    batch: JobBatch,
    *,
    generate: Generate = generate_reply,
    settings: AISettings | None = None,
) -> WorkerOutcome:
    """Process one batch and commit once at the end."""

    active = settings or ai_settings
    limit = active.history_message_limit
    if limit is None or limit <= 0:
        raise RuntimeError("HISTORY_MESSAGE_LIMIT is required and must be positive")

    conversation = session.get(Conversation, batch.conversation_id)
    if conversation is None:
        raise RuntimeError(f"conversation {batch.conversation_id} not found")

    # Do not pay for a model call the AI no longer owns. A handoff moves the
    # conversation to NEEDS_ATTENTION, and staff may take it to
    # HUMAN_HANDLING/RESOLVED; a job left in the queue must be closed without
    # calling the LLM, exactly like the post-call discard path below.
    if conversation.status != "AI_HANDLING":
        now = utcnow()
        mark_jobs_completed(session, batch.jobs, finished_at=now)
        conversation.updated_at = now
        session.commit()
        return WorkerOutcome(
            conversation_id=conversation.id,
            status="discarded",
            reply_saved=False,
        )

    policies, faqs = load_knowledge(session)
    trigger_id = batch.message_ids[-1] if batch.message_ids else batch.jobs[0].message_id
    request = GenerateReplyRequest(
        messages=_history(
            session,
            conversation.id,
            limit=limit,
            through_message_id=trigger_id,
        ),
        policies=policies,
        faqs=faqs,
        channel=conversation.channel,
        conversation_id=conversation.id,
        funnel_state=_stored_funnel_state(conversation),
    )

    result = generate(
        request,
        session=session,
        settings=active,
    )

    # Re-read state after the LLM call. Staff may have taken over meanwhile.
    session.expire_all()
    current = session.get(Conversation, batch.conversation_id)
    if current is None:
        raise RuntimeError(f"conversation {batch.conversation_id} disappeared")

    now = utcnow()

    if current.status != "AI_HANDLING":
        _write_run(
            session,
            conversation_id=current.id,
            trigger_message_id=trigger_id,
            result=result,
            status="discarded",
        )
        mark_jobs_completed(session, batch.jobs, finished_at=now)
        current.updated_at = now
        session.commit()
        return WorkerOutcome(
            conversation_id=current.id,
            status="discarded",
            reply_saved=False,
        )

    status = _run_status(result)
    current.funnel_state = result.funnel_state.model_dump()

    # Every channel follows the same handoff rule (SID 4.3). Telegram no longer
    # gets special treatment: the staff Inbox handles the conversation and the
    # reply goes back to the customer on Telegram.
    reply_text = result.text

    new_message_id = None
    if reply_text:
        new_message = Message(
            conversation_id=current.id,
            sender_type="ai",
            message_type="text",
            content=reply_text,
            message_status=stored_message_status(
                current.channel, "ai"
            ),
        )
        session.add(new_message)
        session.flush()
        new_message_id = new_message.id

    if result.action == "handoff":
        reason = result.handoff_reason or "system_error"
        event = build_handoff_event(
            current.id,
            reason,
            triggered_by="ai" if result.model is not None else "system",
        )
        session.add(event)
        current.status = "NEEDS_ATTENTION"
        current.priority = event.priority

    current.updated_at = now

    _write_run(
        session,
        conversation_id=current.id,
        trigger_message_id=trigger_id,
        result=result,
        status=status,
        error=result.blocked_reason or result.error_kind,
    )

    mark_jobs_completed(session, batch.jobs, finished_at=now)

    session.commit()

    # Deliver the Telegram reply after commit. The send API runs outside the
    # transaction; a failure never rolls back the conversation.
    if current.channel == TELEGRAM_CHANNEL and new_message_id is not None:
        delivered = False
        try:
            from backend.channels.telegram import deliver_telegram_message

            delivered = deliver_telegram_message(session, new_message_id)
        except Exception:  # noqa: BLE001 - delivery failure must not break the worker
            logger.exception("Telegram delivery failed for conversation %d", current.id)

        if not delivered:
            failed = session.get(Message, new_message_id)
            register_delivery_failure(
                session,
                current.id,
                reason=failed.delivery_error if failed is not None else None,
            )

    return WorkerOutcome(
        conversation_id=current.id,
        status=status,
        reply_saved=bool(reply_text),
        handoff_reason=result.handoff_reason,
    )


def run_once(
    session: Session,
    *,
    generate: Generate = generate_reply,
    settings: AISettings | None = None,
) -> WorkerOutcome | None:
    """Take and process one batch; return ``None`` when the queue is empty.

    An unexpected worker error rolls the batch back and marks its jobs failed;
    the exception is re-raised so the caller can log it.
    """

    batch = take_next_job(session)
    if batch is None:
        return None
    try:
        return process_batch(
            session,
            batch,
            generate=generate,
            settings=settings,
        )
    except Exception as error:
        session.rollback()
        fail_batch(session, batch, error=f"{type(error).__name__}: {error}")
        raise


def run_worker_loop(
    stop_event: threading.Event,
    *,
    generate: Generate = generate_reply,
    settings: AISettings | None = None,
    poll_seconds: float = 1.0,
    session_factory: Any = None,
) -> None:
    """Run one worker loop until ``stop_event`` is set (SID 4.4).

    The API startup hook starts exactly one of these threads when every
    required Phase 2 and Phase 3 setting is present.
    """

    from database.session import session_scope

    logger = logging.getLogger(__name__)
    while not stop_event.is_set():
        outcome: WorkerOutcome | None = None
        try:
            with session_scope(session_factory) as session:
                outcome = run_once(
                    session,
                    generate=generate,
                    settings=settings,
                )
        except Exception:  # noqa: BLE001 - the loop must survive one bad batch
            logger.exception("AI worker batch failed")
        if outcome is None:
            stop_event.wait(poll_seconds)


def fail_batch(session: Session, batch: JobBatch, *, error: str) -> None:
    """Mark a batch failed after an unexpected worker error."""

    mark_jobs_failed(session, batch.jobs, error=error)
    session.commit()


__all__ = [
    "Generate",
    "WorkerOutcome",
    "fail_batch",
    "load_knowledge",
    "process_batch",
    "run_once",
    "run_worker_loop",
]
