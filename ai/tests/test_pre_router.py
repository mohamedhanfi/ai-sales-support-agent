from ai.pre_router import route


def test_human_request_in_arabic_hands_off() -> None:
    decision = route("ممكن أتكلم مع موظف؟")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "customer_request"
    assert decision.text == ""


def test_human_request_in_english_hands_off() -> None:
    decision = route("Can I talk to a real person?")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "customer_request"


def test_health_question_gets_safe_referral_and_handoff() -> None:
    decision = route("أنا حامل، هل البروتين ده مناسب؟")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "health_referral"
    assert "الطبيب" in decision.text
    assert decision.language == "ar"


def test_health_question_in_english() -> None:
    decision = route("I take blood pressure medication. Is this safe?")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "health_referral"
    assert "doctor" in decision.text
    assert decision.language == "en"


def test_unsupported_message_gets_fallback_and_handoff() -> None:
    decision = route(None, message_type="unsupported")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "unsupported_message"
    assert decision.text


def test_normal_question_passes_to_agent() -> None:
    decision = route("عندكم واي بروتين؟")
    assert decision.action == "pass"
    assert decision.handoff_reason is None


def test_english_normal_question_passes_to_agent() -> None:
    decision = route("How much is the creatine?")
    assert decision.action == "pass"
    assert decision.language == "en"
