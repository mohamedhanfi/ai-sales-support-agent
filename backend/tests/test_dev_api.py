"""Development playground API tests (Phase 3 follow-up).

The endpoint is called directly with the test session: the in-memory SQLite
engine used by the fixtures is thread-bound, so it cannot back a TestClient
request. Route mounting is checked without issuing a request.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ai.config import AISettings
from backend.api.dev import DevMessage, DevReplyRequest, dev_reply
from backend.core.config import Settings
from backend.main import create_app


def dev_app():
    return create_app(
        Settings(
            _env_file=None,
            app_env="development",
            frontend_origin="http://localhost:3000",
        )
    )


def payload(*messages: tuple[str, str]) -> DevReplyRequest:
    return DevReplyRequest(
        messages=[
            DevMessage(sender=sender, text=text)  # type: ignore[arg-type]
            for sender, text in messages
        ]
    )


def test_dev_route_is_mounted_in_development() -> None:
    paths = set(dev_app().openapi()["paths"])
    assert "/api/dev/reply" in paths


def test_dev_route_is_absent_outside_development() -> None:
    app = create_app(
        Settings(
            _env_file=None,
            app_env="production",
            frontend_origin="http://localhost:3000",
        )
    )
    paths = set(app.openapi()["paths"])
    assert "/api/dev/reply" not in paths


def test_missing_api_key_returns_a_clear_message(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Force the configuration error even if a local .env has a key.
    monkeypatch.setattr(
        "ai.service.ai_settings",
        AISettings(_env_file=None, history_message_limit=10),
    )

    with pytest.raises(HTTPException) as error:
        dev_reply(
            payload(("customer", "الشحن بكام؟")),
            session=session,
        )

    assert error.value.status_code == 400
    assert "OPENROUTER_API_KEY" in str(error.value.detail)


def test_request_without_a_customer_message_is_rejected(
    session: Session,
) -> None:
    with pytest.raises(HTTPException) as error:
        dev_reply(payload(("ai", "أهلاً")), session=session)

    assert error.value.status_code == 422


def test_funnel_facts_are_rewritten_by_the_agent(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai.agent import AgentRun
    from ai.contract import FunnelState
    from ai.funnel import resolve

    turn = resolve(session, "عايز واي بروتين", FunnelState(), "ar")
    assert turn is not None
    seen: dict[str, str] = {}

    class FakeRunner:
        def run(self, messages, session, *, allow_tools=True):
            seen["system"] = messages[0]["content"]
            return AgentRun(text=f"أهلاً!\n{turn.reply}")

    # The clean-clone run has no .env, so provide the history setting the
    # request validator needs instead of relying on a local file.
    monkeypatch.setattr(
        "ai.service.ai_settings",
        AISettings(_env_file=None, history_message_limit=10),
    )
    monkeypatch.setattr(
        "ai.service.build_runner", lambda *args, **kwargs: FakeRunner()
    )

    body = dev_reply(
        payload(("customer", "عايز واي بروتين")),
        session=session,
    )

    assert body["action"] == "reply"
    assert body["llm_called"] is True
    assert body["stage"] == turn.stage
    assert body["funnel_state"]["category_key"] == "whey_protein"
    # The in-memory catalog is empty, so the category has no brands to list.
    assert body["funnel_state"]["last_options"] == []
    assert "لا توجد براندات" in body["text"]
    assert turn.reply in body["text"]
    assert turn.reply in seen["system"]


def test_pre_router_handoff_needs_no_api_key(session: Session) -> None:
    body = dev_reply(
        payload(("customer", "ممكن أتكلم مع موظف؟")),
        session=session,
    )

    assert body["action"] == "handoff"
    assert body["handoff_reason"] == "customer_request"
    assert body["tool_calls"] == []
