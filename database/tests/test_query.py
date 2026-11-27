from database.search.query import parse_query


def _surfaces(text: str) -> tuple[str, ...]:
    return tuple(term.surface for term in parse_query(text))


def test_arabic_price_wording_is_removed() -> None:
    assert _surfaces("سعر واي بروتين") == ("واي بروتين",)


def test_english_request_wording_is_removed() -> None:
    assert _surfaces("do you have whey protein") == ("whey protein",)


def test_single_letter_tokens_are_dropped() -> None:
    assert _surfaces("كرياتين x") == ("كرياتين",)
    assert parse_query("د") == ()


def test_phrase_synonym_is_one_concept() -> None:
    terms = parse_query("بري ورك")
    assert len(terms) == 1
    term = terms[0]
    assert term.surface == "بري ورك"
    assert "بري ورك اوت" in term.alternatives
    assert "pre workout" in term.alternatives
    assert "بري" in term.alternatives
    assert "ورك" in term.alternatives


def test_phrase_components_survive_the_arabic_article() -> None:
    terms = parse_query("أحماض أمينية")
    assert len(terms) == 1
    assert terms[0].surface == "احماض امينيه"
    assert "احماض" in terms[0].alternatives
    assert "امينيه" in terms[0].alternatives
    assert "امينو" in terms[0].alternatives


def test_longest_phrase_wins() -> None:
    terms = parse_query("بري ورك اوت")
    assert len(terms) == 1
    assert terms[0].surface == "بري ورك اوت"


def test_specific_vitamin_is_not_the_whole_vitamins_group() -> None:
    terms = parse_query("فيتامين د")
    assert len(terms) == 1
    assert terms[0].surface == "فيتامين د"
    # The D-specific spellings are alternatives; the bare word "فيتامين" is
    # not, because that would return every multivitamin.
    assert "فيتامين d3" in terms[0].alternatives
    assert "vitamin d" in terms[0].alternatives
    assert "d3" in terms[0].alternatives
    assert "فيتامين" not in terms[0].alternatives


def test_broad_vitamin_query_keeps_the_whole_group() -> None:
    terms = parse_query("فيتامينات")
    assert len(terms) == 1
    assert "فيتامين" in terms[0].alternatives
    assert "معادن" in terms[0].alternatives
