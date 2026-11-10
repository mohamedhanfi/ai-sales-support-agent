from decimal import Decimal

import pytest

from backend.ingestion.prices import parse_price


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (None, None),
        (0, Decimal("0.00")),
        (1400, Decimal("1400.00")),
        ("1400", Decimal("1400.00")),
        ("1,400", Decimal("1400.00")),
        ("١٢٥", Decimal("125.00")),
        ("EGP 1,390.00", Decimal("1390.00")),
        ("1,390 جنيه", Decimal("1390.00")),
        ("2.5", Decimal("2.50")),
    ],
)
def test_parse_price_accepts_clear_values(source, expected) -> None:
    parsed = parse_price(source)
    assert parsed.error is None
    assert parsed.value == expected


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("125 - 140", "ambiguous price range"),
        ("125 إلى 140", "ambiguous price range"),
        ("1.400", "ambiguous thousands separator"),
        ("12.345", "ambiguous thousands separator"),
        ("100%", "percentage is not a price"),
        ("-5", "negative price"),
        ("abc", "expected exactly one number"),
        (True, "boolean is not a price"),
    ],
)
def test_parse_price_rejects_ambiguous_values(source, message) -> None:
    parsed = parse_price(source)
    assert parsed.value is None
    assert parsed.error == message


def test_parse_price_keeps_zero_and_raw_value() -> None:
    parsed = parse_price("0")
    assert parsed.value == Decimal("0.00")
    assert parsed.raw == "0"
