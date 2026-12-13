"""Phase 5 chat limits (SID 7.2): message length, per-IP sessions, hourly rate.

The limits live in ``backend.api.chat`` as module constants read from settings
at import time, so the tests patch those constants instead of the environment.
The per-IP counter is process-wide, so every test starts from a clean bucket.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.api import chat as chat_api
from backend.api.chat import router
from database.models import AiJob, Base, Conversation, Customer, Message
from database.models.base import utcnow
from database.session import create_db_engine, get_session_factory

SESSIONS = "/api/chat/sessions"
MESSAGES = "/api/chat/messages"


def headers(token: str) -> dict[str, str]:
    return {"X-Chat-Token": token}


@pytest.fixture()
def limits(tmp_path, monkeypatch) -> Iterator[dict[str, object]]:
    """A chat app with small, deterministic limits and empty IP counters."""

    engine = create_db_engine(f"sqlite:///{tmp_path / 'limits.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[chat_api.get_session] = override_session

    monkeypatch.setattr(chat_api, "_MAX_MESSAGE_CHARS", 20)
    monkeypatch.setattr(chat_api, "_MAX_MESSAGES_PER_HOUR", 3)
    monkeypatch.setattr(chat_api, "_MAX_SESSIONS_PER_IP_PER_HOUR", 2)
    monkeypatch.setattr(chat_api.settings, "reopen_window_hours", 24)
    monkeypatch.setattr(chat_api, "_ip_session_counts", {})

    with factory() as session:
        with TestClient(app) as client:
            yield {"client": client, "session": session, "app": app}

    engine.dispose()


def _client_for_ip(app: FastAPI, ip: str) -> TestClient:
    return TestClient(app, client=(ip, 50000))


def _new_session(client: TestClient) -> str:
    response = client.post(SESSIONS, json={"display_name": "Guest"})
    assert response.status_code == 201
    return response.json()["session_token"]


def _send(client: TestClient, token: str, text: str):
    return client.post(MESSAGES, json={"content": text}, headers=headers(token))


def _conversation(session: Session) -> Conversation:
    customer = Customer(display_name="Rate Limited")
    session.add(customer)
    session.flush()
    conversation = Conversation(
        customer_id=customer.id,
        channel="website",
        public_token=f"token-{customer.id:04d}-website-session",
        status="AI_HANDLING",
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return conversation


def _count(session: Session, model: type) -> int:
    session.expire_all()
    return session.execute(select(func.count()).select_from(model)).scalar_one()


# ── message length ───────────────────────────────────────────────────


def test_message_over_the_character_limit_is_rejected(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    token = _new_session(client)

    response = _send(client, token, "x" * 21)

    assert response.status_code == 422
    assert response.json()["detail"] == "message too long"
    assert _count(session, Message) == 0
    assert _count(session, AiJob) == 0


def test_message_at_the_character_limit_is_accepted(limits) -> None:
    client: TestClient = limits["client"]
    token = _new_session(client)

    response = _send(client, token, "x" * 20)

    assert response.status_code == 201
    assert response.json()["content"] == "x" * 20


def test_whitespace_only_message_is_rejected(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    token = _new_session(client)

    response = _send(client, token, "   ")

    assert response.status_code == 422
    assert response.json()["detail"] == "message is empty"
    assert _count(session, Message) == 0


def test_length_is_measured_after_trimming(limits) -> None:
    client: TestClient = limits["client"]
    token = _new_session(client)

    response = _send(client, token, "  " + "x" * 20 + "  ")

    assert response.status_code == 201
    assert response.json()["content"] == "x" * 20


# ── session creation per IP ──────────────────────────────────────────


def test_session_creation_over_the_ip_limit_is_rejected(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]

    assert client.post(SESSIONS, json={}).status_code == 201
    assert client.post(SESSIONS, json={}).status_code == 201
    blocked = client.post(SESSIONS, json={})

    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "too many sessions from this IP"
    assert _count(session, Conversation) == 2


def test_session_limit_is_counted_per_ip(limits) -> None:
    app: FastAPI = limits["app"]

    with _client_for_ip(app, "192.0.2.10") as first:
        assert first.post(SESSIONS, json={}).status_code == 201
        assert first.post(SESSIONS, json={}).status_code == 201
        assert first.post(SESSIONS, json={}).status_code == 429

        # A different visitor behind a different IP is unaffected.
        with _client_for_ip(app, "192.0.2.11") as second:
            assert second.post(SESSIONS, json={}).status_code == 201
            assert second.post(SESSIONS, json={}).status_code == 201
            assert second.post(SESSIONS, json={}).status_code == 429


def test_session_creations_older_than_an_hour_do_not_count(limits) -> None:
    client: TestClient = limits["client"]
    counts: dict[str, list] = chat_api._ip_session_counts

    assert client.post(SESSIONS, json={}).status_code == 201
    assert client.post(SESSIONS, json={}).status_code == 201
    assert client.post(SESSIONS, json={}).status_code == 429

    stale = utcnow() - timedelta(hours=2)
    for ip in counts:
        counts[ip] = [stale, stale]

    assert client.post(SESSIONS, json={}).status_code == 201


# ── hourly message rate ──────────────────────────────────────────────


def test_messages_over_the_hourly_limit_are_rejected(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    token = _new_session(client)

    for index in range(3):
        assert _send(client, token, f"msg {index}").status_code == 201
    blocked = _send(client, token, "one too many")

    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "too many messages"
    assert _count(session, Message) == 3


def test_message_rate_limit_is_per_conversation(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    busy = _new_session(client)
    for index in range(3):
        assert _send(client, busy, f"msg {index}").status_code == 201
    assert _send(client, busy, "blocked").status_code == 429

    other = _conversation(session)
    assert _send(client, other.public_token, "fresh conversation").status_code == 201


def test_messages_older_than_an_hour_do_not_count(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    conversation = _conversation(session)
    for index in range(3):
        session.add(
            Message(
                conversation_id=conversation.id,
                sender_type="customer",
                message_type="text",
                content=f"old {index}",
                message_status="received",
                created_at=utcnow() - timedelta(hours=2),
            )
        )
    session.commit()

    response = _send(client, conversation.public_token, "still allowed")

    assert response.status_code == 201


def test_ai_and_staff_replies_do_not_consume_the_customer_quota(limits) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    conversation = _conversation(session)
    for index in range(5):
        session.add(
            Message(
                conversation_id=conversation.id,
                sender_type="ai" if index % 2 else "human",
                message_type="text",
                content=f"reply {index}",
                message_status="sent",
            )
        )
    session.commit()

    assert _send(client, conversation.public_token, "customer turn").status_code == 201


# ── traffic inside the limits ────────────────────────────────────────


def test_requests_inside_the_limits_work_normally(limits, monkeypatch) -> None:
    client: TestClient = limits["client"]
    session: Session = limits["session"]
    monkeypatch.setattr(chat_api, "_MAX_MESSAGE_CHARS", 2000)
    monkeypatch.setattr(chat_api, "_MAX_MESSAGES_PER_HOUR", 30)
    monkeypatch.setattr(chat_api, "_MAX_SESSIONS_PER_IP_PER_HOUR", 10)

    token = _new_session(client)
    for index in range(5):
        response = _send(client, token, f"سؤال رقم {index}")
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"

    poll = client.get(MESSAGES, headers=headers(token))
    assert poll.status_code == 200
    assert len(poll.json()["messages"]) == 5
    assert _count(session, AiJob) == 5