"""Plain-text output normalization (SID 5.8 / 12.3).

Chat replies must never contain Markdown. The sanitizer is a pure function and
runs on every reply before the output guard so the guard sees the exact text the
customer will receive.

Only real Markdown tables are rewritten: a pipe inside a size label such as
``30 جرعة | 1 كيلو`` is catalog data and must survive untouched.
"""

from __future__ import annotations

import re

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*\n?(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1")
_ITALIC_RE = re.compile(r"(?<![\w*])([*_])([^*_\n]+)\1(?![\w*])")
_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]*", re.MULTILINE)
_SEPARATOR_CELL_RE = re.compile(r":?-{3,}:?")
_BULLET_RE = re.compile(r"^[ \t]*[-*+][ \t]+", re.MULTILINE)
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def _is_separator(line: str) -> bool:
    """Return whether ``line`` is a Markdown table delimiter row."""

    stripped = line.strip()
    if "|" not in stripped or "-" not in stripped:
        return False
    cells = stripped.strip("|").split("|")
    return bool(cells) and all(
        _SEPARATOR_CELL_RE.fullmatch(cell.strip()) for cell in cells
    )


def _row_to_text(line: str) -> str:
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    return " — ".join(cell for cell in cells if cell)


def _convert_tables(text: str) -> str:
    lines = text.split("\n")
    rendered: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if "|" in line and _is_separator(following):
            rendered.append(_row_to_text(line))
            index += 2
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                rendered.append(_row_to_text(lines[index]))
                index += 1
            continue
        rendered.append(line)
        index += 1
    return "\n".join(rendered)


def sanitize_markdown(text: str) -> str:
    """Return chat-safe plain text.

    Links become ``label (url)``, code fences keep their body, emphasis markers
    are removed, headings lose their ``#``, Markdown tables become plain lines
    and list markers become ``•``. URLs, pipes in catalog labels, and ordinary
    punctuation are left untouched.
    """

    if not text:
        return ""

    value = _FENCE_RE.sub(lambda match: match.group(1).rstrip(), text)
    value = _LINK_RE.sub(lambda match: f"{match.group(1)} ({match.group(2)})", value)
    value = _INLINE_CODE_RE.sub(lambda match: match.group(1), value)
    value = _BOLD_RE.sub(lambda match: match.group(2), value)
    value = _ITALIC_RE.sub(lambda match: match.group(2), value)
    value = _HEADING_RE.sub("", value)
    value = _convert_tables(value)
    value = _BULLET_RE.sub("• ", value)
    value = _BLANK_LINES_RE.sub("\n\n", value)
    return value.strip()


__all__ = ["sanitize_markdown"]
