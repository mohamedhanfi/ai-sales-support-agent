"""Price parsing for ingestion (SID 6.3).

The parser is deliberately conservative: anything ambiguous becomes ``None``
with a warning instead of being averaged or guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from backend.ingestion.values import normalize_price_text

_CENTS = Decimal("0.01")
_RANGE_RE = re.compile(
    r"\d\s*(?:-|–|—|to|الى|إلى)\s*\d",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_CURRENCY_RE = re.compile(
    r"(?:egp|usd|sar|aed|le|جنيه|ج\.?\s*م|ريال|درهم|\$|£|€)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedPrice:
    value: Decimal | None
    raw: object
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


def parse_price(value: object) -> ParsedPrice:
    """Parse a source price into a non-negative ``Decimal`` or ``None``."""

    if value is None:
        return ParsedPrice(None, value)
    if isinstance(value, bool):
        return ParsedPrice(None, value, "boolean is not a price")
    if isinstance(value, (int, float, Decimal)):
        try:
            parsed = _quantize(Decimal(str(value)))
        except InvalidOperation:
            return ParsedPrice(None, value, "not a number")
        if parsed < 0:
            return ParsedPrice(None, value, "negative price")
        return ParsedPrice(parsed, value)

    text = normalize_price_text(str(value))
    if not text:
        return ParsedPrice(None, value)

    if text.strip().startswith(("-", "−")):
        return ParsedPrice(None, value, "negative price")
    if _RANGE_RE.search(text):
        return ParsedPrice(None, value, "ambiguous price range")
    if "%" in text:
        return ParsedPrice(None, value, "percentage is not a price")

    text = _CURRENCY_RE.sub(" ", text)
    text = text.replace(" ", "")

    if re.fullmatch(r"\d{1,3}\.\d{3}", text):
        return ParsedPrice(None, value, "ambiguous thousands separator")

    if "," in text:
        if _THOUSANDS_RE.fullmatch(text):
            text = text.replace(",", "")
        else:
            return ParsedPrice(None, value, "ambiguous thousands separator")

    numbers = _NUMBER_RE.findall(text)
    if len(numbers) != 1:
        return ParsedPrice(None, value, "expected exactly one number")

    try:
        parsed = _quantize(Decimal(numbers[0]))
    except InvalidOperation:
        return ParsedPrice(None, value, "not a number")
    if parsed < 0:
        return ParsedPrice(None, value, "negative price")
    return ParsedPrice(parsed, value)


__all__ = ["ParsedPrice", "parse_price"]
