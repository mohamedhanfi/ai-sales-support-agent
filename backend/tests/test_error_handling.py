"""Unhandled errors must not leak internals to API clients."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.main import add_error_handlers


def test_unhandled_errors_return_generic_json() -> None:
    app = FastAPI()
    add_error_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("database password is hunter2")

    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "hunter2" not in response.text
    assert "RuntimeError" not in response.text
