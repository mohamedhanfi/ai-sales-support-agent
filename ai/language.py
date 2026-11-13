"""Language detection for replies (SID 5.6).

Arabic script means Arabic. Latin-script Arabizi (for example ``3ayez`` or
``kam``) is treated as Arabic because the SID asks for an Arabic-script reply.
Everything else is English.
"""

from __future__ import annotations

import re

Language = str

_ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
_LATIN_RE = re.compile(r"[a-z]", re.IGNORECASE)
_ARABIZI_WORD_RE = re.compile(r"[a-z]*[23579][a-z]+|[a-z]+[23579][a-z]*", re.IGNORECASE)
_ARABIZI_TOKENS = frozenset(
    {
        "ana",
        "enta",
        "enti",
        "eh",
        "eih",
        "ezay",
        "ezayak",
        "feh",
        "fi",
        "kam",
        "bekam",
        "bkam",
        "3ayez",
        "3awez",
        "3ayza",
        "3aweza",
        "mesh",
        "msh",
        "leh",
        "lw",
        "ya",
        "yalla",
        "khalas",
        "ma3lesh",
        "mafish",
        "shokran",
        "sukran",
        "tayeb",
        "tamam",
        "awel",
        "keda",
    }
)


def detect_language(text: str | None) -> Language:
    """Return ``"ar"`` or ``"en"`` for one customer message."""

    if not text:
        return "ar"

    if _ARABIC_RE.search(text):
        return "ar"

    lowered = text.lower()
    tokens = re.findall(r"[a-z0-9]+", lowered)
    if any(token in _ARABIZI_TOKENS for token in tokens):
        return "ar"
    if any(_ARABIZI_WORD_RE.fullmatch(token) for token in tokens):
        return "ar"
    if _LATIN_RE.search(lowered):
        return "en"
    return "ar"


__all__ = ["Language", "detect_language"]
