"""AI job queue with a single worker (SID 4.4).

Responsibilities:

* Take the oldest ``pending`` job (and coalesce same-conversation jobs).
* Mark jobs ``processing`` / ``completed`` / ``failed`` with an ``attempts``
  counter.
* Startup recovery: jobs left in ``processing`` return to ``pending`` unless
  ``attempts`` has reached ``AI_JOB_MAX_ATTEMPTS``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from database.models import AiJob, Conversation, Message

JobStatus = Literal["pending", "processing", "completed", "failed"]


@dataclass
class JobBatch:
    """A batch of coalesced jobs for one conversation."""

    conversation_id: int
    message_ids: list[int]
    jobs: list[AiJob]


def utcnow() -> datetime:
    """Return the current UTC time as a naive datetime."""

    return datetime.now(timezone.utc).replace(tzinfo=None)


def recover_stuck_jobs(
    session: Session,
    *,
    max_attempts: int,
) -> int:
    """On startup, return stuck ``processing`` jobs to ``pending``.

    Jobs whose ``attempts`` has reached ``max_attempts`` become ``failed``
    instead. Returns the number of jobs recovered.
    """

    stuck = session.execute(
        select(AiJob).where(AiJob.status == "processing")
    ).scalars().all()

    recovered = 0
    for job in stuck:
        if job.attempts >= max_attempts:
            job.status = "failed"
            job.finished_at = utcnow()
        else:
            job.status = "pending"
            job.started_at = None
            recovered += 1

    session.commit()
    return recovered


def take_next_job(
    session: Session,
) -> JobBatch | None:
    """Take the oldest ``pending`` job and coalesce same-conversation jobs.

    Marks the taken jobs ``processing`` and increments ``attempts``. Returns
    ``None`` when no pending jobs exist.
    """

    # Oldest pending job first.
    first = session.execute(
        select(AiJob)
        .where(AiJob.status == "pending")
        .order_by(AiJob.created_at.asc())
        .limit(1)
    ).scalar_one_or_none()

    if first is None:
        return None

    conversation_id = first.conversation_id

    # Coalesce: take all pending jobs for this conversation.
    jobs = session.execute(
        select(AiJob)
        .where(
            AiJob.conversation_id == conversation_id,
            AiJob.status == "pending",
        )
        .order_by(AiJob.created_at.asc())
    ).scalars().all()

    now = utcnow()
    for job in jobs:
        job.status = "processing"
        job.started_at = now
        job.attempts += 1

    session.commit()

    return JobBatch(
        conversation_id=conversation_id,
        message_ids=[job.message_id for job in jobs],
        jobs=jobs,
    )


def complete_jobs(
    session: Session,
    jobs: list[AiJob],
) -> None:
    """Mark a list of jobs ``completed`` with a finished timestamp."""

    now = utcnow()
    for job in jobs:
        job.status = "completed"
        job.finished_at = now
    session.commit()


def fail_jobs(
    session: Session,
    jobs: list[AiJob],
    *,
    error: str,
) -> None:
    """Mark a list of jobs ``failed`` with an error message."""

    now = utcnow()
    for job in jobs:
        job.status = "failed"
        job.finished_at = now
        job.error = error
    session.commit()


def get_conversation_and_messages(
    session: Session,
    conversation_id: int,
    message_ids: list[int],
) -> tuple[Conversation, list[Message]]:
    """Load the conversation and its messages for the AI worker."""

    conversation = session.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .options(joinedload(Conversation.messages))
    ).scalar_one()

    messages = (
        session.execute(
            select(Message)
            .where(Message.id.in_(message_ids))
            .order_by(Message.created_at.asc())
        )
        .scalars()
        .all()
    )

    return conversation, messages
