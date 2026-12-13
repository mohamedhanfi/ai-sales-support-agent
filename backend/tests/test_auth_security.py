"""Staff auth hardening: login throttling and the session cookie flags."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from http.cookies import SimpleCookie

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api import auth as auth_api
from backend.api.auth import router
from backend.core.config import settings
from backend.core.security import hash_password
from database.models import Base, User
from database.session import create_db_engine, get_session_factory


@pytest.fixture()
def login_client(tmp_path, monkeypatch) -> Iterator[tuple[TestClient, object]]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)

    with factory() as session:
        session.add(
            User(
                name="Owner",
                email="owner@example.com",
                password_hash=hash_password("correct-password"),
                role="owner",
            )
        )
        session.commit()

    @contextmanager
    def fake_session_scope():
        session: Session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(auth_api, "session_scope", fake_session_scope)
    monkeypatch.setattr(settings, "session_secret", "test-session-secret")
    monkeypatch.setattr(settings, "session_cookie_secure", False)
    monkeypatch.setattr(auth_api, "_login_failures", {})

    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        yield client, factory

    engine.dispose()


def test_login_sets_an_httponly_samesite_cookie(
    login_client: tuple[TestClient, object],
) -> None:
    client, _ = login_client

    response = client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "correct-password"},
    )

    assert response.status_code == 200
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie[auth_api.COOKIE_NAME]
    assert morsel["httponly"] is True
    assert morsel["samesite"].lower() == "lax"


def test_login_is_throttled_after_repeated_failures(
    login_client: tuple[TestClient, object], monkeypatch
) -> None:
    client, _ = login_client
    monkeypatch.setattr(auth_api, "LOGIN_MAX_ATTEMPTS", 2)

    body = {"email": "owner@example.com", "password": "wrong-password"}
    assert client.post("/api/auth/login", json=body).status_code == 401
    assert client.post("/api/auth/login", json=body).status_code == 401

    limited = client.post("/api/auth/login", json=body)

    assert limited.status_code == 429
    assert limited.json()["detail"] == "too many login attempts"
    assert limited.headers["retry-after"] == str(auth_api.LOGIN_WINDOW_SECONDS)


def test_successful_login_clears_the_failure_counter(
    login_client: tuple[TestClient, object], monkeypatch
) -> None:
    client, _ = login_client
    monkeypatch.setattr(auth_api, "LOGIN_MAX_ATTEMPTS", 2)

    wrong = {"email": "owner@example.com", "password": "wrong-password"}
    assert client.post("/api/auth/login", json=wrong).status_code == 401

    correct = {"email": "owner@example.com", "password": "correct-password"}
    assert client.post("/api/auth/login", json=correct).status_code == 200

    # The buckets were cleared, so a new failure is counted from zero.
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    assert client.post("/api/auth/login", json=wrong).status_code == 429


@pytest.mark.parametrize(
    ("app_env", "configured", "expected"),
    [
        ("production", None, True),
        ("development", None, False),
        ("development", True, True),
        ("production", False, False),
    ],
)
def test_cookie_is_secure_outside_development(
    monkeypatch, app_env: str, configured: bool | None, expected: bool
) -> None:
    monkeypatch.setattr(settings, "app_env", app_env)
    monkeypatch.setattr(settings, "session_cookie_secure", configured)

    assert auth_api._cookie_secure() is expected
