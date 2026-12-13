"""Composer deduplication tests (E2E D-02/D-06)."""

from ai.composer import compose_reply


def _result(name: str, block_id: str, block_text: str) -> dict:
    return {"name": name, "block": {"block_id": block_id, "block_text": block_text}}


def test_composer_skips_block_already_written_by_model() -> None:
    block_text = "• 1. Alpha — 2 منتج\n• 2. Beta — 1 منتج"
    # Model already wrote the list (Arabic-Indic digits this time).
    model_text = "دي باقي البراندات:\n• ١. Alpha — ٢ منتج\n• ٢. Beta — ١ منتج"
    composed = compose_reply(
        model_text,
        [_result("list_brands", "list_brands", block_text)],
    )
    assert composed.auto_appended == []
    assert composed.text.count("Alpha") == 1


def test_composer_appends_at_most_one_block() -> None:
    composed = compose_reply(
        "تمام، دي التفاصيل:",
        [
            _result("get_variants", "get_variants", "• 30 جرعة — 450 EGP"),
            _result("get_details", "get_details", "• السعر: 450.0"),
        ],
    )
    assert composed.auto_appended == ["get_variants"]
    assert "30 جرعة" in composed.text
    assert "السعر: 450.0" not in composed.text


def test_composer_still_appends_unreferenced_block_once() -> None:
    composed = compose_reply(
        "تمام، دي البراندات:",
        [_result("list_brands", "list_brands", "• Alpha — 2 منتج")],
    )
    assert composed.auto_appended == ["list_brands"]
    assert "Alpha" in composed.text
