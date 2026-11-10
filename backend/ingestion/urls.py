"""Product URL validation (SID 6.3)."""

from __future__ import annotations

from urllib.parse import urlsplit

from backend.ingestion.values import clean_text


def validate_product_url(value: object) -> tuple[str | None, str | None]:
    """Return ``(url, error)``.

    The source URLs contain unescaped Arabic path segments, so validation only
    checks the scheme and host (as SID 6.3 requires) and does not re-encode the
    path. Invalid values become ``None`` with a warning instead of being fixed.
    """

    text = clean_text(value)
    if text is None:
        return None, None
    if any(character.isspace() for character in text):
        return None, "URL contains whitespace"

    try:
        parts = urlsplit(text)
    except ValueError:
        return None, "URL cannot be parsed"

    if parts.scheme.lower() not in {"http", "https"}:
        return None, "URL scheme must be http or https"
    if not parts.netloc or "." not in parts.netloc:
        return None, "URL has no valid host"
    return text, None


__all__ = ["validate_product_url"]
