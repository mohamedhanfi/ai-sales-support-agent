from decimal import Decimal

from ai.output_guard import PriceValue, check_reply, extract_prices, required_facts


def price(amount: str, currency: str = "EGP") -> PriceValue:
    return PriceValue(amount=Decimal(amount), currency=currency)


def test_grounded_price_is_allowed() -> None:
    decision = check_reply("سعره 1500 جنيه", [price("1500")])
    assert decision.ok


def test_western_and_arabic_digits_match() -> None:
    assert check_reply("السعر ١٥٠٠ جنيه", [price("1500")]).ok
    assert check_reply("السعر ۱۵۰۰ جنيه", [price("1500")]).ok


def test_thousands_separator_matches() -> None:
    assert check_reply("السعر 1,500 جنيه", [price("1500")]).ok


def test_currency_aliases_match() -> None:
    assert check_reply("Price: 1500 EGP", [price("1500", "EGP")]).ok
    assert check_reply("Price: 1500 LE", [price("1500", "EGP")]).ok
    assert check_reply("السعر 1500 ج.م", [price("1500", "EGP")]).ok
    assert check_reply("السعر 1500 ج م", [price("1500", "EGP")]).ok


def test_arabic_alias_does_not_match_across_words() -> None:
    # "ج م" spans the word break in "سترونج ماسل"; the weight is not a price.
    text = "- واي بروتين — سترونج ماسل — 775 جرام | 25 جرعة — 2590 جنيه"
    assert check_reply(text, [price("2590")]).ok


def test_latin_alias_does_not_match_inside_words() -> None:
    assert check_reply("product supplements 2000", []).ok


def test_keyword_inside_a_word_is_not_a_price() -> None:
    assert check_reply("بروتين كامل 2000", []).ok


def test_decimal_and_thousands_combined() -> None:
    assert check_reply("السعر 1,500.50 جنيه", [price("1500.50")]).ok


def test_price_after_keyword_without_currency() -> None:
    assert check_reply("السعر 1500", [price("1500")]).ok


def test_fabricated_price_is_blocked() -> None:
    decision = check_reply("سعره 2000 جنيه", [price("1500")])
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


def test_price_with_no_tool_output_is_blocked() -> None:
    decision = check_reply("سعره 1500 جنيه", [])
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


def test_customer_budget_echo_is_not_a_price_claim() -> None:
    # The customer's own budget is a constraint, not a product price.
    decision = check_reply(
        "في حدود 1500 جنيه عندك الاختيارات دي.",
        [],
        customer_budget=Decimal("1500"),
    )
    assert decision.ok


def test_budget_exemption_requires_a_budget_word() -> None:
    # Same amount phrased as a product price is still ungrounded.
    decision = check_reply(
        "المنتج بـ1500 جنيه",
        [],
        customer_budget=Decimal("1500"),
    )
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


def test_price_keyword_cancels_the_budget_exemption() -> None:
    # "its price is around 1500" is a price claim, not a budget statement.
    decision = check_reply(
        "سعره في حدود 1500 جنيه",
        [],
        customer_budget=Decimal("1500"),
    )
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


def test_ungrounded_price_is_still_blocked_with_a_budget() -> None:
    decision = check_reply(
        "سعره 2000 جنيه",
        [price("1500")],
        customer_budget=Decimal("1500"),
    )
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


def test_grounded_price_still_passes_with_a_budget() -> None:
    assert check_reply(
        "سعره 1500 جنيه",
        [price("1500")],
        customer_budget=Decimal("1500"),
    ).ok


def test_price_swap_is_blocked() -> None:
    # The run returned 100 for product A and 200 for product B. Quoting 150 for
    # B is not grounded even though 150 is a plausible price.
    decision = check_reply(
        "سعر المنتج التاني 150 جنيه",
        [price("100"), price("200")],
    )
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


def test_bullet_index_is_not_a_price_of_the_previous_line() -> None:
    text = (
        "المقاسات المتاحة:\n"
        "• 1. واي — 30 جرعة — 1,490 EGP\n"
        "• 2. واي — 71 جرعة — 2,790 EGP"
    )

    prices = extract_prices(text)

    assert {price.amount for price in prices} == {
        Decimal("1490"),
        Decimal("2790"),
    }


def test_quantities_and_weights_are_ignored() -> None:
    text = "الجرعة 2 سكوب مع 500 مل ماء، والعبوة 2 كجم."
    assert extract_prices(text) == []
    assert check_reply(text, [price("1500")]).ok


def test_medical_claim_is_blocked_arabic() -> None:
    decision = check_reply("المنتج ده يعالج المرض", [])
    assert not decision.ok
    assert decision.blocked_reason == "medical_claim"


def test_medical_claim_is_blocked_english() -> None:
    decision = check_reply("This product cures diabetes.", [])
    assert not decision.ok
    assert decision.blocked_reason == "medical_claim"


def test_negated_medical_claim_is_not_blocked() -> None:
    assert check_reply("المنتج ده لا يعالج أي مرض.", []).ok
    assert check_reply("This is not a cure.", []).ok


def test_word_containing_cure_is_not_a_claim() -> None:
    assert check_reply("Keep the product secure.", []).ok


def named(
    amount: str,
    product_name: str,
    *,
    product_id: int = 1,
    variant_id: int = 1,
) -> PriceValue:
    return PriceValue(
        amount=Decimal(amount),
        currency="EGP",
        product_id=product_id,
        variant_id=variant_id,
        product_name=product_name,
    )


def test_price_quoted_for_the_wrong_named_product_is_blocked() -> None:
    prices = [
        named("1000", "واي بروتين", product_id=1, variant_id=1),
        named("1500", "كرياتين", product_id=2, variant_id=2),
    ]

    assert not check_reply("واي بروتين سعره 1500 جنيه", prices).ok
    assert check_reply("واي بروتين سعره 1000 جنيه", prices).ok
    assert check_reply("كرياتين سعره 1500 جنيه", prices).ok


def test_shortened_product_name_keeps_its_price_grounded() -> None:
    # The model abbreviated "كرياتين بلاتنيوم مونوهيدرات" to "كرياتين بلاتنيوم".
    prices = [
        named("375", "كرياتين HCL شالنجر", product_id=22, variant_id=25),
        named("2200", "كرياتين بلاتنيوم مونوهيدرات", product_id=27, variant_id=30),
    ]

    text = (
        "أسعار الكرياتين بتبدأ من 375 جنيه (كرياتين HCL شالنجر) "
        "وبتوصل لحد 2200 جنيه (كرياتين بلاتنيوم)."
    )

    assert check_reply(text, prices).ok


def test_shortened_name_still_catches_a_swapped_price() -> None:
    prices = [
        named("375", "كرياتين HCL شالنجر", product_id=22, variant_id=25),
        named("2200", "كرياتين بلاتنيوم مونوهيدرات", product_id=27, variant_id=30),
    ]

    assert not check_reply("كرياتين بلاتنيوم سعره 375 جنيه", prices).ok


def test_ambiguous_shortened_name_falls_back_to_grounding() -> None:
    # Two priced names share the prefix, so it cannot identify one product.
    prices = [
        named("375", "كرياتين مونوهيدرات شالنجر", product_id=1, variant_id=1),
        named("590", "كرياتين مونوهيدرات تراكتور", product_id=2, variant_id=2),
    ]

    assert check_reply("كرياتين مونوهيدرات سعره 590 جنيه", prices).ok


def test_association_is_per_line() -> None:
    prices = [
        named("1000", "واي بروتين", product_id=1, variant_id=1),
        named("1500", "كرياتين", product_id=2, variant_id=2),
    ]

    correct = "• واي بروتين — 1000 جنيه\n• كرياتين — 1500 جنيه"
    swapped = "• واي بروتين — 1500 جنيه\n• كرياتين — 1000 جنيه"

    assert check_reply(correct, prices).ok
    assert not check_reply(swapped, prices).ok


def test_price_without_a_named_product_falls_back_to_grounding() -> None:
    prices = [
        named("1000", "واي بروتين", product_id=1, variant_id=1),
        named("1500", "كرياتين", product_id=2, variant_id=2),
    ]

    assert check_reply("سعر المنتج ده 1500 جنيه", prices).ok
    assert not check_reply("سعر المنتج ده 2000 جنيه", prices).ok


def test_short_product_names_are_not_used_for_association() -> None:
    # Documented limitation: a very short name (under four normalized
    # characters) is too ambiguous to associate by proximity, so the guard
    # falls back to plain grounding for that line.
    prices = [
        named("1000", "2X", product_id=1, variant_id=1),
        named("1500", "كرياتين", product_id=2, variant_id=2),
    ]

    assert check_reply("2X سعره 1500 جنيه", prices).ok


def test_decimal_prices_keep_cent_precision() -> None:
    prices = [named("1000.50", "واي بروتين")]

    assert check_reply("واي بروتين سعره 1000.50 جنيه", prices).ok
    assert not check_reply("واي بروتين سعره 1000.51 جنيه", prices).ok


def test_missing_price_is_never_treated_as_zero() -> None:
    missing = PriceValue(
        amount=None,  # type: ignore[arg-type]
        currency="EGP",
        product_name="واي بروتين",
    )
    decision = check_reply("واي بروتين سعره 0 جنيه", [missing])
    assert not decision.ok
    assert decision.blocked_reason == "price_not_grounded"


BRANDS_FACTS = """البراندات الموجودة في منتجات واي بروتين:
• 1. ريد ريكس — 5 منتج
• 2. ماسل ادد — 4 منتج
• 3. ماسل سيد — 4 منتج
بعرض 1-3 من 3 براند.
اختار رقم."""

DETAILS_FACTS = """تفاصيل بروتين ايزوليت بيف ريدريكس:
• المقاس: 2 كجم
• السعر: 3,190 EGP
• الوصف: بروتين بيف ايزوليت من ريدريكس في عبوة ٢ كيلو.
• تحذيرات: للبالغين فوق ١٨ سنة.
• الرابط: https://example.test/products/بروتين-ايزوليت-بيف-2-كجم"""


def test_option_rows_must_keep_their_names() -> None:
    reply = "تمام، دي البراندات:\n• 1. ريد ريكس — 5 منتج\n• 2. ماسل ادد — 4 منتج"

    decision = check_reply(
        reply, required_facts=required_facts(BRANDS_FACTS)
    )

    assert not decision.ok
    assert decision.blocked_reason == "facts_not_preserved"


def test_option_rows_may_change_layout_and_plural() -> None:
    reply = (
        "تحت أمرك، البراندات المتاحة:\n"
        "1. ريد ريكس: 5 منتجات\n"
        "2. ماسل ادد: 4 منتجات\n"
        "3. ماسل سيد: 4 منتجات"
    )

    assert check_reply(reply, required_facts=required_facts(BRANDS_FACTS)).ok


def test_details_prose_may_be_rewritten_but_size_and_price_stay() -> None:
    reply = (
        "أهلاً بك. تفاصيل المنتج:\n"
        "• بروتين ايزوليت بيف ريدريكس، المقاس: 2 كجم، السعر: 3,190 EGP\n"
        "https://example.test/products/بروتين-ايزوليت-بيف-2-كجم\n"
        "المنتج مناسب للبالغين، ولو عندك حالة صحية كلّم دكتورك."
    )
    prices = [
        PriceValue(
            amount=Decimal("3190"),
            currency="EGP",
            product_name="بروتين ايزوليت بيف ريدريكس",
        )
    ]

    decision = check_reply(
        reply, prices, required_facts=required_facts(DETAILS_FACTS)
    )

    assert decision.ok


def test_unit_and_currency_aliases_keep_the_same_fact() -> None:
    reply = "• بروتين ايزوليت بيف ريدريكس — 2 كيلو — 3190 جنيه"
    prices = [
        PriceValue(
            amount=Decimal("3190"),
            currency="EGP",
            product_name="بروتين ايزوليت بيف ريدريكس",
        )
    ]

    decision = check_reply(
        reply, prices, required_facts=required_facts(DETAILS_FACTS)
    )

    assert decision.ok


def test_variant_row_keeps_its_size_and_price() -> None:
    facts = (
        "المقاسات المتاحة من واي بروتين:\n"
        "• 1. واي بروتين انترا برو — 30 جرعة | 1 كيلو — 1,490 EGP"
    )
    prices = [
        PriceValue(
            amount=Decimal("1490"),
            currency="EGP",
            product_name="واي بروتين انترا برو",
        )
    ]

    good = "• 1. واي بروتين انترا برو — 30 جرعة | 1 كيلو — 1,490 EGP"
    assert check_reply(good, prices, required_facts=required_facts(facts)).ok

    dropped = "تحت أمرك، المقاسات موجودة."
    decision = check_reply(dropped, prices, required_facts=required_facts(facts))
    assert not decision.ok
    assert decision.blocked_reason == "facts_not_preserved"


def test_changed_size_is_blocked_even_when_the_link_still_has_it() -> None:
    reply = (
        "• بروتين ايزوليت بيف ريدريكس، المقاس: 1 كجم، السعر: 3,190 EGP\n"
        "https://example.test/products/بروتين-ايزوليت-بيف-2-كجم"
    )
    prices = [
        PriceValue(
            amount=Decimal("3190"),
            currency="EGP",
            product_name="بروتين ايزوليت بيف ريدريكس",
        )
    ]

    decision = check_reply(
        reply, prices, required_facts=required_facts(DETAILS_FACTS)
    )

    assert not decision.ok
    assert decision.blocked_reason == "facts_not_preserved"


def test_budget_question_adds_no_required_fact() -> None:
    facts = 'تمام — منتجات واي بروتين. ميزانيتك القصوى كام؟ اكتب رقم، أو "مش مهم".'

    assert required_facts(facts) == ()
    assert check_reply("عندنا واي بروتين، ميزانيتك كام؟").ok


def test_unconditional_refund_promise_is_blocked() -> None:
    decision = check_reply("متقلقش، هنرجعلك المبلغ كامل فورًا", [])

    assert not decision.ok
    assert decision.blocked_reason == "refund_promise"


def test_policy_refund_timeline_is_allowed() -> None:
    decision = check_reply(
        "بنرجع المبلغ خلال 2-7 أيام عمل بعد استلام المنتج وفحصه", []
    )

    assert decision.ok
