from backend.ingestion.urls import validate_product_url


def test_valid_urls_are_kept_verbatim() -> None:
    url = "https://example.com/منتج/واحد"
    assert validate_product_url(url) == (url, None)
    assert validate_product_url("http://example.com/p/1") == (
        "http://example.com/p/1",
        None,
    )


def test_empty_and_placeholder_urls_become_none() -> None:
    assert validate_product_url(None) == (None, None)
    assert validate_product_url("غير متوفر") == (None, None)


def test_invalid_urls_return_an_error() -> None:
    assert validate_product_url("example.com/p/1")[1] is not None
    assert validate_product_url("ftp://example.com/p/1")[1] is not None
    assert validate_product_url("https://example.com/a b")[1] is not None
    assert validate_product_url("https://localhost/p/1")[1] is not None
