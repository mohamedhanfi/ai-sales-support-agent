"""Output guard for AI replies (SID 5.8).

Every AI reply passes through this pure function before it is sent:

* every price mentioned in the reply must exist in that run's tool output;
* disease-treatment or cure claims are blocked.

The guard is intentionally conservative. It does not try to prove that a price
belongs to the product named in the sentence; that known limitation is covered
by the evaluation set's price-swap cases (SID 5.8).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from database.search.normalize import normalize, normalize_digits

_AMOUNT_QUANTUM = Decimal("0.01")


@dataclass(frozen=True)
class PriceValue:
    """A structured price returned by a tool."""

    amount: Decimal
    currency: str | None = None
    product_id: int | None = None
    variant_id: int | None = None


@dataclass(frozen=True)
class GuardDecision:
    """Outcome of the output guard."""

    ok: bool
    blocked_reason: str | None = None


# Currency aliases map to ISO-like codes. Keys are matched case-insensitively;
# Arabic keys are also matched after removing diacritics.
CURRENCY_ALIASES: dict[str, str] = {
    "جنيه": "EGP",
    "جنيهات": "EGP",
    "ج.م": "EGP",
    "ج م": "EGP",
    "egp": "EGP",
    "l.e": "EGP",
    "le": "EGP",
    "e£": "EGP",
    "pound": "EGP",
    "pounds": "EGP",
    "دولار": "USD",
    "usd": "USD",
    "$": "USD",
    "ريال": "SAR",
    "sar": "SAR",
    "ر.س": "SAR",
    "درهم": "AED",
    "aed": "AED",
    "د.إ": "AED",
    "يورو": "EUR",
    "eur": "EUR",
    "€": "EUR",
    "gbp": "GBP",
}

# Keywords that introduce a price even when no currency word follows.
PRICE_KEYWORDS = (
    "السعر",
    "سعر",
    "بكام",
    "كام",
    "price",
    "cost",
    "how much",
)

# Disease/treatment claims. Only verb-like forms are listed so ordinary words
# such as the noun "علاج" in "consult a doctor for treatment" do not trip it.
MEDICAL_CLAIM_PATTERNS = (
    "يعالج",
    "تعالج",
    "يشفي",
    "تشفي",
    "شفاء",
    "يقضي على المرض",
    "cures",
    "cure",
    "treats",
    "treat",
    "heals",
    "heal",
    "remedy",
)

_NEGATIONS = (
    "لا ",
    "ليس ",
    "مش ",
    "غير ",
    "not ",
    "not a ",
    "isn't ",
    "isn't a ",
    "does not ",
    "doesn't ",
    "no ",
)

_NUMBER_RE = re.compile(r"\d[\d.,\u066b\u066c]*(?:\s\d{3})*(?:[.,]\d+)?")
_ARABIC_DIGITS_RE = re.compile(r"[\u0660-\u0669\u06f0-\u06f9]")
_ARABIC_LETTER_RE = re.compile(r"[\u0621-\u064a]")


def _normalize_amount(raw: str) -> Decimal | None:
    """Parse a number after normalizing Arabic digits and separators."""

    value = normalize_digits(raw).strip().replace("\u00a0", " ")
    value = value.replace("\u066c", ",").replace("\u066b", ".")
    value = re.sub(r"\s+", "", value)
    if not value or not re.search(r"\d", value):
        return None

    has_dot = "." in value
    has_comma = "," in value

    if has_dot and has_comma:
        decimal_sep = "." if value.rfind(".") > value.rfind(",") else ","
        thousands_sep = "," if decimal_sep == "." else "."
        value = value.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif has_comma:
        parts = value.split(",")
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2:
            value = f"{parts[0]}.{parts[1]}"
        else:
            value = value.replace(",", "")
    elif has_dot:
        parts = value.split(".")
        if len(parts) > 2:
            value = "".join(parts)
        elif len(parts) == 2 and len(parts[1]) == 3 and 1 <= len(parts[0]) <= 3:
            # "1.500" in an Arabic price context is one thousand five hundred.
            value = "".join(parts)
        else:
            value = f"{parts[0]}.{parts[1]}"

    try:
        return Decimal(value).quantize(_AMOUNT_QUANTUM)
    except (InvalidOperation, ValueError):
        return None


def _alias_pattern(alias: str) -> str:
    """Match an alias as a whole token.

    ASCII aliases must not touch other Latin letters because ``le`` would
    otherwise match inside ``supplements``. Arabic aliases must not touch other
    Arabic letters because ``ج م`` would otherwise match across the word break
    in a brand such as ``سترونج ماسل``.
    """

    escaped = re.escape(alias)
    if alias.isascii():
        return rf"(?<![a-z]){escaped}(?![a-z])"
    prefix = r"(?<![\u0621-\u064a])" if _ARABIC_LETTER_RE.match(alias[0]) else ""
    suffix = r"(?![\u0621-\u064a])" if _ARABIC_LETTER_RE.match(alias[-1]) else ""
    return f"{prefix}{escaped}{suffix}"


def _positions(text: str, aliases: dict[str, str]) -> list[tuple[int, int, str]]:
    found: list[tuple[int, int, str]] = []
    lowered = text.lower()
    for alias, code in aliases.items():
        for match in re.finditer(_alias_pattern(alias), lowered):
            found.append((match.start(), match.end(), code))
    return found


def _number_positions(text: str) -> list[tuple[int, int, Decimal]]:
    found: list[tuple[int, int, Decimal]] = []
    for match in _NUMBER_RE.finditer(normalize_digits(text)):
        amount = _normalize_amount(match.group(0))
        if amount is not None:
            found.append((match.start(), match.end(), amount))
    return found


def extract_prices(text: str) -> list[PriceValue]:
    """Extract price candidates from a reply.

    A candidate is a number next to a currency alias, or a number that follows
    a price keyword. Quantities such as ``2 kg`` or ``3 scoops`` are ignored
    because they are neither next to a currency nor after a price keyword.
    """

    numbers = _number_positions(text)
    if not numbers:
        return []

    alias_positions = _positions(text, CURRENCY_ALIASES)
    keyword_positions: list[tuple[int, int]] = []
    lowered = text.lower()
    for keyword in PRICE_KEYWORDS:
        for match in re.finditer(_alias_pattern(keyword), lowered):
            keyword_positions.append((match.start(), match.end()))

    candidates: dict[tuple[Decimal, str | None], PriceValue] = {}

    for start, end, amount in numbers:
        currency: str | None = None
        for alias_start, alias_end, code in alias_positions:
            gap = alias_start - end if alias_start >= end else start - alias_end
            if not (0 <= gap <= 6):
                continue
            # A currency on another line belongs to another row, not this
            # number: in a bullet list "EGP 1,490\n• 2." the "2" is an index.
            between = (
                text[end:alias_start] if alias_start >= end else text[alias_end:start]
            )
            if "\n" in between:
                continue
            currency = code
            break

        if currency is None:
            for key_start, key_end in keyword_positions:
                gap = start - key_end
                if 0 <= gap <= 20 and "\n" not in text[key_end:start]:
                    currency = None
                    break
            else:
                continue

        key = (amount, currency)
        if key not in candidates:
            candidates[key] = PriceValue(amount=amount, currency=currency)

    return list(candidates.values())


def _medical_claim(text: str) -> bool:
    normalized = normalize(text)
    for pattern in MEDICAL_CLAIM_PATTERNS:
        needle = normalize(pattern)
        if pattern.isascii():
            expression = rf"(?<![a-z]){re.escape(needle)}(?![a-z])"
        else:
            expression = re.escape(needle)
        for match in re.finditer(expression, normalized):
            prefix = normalized[max(0, match.start() - 12) : match.start()]
            if not any(prefix.endswith(negation) for negation in _NEGATIONS):
                return True
    return False


def check_reply(
    text: str,
    tool_prices: list[PriceValue] | tuple[PriceValue, ...] = (),
) -> GuardDecision:
    """Return whether ``text`` is safe to send."""

    if _medical_claim(text):
        return GuardDecision(ok=False, blocked_reason="medical_claim")

    structured = {
        (price.amount.quantize(_AMOUNT_QUANTUM), price.currency)
        for price in tool_prices
        if price.amount is not None
    }

    for candidate in extract_prices(text):
        if candidate.currency is not None:
            grounded = (candidate.amount, candidate.currency) in structured
        else:
            grounded = any(
                amount == candidate.amount for amount, _currency in structured
            )
        if not grounded:
            return GuardDecision(ok=False, blocked_reason="price_not_grounded")

    return GuardDecision(ok=True)


__all__ = [
    "CURRENCY_ALIASES",
    "GuardDecision",
    "MEDICAL_CLAIM_PATTERNS",
    "PRICE_KEYWORDS",
    "PriceValue",
    "check_reply",
    "extract_prices",
]
