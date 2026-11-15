"""Small value helpers shared by the ingestion scripts."""

from __future__ import annotations

from datetime import date, datetime, timezone

from database.search.normalize import normalize, normalize_digits

# Whole-cell placeholders. They are compared after ``normalize()`` so spacing,
# diacritics and Arabic-Indic digits do not matter.
PLACEHOLDER_VALUES = frozenset(
    {
        "غير متوفر",
        "غير متاح",
        "غير محدد",
        "غير مصنف",
        "لا يوجد",
        "لايوجد",
        "لا ينطبق",
        "لاينطبق",
        "غير معروف",
        "n a",
        "na",
        "none",
        "null",
    }
)

# A value that starts with one of these is a placeholder too ("غير متوفر
# (المتجر لا ينشر ...)"). "-" and "N/A" are handled explicitly.
PLACEHOLDER_PREFIXES = (
    "غير متوفر",
    "غير محدد",
    "لا ينطبق",
    "n a",
    "n/a",
)

# Marketing collections that must not become a product category.
CATEGORY_SKIP_TITLES = frozenset(
    {
        normalize("Home page"),
        normalize("اطلب عينة مجانية"),
        normalize("اطلب عينه مجانيه"),
        normalize("الأكثر مبيعًا"),
        normalize("الأكثر مبيعا"),
    }
)


def is_placeholder(value: object) -> bool:
    """Return ``True`` for empty values and the approved placeholder strings."""

    if value is None:
        return True
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return True
    if text in {"-", "—", "–"}:
        return True
    normalized = normalize(text)
    if not normalized or normalized in PLACEHOLDER_VALUES:
        return True
    return any(normalized.startswith(prefix) for prefix in PLACEHOLDER_PREFIXES)


def clean_text(value: object) -> str | None:
    """Strip a scalar; placeholders and empty strings become ``None``."""

    if value is None or is_placeholder(value):
        return None
    if isinstance(value, str):
        text = value.replace("\r\n", "\n").strip()
        return text or None
    return str(value).strip() or None


def parse_bool(value: object, default: bool | None = None) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


def parse_datetime(value: object) -> datetime | None:
    """Parse a source timestamp into a naive UTC datetime.

    Accepts ISO-8601 (with ``Z`` or an offset), a plain date, and the
    ``YYYY-MM-DD HH:MM`` form used by the spreadsheet export.
    """

    if value is None or is_placeholder(value):
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None

    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def category_from_collections(
    collections: object,
    tags: object,
    skip_titles: frozenset[str] = CATEGORY_SKIP_TITLES,
) -> str | None:
    """Pick the first non-marketing collection (or tag) title.

    Missing categories stay ``None``; nothing is guessed.
    """

    def titles(value: object) -> list[str]:
        if not isinstance(value, list):
            return []
        result: list[str] = []
        for item in value:
            if isinstance(item, dict):
                title = item.get("title")
            else:
                title = item
            if isinstance(title, str) and title.strip():
                result.append(title.strip())
        return result

    for title in titles(collections) + titles(tags):
        if normalize(title) in skip_titles:
            continue
        return title
    return None


def normalize_price_text(value: str) -> str:
    """Normalize digits and common Arabic punctuation before price parsing."""

    text = normalize_digits(value).strip()
    return text.replace("٬", ",").replace("،", ",").replace("٫", ".")


__all__ = [
    "CATEGORY_SKIP_TITLES",
    "PLACEHOLDER_PREFIXES",
    "PLACEHOLDER_VALUES",
    "category_from_collections",
    "clean_text",
    "is_placeholder",
    "normalize_price_text",
    "parse_bool",
    "parse_datetime",
]
