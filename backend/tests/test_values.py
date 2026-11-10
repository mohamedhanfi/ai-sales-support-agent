from datetime import datetime

from backend.ingestion.values import (
    category_from_collections,
    clean_text,
    is_placeholder,
    normalize_price_text,
    parse_bool,
    parse_datetime,
)


def test_placeholders_are_recognized() -> None:
    assert is_placeholder(None)
    assert is_placeholder("")
    assert is_placeholder("   ")
    assert is_placeholder("غير متوفر")
    assert is_placeholder("N/A")
    assert is_placeholder("n a")
    assert is_placeholder("None")
    assert is_placeholder("غير متوفر المتجر لا ينشر المكونات")


def test_real_values_are_not_placeholders() -> None:
    assert not is_placeholder("بروتين")
    assert not is_placeholder("100")


def test_clean_text_strips_and_drops_placeholders() -> None:
    assert clean_text("  بروتين  ") == "بروتين"
    assert clean_text("غير متوفر") is None
    assert clean_text(None) is None
    assert clean_text("  ") is None


def test_parse_bool() -> None:
    assert parse_bool("true") is True
    assert parse_bool("0") is False
    assert parse_bool("maybe") is None
    assert parse_bool(None, default=True) is True


def test_parse_datetime_utc_and_offsets() -> None:
    assert parse_datetime("2026-11-01T10:00:00Z") == datetime(2026, 11, 1, 10, 0)
    assert parse_datetime("2026-11-01T10:00:00+02:00") == datetime(
        2026, 11, 1, 8, 0
    )
    assert parse_datetime("2026-11-01") == datetime(2026, 11, 1)
    assert parse_datetime("not a date") is None


def test_category_skips_marketing_collections() -> None:
    collections = [{"title": "Home page"}, {"title": "بروتين"}]
    assert category_from_collections(collections, None) == "بروتين"
    assert category_from_collections([{"title": "الأكثر مبيعًا"}], None) is None
    assert category_from_collections(None, None) is None


def test_category_can_fall_back_to_tags() -> None:
    assert category_from_collections(None, [{"title": "بروتين"}]) == "بروتين"
    assert category_from_collections(None, ["بروتين"]) == "بروتين"


def test_normalize_price_text_converts_digits_and_separators() -> None:
    assert normalize_price_text("١٬٢٣٤٫٥") == "1,234.5"
