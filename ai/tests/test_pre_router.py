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
    assert "طبيب" in decision.text
    assert decision.language == "ar"


def test_health_question_in_english() -> None:
    decision = route("I take blood pressure medication. Is this safe?")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "health_referral"
    assert "doctor" in decision.text
    assert decision.language == "en"


def test_health_question_in_arabizi() -> None:
    decision = route("ana bakhod dawa daght, ynfa3 akhod preworkout?")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "health_referral"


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


def test_complaint_arabic_hands_off() -> None:
    decision = route("وصلني المنتج تالف، وأنا غاضب")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "complaint"
    assert decision.language == "ar"
    assert decision.text != ""
    assert "موظف" in decision.text


def test_complaint_english_hands_off() -> None:
    decision = route("I am angry, the product arrived damaged")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "complaint"
    assert decision.language == "en"
    assert decision.text != ""
    assert "team" in decision.text.lower()


def test_order_status_arabic_hands_off() -> None:
    decision = route("وين طلبي؟")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "ar"
    assert decision.text != ""
    assert "موظف" in decision.text


def test_order_status_english_hands_off() -> None:
    decision = route("where is my order?")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "en"
    assert decision.text != ""
    assert "team" in decision.text.lower()


def test_payment_problem_arabic_hands_off() -> None:
    decision = route("تم خصم المبلغ ولا وصلني المنتج")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "ar"
    assert decision.text != ""


def test_payment_problem_english_hands_off() -> None:
    decision = route("I was charged but I did not receive my order")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "en"
    assert decision.text != ""


def test_precedence_health_before_complaint() -> None:
    decision = route("أنا حامل والمنتج تالف")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "health_referral"


def test_precedence_complaint_before_human_request() -> None:
    decision = route("المنتج تالف، عايز أتكلم مع موظف")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "complaint"


def test_precedence_complaint_before_order_payment() -> None:
    decision = route("المنتج تالف، وين طلبي؟")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "complaint"


def test_return_policy_question_passes_to_agent() -> None:
    decision = route("ماهي سياسة الاسترجاع؟")
    assert decision.action == "pass"
    assert decision.handoff_reason is None


def test_shipping_policy_question_passes_to_agent() -> None:
    decision = route("كم تستغرق مدة الشحن؟")
    assert decision.action == "pass"
    assert decision.handoff_reason is None


def test_exchange_policy_question_passes_to_agent() -> None:
    decision = route("أريد استبدال المنتج")
    assert decision.action == "pass"
    assert decision.handoff_reason is None


def test_order_word_in_purchase_intent_passes_to_agent() -> None:
    decision = route("كيف أطلب هذا المنتج؟")
    assert decision.action == "pass"
    assert decision.handoff_reason is None


def test_complaint_reply_has_no_refund_promise() -> None:
    decision = route("المنتج تالف")
    text = decision.text.lower()
    assert "مبلغ" not in text
    assert "استرداد" not in text
    assert "بديل" not in text
    assert "تعويض" not in text
    assert "توقيت" not in text
    assert "whatsapp" not in text
    assert "واتساب" not in text
    assert "phone" not in text
    assert "تليفون" not in text
    assert "email" not in text
    assert "إيميل" not in text
    assert "موقع" not in text
    assert "website" not in text


def test_complaint_broken_product_egyptian_hands_off() -> None:
    decision = route("المنتج وصل بايظ وعايز أشتكي")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "complaint"
    assert decision.language == "ar"
    assert decision.text != ""


def test_complaint_missing_item_gulf_hands_off() -> None:
    decision = route("طلبي وصل ناقص وأنا متضايق جدًا")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "complaint"
    assert decision.language == "ar"
    assert decision.text != ""


def test_order_status_egyptian_hands_off() -> None:
    decision = route("فين طلبي؟ عايز أعرف وصل فين")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "ar"
    assert decision.text != ""


def test_order_address_change_english_hands_off() -> None:
    decision = route("I want to change my order address")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "en"
    assert decision.text != ""


def test_payment_problem_arabizi_hands_off() -> None:
    decision = route("fi moshkela fel payment, 3ayez help")
    assert decision.action == "handoff"
    assert decision.handoff_reason == "needs_authority"
    assert decision.language == "ar"
    assert decision.text != ""


def test_order_lookup_without_order_question_passes() -> None:
    decision = route("إيه أفضل بروتين للتمرين؟")
    assert decision.action == "pass"
    assert decision.handoff_reason is None
