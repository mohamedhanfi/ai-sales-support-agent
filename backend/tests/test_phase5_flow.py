"""Phase 5 end-to-end flow: widget, AI worker, handoff and staff reply.

These tests join the pieces that were built separately: the public chat API,
the queue worker, and the staff conversation API. They pin the Phase 5
acceptance criteria (SID 7.2 and the Phase 5 section):

- a customer message goes through the worker and the AI reply is visible to
  the widget by polling;
- a handoff reaches the staff API and a human reply is visible to the widget;
- a widget token is rejected by staff endpoints.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.config import AISettings
from ai.contract import GenerateReplyResult
from backend.api import chat as chat_api
from backend.api import conversations as conversations_api
from backend.api.auth import get_current_user
from backend.api.chat import router as chat_router
from backend.api.conversations import router as conversations_router
from backend.conversations.jobs import take_next_job
from backend.conversations.worker import process_batch
from backend.core.config import settings
from database.models import AiJob, Base, Message, User
from database.session import create_db_engine, get_session_factory

MESSAGES = "/api/chat/messages"


def headers(token: str) -> dict[str, str]:
    return {"X-Chat-Token": token}


def ai_settings() -> AISettings:
    return AISettings(history_message_limit=10)


def start_session(client: TestClient) -> dict[str, Any]:
    response = client.post("/api/chat/sessions", json={"display_name": "Guest"})
    assert response.status_code == 201
    return response.json()


def send_customer_message(
    client: TestClient, token: str, text: str
) -> dict[str, Any]:
    response = client.post(
        MESSAGES, json={"content": text}, headers=headers(token)
    )
    assert response.status_code == 201
    return response.json()


def run_worker(factory, generate) -> Any:
    """Process the queued job with an injected agent result."""

    with factory() as session:
        batch = take_next_job(session)
        assert batch is not None
        return process_batch(
            session,
            batch,
            generate=generate,
            settings=ai_settings(),
        )


def reply(text: str) -> GenerateReplyResult:
    return GenerateReplyResult(
        action="reply",
        text=text,
        language="ar",
        model="test-model",
    )


def handoff(text: str, reason: str) -> GenerateReplyResult:
    return GenerateReplyResult(
        action="handoff",
        text=text,
        language="ar",
        handoff_reason=reason,
        model="test-model",
    )


@pytest.fixture()
def flow(tmp_path) -> Iterator[dict[str, Any]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'phase5.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        user = User(
            name="Agent",
            email="agent@example.com",
            password_hash="x",
            role="owner",
        )
        session.add(user)
        session.commit()
        user_id = user.id

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    def override_user() -> User:
        with factory() as session:
            return session.get(User, user_id)

    app = FastAPI()
    app.include_router(chat_router, prefix="/api")
    app.include_router(conversations_router, prefix="/api")
    app.dependency_overrides[chat_api.get_session] = override_session
    app.dependency_overrides[conversations_api.get_session] = override_session
    app.dependency_overrides[get_current_user] = override_user

    with TestClient(app) as client:
        yield {"client": client, "factory": factory, "user_id": user_id}

    engine.dispose()


def test_ai_reply_reaches_the_widget(flow: dict[str, Any]) -> None:
    client: TestClient = flow["client"]
    session = start_session(client)
    token = session["session_token"]
    send_customer_message(client, token, "عندكم واي بروتين؟")

    outcome = run_worker(
        flow["factory"],
        lambda request, **kwargs: reply("عندنا واي بروتين من ريد ريكس."),
    )
    assert outcome.reply_saved is True

    poll = client.get(MESSAGES, headers=headers(token))
    assert poll.status_code == 200
    assert [m["sender_type"] for m in poll.json()["messages"]] == [
        "customer",
        "ai",
    ]
    contents = [m["content"] for m in poll.json()["messages"]]
    assert "عندكم واي بروتين؟" in contents
    assert "عندنا واي بروتين من ريد ريكس." in contents


def test_handoff_and_staff_reply_reach_the_widget(flow: dict[str, Any]) -> None:
    client: TestClient = flow["client"]
    session = start_session(client)
    conversation_id = session["conversation_id"]
    token = session["session_token"]
    send_customer_message(client, token, "عايز ألغي الأوردر")

    outcome = run_worker(
        flow["factory"],
        lambda request, **kwargs: handoff(
            "هحولك لموظف يساعدك.", "needs_authority"
        ),
    )
    assert outcome.handoff_reason == "needs_authority"

    detail = client.get(f"/api/conversations/{conversation_id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "NEEDS_ATTENTION"
    assert detail.json()["handoff_reason"] == "needs_authority"

    human_text = "أهلاً، أنا الموظف. هساعدك في إلغاء الأوردر."
    human = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"sender_type": "human", "content": human_text},
    )
    assert human.status_code == 201

    detail = client.get(f"/api/conversations/{conversation_id}")
    assert detail.json()["status"] == "HUMAN_HANDLING"

    poll = client.get(MESSAGES, headers=headers(token))
    assert poll.status_code == 200
    assert [m["sender_type"] for m in poll.json()["messages"]] == [
        "customer",
        "ai",
        "human",
    ]
    contents = [m["content"] for m in poll.json()["messages"]]
    assert "هحولك لموظف يساعدك." in contents
    assert human_text in contents


def test_staff_api_rejects_a_widget_token(
    tmp_path, monkeypatch
) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'permissions.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(conversations_router, prefix="/api")
    app.dependency_overrides[conversations_api.get_session] = override_session
    monkeypatch.setattr(settings, "session_secret", "test-secret")

    with TestClient(app) as client:
        listing = client.get(
            "/api/conversations", headers=headers("a-widget-token-value")
        )
        assert listing.status_code == 401

        detail = client.get(
            "/api/conversations/1", headers=headers("a-widget-token-value")
        )
        assert detail.status_code == 401

    engine.dispose()


def test_return_to_ai_answers_the_pending_message_and_new_ones(
    flow: dict[str, Any],
) -> None:
    """Full lifecycle: AI → handoff → human → back to AI, nothing lost."""

    client: TestClient = flow["client"]
    factory = flow["factory"]
    session = start_session(client)
    conversation_id = session["conversation_id"]
    token = session["session_token"]

    send_customer_message(client, token, "عايز ألغي الأوردر")
    outcome = run_worker(
        factory,
        lambda request, **kwargs: handoff("هحولك لموظف.", "needs_authority"),
    )
    assert outcome.handoff_reason == "needs_authority"

    # Follow-up while NEEDS_ATTENTION: stored for staff, but no AI job and no
    # model call. The AI only resumes when staff return the conversation.
    follow_up = send_customer_message(client, token, "لسه موجود؟")
    with factory() as db:
        assert db.execute(
            select(AiJob).where(AiJob.message_id == follow_up["id"])
        ).scalar_one_or_none() is None
        assert take_next_job(db) is None

    assert client.post(
        f"/api/conversations/{conversation_id}/assign",
        json={"user_id": flow["user_id"]},
    ).status_code == 200
    assert client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"sender_type": "human", "content": "أهلاً، هساعدك."},
    ).status_code == 201
    assert client.post(
        f"/api/conversations/{conversation_id}/return-to-ai", json={}
    ).status_code == 200

    # The resume job answers the unanswered follow-up, with history cut at it.
    captured: list = []

    def resume_generate(request, **kwargs):
        captured.append(request.messages)
        return reply("أيوه موجود، تحب أكمل؟")

    outcome = run_worker(factory, resume_generate)
    assert outcome.reply_saved is True
    history = captured[0]
    assert history[-1].sender_type == "customer"
    assert history[-1].text == "لسه موجود؟"
    assert all(m.sender_type != "human" for m in history)

    # A brand-new message after the return is answered too.
    send_customer_message(client, token, "بكام الواي؟")
    outcome = run_worker(factory, lambda request, **kwargs: reply("بـ 1500 جنيه"))
    assert outcome.reply_saved is True

    poll = client.get(MESSAGES, headers=headers(token))
    contents = [m["content"] for m in poll.json()["messages"]]
    assert contents.count("أيوه موجود، تحب أكمل؟") == 1
    assert contents.count("بـ 1500 جنيه") == 1
    assert "مش هيظهر" not in contents
    assert [m["sender_type"] for m in poll.json()["messages"]] == [
        "customer", "ai", "customer", "human", "ai", "customer", "ai",
    ]

    with factory() as db:
        pending = db.execute(
            select(AiJob).where(AiJob.status.in_(("pending", "processing")))
        ).scalars().all()
        assert pending == []
        jobs = db.execute(
            select(AiJob).where(AiJob.message_id == follow_up["id"])
        ).scalars().all()
        # message_id is unique: return-to-ai created exactly one resume job.
        assert len(jobs) == 1
        assert jobs[0].status == "completed"
        assert jobs[0].attempts == 1


def test_return_to_ai_skips_already_answered_messages(
    flow: dict[str, Any],
) -> None:
    client: TestClient = flow["client"]
    factory = flow["factory"]
    session = start_session(client)
    conversation_id = session["conversation_id"]
    token = session["session_token"]

    send_customer_message(client, token, "عندكم واي؟")
    run_worker(factory, lambda request, **kwargs: reply("أيوه عندنا."))
    last = send_customer_message(client, token, "عايز شكوى")
    run_worker(
        factory,
        lambda request, **kwargs: handoff("هحولك لموظف.", "complaint"),
    )

    client.post(
        f"/api/conversations/{conversation_id}/assign",
        json={"user_id": flow["user_id"]},
    )
    client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"sender_type": "human", "content": "اتفضل قول مشكلتك."},
    )
    assert client.post(
        f"/api/conversations/{conversation_id}/return-to-ai", json={}
    ).status_code == 200

    # The last customer message already has a saved AI reply (the handoff
    # text), so no resume job may be created for it.
    with factory() as db:
        jobs = db.execute(
            select(AiJob).where(AiJob.message_id == last["id"])
        ).scalars().all()
        assert len(jobs) == 1
        assert jobs[0].status == "completed"

    send_customer_message(client, token, "تمام شكرا")
    outcome = run_worker(factory, lambda request, **kwargs: reply("العفو!"))
    assert outcome.reply_saved is True

    poll = client.get(MESSAGES, headers=headers(token))
    contents = [m["content"] for m in poll.json()["messages"]]
    assert contents.count("العفو!") == 1


def test_return_to_ai_does_not_duplicate_an_active_job(
    flow: dict[str, Any],
) -> None:
    client: TestClient = flow["client"]
    factory = flow["factory"]
    session = start_session(client)
    conversation_id = session["conversation_id"]
    token = session["session_token"]

    send_customer_message(client, token, "عايز ألغي الأوردر")
    run_worker(
        factory,
        lambda request, **kwargs: handoff("هحولك لموظف.", "needs_authority"),
    )
    follow_up = send_customer_message(client, token, "في حد هنا؟")

    client.post(
        f"/api/conversations/{conversation_id}/assign",
        json={"user_id": flow["user_id"]},
    )
    client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"sender_type": "human", "content": "موجودين، دقيقة."},
    )
    client.post(f"/api/conversations/{conversation_id}/return-to-ai", json={})

    # The follow-up gets exactly one job, created by return-to-ai; no duplicate.
    with factory() as db:
        jobs = db.execute(
            select(AiJob).where(AiJob.message_id == follow_up["id"])
        ).scalars().all()
        assert len(jobs) == 1
        assert jobs[0].status == "pending"

    outcome = run_worker(factory, lambda request, **kwargs: reply("أيوه في حد"))
    assert outcome.reply_saved is True


def test_no_ai_job_or_reply_while_human_handling(
    flow: dict[str, Any],
) -> None:
    client: TestClient = flow["client"]
    factory = flow["factory"]
    session = start_session(client)
    conversation_id = session["conversation_id"]
    token = session["session_token"]

    send_customer_message(client, token, "عايز ألغي الأوردر")
    run_worker(
        factory,
        lambda request, **kwargs: handoff("هحولك لموظف.", "needs_authority"),
    )
    client.post(
        f"/api/conversations/{conversation_id}/assign",
        json={"user_id": flow["user_id"]},
    )

    send_customer_message(client, token, "تمام هستنى")
    with factory() as db:
        assert take_next_job(db) is None
        ai_replies = db.execute(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.sender_type == "ai",
            )
        ).scalars().all()
        # Only the handoff text; nothing new during HUMAN_HANDLING.
        assert [m.content for m in ai_replies] == ["هحولك لموظف."]
