import pytest

from database.search.synonyms import (
    DEFAULT_SYNONYMS_PATH,
    get_synonyms,
    load_synonyms,
)


def test_shipped_synonyms_have_nineteen_groups() -> None:
    index = load_synonyms(DEFAULT_SYNONYMS_PATH)
    assert len(index.groups) == 19


def test_expansion_is_symmetric_for_arabic_and_english() -> None:
    index = get_synonyms()
    arabic = set(index.expand("كرياتين"))
    english = set(index.expand("creatine"))
    assert arabic == english
    assert "كرياتين" in arabic
    assert "creatine" in arabic


def test_expansion_keeps_unknown_terms_unchanged() -> None:
    index = get_synonyms()
    assert index.expand("منتج-غير-معروف") == ("منتج غير معروف",)


def test_group_lookup_normalizes_input() -> None:
    index = get_synonyms()
    assert index.group_of("كَرْيَاتِين") == "creatine"
    assert index.group_of("WHEY") == "protein"


def test_multi_word_terms_are_indexed_as_phrases() -> None:
    index = get_synonyms()
    # Multi-word terms are phrase synonyms; token expansion still works.
    assert index.phrase_group("واي بروتين") == "protein"
    assert "واي" in index.expand("واي بروتين".split()[0])


def test_duplicate_term_across_groups_is_rejected(tmp_path) -> None:
    path = tmp_path / "synonyms.yaml"
    path.write_text(
        "groups:\n"
        "  - name: a\n"
        "    terms: [protein]\n"
        "  - name: b\n"
        "    terms: [protein]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="appears in both"):
        load_synonyms(path)


def test_malformed_file_is_rejected(tmp_path) -> None:
    path = tmp_path / "synonyms.yaml"
    path.write_text("groups: not-a-list\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_synonyms(path)
