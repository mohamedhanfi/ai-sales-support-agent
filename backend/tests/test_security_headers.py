"""Security headers on real API responses (SID 11).

These go through the full ASGI stack, so they pin what a client actually
receives rather than what the middleware source says. The frontend framing
rules (``frame-ancestors 'none'`` for the dashboard, an allowlist for the
widget) are served by Next.js and are covered by
``frontend/tests/framing-headers.test.ts`` against a live server.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_health_response_carries_the_security_headers() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["content-security-policy"] == "frame-ancestors 'self'"


def test_error_responses_carry_the_same_headers() -> None:
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "frame-ancestors 'self'"


def test_unauthorized_staff_response_carry_the_same_headers() -> None:
    response = client.get("/api/conversations")

    assert response.status_code == 401
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["content-security-policy"] == "frame-ancestors 'self'"


def test_chat_responses_are_not_cached_and_not_frameable_by_others() -> None:
    created = client.post("/api/chat/sessions", json={"display_name": "Guest"})

    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    assert created.headers["content-security-policy"] == "frame-ancestors 'self'"