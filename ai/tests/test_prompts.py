import pytest

from ai.contract import ActiveFaq, ActivePolicy, GenerateReplyRequest, Message
from ai.prompts import build_knowledge_context, build_messages


def test_history_is_limited_and_labelled() -> None:
    request = GenerateReplyRequest(
        messages=[
            Message(sender_type="customer", text="قديم"),
            Message(sender_type="ai", text="رد قديم"),
            Message(sender_type="human", text="رد موظف"),
            Message(sender_type="customer", text="جديد"),
        ],
        channel="website",
    )

    messages = build_messages(request, history_limit=2)

    assert messages[0]["role"] == "system"
    assert [message["role"] for message in messages[1:]] == [
        "assistant",
        "user",
    ]
    assert messages[1]["content"] == "[Staff] رد موظف"
    assert messages[2]["content"] == "جديد"


def test_knowledge_context_contains_policies_and_faqs() -> None:
    context = build_knowledge_context(
        [
            ActivePolicy(
                policy_type="shipping",
                title="الشحن",
                content="الشحن خلال 3-5 أيام.",
            )
        ],
        [
            ActiveFaq(
                question="الشحن كام؟",
                answer="حسب المحافظة.",
                category="shipping",
            )
        ],
    )

    assert "[POLICY:shipping]" in context
    assert "الشحن خلال 3-5 أيام" in context
    assert "[FAQ (shipping)]" in context
    assert "حسب المحافظة" in context


def test_knowledge_context_cap_is_enforced() -> None:
    with pytest.raises(ValueError, match="over the"):
        build_knowledge_context(
            [ActivePolicy(policy_type="return", title="الاسترجاع", content="x" * 50)],
            [],
            max_chars=10,
        )


def test_history_limit_must_be_positive() -> None:
    request = GenerateReplyRequest(
        messages=[Message(sender_type="customer", text="مرحبا")],
        channel="website",
    )
    with pytest.raises(ValueError):
        build_messages(request, history_limit=0)


def _system_text(text: str) -> str:
    request = GenerateReplyRequest(
        messages=[Message(sender_type="customer", text=text)],
        channel="website",
    )
    messages = build_messages(request, history_limit=5)
    return str(messages[0]["content"])


def test_price_objection_includes_consult_module() -> None:
    # E2E D-03: objections must reach the consultative-objection guidance.
    assert "Price: acknowledge it" in _system_text("الواي غالي")


def test_show_me_follow_up_includes_consult_module() -> None:
    # E2E D-05: "وريني" after a goal discussion uses the stored goal.
    assert "use the goal already discussed" in _system_text("اه وريني")


def test_education_question_includes_knowledge_module() -> None:
    assert "# KNOWLEDGE CONTEXT" in _system_text("إيه الفرق بين الواي والإيزوليت؟")
