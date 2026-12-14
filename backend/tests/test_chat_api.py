"""Website chat endpoints (SID 7.2) and the reopen window (SID 4.2/4.4).

The widget sends its token in ``X-Chat-Token`` on every request (never in the
URL). When the conversation auto-resolves after inactivity, a message inside
``REOPEN_WINDOW_HOURS`` must reopen that same conversation (same memory); a
message after the window must start a new conversation and hand its token back.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api import chat as chat_api
from backend.api.chat import router
from database.models import AiJob, Base, Conversation, Customer, Message
from database.models.base import utcnow
from database.session import create_db_engine, get_session_factory

MESSAGES = "/api/chat/messages"


def headers(token: str) -> dict[str, str]:
    return {"X-Chat-Token": token}


@pytest.fixture()
def client(tmp_path, monkeypatch) -> Iterator[tuple[TestClient, Session]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'chat.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[chat_api.get_session] = override_session

    monkeypatch.setattr(chat_api.settings, "reopen_window_hours", 24)

    with factory() as session:
        with TestClient(app) as test_client:
            yield test_client, session

    engine.dispose()


def _conversation(
    session: Session,
    *,
    status: str = "AI_HANDLING",
    resolved_hours_ago: float | None = None,
) -> Conversation:
    customer = Customer(display_name="Returning Customer")
    session.add(customer)
    session.flush()
    conversation = Conversation(
        customer_id=customer.id,
        channel="website",
        public_token=f"token-{customer.id:04d}-website-session",
        status=status,
    )
    if resolved_hours_ago is not None:
        conversation.resolved_at = utcnow() - timedelta(hours=resolved_hours_ago)
        conversation.last_customer_message_at = (
            utcnow() - timedelta(hours=resolved_hours_ago)
        )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return conversation


def _send(test_client: TestClient, token: str, text: str):
    return test_client.post(MESSAGES, json={"content": text}, headers=headers(token))


def test_create_session_returns_token_and_ai_handling(
    client: tuple[TestClient, Session],
) -> None:
    test_client, session = client

    response = test_client.post("/api/chat/sessions", json={"display_name": "Guest"})

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["session_token"]
    assert body["conversation_id"]

    conversation = session.get(Conversation, body["conversation_id"])
    assert conversation is not None
    assert conversation.status == "AI_HANDLING"
    assert conversation.channel == "website"
    assert conversation.public_token == body["session_token"]


def test_message_is_saved_and_queues_a_job(client: tuple[TestClient, Session]) -> None:
    test_client, session = client
    conversation = _conversation(session)

    response = _send(test_client, conversation.public_token, "عايز بروتين")

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["session_token"] is None
    session.expire_all()
    message = session.query(Message).filter_by(conversation_id=conversation.id).one()
    assert message.content == "عايز بروتين"
    assert message.sender_type == "customer"
    assert session.query(AiJob).filter_by(conversation_id=conversation.id).count() == 1


@pytest.mark.parametrize("status", ["NEEDS_ATTENTION", "HUMAN_HANDLING"])
def test_handed_off_conversation_stores_the_message_but_queues_no_ai_job(
    client: tuple[TestClient, Session],
    status: str,
) -> None:
    test_client, session = client
    conversation = _conversation(session, status=status)

    response = _send(test_client, conversation.public_token, "متابعة مع الموظف")

    assert response.status_code == 201
    session.expire_all()
    message = session.query(Message).filter_by(conversation_id=conversation.id).one()
    assert message.content == "متابعة مع الموظف"
    assert session.query(AiJob).filter_by(conversation_id=conversation.id).count() == 0

    # Sending a customer follow-up does not change the handoff state.
    stored = session.get(Conversation, conversation.id)
    assert stored is not None
    assert stored.status == status


def test_missing_token_is_rejected(client: tuple[TestClient, Session]) -> None:
    test_client, _ = client

    response = test_client.get(MESSAGES)

    assert response.status_code == 422


def test_unknown_token_is_unauthorized(client: tuple[TestClient, Session]) -> None:
    test_client, _ = client

    response = test_client.get(MESSAGES, headers=headers("unknown-token-value"))

    assert response.status_code == 401


def test_staff_cookie_does_not_authorize_chat(
    client: tuple[TestClient, Session],
) -> None:
    test_client, _ = client
    test_client.cookies.set("session", "forged-staff-cookie")

    response = test_client.get(MESSAGES)

    assert response.status_code == 422


def test_token_cannot_read_another_session(
    client: tuple[TestClient, Session],
) -> None:
    test_client, session = client
    first = _conversation(session)
    second = _conversation(session)
    _send(test_client, first.public_token, "رسالة المحادثة الأولى")

    response = test_client.get(MESSAGES, headers=headers(second.public_token))

    assert response.status_code == 200
    assert response.json()["messages"] == []


def test_system_messages_are_not_exposed(client: tuple[TestClient, Session]) -> None:
    test_client, session = client
    conversation = _conversation(session)
    session.add(
        Message(
            conversation_id=conversation.id,
            sender_type="system",
            content="تم تحويل المحادثة لموظف",
        )
    )
    session.add(
        Message(
            conversation_id=conversation.id,
            sender_type="ai",
            content="أهلاً بيك",
        )
    )
    session.commit()

    response = test_client.get(MESSAGES, headers=headers(conversation.public_token))

    contents = [message["content"] for message in response.json()["messages"]]
    assert contents == ["أهلاً بيك"]


def test_poll_reports_expired_after_the_reopen_window(
    client: tuple[TestClient, Session],
) -> None:
    test_client, session = client
    conversation = _conversation(session, status="RESOLVED", resolved_hours_ago=25)

    response = test_client.get(MESSAGES, headers=headers(conversation.public_token))

    assert response.status_code == 200
    assert response.json()["status"] == "RESOLVED"
    assert response.json()["expired"] is True


def test_poll_is_not_expired_inside_the_reopen_window(
    client: tuple[TestClient, Session],
) -> None:
    test_client, session = client
    conversation = _conversation(session, status="RESOLVED", resolved_hours_ago=1)

    response = test_client.get(MESSAGES, headers=headers(conversation.public_token))

    assert response.status_code == 200
    assert response.json()["expired"] is False


def test_resolved_inside_window_reopens_the_same_conversation(
    client: tuple[TestClient, Session],
) -> None:
    test_client, session = client
    conversation = _conversation(session, status="RESOLVED", resolved_hours_ago=1)
    conversation_id = conversation.id
    token = conversation.public_token

    response = _send(test_client, token, "رجعت تاني")

    assert response.status_code == 201
    assert response.json()["session_token"] is None
    session.expire_all()
    reopened = session.get(Conversation, conversation_id)
    assert reopened is not None
    assert reopened.status == "AI_HANDLING"
    assert reopened.resolved_at is None
    assert session.query(Conversation).count() == 1


def test_resolved_after_window_starts_a_new_conversation(
    client: tuple[TestClient, Session],
) -> None:
    test_client, session = client
    conversation = _conversation(session, status="RESOLVED", resolved_hours_ago=25)
    old_id = conversation.id
    old_token = conversation.public_token

    response = _send(test_client, old_token, "أهلاً، استفسار جديد")

    assert response.status_code == 201
    new_token = response.json()["session_token"]
    assert new_token
    assert new_token != old_token

    session.expire_all()
    old = session.get(Conversation, old_id)
    assert old is not None
    assert old.status == "RESOLVED"

    new = session.query(Conversation).filter_by(public_token=new_token).one()
    assert new.id != old_id
    assert new.status == "AI_HANDLING"
    assert new.customer_id == old.customer_id

    # The new conversation is the one that received the message.
    message = session.query(Message).filter_by(conversation_id=new.id).one()
    assert message.content == "أهلاً، استفسار جديد"
