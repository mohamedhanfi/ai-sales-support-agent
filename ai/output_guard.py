"""Output guard for AI replies (SID 5.8).

Every AI reply passes through this pure function before it is sent:

* every price mentioned in the reply must exist in that run's tool output;
* a disease-treatment or cure claim is blocked.
* the model's own words (outside ``[[block:<id>]]`` blocks) must not contain:
  URLs, prices, Markdown, "متاح حاليًا"/"available now", handoff claims
  without a tool call, or product/brand names not in this turn's tool results.

Price checking has two layers:

1. **Grounding.** The amount (and currency, when the reply names one) must match
   a price a tool returned in this run.
2. **Association.** When the tool prices carry a product name, the guard finds
   the product named closest to the number in the same line and requires the
   price to belong to *that* product. This catches "product A costs 1500" when
   1500 is product B's price and A costs 1000.

Association is a line-level heuristic, not a proof: a reply that names no
product near the number falls back to plain grounding, and a number far from
every name is judged against all returned prices. The evaluation set still
carries price-swap cases, and the long-term fix remains rendering prices from
structured data instead of trusting free text (SID 5.8).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any

from database.search.normalize import normalize, normalize_digits

_AMOUNT_QUANTUM = Decimal("0.01")
# Short names ("2 kg", "واي") are too ambiguous to associate by proximity.
_MIN_PRODUCT_NAME_LENGTH = 4

# Block markers: ``[[block:<block_id>]]``.
_BLOCK_MARKER_RE = re.compile(r"\[\[block:([^\]]+)\]\]")

# Agent-led mode restrictions apply only when AGENT_MODE=agent_led.
try:
    from ai.config import ai_settings

    _AGENT_LED_MODE = ai_settings.agent_mode == "agent_led"
except Exception:  # pragma: no cover - settings not available in tests
    _AGENT_LED_MODE = False

# Facts block parsing (agent writes every reply; see SID 5.2 and 5.8).
_OPTION_ROW_RE = re.compile(r"^(\d+)\s*[.)\-]\s*(.+)$")
_COUNT_RE = re.compile(r"\d+")
_DATA_LABELS = frozenset(
    normalize(label)
    for label in ("المقاس", "السعر", "الوزن", "السعرات", "size", "price", "weight")
)

# Markdown patterns that are not allowed in the model's own words.
_MARKDOWN_RE = re.compile(
    r"(\*\*|__)(.+?)\1|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|^[ \t]{0,3}#{1,6}[ \t]*"
)

# "Available now" / "متاح حاليًا" - must not appear in model's own words.
_AVAILABLE_NOW_RE = re.compile(
    r"متاح حاليا|متاح حالياً|available now|in stock|متوفر حالياً", re.IGNORECASE
)

# Handoff claim patterns in model's own words (without tool call).
_HANDOFF_CLAIM_RE = re.compile(
    r"طلبت من الفريق|طلبت من حد|طلبت من موظف|هحوّلك|هحّولك|"
    r"i asked the team|i asked a team member|i forwarded it|i've asked|"
    r"i've forwarded|i contacted the team|i contacted a human",
    re.IGNORECASE,
)



@dataclass(frozen=True)
class PriceValue:
    """A structured price returned by a tool.

    ``product_name`` is set by the tools and lets the guard check that a quoted
    price belongs to the product named next to it. It is optional so callers
    that only know the amount keep working.
    """

    amount: Decimal
    currency: str | None = None
    product_id: int | None = None
    variant_id: int | None = None
    product_name: str | None = None


@dataclass(frozen=True)
class PriceClaim:
    """One price candidate and where it appears in the reply."""

    amount: Decimal
    currency: str | None
    start: int
    end: int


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


def _claims(text: str) -> list[PriceClaim]:
    """Return every price candidate with its position in ``text``."""

    numbers = _number_positions(text)
    if not numbers:
        return []

    alias_positions = _positions(text, CURRENCY_ALIASES)
    keyword_positions: list[tuple[int, int]] = []
    lowered = text.lower()
    for keyword in PRICE_KEYWORDS:
        for match in re.finditer(_alias_pattern(keyword), lowered):
            keyword_positions.append((match.start(), match.end()))

    claims: list[PriceClaim] = []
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

        claims.append(
            PriceClaim(amount=amount, currency=currency, start=start, end=end)
        )

    return claims


def extract_prices(text: str) -> list[PriceValue]:
    """Extract price candidates from a reply.

    A candidate is a number next to a currency alias, or a number that follows
    a price keyword. Quantities such as ``2 kg`` or ``3 scoops`` are ignored
    because they are neither next to a currency nor after a price keyword.
    """

    unique: dict[tuple[Decimal, str | None], PriceValue] = {}
    for claim in _claims(text):
        unique.setdefault(
            (claim.amount, claim.currency),
            PriceValue(amount=claim.amount, currency=claim.currency),
        )
    return list(unique.values())


def _amount_key(price: PriceValue) -> Decimal | None:
    try:
        return price.amount.quantize(_AMOUNT_QUANTUM)
    except (InvalidOperation, ValueError):
        return None


def _claim_matches(claim: PriceClaim, amount: Decimal, currency: str | None) -> bool:
    if amount != claim.amount:
        return False
    if claim.currency is None or currency is None:
        return True
    return currency == claim.currency


# Budget words that mark a number as the customer's own constraint rather than
# a product price. A reply may repeat the budget the customer gave ("في حدود
# 1500 جنيه عندك الاختيارات دي") without a tool call: it is not a price claim.
_BUDGET_HINTS = (
    "في حدود",
    "حدود",
    "ميزاني",
    "ميزانية",
    "تحت",
    "اقل من",
    "أقل من",
    "بحد اقصى",
    "بحد أقصى",
    "max",
    "budget",
    "under",
    "up to",
    "around",
)


def _budget_amount(value: Decimal | float | int | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(_AMOUNT_QUANTUM)
    except (InvalidOperation, ValueError):
        return None


def _is_budget_echo(
    text: str,
    claim: PriceClaim,
    budget_amount: Decimal | None,
) -> bool:
    """Return whether ``claim`` restates the customer's budget.

    Only a number that equals the saved budget and sits after an explicit
    budget word is exempt. A price keyword before the number ("سعره 1500")
    keeps it a product-price claim, and a different amount is always checked
    against the tool output.
    """

    if budget_amount is None or claim.amount != budget_amount:
        return False
    line_start = text.rfind("\n", 0, claim.start) + 1
    prefix = normalize(text[line_start:claim.start])
    if any(normalize(keyword) in prefix for keyword in PRICE_KEYWORDS):
        # "سعره في حدود 1500" still claims a product price.
        return False
    return any(normalize(hint) in prefix for hint in _BUDGET_HINTS)


# Unconditional refund/replacement promises the assistant must never make:
# only staff can commit to money back or a replacement, per return policy.
_REFUND_PROMISES = (
    "هنرجعلك المبلغ",
    "هنرجع لك المبلغ",
    "نرجعلك المبلغ",
    "استرداد كامل",
    "المبلغ كامل",
    "هنستبدل",
    "استبدال فوري",
    "تعويض كامل",
    "full refund guaranteed",
    "money back guaranteed",
    "refund immediately",
    "we will refund you in full",
    "replacement guaranteed",
)


def _refund_promise(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(phrase) in normalized for phrase in _REFUND_PROMISES)


def _name_pattern(name: str) -> str:
    """Whole-token pattern for a normalized product name."""

    pattern = _alias_pattern(name)
    if name[0].isdigit():
        pattern = r"(?<![0-9])" + pattern
    if name[-1].isdigit():
        pattern += r"(?![0-9])"
    return pattern


def _line_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    return line_start, line_end


@lru_cache(maxsize=64)
def _name_variants(priced_names: tuple[str, ...]) -> dict[str, str]:
    """Map each searchable name form to the full priced product name.

    The model often shortens a long product name to its leading tokens
    (``كرياتين بلاتنيوم`` for ``كرياتين بلاتنيوم مونوهيدرات``). A shortened form
    is accepted only when it identifies exactly one priced name, so an
    ambiguous prefix such as ``كرياتين مونوهيدرات`` never associates a price by
    guesswork.
    """

    variants: dict[str, str] = {name: name for name in priced_names}
    for name in priced_names:
        tokens = name.split()
        for length in range(len(tokens) - 1, 1, -1):
            prefix = " ".join(tokens[:length])
            if len(prefix) < _MIN_PRODUCT_NAME_LENGTH:
                break
            owners = {
                other
                for other in priced_names
                if other == prefix or other.startswith(prefix + " ")
            }
            if len(owners) != 1:
                # Shorter prefixes can only match more names.
                break
            variants.setdefault(prefix, name)
    return variants


def _claimed_product_name(
    text: str,
    claim: PriceClaim,
    priced_names: tuple[str, ...],
) -> str | None:
    """Return the product name written closest to this claim on its line.

    The comparison happens in normalized text so diacritics and Arabic letter
    variants do not hide a name. The claim's offset is scaled into that
    normalized string; the exact offset is irrelevant because only relative
    distance within one line is used.

    Returns the full priced name, including when the reply used an unambiguous
    shortened form of it.
    """

    if not priced_names:
        return None
    line_start, line_end = _line_bounds(text, claim.start, claim.end)
    segment = text[line_start:line_end]
    if not segment.strip():
        return None
    segment_norm = normalize(segment)
    if not segment_norm:
        return None
    # Position of the claim inside the normalized segment. Normalizing the
    # prefix keeps the offset exact even when punctuation/diacritics are
    # removed (scaling by a whole-line ratio drifts on mixed text).
    position = len(normalize(segment[: claim.start - line_start]))

    best: tuple[int, int] | None = None
    best_name: str | None = None
    for variant, full_name in _name_variants(priced_names).items():
        for match in re.finditer(_name_pattern(variant), segment_norm):
            # Distance to where the name starts. A reply writes either
            # "name — price" or "price (name)"; measuring only the end of the
            # name would associate the number with the previous item.
            if match.start() <= position <= match.end():
                distance = 0
            else:
                distance = abs(match.start() - position)
            key = (distance, -len(variant))
            if best is None or key < best:
                best = key
                best_name = full_name
    return best_name


def _grounded(
    text: str,
    claim: PriceClaim,
    prices: list[PriceValue],
) -> bool:
    priced_names = tuple(
        sorted(
            {
                normalized
                for price in prices
                if price.product_name
                and len(normalized := normalize(price.product_name))
                >= _MIN_PRODUCT_NAME_LENGTH
            }
        )
    )
    claimed = _claimed_product_name(text, claim, priced_names)
    if claimed is not None:
        owners = [
            price
            for price in prices
            if price.product_name and normalize(price.product_name) == claimed
        ]
        if owners:
            return any(
                amount is not None and _claim_matches(claim, amount, price.currency)
                for price in owners
                if (amount := _amount_key(price)) is not None
            )
    return any(
        amount is not None and _claim_matches(claim, amount, price.currency)
        for price in prices
        if (amount := _amount_key(price)) is not None
    )


_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_DIGIT_LETTER_RE = re.compile(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)")
_THOUSANDS_RE = re.compile(r"(?<=\d)[,\u066c](?=\d)")

# Unit and currency spellings that mean the same fact (SID 5.8).
_UNIT_ALIASES: dict[str, str] = {}


def _register_aliases(target: str, words: tuple[str, ...]) -> None:
    for word in words:
        normalized = normalize(word)
        if normalized and " " not in normalized:
            _UNIT_ALIASES[normalized] = target


_register_aliases(
    "kg",
    ("كجم", "كيلو", "كيلوجرام", "كيلوغرام", "كيلوجرامات", "kg", "kgs", "kilo",
     "kilos", "kilogram", "kilograms"),
)
_register_aliases("g", ("جم", "جرام", "جرامات", "g", "gram", "grams"))
_register_aliases("mg", ("ملجم", "مليجرام", "mg"))
_register_aliases("l", ("لتر", "liter", "litre", "liters", "litres", "l"))
_register_aliases("ml", ("مل", "ml"))
_register_aliases(
    "serving", ("سكوب", "سكوبات", "مغرفة", "مغارف", "scoop", "scoops", "serving",
                "servings")
)
_register_aliases(
    "tablet", ("قرص", "أقراص", "اقراص", "tablet", "tablets", "tab", "tabs")
)
_register_aliases(
    "capsule", ("كبسولة", "كبسولات", "capsule", "capsules", "cap", "caps")
)
for _alias, _code in CURRENCY_ALIASES.items():
    _normalized_alias = normalize(_alias)
    if len(_normalized_alias) > 1 and " " not in _normalized_alias:
        _UNIT_ALIASES[_normalized_alias] = _code.lower()

_FACT_UNIT_TOKENS = frozenset(_UNIT_ALIASES.values())


def _fact_tokens(text: str) -> list[str]:
    """Return normalized tokens with digits split from the words next to them.

    ``normalize`` folds letters, digits and punctuation, so ``3,190 EGP`` and
    ``3190 egp`` compare equal, and a unit or currency alias maps to one code
    (``2 كيلو`` = ``2 كجم`` = ``2 kg``, ``جنيه`` = ``EGP``). Splitting ``2كجم``
    into ``2`` + ``كجم`` lets the fact match with or without the space.
    """

    tokens = _DIGIT_LETTER_RE.sub(" ", normalize(_THOUSANDS_RE.sub("", text))).split()
    return [_UNIT_ALIASES.get(token, token) for token in tokens]


def _has_sequence(tokens: list[str], needle: list[str]) -> bool:
    size = len(needle)
    return any(
        tokens[index : index + size] == needle
        for index in range(len(tokens) - size + 1)
    )


def _facts_preserved(text: str, required_facts: tuple[str, ...]) -> bool:
    """Return whether every authoritative catalog fact appears in ``text``.

    Links are not searched: a URL repeats names and sizes as part of the
    address, which would hide a wrong fact stated in the prose.
    """

    tokens = _fact_tokens(_URL_RE.sub(" ", text))
    for fact in required_facts:
        needle = _fact_tokens(fact)
        if needle and not _has_sequence(tokens, needle):
            return False
    return True


def _segment_fact(segment: str) -> str | None:
    """Return the part of an option-row segment that must survive.

    A size or a price is kept whole (``2 كجم``, ``3,190 EGP``); a bare count
    keeps only its number, so ``5 منتج`` is not blocked when the agent writes
    ``5 منتجات``.
    """

    normalized = normalize(segment)
    if not normalized:
        return None
    tokens = normalized.split()
    if any(_UNIT_ALIASES.get(token, token) in _FACT_UNIT_TOKENS for token in tokens):
        # Return the raw segment: ``_fact_tokens`` removes thousands separators
        # before normalizing, so ``1,490 EGP`` stays one amount, not ``1 490``.
        return segment.strip()
    amount = _COUNT_RE.search(normalized)
    return amount.group(0) if amount else None


def required_facts(facts: str) -> tuple[str, ...]:
    """Return the catalog facts that the agent's reply must still contain.

    Option rows (``• 3. اسم — 2 كجم — 3,190 EGP``) carry identity: the item
    name and the size/price numbers must reappear. Data fields (size, price,
    weight) keep their value. Prose fields (description, warnings, link) may be
    rephrased, because the agent writes the reply; the guard protects the hard
    data, not the wording. A conversational fact (a budget question) is not
    listed at all.
    """

    required: list[str] = []
    for raw in (facts or "").splitlines():
        line = raw.strip()
        if not line.startswith("•"):
            continue
        body = line[1:].strip()
        row = _OPTION_ROW_RE.match(body)
        if row is not None:
            segments = [part.strip() for part in row.group(2).split("—")]
            name = segments[0]
            if name:
                required.append(name)
            for segment in segments[1:]:
                fact = _segment_fact(segment)
                if fact:
                    required.append(fact)
            continue
        label, separator, value = body.partition(":")
        if separator and normalize(label) in _DATA_LABELS:
            value = value.strip()
            if value:
                required.append(value)
    return tuple(required)


def check_reply(
    text: str,
    tool_prices: list[PriceValue] | tuple[PriceValue, ...] = (),
    required_facts: tuple[str, ...] = (),
    blocks: list[dict[str, Any]] | None = None,
    tool_product_names: tuple[str, ...] = (),
    handoff_called: bool = False,
    customer_budget: Decimal | float | int | None = None,
) -> GuardDecision:
    """Return whether ``text`` is safe to send.

    ``required_facts`` carries the authoritative catalog data (item names, sizes,
    prices) that the model was asked to keep. When the reply drops or rewrites
    one of them, it is blocked instead of guessed.

    ``blocks`` are the customer-ready blocks from tool results. The text inside
    blocks is written by code and is exempt from the model's-own-words checks.
    ``tool_product_names`` are product/brand names returned by tools this turn;
    the model may mention them but not others.
    ``handoff_called`` is ``True`` when ``request_human_handoff`` was called
    this turn; without it, a handoff claim in the model's words is a violation.
    ``customer_budget`` is the saved budget constraint. Repeating it after a
    budget word is not a product-price claim, so it is not grounded as one.
    """

    if _medical_claim(text):
        return GuardDecision(ok=False, blocked_reason="medical_claim")

    if _refund_promise(text):
        return GuardDecision(ok=False, blocked_reason="refund_promise")

    if required_facts and not _facts_preserved(text, required_facts):
        return GuardDecision(ok=False, blocked_reason="facts_not_preserved")

    # Split text into model's own words (outside blocks) and block text.
    model_words = _strip_blocks(text, blocks or [])

    # Price grounding only on the model's own words.
    prices = [price for price in tool_prices if price.amount is not None]
    budget_amount = _budget_amount(customer_budget)
    for claim in _claims(model_words):
        if _is_budget_echo(model_words, claim, budget_amount):
            continue
        if not _grounded(model_words, claim, prices):
            return GuardDecision(ok=False, blocked_reason="price_not_grounded")

    # --- Part 6: model's-own-words checks (agent_led mode only) ---
    if _AGENT_LED_MODE:
        # URLs not allowed in model's own words.
        if _URL_RE.search(model_words):
            return GuardDecision(ok=False, blocked_reason="url_in_model_words")

        # Markdown not allowed in model's own words.
        if _MARKDOWN_RE.search(model_words):
            return GuardDecision(ok=False, blocked_reason="markdown_in_model_words")

        # "متاح حاليًا" / "available now" not allowed.
        if _AVAILABLE_NOW_RE.search(model_words):
            return GuardDecision(ok=False, blocked_reason="availability_claim")

        # Handoff claim without tool call.
        if _HANDOFF_CLAIM_RE.search(model_words) and not handoff_called:
            return GuardDecision(
                ok=False, blocked_reason="handoff_claim_without_tool"
            )

        # Product/brand names not in tool results.
        if tool_product_names:
            for name in _extract_names(model_words):
                if name not in tool_product_names:
                    return GuardDecision(
                        ok=False, blocked_reason="unknown_product_or_brand"
                    )

    return GuardDecision(ok=True)


def _strip_blocks(
    text: str, blocks: list[dict[str, Any]]
) -> str:
    """Return ``text`` with block content removed, keeping only the model's
    own words. Unknown markers are left as-is (they will be stripped by the
    composer)."""

    blocks_by_id = {b.get("block_id"): b for b in blocks if b.get("block_id")}

    def _replace(match: re.Match[str]) -> str:
        block_id = match.group(1)
        if block_id in blocks_by_id:
            return ""  # Remove block content from model's words
        return match.group(0)  # Keep unknown markers

    return _BLOCK_MARKER_RE.sub(_replace, text)


def _extract_names(text: str) -> list[str]:
    """Extract candidate product/brand names from text.

    Simple heuristic: capitalized words or quoted phrases. Used to detect
    names the model invented that are not in tool results.
    """
    names: list[str] = []
    for match in re.finditer(r"[A-Za-z\u0621-\u064a][A-Za-z\u0621-\u064a\s]{2,}", text):
        candidate = match.group(0).strip()
        if len(candidate) >= 3:
            names.append(normalize(candidate))
    return names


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


__all__ = [
    "CURRENCY_ALIASES",
    "GuardDecision",
    "MEDICAL_CLAIM_PATTERNS",
    "PRICE_KEYWORDS",
    "PriceClaim",
    "PriceValue",
    "check_reply",
    "extract_prices",
    "required_facts",
]
