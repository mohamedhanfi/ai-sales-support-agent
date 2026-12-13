"""Telegram delivery from the Inbox (unified handoff).

These tests pin the business rule: staff reply from the dashboard and the
message reaches the customer on the original channel. A send failure must not
fail the reply or the conversation; it is stored on the message and raises a
staff alert.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import backend.channels.telegram as telegram_channel
from backend.api.auth import get_current_user
from backend.api.conversations import get_session, router
from database.models import Base, Conversation, Customer, User
from database.session import create_db_engine, get_session_factory

CHAT_ID = 4242


@pytest.fixture()
def client(tmp_path) -> Iterator[tuple[TestClient, int]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'telegram.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        user = User(
            name="Owner",
            email="owner@example.com",
            password_hash="x",
            role="owner",
        )
        customer = Customer(
            display_name="Telegram Customer",
            external_customer_id="telegram:42",
        )
        session.add_all([user, customer])
        session.flush()

        conversation = Conversation(
            customer_id=customer.id,
            channel="telegram",
            external_conversation_id=str(CHAT_ID),
            status="AI_HANDLING",
        )
        session.add(conversation)
        session.commit()
        user_id = user.id
        conversation_id = conversation.id

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    def override_user() -> User:
        with factory() as session:
            return session.get(User, user_id)

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_current_user] = override_user

    with TestClient(app) as test_client:
        yield test_client, conversation_id

    engine.dispose()


def _allow_telegram(monkeypatch) -> None:
    monkeypatch.setattr(
        telegram_channel,
        "settings",
        SimpleNamespace(telegram_bot_token="test-token"),
    )


def _reply(test_client: TestClient, conversation_id: int) -> dict:
    response = test_client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={
            "sender_type": "human",
            "message_type": "text",
            "content": "المنتج ده مناسب لاستخدامك.",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_human_reply_is_delivered_to_telegram(
    client: tuple[TestClient, int],
    monkeypatch,
) -> None:
    test_client, conversation_id = client
    sent: list[tuple[int, str]] = []
    _allow_telegram(monkeypatch)
    monkeypatch.setattr(
        telegram_channel,
        "_send_telegram_message_sync",
        lambda chat_id, text: sent.append((chat_id, text)) or {"ok": True},
    )

    body = _reply(test_client, conversation_id)

    assert body["message_status"] == "sent"
    assert body["delivery_error"] is None
    assert sent == [(CHAT_ID, "المنتج ده مناسب لاستخدامك.")]

    detail = test_client.get(f"/api/conversations/{conversation_id}").json()
    assert detail["status"] == "HUMAN_HANDLING"
    assert detail["assigned_user_id"] is not None


def test_reply_retries_before_succeeding(
    client: tuple[TestClient, int],
    monkeypatch,
) -> None:
    test_client, conversation_id = client
    _allow_telegram(monkeypatch)
    monkeypatch.setattr(telegram_channel, "DELIVERY_RETRY_SECONDS", (0.0,))

    attempts: list[str] = []

    def flaky_send(chat_id, text):
        attempts.append(text)
        if len(attempts) == 1:
            raise RuntimeError("temporary network error")
        return {"ok": True}

    monkeypatch.setattr(
        telegram_channel, "_send_telegram_message_sync", flaky_send
    )

    body = _reply(test_client, conversation_id)

    assert body["message_status"] == "sent"
    assert len(attempts) == 2


def test_delivery_failure_is_saved_and_flags_the_inbox(
    client: tuple[TestClient, int],
    monkeypatch,
) -> None:
    test_client, conversation_id = client
    _allow_telegram(monkeypatch)
    monkeypatch.setattr(telegram_channel, "DELIVERY_RETRY_SECONDS", ())

    def fail_send(chat_id, text):
        raise RuntimeError("telegram is down")

    monkeypatch.setattr(
        telegram_channel, "_send_telegram_message_sync", fail_send
    )

    body = _reply(test_client, conversation_id)

    assert body["message_status"] == "failed"
    assert "telegram is down" in (body["delivery_error"] or "")

    detail = test_client.get(f"/api/conversations/{conversation_id}").json()
    assert detail["status"] == "NEEDS_ATTENTION"
    assert detail["handoff_reason"] == "system_error"
