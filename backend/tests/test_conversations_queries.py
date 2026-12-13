"""Inbox list/detail queries: correctness after the over-fetching fix.

The list endpoint now uses aggregate subqueries instead of eager-loading every
message and handoff. These tests pin the values it must still return.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api.auth import get_current_user
from backend.api.conversations import get_session, router
from backend.core.config import settings
from database.models import (
    AiRun,
    Base,
    Conversation,
    Customer,
    HandoffEvent,
    Message,
    User,
)
from database.models.base import utcnow
from database.session import create_db_engine, get_session_factory


@pytest.fixture()
def client(tmp_path) -> Iterator[tuple[TestClient, dict[str, int]]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'inbox.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)
    now = utcnow()

    with factory() as session:
        user = User(
            name="Owner",
            email="owner@example.com",
            password_hash="x",
            role="owner",
        )
        mona = Customer(display_name="Mona Customer")
        ali = Customer(display_name="Ali Customer")
        session.add_all([user, mona, ali])
        session.flush()

        active = Conversation(
            customer_id=mona.id,
            channel="website",
            status="NEEDS_ATTENTION",
            priority="URGENT",
            updated_at=now,
        )
        empty = Conversation(
            customer_id=ali.id,
            channel="telegram",
            status="AI_HANDLING",
            updated_at=now - timedelta(hours=1),
        )
        session.add_all([active, empty])
        session.flush()

        messages = [
            Message(
                conversation_id=active.id,
                sender_type="customer",
                content=content,
            )
            for content in ("one", "two", "three")
        ]
        session.add_all(messages)
        session.flush()

        session.add(
            HandoffEvent(
                conversation_id=active.id,
                reason="complaint",
                priority="URGENT",
                triggered_by="ai",
            )
        )
        for index in range(12):
            session.add(
                AiRun(
                    conversation_id=active.id,
                    trigger_message_id=messages[-1].id,
                    status="ok",
                    created_at=now + timedelta(minutes=index),
                )
            )
        session.commit()

        ids = {
            "active": active.id,
            "empty": empty.id,
            "latest_run": None,
        }

    with factory() as session:
        ids["latest_run"] = session.query(AiRun).order_by(AiRun.id.desc()).first().id

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1,
        name="Owner",
        email="owner@example.com",
        password_hash="x",
        role="owner",
    )

    with TestClient(app) as test_client:
        yield test_client, ids

    engine.dispose()


def test_list_returns_last_message_count_and_handoff(
    client: tuple[TestClient, dict[str, int]],
) -> None:
    test_client, ids = client

    response = test_client.get("/api/conversations")

    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()}
    assert list(items) == [ids["active"], ids["empty"]]

    active = items[ids["active"]]
    assert active["message_count"] == 3
    assert active["last_message_preview"] == "three"
    assert active["handoff_reason"] == "complaint"
    assert active["status"] == "NEEDS_ATTENTION"

    empty = items[ids["empty"]]
    assert empty["message_count"] == 0
    assert empty["last_message_preview"] is None
    assert empty["handoff_reason"] is None


def test_list_filters_by_status_and_customer_name(
    client: tuple[TestClient, dict[str, int]],
) -> None:
    test_client, ids = client

    by_status = test_client.get("/api/conversations", params={"status": "AI_HANDLING"})
    assert [item["id"] for item in by_status.json()] == [ids["empty"]]

    by_search = test_client.get("/api/conversations", params={"search": "Mona"})
    assert [item["id"] for item in by_search.json()] == [ids["active"]]


def test_detail_returns_only_the_ten_newest_ai_runs(
    client: tuple[TestClient, dict[str, int]],
) -> None:
    test_client, ids = client

    response = test_client.get(f"/api/conversations/{ids['active']}")

    assert response.status_code == 200
    body = response.json()
    assert body["handoff_reason"] == "complaint"
    assert len(body["ai_runs"]) == 10
    assert body["ai_runs"][0]["id"] == ids["latest_run"]


def test_messages_are_returned_in_chronological_order(
    client: tuple[TestClient, dict[str, int]],
) -> None:
    test_client, ids = client

    response = test_client.get(f"/api/conversations/{ids['active']}/messages")

    assert response.status_code == 200
    assert [message["content"] for message in response.json()] == [
        "one",
        "two",
        "three",
    ]


def test_create_conversation_requires_a_staff_session(monkeypatch) -> None:
    monkeypatch.setattr(settings, "session_secret", "test-session-secret")
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = lambda: None
    client = TestClient(app)

    response = client.post(
        "/api/conversations",
        json={"customer_id": 1, "channel": "website"},
    )

    assert response.status_code == 401
