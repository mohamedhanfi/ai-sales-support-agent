from sqlalchemy import select
from sqlalchemy.orm import Session

import json
from types import SimpleNamespace

import pytest

import backend.channels.telegram as telegram_channel
from ai.config import AISettings
from ai.contract import FunnelState, GenerateReplyResult
from backend.conversations.delivery import (
    fail_interrupted_queued_messages,
    stored_message_status,
)
from backend.conversations.jobs import take_next_job
from backend.conversations.runtime import (
    missing_worker_settings,
    startup_maintenance,
)
from backend.conversations.worker import fail_batch, process_batch, run_once
from backend.core.config import Settings
from database.models import (
    AiJob,
    AiRun,
    Conversation,
    Customer,
    HandoffEvent,
    Message,
)


def settings() -> AISettings:
    return AISettings(history_message_limit=10)


def setup_conversation(
    session: Session,
    text: str = "عندكم واي بروتين؟",
    *,
    job_count: int = 1,
    channel: str = "website",
) -> tuple[Conversation, list[Message]]:
    customer = Customer(display_name="Test Customer")
    session.add(customer)
    session.flush()

    conversation = Conversation(
        customer_id=customer.id,
        channel=channel,
        status="AI_HANDLING",
    )
    session.add(conversation)
    session.flush()

    messages: list[Message] = []
    for index in range(job_count):
        message = Message(
            conversation_id=conversation.id,
            sender_type="customer",
            message_type="text",
            content=f"{text} {index + 1}",
            message_status="received",
        )
        session.add(message)
        session.flush()
        session.add(AiJob(message_id=message.id, conversation_id=conversation.id))
        messages.append(message)
    session.commit()
    return conversation, messages


def reply(text: str = "سعره 1500 جنيه") -> GenerateReplyResult:
    return GenerateReplyResult(
        action="reply",
        text=text,
        language="ar",
        model="test-model",
        latency_ms=12,
        prompt_tokens=10,
        completion_tokens=5,
    )


def test_reply_is_saved_with_run_and_job_completed(session: Session) -> None:
    conversation, messages = setup_conversation(session)
    batch = take_next_job(session)

    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: reply(),
        settings=settings(),
    )

    assert outcome.status == "ok"
    assert outcome.reply_saved is True

    stored = session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).scalar_one()
    assert stored.content == "سعره 1500 جنيه"
    assert stored.message_status == "sent"

    run = session.execute(select(AiRun)).scalar_one()
    assert run.status == "ok"
    assert run.model == "test-model"
    assert run.trigger_message_id == messages[0].id

    job = session.execute(select(AiJob)).scalar_one()
    assert job.status == "completed"


def test_funnel_state_round_trips_and_run_records_stage(session: Session) -> None:
    conversation, _ = setup_conversation(session)
    conversation.funnel_state = {
        "stage": "category",
        "category_key": "whey_protein",
        "brand_offset": 8,
        "last_options": [{"index": 1, "kind": "brand", "key": "demolab"}],
    }
    session.commit()
    batch = take_next_job(session)
    seen: dict[str, FunnelState] = {}

    def generate(request, **kwargs):
        seen["state"] = request.funnel_state
        return GenerateReplyResult(
            action="reply",
            text="منتجات DemoLab:",
            language="ar",
            stage="brand",
            llm_called=False,
            funnel_state=FunnelState(
                stage="brand",
                category_key="whey_protein",
                brand_key="demolab",
            ),
        )

    process_batch(session, batch, generate=generate, settings=settings())

    assert seen["state"] is not None
    assert seen["state"].stage == "category"
    assert seen["state"].brand_offset == 8

    session.refresh(conversation)
    assert conversation.funnel_state is not None
    assert conversation.funnel_state["stage"] == "brand"
    assert conversation.funnel_state["brand_key"] == "demolab"

    run = session.execute(select(AiRun)).scalar_one()
    assert run.stage == "brand"
    assert run.llm_called is False


def test_unreadable_funnel_state_falls_back_to_a_fresh_state(
    session: Session,
) -> None:
    conversation, _ = setup_conversation(session)
    conversation.funnel_state = {"stage": "not-a-stage"}
    session.commit()
    batch = take_next_job(session)
    seen: dict[str, FunnelState] = {}

    def generate(request, **kwargs):
        seen["state"] = request.funnel_state
        return reply()

    process_batch(session, batch, generate=generate, settings=settings())

    assert seen["state"] is not None
    assert seen["state"].stage == "discover"


def test_handoff_updates_state_and_priority(session: Session) -> None:
    conversation, _ = setup_conversation(session, "المنتج وصل بايظ")
    batch = take_next_job(session)

    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: GenerateReplyResult(
            action="handoff",
            text="هحولك لموظف.",
            language="ar",
            handoff_reason="complaint",
            model="test-model",
        ),
        settings=settings(),
    )

    assert outcome.status == "ok"
    assert outcome.handoff_reason == "complaint"

    session.refresh(conversation)
    assert conversation.status == "NEEDS_ATTENTION"
    assert conversation.priority == "URGENT"

    event = session.execute(select(HandoffEvent)).scalar_one()
    assert event.reason == "complaint"
    assert event.priority == "URGENT"
    assert event.triggered_by == "ai"


def handoff_result(reason: str = "complaint", text: str = "") -> GenerateReplyResult:
    return GenerateReplyResult(
        action="handoff",
        text=text,
        language="ar",
        handoff_reason=reason,
        model="test-model",
    )


def test_telegram_handoff_goes_to_the_inbox(session: Session) -> None:
    conversation, _ = setup_conversation(session, channel="telegram")
    batch = take_next_job(session)

    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: handoff_result(),
        settings=settings(),
    )

    assert outcome.handoff_reason == "complaint"
    assert outcome.reply_saved is False

    session.refresh(conversation)
    assert conversation.status == "NEEDS_ATTENTION"
    assert conversation.priority == "URGENT"

    event = session.execute(select(HandoffEvent)).scalar_one()
    assert event.reason == "complaint"
    assert event.triggered_by == "ai"
    assert session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).first() is None


def test_telegram_ai_reply_is_delivered_after_commit(
    session: Session,
    monkeypatch,
) -> None:
    conversation, _ = setup_conversation(session, channel="telegram")
    conversation.external_conversation_id = "123"
    session.commit()

    sent: list[tuple[int, str]] = []
    monkeypatch.setattr(
        telegram_channel,
        "settings",
        SimpleNamespace(telegram_bot_token="test-token"),
    )
    monkeypatch.setattr(
        telegram_channel,
        "_send_telegram_message_sync",
        lambda chat_id, text: sent.append((chat_id, text)) or {"ok": True},
    )

    batch = take_next_job(session)
    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: handoff_result(text="هحولك لموظف."),
        settings=settings(),
    )

    assert outcome.reply_saved is True
    assert sent == [(123, "هحولك لموظف.")]

    stored = session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).scalar_one()
    assert stored.message_status == "sent"
    assert stored.delivery_error is None

    session.refresh(conversation)
    assert conversation.status == "NEEDS_ATTENTION"


def test_telegram_delivery_failure_flags_the_inbox(
    session: Session,
    monkeypatch,
) -> None:
    conversation, _ = setup_conversation(session, channel="telegram")
    conversation.external_conversation_id = "123"
    session.commit()

    monkeypatch.setattr(
        telegram_channel,
        "settings",
        SimpleNamespace(telegram_bot_token="test-token"),
    )
    monkeypatch.setattr(telegram_channel, "DELIVERY_RETRY_SECONDS", ())

    def fail_send(chat_id, text):
        raise RuntimeError("telegram is down")

    monkeypatch.setattr(telegram_channel, "_send_telegram_message_sync", fail_send)

    batch = take_next_job(session)
    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: reply("رد عادي"),
        settings=settings(),
    )

    stored = session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).scalar_one()
    assert stored.message_status == "failed"
    assert "telegram is down" in (stored.delivery_error or "")

    session.refresh(conversation)
    assert conversation.status == "NEEDS_ATTENTION"
    assert conversation.priority == "NORMAL"
    event = session.execute(select(HandoffEvent)).scalar_one()
    assert event.reason == "system_error"


def test_website_handoff_keeps_existing_behavior(session: Session) -> None:
    conversation, _ = setup_conversation(session)
    batch = take_next_job(session)

    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: handoff_result(text="هحولك لموظف."),
        settings=settings(),
    )

    assert outcome.reply_saved is True
    session.refresh(conversation)
    assert conversation.status == "NEEDS_ATTENTION"
    stored = session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).scalar_one()
    assert stored.message_status == "sent"


def test_state_change_mid_run_discards_reply(session: Session) -> None:
    conversation, _ = setup_conversation(session)
    batch = take_next_job(session)

    def generate(request, **kwargs):
        current = session.get(Conversation, request.conversation_id)
        current.status = "HUMAN_HANDLING"
        session.commit()
        return reply()

    outcome = process_batch(
        session,
        batch,
        generate=generate,
        settings=settings(),
    )

    assert outcome.status == "discarded"
    assert outcome.reply_saved is False

    ai_messages = session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).scalars().all()
    assert ai_messages == []

    run = session.execute(select(AiRun)).scalar_one()
    assert run.status == "discarded"

    job = session.execute(select(AiJob)).scalar_one()
    assert job.status == "completed"


@pytest.mark.parametrize("status", ["NEEDS_ATTENTION", "HUMAN_HANDLING"])
def test_job_for_a_non_ai_conversation_never_calls_the_llm(
    session: Session,
    status: str,
) -> None:
    conversation, _ = setup_conversation(session)
    conversation.status = status
    session.commit()
    batch = take_next_job(session)
    calls: list[object] = []

    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: calls.append(request) or reply(),
        settings=settings(),
    )

    assert calls == []
    assert outcome.status == "discarded"
    assert outcome.reply_saved is False

    session.refresh(conversation)
    assert conversation.status == status

    job = session.execute(select(AiJob)).scalar_one()
    assert job.status == "completed"
    # No model run was recorded because the LLM was never called.
    assert session.execute(select(AiRun)).first() is None

    # The customer message is still stored for staff to see.
    customer_messages = session.execute(
        select(Message).where(Message.sender_type == "customer")
    ).scalars().all()
    assert len(customer_messages) == 1


def test_run_metadata_records_the_fallback_flag(session: Session) -> None:
    setup_conversation(session)
    batch = take_next_job(session)

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: GenerateReplyResult(
            action="reply",
            text="رد من النموذج البديل",
            language="ar",
            model="fallback-model",
            fallback_used=True,
            primary_error="rate_limit",
        ),
        settings=settings(),
    )

    run = session.execute(select(AiRun)).scalar_one()
    metadata = json.loads(run.tool_calls or "{}")
    assert run.model == "fallback-model"
    assert metadata["fallback_used"] is True
    assert metadata["primary_error"] == "rate_limit"
    assert metadata["tool_calls"] == []


def test_blocked_reply_is_recorded_as_blocked(session: Session) -> None:
    setup_conversation(session)
    batch = take_next_job(session)

    outcome = process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: GenerateReplyResult(
            action="handoff",
            text="مش هقدر أأكد المعلومة.",
            language="ar",
            handoff_reason="system_error",
            blocked_reason="price_not_grounded",
            model="test-model",
        ),
        settings=settings(),
    )

    assert outcome.status == "blocked"
    run = session.execute(select(AiRun)).scalar_one()
    assert run.status == "blocked"
    assert run.error == "price_not_grounded"
    assert run.blocked_reason == "price_not_grounded"


def test_two_jobs_are_coalesced_into_one_ai_call(session: Session) -> None:
    setup_conversation(session, job_count=2)
    batch = take_next_job(session)
    calls: list[int] = []

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: (
            calls.append(len(request.messages)) or reply()
        ),
        settings=settings(),
    )

    assert calls == [2]
    jobs = session.execute(select(AiJob)).scalars().all()
    assert [job.status for job in jobs] == ["completed", "completed"]


def test_history_is_limited_to_the_configured_window(session: Session) -> None:
    setup_conversation(session, job_count=4)
    batch = take_next_job(session)
    captured: list[int] = []

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: (
            captured.append(len(request.messages)) or reply()
        ),
        settings=AISettings(history_message_limit=2),
    )

    assert captured == [2]


def test_history_is_cut_at_the_trigger_message(session: Session) -> None:
    conversation, messages = setup_conversation(session)
    # Staff activity saved after the queued customer message (resume job).
    session.add(Message(
        conversation_id=conversation.id,
        sender_type="human",
        message_type="text",
        content="رد الموظف",
        message_status="sent",
    ))
    session.add(Message(
        conversation_id=conversation.id,
        sender_type="system",
        message_type="text",
        content="المحادثة رجعت للـ AI",
        message_status="sent",
    ))
    session.commit()
    batch = take_next_job(session)
    captured: list = []

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: (
            captured.append(request.messages) or reply()
        ),
        settings=settings(),
    )

    history = captured[0]
    assert history[-1].sender_type == "customer"
    assert history[-1].text == messages[0].content
    assert all(m.sender_type != "human" for m in history)
    assert all(m.text != "المحادثة رجعت للـ AI" for m in history)


def test_history_cut_keeps_all_coalesced_customer_messages(
    session: Session,
) -> None:
    conversation, messages = setup_conversation(session, job_count=2)
    session.add(Message(
        conversation_id=conversation.id,
        sender_type="human",
        message_type="text",
        content="رد الموظف",
        message_status="sent",
    ))
    session.commit()
    batch = take_next_job(session)
    captured: list = []

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: (
            captured.append(request.messages) or reply()
        ),
        settings=settings(),
    )

    history = captured[0]
    assert [m.text for m in history] == [m.content for m in messages]


def test_history_orders_equal_timestamps_by_id(session: Session) -> None:
    _, messages = setup_conversation(session, job_count=2)
    fixed = messages[0].created_at
    for message in messages:
        message.created_at = fixed
    session.commit()
    batch = take_next_job(session)
    captured: list = []

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: (
            captured.append(request.messages) or reply()
        ),
        settings=settings(),
    )

    assert [m.text for m in captured[0]] == [m.content for m in messages]


def test_run_once_returns_none_when_queue_is_empty(session: Session) -> None:
    assert run_once(session, settings=settings()) is None


def test_run_once_marks_jobs_failed_on_unexpected_error(session: Session) -> None:
    setup_conversation(session)

    def explode(request, **kwargs):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        run_once(session, generate=explode, settings=settings())

    job = session.execute(select(AiJob)).scalar_one()
    assert job.status == "failed"
    assert "boom" in (job.error or "")


def test_fail_batch_records_error(session: Session) -> None:
    setup_conversation(session)
    batch = take_next_job(session)

    fail_batch(session, batch, error="worker crashed")

    job = session.execute(select(AiJob)).scalar_one()
    assert job.status == "failed"
    assert job.error == "worker crashed"


def test_website_reply_is_sent_but_external_replies_are_queued(
    session: Session,
) -> None:
    assert stored_message_status("website", "ai") == "sent"
    assert stored_message_status("website", "human") == "sent"
    assert stored_message_status("whatsapp", "ai") == "queued"
    assert stored_message_status("whatsapp", "human") == "queued"
    assert stored_message_status("telegram", "ai") == "queued"
    assert stored_message_status("telegram", "human") == "queued"
    assert stored_message_status("website", "customer") == "received"
    assert stored_message_status("telegram", "customer") == "received"


def test_whatsapp_ai_reply_stays_queued(session: Session) -> None:
    setup_conversation(session, channel="whatsapp")
    batch = take_next_job(session)

    process_batch(
        session,
        batch,
        generate=lambda request, **kwargs: reply(),
        settings=settings(),
    )

    stored = session.execute(
        select(Message).where(Message.sender_type == "ai")
    ).scalar_one()
    assert stored.message_status == "queued"


def test_startup_marks_unfinished_external_messages_failed(
    session: Session,
) -> None:
    conversation, _ = setup_conversation(session, channel="whatsapp")
    session.add(
        Message(
            conversation_id=conversation.id,
            sender_type="ai",
            message_type="text",
            content="رد سابق",
            message_status="queued",
        )
    )
    telegram, _ = setup_conversation(session, channel="telegram")
    session.add(
        Message(
            conversation_id=telegram.id,
            sender_type="human",
            message_type="text",
            content="رد تليجرام",
            message_status="queued",
        )
    )
    session.add(
        Message(
            conversation_id=telegram.id,
            sender_type="human",
            message_type="text",
            content="رد قيد الإرسال",
            message_status="sending",
        )
    )
    website, _ = setup_conversation(session, channel="website")
    session.add(
        Message(
            conversation_id=website.id,
            sender_type="ai",
            message_type="text",
            content="رد ويب",
            message_status="sent",
        )
    )
    session.commit()

    failed = fail_interrupted_queued_messages(session)

    assert failed == 3
    for content in ("رد سابق", "رد تليجرام", "رد قيد الإرسال"):
        message = session.execute(
            select(Message).where(Message.content == content)
        ).scalar_one()
        assert message.message_status == "failed"
        assert message.delivery_error == "interrupted"
    website_message = session.execute(
        select(Message).where(Message.content == "رد ويب")
    ).scalar_one()
    assert website_message.message_status == "sent"


def test_startup_maintenance_recovers_jobs_and_messages(
    session: Session,
) -> None:
    conversation, _ = setup_conversation(session, channel="whatsapp")
    batch = take_next_job(session)
    assert batch is not None
    batch.jobs[0].error = None
    session.commit()
    session.add(
        Message(
            conversation_id=conversation.id,
            sender_type="ai",
            message_type="text",
            content="رد معلق",
            message_status="queued",
        )
    )
    session.commit()

    jobs, messages = startup_maintenance(
        session,
        backend=Settings(_env_file=None, ai_job_max_attempts=3),
    )

    assert jobs == 1
    assert messages == 1
    job = session.execute(select(AiJob)).scalar_one()
    assert job.status == "pending"
    message = session.execute(
        select(Message).where(Message.content == "رد معلق")
    ).scalar_one()
    assert message.message_status == "failed"


def test_worker_readiness_names_missing_settings() -> None:
    missing = missing_worker_settings(
        Settings(_env_file=None),
        AISettings(_env_file=None),
    )
    assert "AI_JOB_MAX_ATTEMPTS" in missing
    assert "BUSINESS_HOURS_TEXT" in missing
    assert "OPENROUTER_API_KEY" in missing
    assert "HISTORY_MESSAGE_LIMIT" in missing
    assert "LLM_MAX_TOOL_ROUNDS" in missing


def test_worker_readiness_is_ready_with_all_settings() -> None:
    backend = Settings(
        _env_file=None,
        auto_resolve_hours=24,
        reopen_window_hours=48,
        business_hours_text="من 10 صباحًا إلى 6 مساءً",
        ai_job_max_attempts=3,
    )
    ai = AISettings(
        _env_file=None,
        openrouter_api_key="test-key",
        openrouter_base_url="https://example.com/api/v1",
        openrouter_model="test-model",
        llm_timeout_seconds=30,
        llm_max_calls_per_day=40,
        llm_max_tool_rounds=4,
        history_message_limit=12,
    )
    assert missing_worker_settings(backend, ai) == []
