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

def test_contains_term_arabic_prefix_allowed_but_not_infix() -> None:
    from database.search.catalog_config import contains_term

    # Arabic proclitic prefixes are attached in text; match should work.
    assert contains_term("\u0627\u0644\u0643\u062a\u0627\u0628", "\u0643\u062a\u0627\u0628")  # ?????? / ????
    assert contains_term("\u0628\u0627\u0644\u0643\u062a\u0627\u0628", "\u0643\u062a\u0627\u0628")  # ??????? / ????
    assert contains_term("\u0648\u0627\u0644\u0643\u062a\u0627\u0628", "\u0643\u062a\u0627\u0628")  # ??????? / ????

    # Bare single-letter proclitics (wa/bi/li/ka attached) also match when the
    # following boundary holds; Egyptian customers write these routinely.
    assert contains_term("\u0648\u0628\u0631\u0648\u062a\u064a\u0646", "\u0628\u0631\u0648\u062a\u064a\u0646")
    assert contains_term("\u0648\u0643\u0631\u064a\u0627\u062a\u064a\u0646", "\u0643\u0631\u064a\u0627\u062a\u064a\u0646")
    assert contains_term("\u0628\u0643\u0631\u064a\u0627\u062a\u064a\u0646", "\u0643\u0631\u064a\u0627\u062a\u064a\u0646")
    assert contains_term("\u0648\u0628\u0631\u0648\u062a\u064a\u0646 \u0648\u0643\u0631\u064a\u0627\u062a\u064a\u0646", "\u0643\u0631\u064a\u0627\u062a\u064a\u0646")
    # ...but the end boundary still blocks infix matches with a suffix letter.
    assert not contains_term("\u0628\u0643\u0631\u064a\u0627\u062a\u064a\u0646\u0647", "\u0643\u0631\u064a\u0627\u062a\u064a\u0646")

    # Infix inside a larger unrelated word must NOT match (root cause of intent bug).
    assert not contains_term("\u0641\u0648\u0627\u064a\u062f", "\u0648\u0627\u064a")  # ????? contains ???
    assert not contains_term("\u0633\u0648\u0627\u064a", "\u0648\u0627\u064a")  # ???? contains ???
    assert not contains_term("\u0645\u0648\u0627\u0632\u064a\u0646", "\u0648\u0627\u064a")  # ?????? contains ???

    # Whole-word / standalone still matches.
    assert contains_term("\u0648\u0627\u064a \u0628\u0631\u0648\u062a\u064a\u0646", "\u0648\u0627\u064a")
    assert contains_term("whey protein", "whey")
    assert not contains_term("preworkout", "work")
