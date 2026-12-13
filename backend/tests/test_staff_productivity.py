"""Staff productivity + AI quality loop endpoints.

Snooze/tags on conversations, staff feedback on AI replies, blocked-reply
review workflow, and per-customer conversation history.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api import analytics as analytics_api
from backend.api import conversations as conversations_api
from backend.api.analytics import router as analytics_router
from backend.api.auth import get_current_user
from backend.api.conversations import router as conversations_router
from database.models import (
    AiRun,
    Base,
    Conversation,
    Customer,
    Message,
    User,
)
from database.models.base import utcnow
from database.session import create_db_engine, get_session_factory


@pytest.fixture()
def flow(tmp_path) -> Iterator[dict]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'productivity.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        user = User(name="Owner", email="owner@example.com", password_hash="x", role="owner")
        customer = Customer(display_name="سارة")
        session.add_all([user, customer])
        session.flush()

        first = Conversation(customer_id=customer.id, channel="website", status="NEEDS_ATTENTION", priority="MEDIUM")
        second = Conversation(customer_id=customer.id, channel="website", status="RESOLVED", priority="NORMAL")
        session.add_all([first, second])
        session.flush()

        customer_msg = Message(conversation_id=first.id, sender_type="customer", content="عايز واي بروتين")
        ai_msg = Message(conversation_id=first.id, sender_type="ai", content="تمام، دي البراندات المتاحة")
        session.add_all([customer_msg, ai_msg])
        session.flush()
        run = AiRun(
            conversation_id=first.id,
            trigger_message_id=customer_msg.id,
            status="blocked",
            blocked_reason="price_not_grounded",
        )
        session.add(run)
        session.commit()
        ids = {
            "user_id": user.id,
            "customer_id": customer.id,
            "conversation_id": first.id,
            "customer_message_id": customer_msg.id,
            "ai_message_id": ai_msg.id,
            "run_id": run.id,
        }

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    def override_user() -> User:
        with factory() as session:
            return session.get(User, ids["user_id"])

    app = FastAPI()
    app.include_router(conversations_router, prefix="/api")
    app.include_router(analytics_router, prefix="/api")
    app.dependency_overrides[conversations_api.get_session] = override_session
    app.dependency_overrides[analytics_api.get_session] = override_session
    app.dependency_overrides[get_current_user] = override_user

    with TestClient(app) as client:
        yield {"client": client, **ids}

    engine.dispose()


def test_snooze_set_clear_and_validation(flow: dict) -> None:
    client: TestClient = flow["client"]
    cid = flow["conversation_id"]
    future = (utcnow() + timedelta(hours=2)).isoformat()

    set_result = client.post(f"/api/conversations/{cid}/snooze", json={"snoozed_until": future})
    assert set_result.status_code == 200
    assert set_result.json()["status"] == "snoozed"
    assert set_result.json()["snoozed_until"]

    listing = client.get("/api/conversations")
    assert listing.status_code == 200
    row = next(r for r in listing.json() if r["id"] == cid)
    assert row["snoozed_until"]

    past = client.post(
        f"/api/conversations/{cid}/snooze",
        json={"snoozed_until": (utcnow() - timedelta(hours=1)).isoformat()},
    )
    assert past.status_code == 422

    cleared = client.post(f"/api/conversations/{cid}/snooze", json={"snoozed_until": None})
    assert cleared.status_code == 200
    assert cleared.json()["status"] == "unsnoozed"


def test_tags_cleaned_and_validated(flow: dict) -> None:
    client: TestClient = flow["client"]
    cid = flow["conversation_id"]

    result = client.post(
        f"/api/conversations/{cid}/tags",
        json={"tags": ["VIP", " متابعة دفع ", "VIP", ""]},
    )
    assert result.status_code == 200
    assert result.json()["tags"] == ["VIP", "متابعة دفع"]

    too_long = client.post(
        f"/api/conversations/{cid}/tags", json={"tags": ["x" * 31]}
    )
    assert too_long.status_code == 422


def test_ai_reply_feedback_lifecycle(flow: dict) -> None:
    client: TestClient = flow["client"]
    cid = flow["conversation_id"]
    ai_id = flow["ai_message_id"]

    up = client.post(
        f"/api/conversations/{cid}/messages/{ai_id}/feedback", json={"rating": "up"}
    )
    assert up.status_code == 200
    assert up.json()["rating"] == "up"

    messages = client.get(f"/api/conversations/{cid}/messages").json()
    ai_row = next(m for m in messages if m["id"] == ai_id)
    assert ai_row["feedback_rating"] == "up"

    down = client.post(
        f"/api/conversations/{cid}/messages/{ai_id}/feedback", json={"rating": "down"}
    )
    assert down.status_code == 200
    assert down.json()["rating"] == "down"

    summary = client.get("/api/analytics/summary").json()
    assert summary["feedback_down"] == 1
    assert summary["feedback_up"] == 0

    wrong_target = client.post(
        f"/api/conversations/{cid}/messages/{flow['customer_message_id']}/feedback",
        json={"rating": "up"},
    )
    assert wrong_target.status_code == 404


def test_blocked_reply_review_workflow(flow: dict) -> None:
    client: TestClient = flow["client"]

    result = client.post(
        f"/api/analytics/blocked-replies/{flow['run_id']}/review",
        json={"status": "action_needed"},
    )
    assert result.status_code == 200
    assert result.json()["review_status"] == "action_needed"

    rows = client.get("/api/analytics/blocked-replies").json()
    assert rows[0]["review_status"] == "action_needed"

    summary = client.get("/api/analytics/summary").json()
    assert "blocked_previous_total" in summary


def test_customer_conversation_history(flow: dict) -> None:
    client: TestClient = flow["client"]

    response = client.get(
        f"/api/conversations/customers/{flow['customer_id']}/conversations"
    )
    assert response.status_code == 200
    ids = [row["id"] for row in response.json()]
    assert flow["conversation_id"] in ids
    assert len(ids) == 2

    missing = client.get("/api/conversations/customers/9999/conversations")
    assert missing.status_code == 404
