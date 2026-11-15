"""Markdown sanitizer tests (SID 5.8)."""

from ai.text import sanitize_markdown


def test_bold_italic_and_inline_code_are_unwrapped() -> None:
    text = "**عرض** و _مهم_ و `كود`"
    assert sanitize_markdown(text) == "عرض و مهم و كود"


def test_links_become_label_and_url() -> None:
    text = "شوف [المنتج](https://example.test/p?x=1&y=2) هنا"
    assert sanitize_markdown(text) == (
        "شوف المنتج (https://example.test/p?x=1&y=2) هنا"
    )


def test_headings_and_list_markers() -> None:
    text = "# عنوان\n\n- أول\n* تاني\n+ تالت"
    assert sanitize_markdown(text) == "عنوان\n\n• أول\n• تاني\n• تالت"


def test_tables_become_plain_lines() -> None:
    text = "| المنتج | السعر |\n| --- | --- |\n| واي | 1500 |"
    cleaned = sanitize_markdown(text)
    assert "|" not in cleaned
    assert "---" not in cleaned
    assert "المنتج — السعر" in cleaned
    assert "واي — 1500" in cleaned


def test_code_fence_keeps_the_body() -> None:
    assert sanitize_markdown("```text\nسطر\n```") == "سطر"


def test_pipe_inside_a_catalog_label_is_not_a_table() -> None:
    text = "• 1. واي — 30 جرعة | 1 كيلو — 1,490 EGP"
    assert sanitize_markdown(text) == text


def test_plain_arabic_and_urls_are_untouched() -> None:
    text = "سعر واي بروتين 1,500 EGP\nhttps://example.test/p"
    assert sanitize_markdown(text) == text


def test_blank_lines_are_collapsed() -> None:
    assert sanitize_markdown("أ\n\n\n\nب") == "أ\n\nب"
