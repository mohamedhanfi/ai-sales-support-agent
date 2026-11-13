from ai.language import detect_language


def test_arabic_script_is_arabic() -> None:
    assert detect_language("عايز بروتين") == "ar"


def test_english_is_english() -> None:
    assert detect_language("Do you have whey protein?") == "en"


def test_arabizi_is_arabic() -> None:
    assert detect_language("3ayez whey protein, kam?") == "ar"


def test_empty_defaults_to_arabic() -> None:
    assert detect_language(None) == "ar"
    assert detect_language("") == "ar"
