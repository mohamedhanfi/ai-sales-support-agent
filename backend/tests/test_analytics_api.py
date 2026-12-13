"""Staff analytics endpoints over real conversation/AI-run rows."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api import analytics as analytics_api
from backend.api.analytics import router
from backend.api.auth import get_current_user
from database.models import (
    AiRun,
    Base,
    Conversation,
    Customer,
    HandoffEvent,
    Message,
    User,
)
from database.session import create_db_engine, get_session_factory


@pytest.fixture()
def client(tmp_path) -> Iterator[TestClient]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'analytics.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        user = User(name="Owner", email="owner@example.com", password_hash="x", role="owner")
        customer = Customer(display_name="سارة")
        session.add_all([user, customer])
        session.flush()

        waiting = Conversation(
            customer_id=customer.id,
            channel="website",
            status="NEEDS_ATTENTION",
            priority="URGENT",
        )
        done = Conversation(
            customer_id=customer.id,
            channel="website",
            status="RESOLVED",
            priority="NORMAL",
        )
        session.add_all([waiting, done])
        session.flush()

        trigger = Message(
            conversation_id=waiting.id,
            sender_type="customer",
            content="عايز أعرف مقاسات منتج مش في الكتالوج",
        )
        done_customer = Message(
            conversation_id=done.id,
            sender_type="customer",
            content="عايز واي بروتين",
        )
        session.add_all(
            [
                trigger,
                done_customer,
                Message(
                    conversation_id=done.id,
                    sender_type="ai",
                    content="تمام، دي البراندات المتاحة",
                ),
            ]
        )
        session.flush()

        session.add_all(
            [
                AiRun(
                    conversation_id=waiting.id,
                    trigger_message_id=trigger.id,
                    status="blocked",
                    blocked_reason="price_not_grounded",
                ),
                AiRun(
                    conversation_id=done.id,
                    trigger_message_id=done_customer.id,
                    status="ok",
                    latency_ms=1000,
                ),
                HandoffEvent(
                    conversation_id=waiting.id,
                    reason="missing_information",
                    priority="MEDIUM",
                    triggered_by="ai",
                ),
            ]
        )
        session.flush()
        done.resolved_at = done.updated_at
        session.commit()
        user_id = user.id

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    def override_user() -> User:
        with factory() as session:
            return session.get(User, user_id)

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[analytics_api.get_session] = override_session
    app.dependency_overrides[get_current_user] = override_user

    with TestClient(app) as test_client:
        yield test_client

    engine.dispose()


def test_summary_counts_real_rows(client: TestClient) -> None:
    response = client.get("/api/analytics/summary", params={"range_days": 30})
    assert response.status_code == 200
    body = response.json()

    assert body["conversations_total"] == 2
    assert body["by_status"] == {"NEEDS_ATTENTION": 1, "RESOLVED": 1}
    assert body["needs_attention_now"] == 1
    assert body["urgent_waiting"] == 1
    assert body["resolved_in_range"] == 1
    assert body["handoffs_by_reason"] == [
        {"reason": "missing_information", "count": 1}
    ]
    assert body["messages_by_sender"] == {"customer": 2, "ai": 1}
    assert body["ai_runs_total"] == 2
    assert body["blocked_total"] == 1
    assert body["avg_ai_latency_ms"] == 1000.0


def test_blocked_replies_list(client: TestClient) -> None:
    response = client.get("/api/analytics/blocked-replies")
    assert response.status_code == 200
    rows = response.json()

    assert len(rows) == 1
    assert rows[0]["blocked_reason"] == "price_not_grounded"
    assert rows[0]["customer_name"] == "سارة"
    assert rows[0]["trigger_preview"].startswith("عايز أعرف مقاسات")


def test_knowledge_gaps_with_examples(client: TestClient) -> None:
    response = client.get("/api/analytics/knowledge-gaps")
    assert response.status_code == 200
    gaps = response.json()

    assert len(gaps) == 1
    assert gaps[0]["reason"] == "missing_information"
    assert gaps[0]["count"] == 1
    assert gaps[0]["examples"][0].startswith("عايز أعرف مقاسات")
