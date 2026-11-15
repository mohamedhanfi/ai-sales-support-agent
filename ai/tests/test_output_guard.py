from decimal import Decimal

from ai.output_guard import PriceValue, check_reply, extract_prices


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
