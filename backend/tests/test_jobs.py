"""Tests for the ai_jobs queue (SID Section 4.4)."""

from datetime import datetime, timezone

from backend.conversations.jobs import (
    complete_jobs,
    fail_jobs,
    recover_stuck_jobs,
    take_next_job,
    utcnow,
)
from database.models import AiJob, Conversation, Customer, Message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _setup_conversation(session) -> int:
    customer = Customer(display_name="Test Customer", phone="+201000000000")
    session.add(customer)
    session.flush()

    conversation = Conversation(
        customer_id=customer.id,
        channel="website",
        status="AI_HANDLING",
    )
    session.add(conversation)
    session.flush()
    return conversation.id


def _setup_message(session, conversation_id: int) -> int:
    message = Message(
        conversation_id=conversation_id,
        sender_type="customer",
        content="test message",
        message_status="received",
    )
    session.add(message)
    session.flush()
    return message.id


def test_take_next_job_marks_processing_and_increments_attempts(
    session,
) -> None:
    conversation_id = _setup_conversation(session)
    message_id = _setup_message(session, conversation_id)

    job = AiJob(
        message_id=message_id,
        conversation_id=conversation_id,
        status="pending",
        attempts=0,
        created_at=_utcnow(),
    )
    session.add(job)
    session.commit()

    batch = take_next_job(session)
    assert batch is not None
    assert batch.conversation_id == conversation_id
    assert batch.message_ids == [message_id]

    # Verify job is now processing with attempts=1
    db_job = session.get(AiJob, job.id)
    assert db_job.status == "processing"
    assert db_job.attempts == 1
    assert db_job.started_at is not None


def test_take_next_job_coalesces_same_conversation(session) -> None:
    conversation_id = _setup_conversation(session)
    message_id_1 = _setup_message(session, conversation_id)
    message_id_2 = _setup_message(session, conversation_id)

    job_1 = AiJob(
        message_id=message_id_1,
        conversation_id=conversation_id,
        status="pending",
        attempts=0,
        created_at=_utcnow(),
    )
    job_2 = AiJob(
        message_id=message_id_2,
        conversation_id=conversation_id,
        status="pending",
        attempts=0,
        created_at=_utcnow(),
    )
    session.add_all([job_1, job_2])
    session.commit()

    batch = take_next_job(session)
    assert batch is not None
    assert len(batch.jobs) == 2
    assert set(batch.message_ids) == {message_id_1, message_id_2}

    for job in batch.jobs:
        db_job = session.get(AiJob, job.id)
        assert db_job.status == "processing"
        assert db_job.attempts == 1


def test_take_next_job_returns_none_when_empty(session) -> None:
    assert take_next_job(session) is None


def test_complete_jobs_marks_completed(session) -> None:
    conversation_id = _setup_conversation(session)
    message_id = _setup_message(session, conversation_id)

    job = AiJob(
        message_id=message_id,
        conversation_id=conversation_id,
        status="processing",
        attempts=1,
        created_at=_utcnow(),
        started_at=_utcnow(),
    )
    session.add(job)
    session.commit()

    complete_jobs(session, [job])

    db_job = session.get(AiJob, job.id)
    assert db_job.status == "completed"
    assert db_job.finished_at is not None


def test_fail_jobs_marks_failed_with_error(session) -> None:
    conversation_id = _setup_conversation(session)
    message_id = _setup_message(session, conversation_id)

    job = AiJob(
        message_id=message_id,
        conversation_id=conversation_id,
        status="processing",
        attempts=1,
        created_at=_utcnow(),
        started_at=_utcnow(),
    )
    session.add(job)
    session.commit()

    fail_jobs(session, [job], error="LLM timeout")

    db_job = session.get(AiJob, job.id)
    assert db_job.status == "failed"
    assert db_job.error == "LLM timeout"
    assert db_job.finished_at is not None


def test_recover_stuck_jobs_returns_processing_to_pending(session) -> None:
    conversation_id = _setup_conversation(session)
    message_id = _setup_message(session, conversation_id)

    job = AiJob(
        message_id=message_id,
        conversation_id=conversation_id,
        status="processing",
        attempts=1,
        created_at=_utcnow(),
        started_at=_utcnow(),
    )
    session.add(job)
    session.commit()

    recovered = recover_stuck_jobs(session, max_attempts=3)
    assert recovered == 1

    db_job = session.get(AiJob, job.id)
    assert db_job.status == "pending"
    assert db_job.started_at is None


def test_recover_stuck_jobs_fails_when_max_attempts_reached(session) -> None:
    conversation_id = _setup_conversation(session)
    message_id = _setup_message(session, conversation_id)

    job = AiJob(
        message_id=message_id,
        conversation_id=conversation_id,
        status="processing",
        attempts=3,
        created_at=_utcnow(),
        started_at=_utcnow(),
    )
    session.add(job)
    session.commit()

    recovered = recover_stuck_jobs(session, max_attempts=3)
    assert recovered == 0

    db_job = session.get(AiJob, job.id)
    assert db_job.status == "failed"
    assert db_job.finished_at is not None


def test_utcnow_returns_naive_utc() -> None:
    now = utcnow()
    assert now.tzinfo is None
