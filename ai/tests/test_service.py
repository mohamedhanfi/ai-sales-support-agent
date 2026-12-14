from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ai.agent import AgentError, AgentRun, DailyCapReached
from ai.config import AISettings
from ai.contract import (
    ActiveFaq,
    ActivePolicy,
    FunnelState,
    GenerateReplyRequest,
    Message,
)
from ai.funnel import resolve
from ai.output_guard import PriceValue
from ai.text import sanitize_markdown
from ai.service import generate_reply
from ai.tools import ToolResult
from database.models import Product, ProductVariant
from database.search.normalize import normalize


class ScriptedRunner:
    def __init__(self, runs):
        self.runs = list(runs)
        self.calls = 0

    def run(self, messages, session, *, allow_tools=True):
        self.calls += 1
        result = self.runs.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def request(text: str = "الشحن بكام؟") -> GenerateReplyRequest:
    return GenerateReplyRequest(
        messages=[Message(sender_type="customer", text=text)],
        channel="website",
        conversation_id=1,
    )


def settings() -> AISettings:
    return AISettings(_env_file=None, history_message_limit=10)


def priced_run(text: str, amount: str = "1500") -> AgentRun:
    tool = ToolResult(
        name="find_products",
        arguments={"query": "واي"},
        source={"table": "products", "id": 1, "updated_at": None},
        data={"total_matches": 1},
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


def test_numeric_answer_keeps_the_previous_language(session: Session) -> None:
    product = Product(
        external_product_key="demolab:whey",
        name="واي بروتين",
        brand="DemoLab",
        brand_key="demolab",
        category_key="whey_protein",
        category_ar="منتجات واي بروتين",
        subtypes=["whey"],
        is_active=True,
        name_norm=normalize("واي بروتين"),
        brand_norm=normalize("DemoLab"),
        category_norm=normalize("whey protein"),
        variants=[
            ProductVariant(
                external_variant_key="v1",
                size_label="2 kg",
                price=Decimal("1500"),
                currency="EGP",
                flavors=[],
            )
        ],
    )
    session.add(product)
    session.commit()
    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="ai", text="Type a number, or type no limit."),
            Message(sender_type="customer", text="1"),
        ],
        funnel_state=FunnelState(
            stage="category",
            category_key="whey_protein",
            last_options=[
                {"index": 1, "kind": "brand", "label": "DemoLab", "key": "demolab"}
            ],
        ),
        channel="website",
    )

    funnel = resolve(session, "1", request.funnel_state, "en")
    assert funnel is not None
    runner = ScriptedRunner(
        [AgentRun(text=f"Here are the options:\n{funnel.reply}")]
    )

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.llm_called is True
    assert result.language == "en"
    assert "Products from DemoLab" in result.text
    assert funnel.reply in result.text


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
    assert result.tool_calls[0].tool == "find_products"
    assert runner.calls == 1


def test_fabricated_price_is_blocked_and_hands_off(session: Session) -> None:
    # F1: a blocked price must not leave an empty customer-facing reply.
    runner = ScriptedRunner(
        [
            priced_run("سعره 2000 جنيه", amount="1500"),
            priced_run("سعره 2000 جنيه", amount="1500"),
        ]
    )

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.blocked_reason == "price_not_grounded"
    assert result.text.strip()
    # One deterministic repair attempt before the safe handoff.
    assert runner.calls == 2


def test_price_quoted_for_the_wrong_product_is_blocked(session: Session) -> None:
    tool = ToolResult(
        name="find_products",
        arguments={"query": "واي"},
        source={"table": "products", "id": [1, 2], "updated_at": None},
        data={"total_matches": 2},
        prices=(
            PriceValue(
                Decimal("1000"),
                "EGP",
                product_id=1,
                variant_id=1,
                product_name="واي بروتين",
            ),
            PriceValue(
                Decimal("1500"),
                "EGP",
                product_id=2,
                variant_id=2,
                product_name="كرياتين",
            ),
        ),
    )
    runner = ScriptedRunner(
        [
            AgentRun(text="واي بروتين سعره 1500 جنيه", tool_results=[tool]),
            AgentRun(text="واي بروتين سعره 1500 جنيه", tool_results=[tool]),
        ]
    )

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.blocked_reason == "price_not_grounded"
    assert result.text.strip()
    assert runner.calls == 2


def test_customer_budget_echo_on_funnel_turn_is_not_a_handoff(
    session: Session,
) -> None:
    product = Product(
        external_product_key="demolab:whey",
        name="واي بروتين",
        brand="DemoLab",
        brand_key="demolab",
        category_key="whey_protein",
        category_ar="منتجات واي بروتين",
        subtypes=["whey"],
        is_active=True,
        name_norm=normalize("واي بروتين"),
        brand_norm=normalize("DemoLab"),
        category_norm=normalize("whey protein"),
        variants=[
            ProductVariant(
                external_variant_key="v1",
                size_label="2 kg",
                price=Decimal("1500"),
                currency="EGP",
                flavors=[],
            )
        ],
    )
    session.add(product)
    session.commit()

    state = FunnelState(
        stage="category",
        category_key="whey_protein",
        budget_max=1500.0,
    )
    turn = resolve(
        session, "رشحلي واي بروتين في حدود 1500 جنيه", state, "ar"
    )
    assert turn is not None

    budget_request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="عايز بروتين"),
            Message(sender_type="ai", text="عندنا براندات كتير."),
            Message(
                sender_type="customer",
                text="رشحلي واي بروتين في حدود 1500 جنيه",
            ),
        ],
        funnel_state=state,
        channel="website",
    )
    runner = ScriptedRunner(
        [AgentRun(text=f"في حدود 1500 جنيه عندك الاختيارات دي:\n{turn.reply}")]
    )

    result = generate_reply(
        budget_request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.handoff_reason is None
    assert result.blocked_reason is None
    # The model's budget wording survives instead of being replaced by facts.
    assert "1500" in result.text
    assert turn.reply in result.text
    assert runner.calls == 1


def test_deferred_price_quote_gets_one_grounding_repair(
    session: Session,
) -> None:
    seen: list[list[dict]] = []

    class CapturingRunner:
        def __init__(self) -> None:
            self.calls = 0

        def run(self, messages, session, *, allow_tools=True):
            self.calls += 1
            seen.append([dict(message) for message in messages])
            if self.calls == 1:
                return AgentRun(text="سعره 1500 جنيه")
            return priced_run("سعره 1500 جنيه")

    runner = CapturingRunner()
    result = generate_reply(
        request("الشحن بكام؟"),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.text == "سعره 1500 جنيه"
    assert result.blocked_reason is None
    assert runner.calls == 2
    first_system = seen[0][0]["content"]
    repair_system = seen[1][0]["content"]
    assert "PRICE GROUNDING REPAIR" not in first_system
    assert "PRICE GROUNDING REPAIR" in repair_system
    assert "get_variants" in repair_system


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
        request("عندي شكوى من الطلب"),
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


def test_agent_error_after_retry_sends_nothing(session: Session) -> None:
    runner = ScriptedRunner([AgentError("timeout"), AgentError("timeout")])

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"
    assert result.text == ""
    assert result.error_kind == "timeout"


def test_non_retryable_error_is_not_retried(session: Session) -> None:
    # max_tool_rounds is not retried: the runner is called once and the
    # customer lands on the deterministic funnel menu instead of a handoff.
    runner = ScriptedRunner(
        [AgentError("max_tool_rounds"), priced_run("سعره 1500 جنيه")]
    )

    result = generate_reply(
        request(),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.error_kind == "max_tool_rounds"
    assert result.text.strip()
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
    assert result.text == ""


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


def test_funnel_facts_are_sent_to_the_agent(session: Session) -> None:
    turn = resolve(session, "عايز واي بروتين", FunnelState(), "ar")
    assert turn is not None
    captured: list[dict] = []
    captured_allow_tools: list[bool] = []

    class CapturingFactsRunner:
        def run(self, messages, session, *, allow_tools=True):
            captured.extend(messages)
            captured_allow_tools.append(allow_tools)
            return AgentRun(text=f"تحت أمرك.\n{turn.reply}")

    result = generate_reply(
        request("عايز واي بروتين"),
        session=session,
        runner=CapturingFactsRunner(),
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.llm_called is True
    assert result.stage == turn.stage
    assert result.funnel_state.category_key == "whey_protein"
    assert turn.reply in result.text
    system = captured[0]["content"]
    assert "DETERMINISTIC CATALOG RESULT" in system or turn.reply in system
    assert turn.reply in system
    # Funnel facts already carry the catalog result: no tools are offered.
    assert captured_allow_tools == [False]


def test_reply_that_drops_a_funnel_fact_is_blocked(session: Session) -> None:
    product = Product(
        external_product_key="demolab:whey",
        name="واي بروتين",
        brand="DemoLab",
        brand_key="demolab",
        category_key="whey_protein",
        category_ar="منتجات واي بروتين",
        subtypes=["whey"],
        is_active=True,
        name_norm=normalize("واي بروتين"),
        brand_norm=normalize("DemoLab"),
        category_norm=normalize("whey protein"),
        variants=[
            ProductVariant(
                external_variant_key="v1",
                size_label="2 kg",
                price=Decimal("1500"),
                currency="EGP",
                flavors=[],
            )
        ],
    )
    session.add(product)
    session.commit()

    first = resolve(session, "عايز واي بروتين", FunnelState(), "ar")
    assert first is not None
    second = resolve(session, "مش مهم", first.state, "ar")
    assert second is not None and "•" in second.reply

    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="عايز واي بروتين"),
            Message(sender_type="ai", text=first.reply),
            Message(sender_type="customer", text="مش مهم"),
        ],
        funnel_state=first.state,
        channel="website",
    )
    runner = ScriptedRunner([AgentRun(text="تمام، دي البراندات المتاحة عندنا:")])

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.blocked_reason == "facts_not_preserved"
    assert result.text == sanitize_markdown(second.reply)
    assert result.stage == second.stage


def test_empty_model_reply_on_funnel_turn_relays_facts(session: Session) -> None:
    # E2E D-01: an empty model reply on a funnel turn must relay the
    # code-rendered facts instead of becoming a silent system handoff.
    product = Product(
        external_product_key="demolab:whey",
        name="واي بروتين",
        brand="DemoLab",
        brand_key="demolab",
        category_key="whey_protein",
        category_ar="منتجات واي بروتين",
        subtypes=["whey"],
        is_active=True,
        name_norm=normalize("واي بروتين"),
        brand_norm=normalize("DemoLab"),
        category_norm=normalize("whey protein"),
        variants=[
            ProductVariant(
                external_variant_key="v1",
                size_label="2 kg",
                price=Decimal("1500"),
                currency="EGP",
                flavors=[],
            )
        ],
    )
    session.add(product)
    session.commit()

    first = resolve(session, "عايز واي بروتين", FunnelState(), "ar")
    assert first is not None
    second = resolve(session, "مش مهم", first.state, "ar")
    assert second is not None and "•" in second.reply

    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="عايز واي بروتين"),
            Message(sender_type="ai", text=first.reply),
            Message(sender_type="customer", text="مش مهم"),
        ],
        funnel_state=first.state,
        channel="website",
    )
    runner = ScriptedRunner([AgentRun(text=""), AgentRun(text="")])

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.error_kind == "empty_reply"
    assert result.text == sanitize_markdown(second.reply)
    assert result.stage == second.stage


def test_empty_handoff_text_gets_short_acknowledgement(session: Session) -> None:
    # E2E D-07: a model handoff with empty text still acknowledges the customer.
    request = GenerateReplyRequest(
        messages=[Message(sender_type="customer", text="محتاج مساعدة في الطلب")],
        funnel_state=FunnelState(),
        channel="website",
    )
    runner = ScriptedRunner([AgentRun(text="", handoff_reason="complaint")])

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "handoff"
    assert result.handoff_reason == "complaint"
    assert result.text.strip()
    assert "موظف" in result.text
    assert "استرجاع" not in result.text


def test_knowledge_context_is_passed_to_prompt(session: Session, monkeypatch) -> None:
    captured: list[dict] = []

    class CapturingRunner:
        def run(self, messages, session, *, allow_tools=True):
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


def _seed_whey(session: Session) -> None:
    session.add(
        Product(
            external_product_key="demolab:whey",
            name="واي بروتين",
            brand="DemoLab",
            brand_key="demolab",
            category_key="whey_protein",
            category_ar="منتجات واي بروتين",
            subtypes=["whey"],
            is_active=True,
            name_norm=normalize("واي بروتين"),
            brand_norm=normalize("DemoLab"),
            category_norm=normalize("whey protein"),
            variants=[
                ProductVariant(
                    external_variant_key="v1",
                    size_label="2 kg",
                    price=Decimal("1500"),
                    currency="EGP",
                    flavors=[],
                )
            ],
        )
    )
    session.commit()


def test_max_tool_rounds_on_funnel_turn_relays_facts(session: Session) -> None:
    _seed_whey(session)
    first = resolve(session, "عايز واي بروتين", FunnelState(), "ar")
    assert first is not None
    second = resolve(session, "مش مهم", first.state, "ar")
    assert second is not None and "•" in second.reply

    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="عايز واي بروتين"),
            Message(sender_type="ai", text=first.reply),
            Message(sender_type="customer", text="مش مهم"),
        ],
        funnel_state=first.state,
        channel="website",
    )
    runner = ScriptedRunner([AgentError("max_tool_rounds", "max tool rounds")])

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.error_kind == "max_tool_rounds"
    assert result.text == sanitize_markdown(second.reply)
    assert runner.calls == 1


def test_max_tool_rounds_on_deferred_turn_falls_back_to_menu(
    session: Session,
) -> None:
    _seed_whey(session)
    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="اقترح انت عليا مش مهم الميزانيه"),
        ],
        funnel_state=FunnelState(),
        channel="website",
    )
    runner = ScriptedRunner([AgentError("max_tool_rounds", "max tool rounds")])

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.error_kind == "max_tool_rounds"
    assert result.text.strip()
    assert runner.calls == 1


def test_deferred_turn_persists_stated_budget(session: Session) -> None:
    # A policy turn defers to the LLM (turn=None); the budget stated in the
    # same message must still land in the funnel state for later turns.
    runner = ScriptedRunner([AgentRun(text="تمام، الشحن حسب المحافظة")])

    result = generate_reply(
        request("الشحن بكام؟ ميزانيتي 2000"),
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.funnel_state.budget_max == 2000


def test_price_blocked_deferred_turn_falls_back_to_menu(session: Session) -> None:
    # The model quotes an ungrounded price twice (initial + repair); the
    # customer lands on the deterministic stage menu, not a silent handoff.
    _seed_whey(session)
    runner = ScriptedRunner(
        [
            AgentRun(text="سعره 999 جنيه"),
            AgentRun(text="سعره 999 جنيه"),
        ]
    )
    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="ايه فوايد الواي بروتين؟"),
        ],
        funnel_state=FunnelState(),
        channel="website",
    )

    result = generate_reply(
        request,
        session=session,
        runner=runner,
        settings=settings(),
    )

    assert result.action == "reply"
    assert result.blocked_reason == "price_not_grounded"
    assert "اختار قسم" in result.text
    assert "999" not in result.text
    assert runner.calls == 2
