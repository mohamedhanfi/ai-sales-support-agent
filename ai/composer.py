"""Reply composer for agent-led mode (Part 6).

The model writes a reply that may contain markers of the form
``[[block:<block_id>]]``. The composer replaces each marker with the matching
``block_text`` from a tool result. Unknown markers are removed and logged.

If a display tool (``list_brands``, ``list_products``, ``get_variants``,
``get_details``, ``compare_variants``) was called in this turn and its block is
not referenced by any marker, that block is appended at the end and
``auto_appended_block`` is logged.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from database.search.normalize import normalize_digits

logger = logging.getLogger(__name__)

_BLOCK_MARKER_RE = re.compile(r"\[\[block:([^\]]+)\]\]")

# Tools whose results carry a customer-ready block.
DISPLAY_TOOLS = frozenset(
    {
        "list_brands",
        "list_products",
        "get_variants",
        "get_details",
        "compare_variants",
    }
)


@dataclass
class ComposedReply:
    """The composed reply plus metadata about block usage."""

    text: str
    blocks_used: list[str]
    auto_appended: list[str]
    unknown_markers: list[str]


def compose_reply(
    model_text: str,
    tool_results: list[dict[str, Any]],
) -> ComposedReply:
    """Replace ``[[block:<id>]]`` markers with block text and auto-append
    unreferenced display-tool blocks.

    Returns the composed text and a record of which blocks were used, which
    were auto-appended, and which markers were unknown.
    """

    # Index blocks by their block_id.
    blocks_by_id: dict[str, dict[str, Any]] = {}
    for result in tool_results:
        block = result.get("block")
        if block and block.get("block_id"):
            blocks_by_id[block["block_id"]] = block

    used_block_ids: set[str] = set()
    unknown_markers: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        block_id = match.group(1)
        block = blocks_by_id.get(block_id)
        if block is None:
            unknown_markers.append(block_id)
            logger.warning("unknown block marker referenced: %r", block_id)
            return ""
        used_block_ids.add(block_id)
        return block.get("block_text", "")

    composed = _BLOCK_MARKER_RE.sub(_replace, model_text)

    def _normalized_lines(text: str) -> list[str]:
        return [
            re.sub(r"\s+", " ", normalize_digits(line)).strip().lower()
            for line in text.splitlines()
            if line.strip()
        ]

    def _already_present(block_text: str) -> bool:
        """True when the model already wrote most of this block itself."""

        block_lines = _normalized_lines(block_text)
        if not block_lines:
            return False
        haystack = " \n".join(_normalized_lines(composed))
        present = sum(1 for line in block_lines if line in haystack)
        return present / len(block_lines) >= 0.6

    def _model_already_listed() -> bool:
        return any(line.strip().startswith("•") for line in composed.splitlines())

    # Auto-append blocks from display tools that were not referenced. Skip a
    # block the model already wrote out, skip appending when the model already
    # presented its own list, and append at most one block per reply so tool
    # details do not bury the answer (E2E D-02/D-06).
    auto_appended: list[str] = []
    for result in tool_results:
        tool_name = result.get("name", "")
        if tool_name not in DISPLAY_TOOLS:
            continue
        block = result.get("block")
        if not block:
            continue
        block_id = block.get("block_id")
        if not block_id or block_id in used_block_ids:
            continue
        appended_text = block.get("block_text", "")
        if not appended_text:
            continue
        if auto_appended or _already_present(appended_text) or _model_already_listed():
            continue
        composed = (composed + "\n\n" + appended_text).strip()
        auto_appended.append(block_id)
        logger.warning(
            "auto-appended block %r from tool %r", block_id, tool_name
        )

    return ComposedReply(
        text=composed,
        blocks_used=sorted(used_block_ids),
        auto_appended=auto_appended,
        unknown_markers=unknown_markers,
    )


__all__ = ["ComposedReply", "compose_reply", "DISPLAY_TOOLS"]
