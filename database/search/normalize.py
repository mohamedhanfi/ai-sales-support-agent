"""Arabic/Latin text normalization used by search and ingestion (SID 6.4)."""

from __future__ import annotations

import re
import unicodedata

# Arabic harakat, Quranic marks, superscript alef and tatweel.
_DIACRITICS_RE = re.compile(
    "[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]"
)
_WHITESPACE_RE = re.compile(r"\s+")

_ARABIC_FOLD = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ؤ": "و",
        "ئ": "ي",
        "ى": "ي",
        "ة": "ه",
    }
)

_DIGITS = str.maketrans(
    {
        **{chr(0x0660 + i): str(i) for i in range(10)},  # Arabic-Indic
        **{chr(0x06F0 + i): str(i) for i in range(10)},  # Persian
    }
)


def normalize_digits(text: str) -> str:
    """Convert Arabic-Indic and Persian digits to Western digits."""

    return text.translate(_DIGITS)


def normalize(text: str | None) -> str:
    """Return the search/compare form of ``text``.

    Rules (SID 6.4): NFKC, strip diacritics and tatweel, unify alef/hamza
    forms, ``ى`` to ``ي``, ``ة`` to ``ه``, Arabic-Indic/Persian digits to
    Western, lowercase, remove punctuation, collapse whitespace.
    """

    if not text:
        return ""

    value = unicodedata.normalize("NFKC", str(text))
    value = _DIACRITICS_RE.sub("", value)
    value = value.translate(_ARABIC_FOLD)
    value = normalize_digits(value)
    value = value.lower()

    # Keep letters, digits and whitespace; everything else separates tokens.
    cleaned = "".join(
        character if character.isalnum() or character.isspace() else " "
        for character in value
    )
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def tokenize(text: str | None) -> list[str]:
    """Return normalized tokens in their original order (duplicates removed)."""

    seen: set[str] = set()
    tokens: list[str] = []
    for token in normalize(text).split():
        if token and token not in seen:
            seen.add(token)
            tokens.append(token)
    return tokens


__all__ = ["normalize", "normalize_digits", "tokenize"]
