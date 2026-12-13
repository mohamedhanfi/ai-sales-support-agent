"""Internal staff notes: saved for staff, never delivered to the customer.

Pins the privacy contract from the inbox Phase B work:
- a note is stored with ``is_internal=True`` and appears in the staff timeline;
- the widget poll never returns it;
- the conversation list preview never becomes a note;
- the generic message-create path cannot mint internal rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api import auth as auth_api
from backend.api import chat as chat_api
from backend.api import conversations as conversations_api
from backend.api.auth import get_current_user
from backend.api.auth import router as auth_router
from backend.api.chat import router as chat_router
from backend.api.conversations import router as conversations_router
from database.models import Base, Conversation, Customer, Message, User
from database.session import create_db_engine, get_session_factory

NOTE_TEXT = "ملاحظة داخلية: العميل اتصل وطلب تأجيل."
SEEDED_CONVERSATION_VALUE = "notes-test-conversation-key"


@pytest.fixture()
def flow(tmp_path) -> Iterator[dict[str, Any]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'notes.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        user = User(
            name="Agent",
            email="agent@example.com",
            password_hash="x",
            role="owner",
        )
        customer = Customer(display_name="Guest")
        session.add_all([user, customer])
        session.flush()

        # Seed the website conversation directly instead of POSTing
        # /chat/sessions: the per-IP session limiter is process-global and
        # shared with other tests in the full-suite run.
        conversation = Conversation(
            customer_id=customer.id,
            channel="website",
            public_token=SEEDED_CONVERSATION_VALUE,
            status="AI_HANDLING",
        )
        session.add(conversation)
        session.flush()
        session.add(
            Message(
                conversation_id=conversation.id,
                sender_type="customer",
                content="عايز أعرف الشحن",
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
    app.include_router(chat_router, prefix="/api")
    app.include_router(conversations_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.dependency_overrides[chat_api.get_session] = override_session
    app.dependency_overrides[conversations_api.get_session] = override_session
    app.dependency_overrides[auth_api.get_db_session] = override_session
    app.dependency_overrides[get_current_user] = override_user

    with TestClient(app) as client:
        yield {
            "client": client,
            "factory": factory,
            "user_id": user_id,
            "token": SEEDED_CONVERSATION_VALUE,
            "conversation_id": conversation_id,
        }

    engine.dispose()


def _poll(client: TestClient, token: str) -> list[dict[str, Any]]:
    response = client.get(
        "/api/chat/messages", headers={"X-Chat-Token": token}
    )
    assert response.status_code == 200
    return response.json()["messages"]


def test_internal_note_reaches_staff_but_not_the_widget(flow: dict[str, Any]) -> None:
    client: TestClient = flow["client"]
    token, conversation_id = flow["token"], flow["conversation_id"]

    note = client.post(
        f"/api/conversations/{conversation_id}/internal-notes",
        json={"content": NOTE_TEXT},
    )
    assert note.status_code == 201
    assert note.json()["is_internal"] is True
    assert note.json()["sender_type"] == "human"

    staff_messages = client.get(f"/api/conversations/{conversation_id}/messages")
    assert staff_messages.status_code == 200
    contents = [m["content"] for m in staff_messages.json()]
    assert NOTE_TEXT in contents

    detail = client.get(f"/api/conversations/{conversation_id}")
    assert detail.status_code == 200
    assert detail.json()["customer_conversation_count"] == 1

    widget_contents = [m["content"] for m in _poll(client, token)]
    assert NOTE_TEXT not in widget_contents

    listing = client.get("/api/conversations")
    assert listing.status_code == 200
    previews = [row["last_message_preview"] for row in listing.json()]
    assert NOTE_TEXT not in previews


def test_internal_note_rejects_blank_content(flow: dict[str, Any]) -> None:
    client: TestClient = flow["client"]
    conversation_id = flow["conversation_id"]

    response = client.post(
        f"/api/conversations/{conversation_id}/internal-notes",
        json={"content": "   "},
    )
    assert response.status_code == 422


def test_generic_create_cannot_mint_internal_messages(flow: dict[str, Any]) -> None:
    client: TestClient = flow["client"]
    token, conversation_id = flow["token"], flow["conversation_id"]

    created = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={
            "sender_type": "human",
            "content": "رد ظاهر للعميل",
            "is_internal": True,
        },
    )
    assert created.status_code == 201
    assert created.json()["is_internal"] is False

    widget_contents = [m["content"] for m in _poll(client, token)]
    assert "رد ظاهر للعميل" in widget_contents


def test_staff_directory_lists_users(flow: dict[str, Any]) -> None:
    client: TestClient = flow["client"]

    response = client.get("/api/auth/users")
    assert response.status_code == 200
    emails = [row["email"] for row in response.json()]
    assert emails == ["agent@example.com"]
