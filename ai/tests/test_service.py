from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ai.agent import AgentError, AgentRun, DailyCapReached
from ai.config import AISettings
from ai.contract import ActiveFaq, ActivePolicy, GenerateReplyRequest, Message
from ai.output_guard import PriceValue
from ai.service import generate_reply
from ai.tools import ToolResult


class ScriptedRunner:
    def __init__(self, runs):
        self.runs = list(runs)
        self.calls = 0

    def run(self, messages, session):
        self.calls += 1
        result = self.runs.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def request(text: str = "عندكم واي بروتين؟") -> GenerateReplyRequest:
    return GenerateReplyRequest(
        messages=[Message(sender_type="customer", text=text)],
        channel="website",
        conversation_id=1,
    )


def settings() -> AISettings:
    return AISettings(_env_file=None, history_message_limit=10)


def priced_run(text: str, amount: str = "1500") -> AgentRun:
    tool = ToolResult(
        name="search_products",
        arguments={"keywords": "واي"},
        source={"table": "products", "id": 1, "updated_at": None},
        data={"count": 1},
        prices=(PriceValue(Decimal(amount), "EGP", product_id=1),),
    )
    return AgentRun(text=text, tool_results=[tool])


def test_human_request_hands_off_without_llm(session: Session) -> None:
    result = generate_reply(request("عايز أتكلم مع موظف"))
    assert result.action == "handoff"
    assert result.handoff_reason == "customer_request"
    assert result.model is None


def test_health_question_hands_off_without_llm() -> None:
    result = generate_reply(request("أنا حامل، ينفع أستخدمه؟"))
    assert result.action == "handoff"
    assert result.handoff_reason == "health_referral"
    assert result.text


def test_agent_reply_with_grounded_price_is_sent(session: Session) -> None:
    runner = ScriptedRunner([priced_run("سعره 1500 جنيه")])

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.text == "سعره 1500 جنيه"
    assert result.language == "ar"
    assert result.tool_calls[0].tool == "search_products"
    assert runner.calls == 1


def test_fabricated_price_is_blocked_and_hands_off(session: Session) -> None:
    runner = ScriptedRunner([priced_run("سعره 2000 جنيه", amount="1500")])

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.blocked_reason == "price_not_grounded"
    assert result.text


def test_model_handoff_reason_is_returned(session: Session) -> None:
    handoff = ToolResult(
        name="request_human_handoff",
        arguments={"reason": "complaint"},
        source={"table": "none", "id": None, "updated_at": None},
        data={"requested": True, "reason": "complaint"},
    )
    runner = ScriptedRunner(
        [AgentRun(text="", tool_results=[handoff], handoff_reason="complaint")]
    )

    result = generate_reply(
        request("المنتج وصل بايظ"),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "complaint"


def test_agent_error_is_retried_once(session: Session) -> None:
    runner = ScriptedRunner(
        [AgentError("timeout"), priced_run("سعره 1500 جنيه")]
    )

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert runner.calls == 2


def test_agent_error_after_retry_uses_fallback(session: Session) -> None:
    runner = ScriptedRunner([AgentError("timeout"), AgentError("timeout")])

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.text
    assert result.error_kind == "timeout"


def test_non_retryable_error_is_not_retried(session: Session) -> None:
    runner = ScriptedRunner(
        [AgentError("max_tool_rounds"), priced_run("سعره 1500 جنيه")]
    )

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.error_kind == "max_tool_rounds"
    assert runner.calls == 1


def test_rate_limit_retry_honours_retry_after(session: Session) -> None:
    runner = ScriptedRunner(
        [
            AgentError("rate_limit", retry_after=0),
            priced_run("سعره 1500 جنيه"),
        ]
    )

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert runner.calls == 2


def test_daily_cap_uses_fallback(session: Session) -> None:
    runner = ScriptedRunner([DailyCapReached()])

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.error_kind == "daily_cap"


def test_empty_reply_is_retried_then_falls_back(session: Session) -> None:
    runner = ScriptedRunner([AgentRun(text=""), AgentRun(text="")])

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.error_kind == "empty_reply"


def test_agent_path_requires_a_session() -> None:
    with pytest.raises(Exception, match="database session"):
        generate_reply(request(), settings=settings())


def test_history_limit_is_required(session: Session) -> None:
    with pytest.raises(Exception, match="HISTORY_MESSAGE_LIMIT"):
        generate_reply(
            request(),
            session=session,
            runner=ScriptedRunner([AgentRun(text="ok")]),
            settings=AISettings(_env_file=None, history_message_limit=None),
        )


def test_knowledge_context_is_passed_to_prompt(session: Session, monkeypatch) -> None:
    captured: list[dict] = []

    class CapturingRunner:
        def run(self, messages, session):
            captured.extend(messages)
            return priced_run("سعره 1500 جنيه")

    req = GenerateReplyRequest(
        messages=[Message(sender_type="customer", text="الشحن بكام؟")],
        policies=[
            ActivePolicy(
                policy_type="shipping",
                title="الشحن",
                content="الشحن خلال 3-5 أيام.",
            )
        ],
        faqs=[ActiveFaq(question="الشحن كام؟", answer="حسب المحافظة.")],
        channel="website",
    )

    result = generate_reply(
        req,
        session=session,
        runner=CapturingRunner(),
        settings=settings(),
    )

    assert result.action == "reply"
    system = captured[0]["content"]
    assert "الشحن خلال 3-5 أيام" in system
    assert "حسب المحافظة" in system
