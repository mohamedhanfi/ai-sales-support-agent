from database.search.normalize import normalize, normalize_digits, tokenize


def test_normalize_handles_none_and_empty() -> None:
    assert normalize(None) == ""
    assert normalize("") == ""
    assert normalize("   ") == ""


def test_normalize_strips_diacritics_and_tatweel() -> None:
    assert normalize("كَرْيَاتِين") == "كرياتين"
    assert normalize("مـــن") == "من"


def test_normalize_unifies_arabic_letter_forms() -> None:
    assert normalize("أحمد") == "احمد"
    assert normalize("إبراهيم") == "ابراهيم"
    assert normalize("آدم") == "ادم"
    assert normalize("مؤمن") == "مومن"
    assert normalize("مسئول") == "مسيول"
    assert normalize("مصطفى") == "مصطفي"
    assert normalize("كرة") == "كره"


def test_normalize_converts_arabic_indic_digits() -> None:
    assert normalize("١٢٣") == "123"
    assert normalize("۱۲۳") == "123"
    assert normalize_digits("جرعة ٢٥٠") == "جرعة 250"


def test_normalize_lowercases_and_removes_punctuation() -> None:
    assert normalize("WHEY Protein") == "whey protein"
    assert normalize("واي، بروتين!") == "واي بروتين"
    assert normalize("  واي   بروتين  ") == "واي بروتين"


def test_tokenize_preserves_order_and_drops_duplicates() -> None:
    assert tokenize("Protein protein بروتين بروتين") == ["protein", "بروتين"]
    assert tokenize(None) == []
