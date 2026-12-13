"""The Telegram test-send endpoint must require a staff session.

``POST /api/telegram/send/{chat_id}`` used to call the Bot API with no auth,
which would let anyone use the store's bot as an open relay.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.auth import get_current_user
from backend.channels import telegram
from backend.channels.telegram import router
from backend.core.config import settings
from database.models import User
from database.models.base import utcnow

URL = "/api/telegram/send/12345"


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return app


def test_send_endpoint_rejects_anonymous_callers(monkeypatch) -> None:
    monkeypatch.setattr(settings, "session_secret", "test-session-secret")
    client = TestClient(_app())

    response = client.post(URL, params={"text": "hello"})

    assert response.status_code == 401


def test_send_endpoint_works_for_a_staff_session(monkeypatch) -> None:
    app = _app()
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1,
        name="Owner",
        email="owner@example.com",
        password_hash="x",
        role="owner",
        created_at=utcnow(),
    )
    monkeypatch.setattr(settings, "telegram_bot_token", "test-token")

    async def fake_send(chat_id: int | str, text: str) -> dict:
        assert str(chat_id) == "12345"
        assert text == "hello"
        return {"message_id": 1}

    monkeypatch.setattr(telegram, "send_telegram_message", fake_send)
    client = TestClient(app)

    response = client.post(URL, params={"text": "hello"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "result": {"message_id": 1}}


def test_send_failure_does_not_echo_the_bot_token(monkeypatch) -> None:
    app = _app()
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1,
        name="Owner",
        email="owner@example.com",
        password_hash="x",
        role="owner",
        created_at=utcnow(),
    )
    fake_token = "123456:test-only-bot-token"
    monkeypatch.setattr(settings, "telegram_bot_token", fake_token)

    async def failing_send(chat_id: int | str, text: str) -> dict:
        raise RuntimeError(
            f"POST https://api.telegram.org/bot{fake_token}/sendMessage"
        )

    monkeypatch.setattr(telegram, "send_telegram_message", failing_send)
    client = TestClient(app)

    response = client.post(URL, params={"text": "hello"})

    assert response.status_code == 502
    assert response.json() == {"detail": "Telegram send failed"}
    assert fake_token not in response.text
    assert "api.telegram.org" not in response.text
