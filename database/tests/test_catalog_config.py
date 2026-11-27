from database.search.catalog_config import brand_search_text, load_brand_aliases


def test_brand_search_text_indexes_arabic_english_and_aliases() -> None:
    text = brand_search_text(
        "ريد ريكس", "Red Rex", "red_rex", load_brand_aliases()
    )
    assert "ريد ريكس" in text
    assert "red rex" in text
    assert "ريدريكس" in text


def test_brand_search_text_deduplicates_identical_forms() -> None:
    assert brand_search_text("DemoLab", "DemoLab", "demolab") == "demolab"
