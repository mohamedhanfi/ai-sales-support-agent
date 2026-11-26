"""Conversation detail endpoint tests (F-02).

The detail endpoint used to raise ``AttributeError`` as soon as a conversation
had one AI run, because ``AiRun.blocked_reason`` was referenced by the schema
but missing from the model and the table. This test pins the column and the
endpoint response together.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api.auth import get_current_user
from backend.api.conversations import get_session, router
from database.models import AiRun, Base, Conversation, Customer, Message, User
from database.session import create_db_engine, get_session_factory


@pytest.fixture()
def client(tmp_path) -> Iterator[tuple[TestClient, int]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'api.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        user = User(
            name="Owner",
            email="owner@example.com",
            password_hash="x",
            role="owner",
        )
        customer = Customer(display_name="Test Customer")
        session.add_all([user, customer])
        session.flush()

        conversation = Conversation(customer_id=customer.id, channel="website")
        session.add(conversation)
        session.flush()

        message = Message(
            conversation_id=conversation.id,
            sender_type="customer",
            content="الشحن بكام؟",
        )
        session.add(message)
        session.flush()

        session.add(
            AiRun(
                conversation_id=conversation.id,
                trigger_message_id=message.id,
                status="blocked",
                blocked_reason="price_not_grounded",
                error="price_not_grounded",
            )
        )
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


def test_conversation_detail_returns_200_with_a_blocked_ai_run(
    client: tuple[TestClient, int],
) -> None:
    test_client, conversation_id = client

    response = test_client.get(f"/api/conversations/{conversation_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["ai_runs"][0]["status"] == "blocked"
    assert body["ai_runs"][0]["blocked_reason"] == "price_not_grounded"
