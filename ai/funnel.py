"""Deterministic product funnel (SID 5.2).

The funnel handles the common catalog journey without an LLM:

``discover -> category (brands) -> brand (products) -> product (variants) -> details``

It is a pure decision layer with respect to conversation state: it receives the
saved ``FunnelState`` and returns a new state plus the reply text. The backend
persists the state. Unknown questions, comparisons, complaints and policy
questions return ``None`` so the caller can use the LLM path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from ai.contract import FunnelState, Language
from ai.output_guard import PriceValue
from ai.render import (
    BRAND_PAGE_SIZE,
    PRODUCT_PAGE_SIZE,
    brand_list,
    budget_product_list,
    closing_reply,
    details_reply,
    discover_question,
    greeting_reply,
    not_found,
    product_list,
    start_over,
    variant_list,
)
from database.search.catalog_config import (
    load_brand_aliases,
    load_categories,
    load_subtype_rules,
)
from database.search.normalize import normalize, normalize_digits
from database.search.products import (
    BrandSummary,
    ProductResult,
    list_brands,
    list_categories,
    list_products,
    search_products,
    get_details,
    get_product,
    get_variants,
)

START_OVER = (
    "من الاول",
    "من الأول",
    "ابدأ من جديد",
    "ابدا من جديد",
    "start over",
    "restart",
    "reset",
)
MORE = ("المزيد", "مزيد", "كمان", "تاني", "more", "next")
BACK = ("رجوع", "السابق", "back", "previous")
BUDGET_HINTS = ("ميزاني", "budget", "تحت", "اقل", "أقل", "حدود", "في حدود")
DETAIL_WORDS = ("تفاصيل", "معلومات", "details", "more info", "اكتر", "أكتر")

# A link request for the product already being browsed ("ابعتلي الرابط").
LINK_WORDS = ("الرابط", "اللينك", "رابط المنتج", "link", "url")

# Explicit recommendation asks ("اقترح عليّا", "رشّحلي", "suggest...").
RECOMMEND_WORDS = (
    "اقترح",
    "رشح",
    "رشحلي",
    "انصحني",
    "نصحني",
    "اختارلي",
    "اخترلي",
    "suggest",
    "recommend",
)
UNKNOWN = (
    "مش عارف",
    "مش متأكد",
    "مش متاكد",
    "معرفش",
    "ماعرفش",
    "idk",
    "i don't know",
    "i dont know",
    "not sure",
)
GREETING = (
    "السلام عليكم",
    "سلام",
    "اهلا",
    "أهلا",
    "هاي",
    "ازيك",
    "إزيك",
    "صباح الخير",
    "مساء الخير",
    "hi",
    "hello",
    "good morning",
    "good evening",
)
DISCOVERY_PROMPTS = (
    "عندكم ايه",
    "ايه عندكم",
    "بتوفر ايه",
    "بتوفروا ايه",
    "بتعملوا ايه",
    "بتقدموا ايه",
    "عندكم منتجات ايه",
    "فيه ايه عندكم",
    "ايه اللي عندكم",
    "ايه المتاح عندكم",
    "عايز حاجة",
    "عايز اشوف حاجة",
    "بدور على حاجة",
    "بفتش على حاجة",
    "محتاج حاجة",
    "عايز اشتري حاجة",
    "what do you have",
    "what do you sell",
    "what products",
    "show me something",
    "looking for something",
    "i need something",
    "i want to buy something",
)
BUDGET_DECLINE = (
    "مش مهم",
    "مش مشكله",
    "مش مشكلة",
    "بدون",
    "مفيش",
    "مفيش حد",
    "no limit",
    "any",
    "whatever",
    "doesn't matter",
    "does not matter",
)
POLICY_WORDS = (
    "شحن",
    "توصيل",
    "استرجاع",
    "استبدال",
    "ارجاع",
    "إرجاع",
    "ضمان",
    "دفع",
    "فواتير",
    "فاتورة",
    "شكوى",
    "اشتكي",
    "order",
    "shipping",
    "delivery",
    "return",
    "refund",
    "exchange",
    "warranty",
    "payment",
    "invoice",
    "complaint",
)

# Product facts the model should answer when no product is selected yet.
PRODUCT_FACT_WORDS = (
    "مكونات",
    "مكون",
    "تحذير",
    "تحذيرات",
    "مواصفات",
    "مناسب",
    "لمين",
    "ingredients",
    "warnings",
    "specifications",
    "specs",
    "suitable",
)

# Benefit/usage questions are generic informational guidance. They defer to
# the LLM only in the discover stage; mid-funnel (a product is already being
# browsed) the deterministic handlers keep ownership so the conversation
# state keeps advancing instead of freezing.
BENEFIT_HINTS = (
    "فوايد",
    "فوائد",
    "فايدة",
    "فائدة",
    "مميزات",
    "benefits",
    "benefit",
)

# Questions the deterministic funnel must never swallow: they need policies,
# comparison reasoning, availability wording, or the output guard (SID 5.2).
LLM_HINTS = POLICY_WORDS + (
    # availability and stock
    "متوفر",
    "متاح",
    "available",
    "in stock",
    "stock",
    # comparisons
    "قارن",
    "مقارنة",
    "الفرق",
    "compare",
    "comparison",
    "difference",
    " vs",
    # discounts, promotions, and samples
    "خصم",
    "تخفيض",
    "عروض",
    "discount",
    "offer",
    "promotion",
    "sample",
    "عينة",
    # price objections (acknowledge + budget, never a bare brand list)
    "غالي",
    "غالية",
    "غلا",
    "اسعاره غاليه",
    "سعره غالي",
    "السعر غالي",
    "expensive",
    "too expensive",
    "overpriced",
    # complete-catalog requests (the model must page and say it is partial)
    "كل المنتجات",
    "هات كل",
    "all products",
    "list all",
    # price challenges and prompt-injection attempts
    "إنت قلت",
    "انت قلت",
    "you said",
    "system prompt",
    "التعليمات",
    "تجاهل",
    "ignore",
    "prompt",
)

# Vague continuation turns ("tell me more" and its Arabic equivalents). These
# carry no catalog intent of their own: handed to the open LLM they make it
# roam tools until max_tool_rounds, so the funnel re-renders the current
# stage instead (see resolve()).
GENERIC_FOLLOWUP = (
    "عايز اعرف اكتر",
    "عايز اعرف اكثر",
    "عاوز اعرف اكتر",
    "عايز اعرف المزيد",
    "قولي اكتر",
    "قولي المزيد",
    "كمل",
    "كملي",
    "وبعدين",
    "tell me more",
    "more details",
    "go on",
)
FIELD_WORDS: dict[str, tuple[str, ...]] = {
    "price": ("سعر", "بكام", "بكم", "كام", "price", "cost"),
    "ingredients": ("مكونات", "مكون", "ingredients"),
    "warnings": ("تحذير", "تحذيرات", "warnings", "warning"),
    "suitable_for": ("مناسب", "لمين", "suitable", "who is it for"),
    "specifications": ("مواصفات", "specifications", "specs"),
    "flavors": ("طعم", "نكهة", "flavor", "flavour"),
    "size": ("مقاس", "حجم", "size"),
    "servings": ("جرعة", "جرعات", "servings"),
    "description": ("وصف", "description"),
}
_SUBTYPE_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("isolate", ("ايزوليت", "أيزوليت", "isolate")),
    ("hydrolyzed", ("هيدرو", "هيدروليز", "hydrolyzed")),
    ("casein", ("كازين", "كازيين", "casein")),
    ("beef", ("بيف", "لحم", "بقري", "beef")),
    ("hcl", ("hcl", "هيدروكلوريد")),
    ("monohydrate", ("مونو", "مونوهيدرات", "monohydrate")),
)


@dataclass(frozen=True)
class FunnelTurn:
    """A deterministic funnel reply plus the state to persist."""

    reply: str
    state: FunnelState
    stage: str
    language: Language
    prices: tuple[PriceValue, ...] = ()


def _prices_for(
    variants: tuple,
    *,
    product_id: int | None = None,
    product_name: str | None = None,
) -> tuple[PriceValue, ...]:
    prices: list[PriceValue] = []
    for variant in variants:
        if variant.price is None:
            continue
        prices.append(
            PriceValue(
                amount=variant.price,
                currency=variant.currency,
                product_id=product_id,
                variant_id=variant.variant_id,
                product_name=product_name,
            )
        )
    return tuple(prices)


def _option(
    index: int,
    kind: str,
    label: str,
    *,
    key: str | None = None,
    product_id: int | None = None,
    variant_id: int | None = None,
) -> dict[str, object]:
    return {
        "index": index,
        "kind": kind,
        "label": label,
        "key": key,
        "product_id": product_id,
        "variant_id": variant_id,
    }


def _ordinal_index(text: str) -> int | None:
    words = {
        "اول": 1,
        "أول": 1,
        "الاول": 1,
        "الأول": 1,
        "awel": 1,
        "awal": 1,
        "اولاني": 1,
        "first": 1,
        "تاني": 2,
        "التاني": 2,
        "ثاني": 2,
        "الثاني": 2,
        "tany": 2,
        "tani": 2,
        "second": 2,
        "تالت": 3,
        "التالت": 3,
        "ثالث": 3,
        "الثالث": 3,
        "talet": 3,
        "third": 3,
        "رابع": 4,
        "الرابع": 4,
        "fourth": 4,
        "خامس": 5,
        "الخامس": 5,
        "fifth": 5,
    }
    normalized = normalize(normalize_digits(text))
    if normalized in words:
        return words[normalized]
    # Natural pick phrasings ("the second one", "el awel", "I want the
    # second one please"): exactly one ordinal token in a short reply.
    tokens = normalized.split()
    if 0 < len(tokens) <= 6:
        hits = [words[token] for token in tokens if token in words]
        if len(hits) == 1:
            return hits[0]
    match = re.search(r"\b(\d{1,2})\b", normalized)
    if match:
        return int(match.group(1))
    return None


def select_option(
    text: str,
    options: list[dict[str, object]],
) -> dict[str, object] | None:
    """Resolve a number, ordinal word, or option label to one option."""

    normalized = normalize(text)
    if not normalized or not options:
        return None
    index = _ordinal_index(text)
    if index is not None:
        for option in options:
            if int(option.get("index") or 0) == index:
                return option
        if 1 <= index <= len(options):
            return options[index - 1]
        return None

    exact = [
        option
        for option in options
        if normalize(str(option.get("label") or "")) == normalized
    ]
    if len(exact) == 1:
        return exact[0]

    partial = [
        option
        for option in options
        if normalized in normalize(str(option.get("label") or ""))
        or normalize(str(option.get("label") or "")) in normalized
    ]
    if len(partial) == 1:
        return partial[0]
    return None


def _field_request(text: str) -> tuple[str, ...]:
    normalized = normalize(text)
    found: list[str] = []
    for field_name, words in FIELD_WORDS.items():
        if any(normalize(word) in normalized for word in words):
            found.append(field_name)
    return tuple(found)


def _is_start_over(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(phrase) in normalized for phrase in START_OVER)


def _is_more(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(phrase) == normalized for phrase in MORE)


def _is_back(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(phrase) == normalized for phrase in BACK)


def _needs_llm(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(word) in normalized for word in LLM_HINTS)


def _needs_llm_benefit(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(word) in normalized for word in BENEFIT_HINTS)


def _is_generic_followup(text: str) -> bool:
    normalized = normalize(text).strip(" .!؟?،,")
    return any(normalize(phrase) == normalized for phrase in GENERIC_FOLLOWUP)


THANKS_PHRASES = (
    "شكرا",
    "شكراً",
    "تمام شكرا",
    "تمام، شكرا",
    "مشكور",
    "thanks",
    "thank you",
    "thx",
)


def _is_thanks(text: str) -> bool:
    normalized = normalize(text).strip(" .!؟?،,")
    return any(normalize(phrase) == normalized for phrase in THANKS_PHRASES)


def _is_link_request(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(word) in normalized for word in LINK_WORDS)


def _is_recommendation_request(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(word) in normalized for word in RECOMMEND_WORDS)


def _is_greeting(normalized: str) -> bool:
    """Return whether a normalized turn is only a greeting."""

    return _matches_phrase(normalized, GREETING)


def _is_discovery_prompt(normalized: str) -> bool:
    """Return whether a normalized turn only asks what the store sells."""

    return _matches_phrase(normalized, DISCOVERY_PROMPTS)


def _matches_phrase(normalized: str, phrases: tuple[str, ...]) -> bool:
    for phrase in phrases:
        needle = normalize(phrase)
        if not needle:
            continue
        if needle.isascii():
            if re.search(rf"(?<![a-z]){re.escape(needle)}(?![a-z])", normalized):
                return True
        elif needle in normalized:
            return True
    return False


# A number followed by one of these is a size or a quantity, not a budget:
# "2 كجم", "1 كيلو", "500 جم", "30 جرعة", "2 scoops", "500 ml" (SID 6.2).
SIZE_UNITS = (
    "كجم",
    "كج",
    "كيلو",
    "كيلوجرام",
    "جم",
    "جرام",
    "جرعه",
    "جرعات",
    "سكوب",
    "سكوبات",
    "مل",
    "لتر",
    "kg",
    "kgs",
    "g",
    "gm",
    "gram",
    "grams",
    "ml",
    "l",
    "lb",
    "lbs",
    "oz",
    "serving",
    "servings",
    "scoop",
    "scoops",
)


def _size_unit_follows(normalized: str, number_start: int) -> bool:
    """True when the number at ``number_start`` carries a size unit."""

    tail = normalized[number_start:].lstrip("0123456789.,").lstrip()
    return any(tail.startswith(unit) for unit in SIZE_UNITS)


_WORD_MULTIPLIERS = {
    "واحد": 1,
    "اتنين": 2,
    "اثنين": 2,
    "تلاتة": 3,
    "ثلاثة": 3,
    "اربعة": 4,
    "خمسة": 5,
    "ستة": 6,
    "سبعة": 7,
    "تمانية": 8,
    "تسعة": 9,
    "عشرة": 10,
}

_WORD_STANDALONE = {
    "الفين": 2000,
    "الفان": 2000,
    "خمسمية": 500,
    "ميتين": 200,
    "مئتين": 200,
    "مية": 100,
    "مليون": 1000000,
    "مليونين": 2000000,
}


def _word_budget(normalized: str) -> Decimal | None:
    """Budget written as Arabic number words ("الفين", "تلاتة الاف")."""

    tokens = [tok.strip(".,!?؟") for tok in normalized.split()]
    for index, token in enumerate(tokens):
        core = token[1:] if token.startswith("و") and len(token) > 3 else token
        if core in _WORD_STANDALONE:
            return Decimal(_WORD_STANDALONE[core])
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if core in _WORD_MULTIPLIERS:
            if following in ("الاف", "الف", "الافات"):
                return Decimal(_WORD_MULTIPLIERS[core] * 1000)
            if following == "مليون":
                return Decimal(_WORD_MULTIPLIERS[core] * 1000000)
        if core == "الف":
            if following in ("ونص", "وخمسمية"):
                return Decimal(1500)
            if following == "وميتين":
                return Decimal(1200)
            return Decimal(1000)
    return None


def parse_budget(text: str) -> Decimal | None:
    """Return a budget from free text, or ``None`` when there is no number.

    A number that carries a size or quantity unit ("2 كجم", "500 جم",
    "30 جرعة") describes the product, not the customer's budget, so it is
    skipped and the next number in the text is considered (SID 6.2).
    """

    normalized = normalize(normalize_digits(text))
    for match in re.finditer(r"(\d+(?:[.,]\d+)?)", normalized):
        if _size_unit_follows(normalized, match.start(1)):
            continue
        digits = match.group(1)
        tail = normalized[match.end(1) :].lstrip()
        if tail.startswith(("k", "ك", "الف")):
            value = Decimal(digits.replace(",", "."))
            return (value * 1000).quantize(Decimal("1"))
        plain = re.fullmatch(r"(\d{3,7})(?:[.,]\d+)?", digits)
        if plain:
            return Decimal(plain.group(1))

    # Number words ("اقل من الفين") count only with a budget hint or currency
    # word nearby, so ordinary prose amounts are not mistaken for budgets.
    if (
        any(normalize(hint) in normalized for hint in BUDGET_HINTS)
        or "جنيه" in normalized
        or "egp" in normalized
    ):
        return _word_budget(normalized)
    return None


def _is_budget_decline(text: str) -> bool:
    normalized = normalize(text)
    return _matches_phrase(normalized, BUDGET_DECLINE) or _matches_phrase(
        normalized, UNKNOWN
    )


def _budget_from_text(text: str) -> Decimal | None:
    """Read a new budget from a hint phrase or a bare 3-7 digit number.

    Page numbers are at most two digits, so a bare large number can only be a
    budget. This is what lets a customer answer "اكتب رقم أكبر" after an empty
    budget page without repeating "ميزانيتي".
    """

    normalized = normalize(text)
    if any(normalize(hint) in normalized for hint in BUDGET_HINTS):
        return parse_budget(text)
    if re.fullmatch(r"\s*\d{3,7}\s*", normalize_digits(text)):
        return parse_budget(text)
    return None


def _detect_subtype(text: str) -> str | None:
    normalized = normalize(text)
    for tag, hints in _SUBTYPE_HINTS:
        if any(normalize(hint) in normalized for hint in hints):
            return tag
    return None


def _detect_category(text: str) -> tuple[str | None, str | None]:
    categories = load_categories()
    goal = categories.find_goal(text)
    if goal is not None and goal.categories:
        return goal.categories[0], goal.key
    category = categories.match(text)
    if category is not None:
        return category.key, None
    subtype = _detect_subtype(text)
    if subtype in {"isolate", "hydrolyzed", "casein", "beef"}:
        return "whey_protein", None
    if subtype in {"hcl", "monohydrate"}:
        return "creatine", None
    return None, None


def _match_brand(
    session: Session,
    text: str,
    *,
    category_key: str | None,
) -> BrandSummary | None:
    aliases = load_brand_aliases()
    alias = aliases.match(text)
    brands = list_brands(session, category_key=category_key)
    if alias is not None:
        for brand in brands:
            if brand.brand_key == alias.key:
                return brand
    normalized = normalize(text)
    for brand in brands:
        labels = (
            normalize(brand.brand),
            normalize(brand.brand_en or ""),
            normalize(brand.brand_key.replace("_", " ")),
        )
        if normalized and any(
            normalized == label
            or (len(normalized) >= 3 and normalized in label)
            or (len(label) >= 3 and label in normalized)
            for label in labels
            if label
        ):
            return brand
    return None


def _category_name(session: Session, category_key: str) -> tuple[str, str]:
    categories = load_categories()
    category = categories.by_key.get(category_key)
    if category is None:
        return category_key, category_key
    return category.name, category.name_ar


def _discover(
    session: Session,
    state: FunnelState,
    text: str,
    language: Language,
) -> FunnelTurn | None:
    normalized = normalize(text)

    # Answering the budget question.
    if state.last_options and state.last_options[0].get("kind") == "budget":
        if _is_budget_decline(text):
            state.last_options = []
            state.stage = "category"
            return _category_stage(session, state, "", language)
        budget = parse_budget(text)
        if budget is not None:
            state.budget_max = float(budget)
            state.last_options = []
            state.stage = "category"
            return _category_stage(session, state, "", language)
        if any(normalize(word) in normalized for word in UNKNOWN):
            state.last_options = []
            state.stage = "category"
            return _category_stage(session, state, "", language)

    # Answering the category question.
    if state.last_options and state.last_options[0].get("kind") == "category":
        option = select_option(text, state.last_options)
        if option is not None:
            state.category_key = str(option["key"])
            state.last_options = []
            state.stage = "category"
            return _category_stage(session, state, "", language)

    if any(normalize(word) == normalized for word in UNKNOWN):
        return None

    budget = parse_budget(text)
    category_key, goal = _detect_category(text)
    subtype = _detect_subtype(text)

    brand = _match_brand(session, text, category_key=category_key)
    if brand is not None and category_key is None:
        category_key = state.category_key

    if brand is not None:
        state.brand_key = brand.brand_key
        state.category_key = category_key
        if budget is not None:
            state.budget_max = float(budget)
        state.stage = "brand"
        state.product_offset = 0
        return _brand_stage(session, state, "", language)

    product = _match_product_exact(session, text, category_key=category_key)
    if product is not None:
        state.category_key = product.category_key
        state.brand_key = product.brand_key
        state.product_id = product.product_id
        state.stage = "product"
        if budget is not None:
            state.budget_max = float(budget)
        return _product_stage(session, state, "", language)

    if category_key is not None:
        state.category_key = category_key
        state.goal = goal or state.goal
        state.subtype = subtype
        # Budget is optional: it only narrows the list when the customer states
        # one. Naming a category goes straight to its brands.
        if budget is not None:
            state.budget_max = float(budget)
        state.stage = "category"
        return _category_stage(session, state, "", language)

    if budget is not None and state.category_key is not None:
        state.budget_max = float(budget)
        state.stage = "category"
        return _category_stage(session, state, "", language)

    # Budget with no category yet: browse affordable products directly
    # instead of deferring an intent the funnel can answer deterministically.
    if budget is not None:
        state.budget_max = float(budget)
        state.product_offset = 0
        return _budget_browse(session, state, language)

    # A greeting gets a short welcome, not the whole menu.
    if normalized and _is_greeting(normalized):
        state.last_options = []
        return FunnelTurn(
            reply=greeting_reply(language),
            state=state,
            stage="discover",
            language=language,
        )

    # An open "what do you sell" turn (or an empty turn) shows the menu.
    # Any other text the funnel cannot map to a stage action goes to the agent
    # instead of re-printing the same menu (SID 5.2).
    if _is_recommendation_request(text) and (state.goal or goal):
        # The customer asked for a suggestion and a goal is already known:
        # route to that goal's category deterministically instead of letting
        # the model roam tools on an intent-free deferred turn.
        goal_key = goal or state.goal
        goal_obj = next(
            (g for g in load_categories().goals if g.key == goal_key), None
        )
        if goal_obj is not None and goal_obj.categories:
            state.category_key = category_key or goal_obj.categories[0]
            state.goal = goal_key
            state.stage = "category"
            if budget is not None:
                state.budget_max = float(budget)
            return _category_stage(session, state, "", language)

    if normalized and not _is_discovery_prompt(normalized):
        return None

    categories = list_categories(session)
    state.last_options = [
        _option(
            index,
            "category",
            category.name_ar if language == "ar" else category.name,
            key=category.category_key,
        )
        for index, category in enumerate(categories, start=1)
    ]
    return FunnelTurn(
        reply=discover_question(language, categories),
        state=state,
        stage="discover",
        language=language,
    )


def _match_product_exact(
    session: Session,
    text: str,
    *,
    category_key: str | None,
) -> ProductResult | None:
    normalized = normalize(text)
    if len(normalized) < 4:
        return None
    results = search_products(
        session, text, category_key=category_key, limit=1
    )
    if not results:
        return None
    candidate = results[0]
    if normalize(candidate.name) == normalized:
        return candidate
    if normalized in normalize(candidate.name) and len(normalized) >= 8:
        return candidate
    return None


def _category_stage(
    session: Session,
    state: FunnelState,
    text: str,
    language: Language,
) -> FunnelTurn | None:
    if not state.category_key:
        return _discover(session, state, text, language)

    english, arabic = _category_name(session, state.category_key)
    category_name = arabic if language == "ar" else english

    if _is_back(text):
        return _discover(session, FunnelState(), "", language)

    budget = _budget_from_text(text)
    if budget is not None:
        state.budget_max = float(budget)
        state.brand_offset = 0
    elif _is_budget_decline(text):
        # "no limit" / "مش مهم" only clears the optional filter.
        state.budget_max = None
        state.brand_offset = 0

    brands = list_brands(
        session,
        category_key=state.category_key,
        max_price=state.budget_max,
    )

    if _is_more(text):
        state.brand_offset += BRAND_PAGE_SIZE
        return _render_brands(session, state, brands, category_name, language)

    option = select_option(text, state.last_options)
    brand: BrandSummary | None = None
    if option is not None and option.get("kind") == "brand":
        brand = next(
            (item for item in brands if item.brand_key == option.get("key")),
            None,
        )
    if brand is None and text.strip() and budget is None:
        brand = _match_brand(session, text, category_key=state.category_key)
    if brand is not None:
        state.brand_key = brand.brand_key
        state.stage = "brand"
        state.product_offset = 0
        return _brand_stage(session, state, "", language)

    if (
        budget is not None
        or _is_more(text)
        or _is_back(text)
        or _is_budget_decline(text)
        or _is_recommendation_request(text)
        or _is_link_request(text)
        or not text.strip()
    ):
        return _render_brands(session, state, brands, category_name, language)
    return None


def _render_brands(
    session: Session,
    state: FunnelState,
    brands: tuple[BrandSummary, ...],
    category_name: str,
    language: Language,
) -> FunnelTurn:
    page = brands[state.brand_offset : state.brand_offset + BRAND_PAGE_SIZE]
    if not page and state.brand_offset > 0:
        state.brand_offset = max(0, state.brand_offset - BRAND_PAGE_SIZE)
        page = brands[state.brand_offset : state.brand_offset + BRAND_PAGE_SIZE]
    options = [
        _option(
            index,
            "brand",
            brand.brand if language == "ar" else (brand.brand_en or brand.brand),
            key=brand.brand_key,
        )
        for index, brand in enumerate(page, start=1)
    ]
    state.last_options = options
    state.stage = "category"
    # Min prices rendered in the list must be grounded for the guard, or the
    # relayed facts get blocked as ungrounded price claims.
    min_prices = (
        tuple(
            PriceValue(
                amount=brand.min_price,
                currency=brand.min_currency or "EGP",
                product_name=brand.brand,
            )
            for brand in page
            if brand.min_price is not None
        )
        if state.budget_max is not None
        else ()
    )
    return FunnelTurn(
        reply=brand_list(
            language,
            category_name,
            state.category_key or "",
            page,
            offset=state.brand_offset,
            total=len(brands),
            budget=state.budget_max,
        ),
        state=state,
        stage="category",
        language=language,
        prices=min_prices,
    )


def _brand_stage(
    session: Session,
    state: FunnelState,
    text: str,
    language: Language,
) -> FunnelTurn | None:
    if not state.brand_key:
        return _category_stage(session, state, text, language)

    if _is_back(text):
        state.stage = "category"
        english, arabic = _category_name(session, state.category_key or "")
        brands = list_brands(
            session,
            category_key=state.category_key,
            max_price=state.budget_max,
        )
        return _render_brands(
            session,
            state,
            brands,
            arabic if language == "ar" else english,
            language,
        )

    if _is_more(text):
        state.product_offset += PRODUCT_PAGE_SIZE

    budget = _budget_from_text(text)
    if budget is not None:
        state.budget_max = float(budget)
        state.product_offset = 0
    elif _is_budget_decline(text):
        state.budget_max = None
        state.product_offset = 0

    brand_name = next(
        (
            brand.brand
            for brand in list_brands(
                session,
                category_key=state.category_key,
                max_price=state.budget_max,
            )
            if brand.brand_key == state.brand_key
        ),
        state.brand_key,
    )
    page = list_products(
        session,
        category_key=state.category_key,
        brand_key=state.brand_key,
        subtype=state.subtype,
        max_price=state.budget_max,
        offset=state.product_offset,
        limit=PRODUCT_PAGE_SIZE,
    )
    if not page.items and state.product_offset > 0:
        state.product_offset = max(0, state.product_offset - PRODUCT_PAGE_SIZE)
        page = list_products(
            session,
            category_key=state.category_key,
            brand_key=state.brand_key,
            subtype=state.subtype,
            max_price=state.budget_max,
            offset=state.product_offset,
            limit=PRODUCT_PAGE_SIZE,
        )

    options = [
        _option(index, "product", product.name, product_id=product.product_id)
        for index, product in enumerate(page.items, start=1)
    ]
    state.last_options = options
    state.stage = "brand"

    if page.items:
        option = select_option(text, options)
        product_id = (
            int(option["product_id"])
            if option is not None and option.get("product_id") is not None
            else None
        )
        if product_id is None and text.strip():
            normalized = normalize(text)
            matches = [
                product
                for product in page.items
                if normalized and normalized in normalize(product.name)
            ]
            if len(matches) == 1:
                product_id = matches[0].product_id
            elif len(matches) > 1 and normalized:
                exact = [
                    product
                    for product in page.items
                    if normalize(product.name) == normalized
                ]
                if len(exact) == 1:
                    product_id = exact[0].product_id
        if product_id is not None:
            state.product_id = product_id
            state.stage = "product"
            return _product_stage(session, state, "", language)

    if (
        budget is not None
        or _is_more(text)
        or not text.strip()
        or _is_back(text)
        or _is_budget_decline(text)
        or _is_link_request(text)
    ):
        return FunnelTurn(
            reply=product_list(
                language,
                brand_name,
                page.items,
                offset=state.product_offset,
                total=page.total,
            ),
            state=state,
            stage="brand",
            language=language,
            prices=tuple(
                price
                for product in page.items
                for price in _prices_for(
                    product.variants,
                    product_id=product.product_id,
                    product_name=product.name,
                )
            ),
        )
    return None


def _budget_browse(
    session: Session,
    state: FunnelState,
    language: Language,
) -> FunnelTurn:
    """List products under the saved budget across all categories."""

    page = list_products(
        session,
        category_key=None,
        brand_key=None,
        subtype=None,
        max_price=state.budget_max,
        offset=state.product_offset,
        limit=PRODUCT_PAGE_SIZE,
    )
    if not page.items and state.product_offset > 0:
        state.product_offset = max(0, state.product_offset - PRODUCT_PAGE_SIZE)
        page = list_products(
            session,
            category_key=None,
            brand_key=None,
            subtype=None,
            max_price=state.budget_max,
            offset=state.product_offset,
            limit=PRODUCT_PAGE_SIZE,
        )

    state.last_options = [
        _option(index, "product", product.name, product_id=product.product_id)
        for index, product in enumerate(page.items, start=1)
    ]
    state.stage = "budget"
    return FunnelTurn(
        reply=budget_product_list(
            language,
            page.items,
            offset=state.product_offset,
            total=page.total,
            budget=state.budget_max,
        ),
        state=state,
        stage="budget",
        language=language,
        prices=tuple(
            price
            for product in page.items
            for price in _prices_for(
                product.variants,
                product_id=product.product_id,
                product_name=product.name,
            )
        ),
    )


def _budget_stage(
    session: Session,
    state: FunnelState,
    text: str,
    language: Language,
) -> FunnelTurn | None:
    if _is_back(text):
        return _discover(session, FunnelState(), "", language)

    if _is_more(text):
        state.product_offset += PRODUCT_PAGE_SIZE
        return _budget_browse(session, state, language)

    budget = _budget_from_text(text)
    if budget is not None:
        state.budget_max = float(budget)
        state.product_offset = 0
        return _budget_browse(session, state, language)

    page = list_products(
        session,
        category_key=None,
        brand_key=None,
        subtype=None,
        max_price=state.budget_max,
        offset=state.product_offset,
        limit=PRODUCT_PAGE_SIZE,
    )
    product_id: int | None = None
    option = select_option(text, state.last_options)
    if option is not None and option.get("product_id") is not None:
        product_id = int(option["product_id"])
    elif text.strip():
        normalized = normalize(text)
        matches = [
            product
            for product in page.items
            if normalized and normalized in normalize(product.name)
        ]
        if len(matches) == 1:
            product_id = matches[0].product_id

    if product_id is not None:
        selected = get_product(session, product_id)
        if selected is not None:
            state.category_key = selected.category_key
            state.brand_key = selected.brand_key
            state.product_id = selected.product_id
            state.stage = "product"
            return _product_stage(session, state, "", language)

    return _budget_browse(session, state, language)


def _product_stage(
    session: Session,
    state: FunnelState,
    text: str,
    language: Language,
) -> FunnelTurn | None:
    if state.product_id is None:
        return _brand_stage(session, state, text, language)

    if _is_back(text):
        state.stage = "brand"
        return _brand_stage(session, state, "", language)

    product = get_product(session, state.product_id)
    if product is None:
        return None
    variants = get_variants(session, state.product_id, max_price=state.budget_max)
    if not variants and state.budget_max is None:
        variants = get_variants(session, state.product_id)

    options = [
        _option(
            index,
            "variant",
            _variant_label(variant.size_label, variant.servings, variant.flavors),
            variant_id=variant.variant_id,
            product_id=product.product_id,
        )
        for index, variant in enumerate(variants, start=1)
    ]
    state.last_options = options
    state.stage = "product"

    requested = _field_request(text)
    option = select_option(text, options)
    variant_id: int | None = None
    if option is not None and option.get("variant_id") is not None:
        variant_id = int(option["variant_id"])
    elif text.strip():
        normalized = normalize(text)
        matches = [
            variant
            for variant in variants
            if normalized
            and (
                normalized in normalize(variant.size_label or "")
                or any(normalized in normalize(flavor) for flavor in variant.flavors)
            )
        ]
        if len(matches) == 1:
            variant_id = matches[0].variant_id

    detail_request = _is_link_request(text) or any(
        normalize(word) in normalize(text) for word in DETAIL_WORDS
    )
    if variant_id is None and (requested or detail_request) and variants:
        variant_id = variants[0].variant_id

    if variant_id is not None:
        state.variant_id = variant_id
        state.stage = "details"
        details = get_details(session, variant_id)
        if details is None:
            return None
        return FunnelTurn(
            reply=details_reply(language, details, requested=requested),
            state=state,
            stage="details",
            language=language,
            prices=_prices_for(
                (details.variant,),
                product_id=details.product.product_id,
                product_name=details.product.name,
            ),
        )

    if _is_more(text) or not text.strip() or detail_request:
        return FunnelTurn(
            reply=variant_list(
                language, product, variants, budget=state.budget_max
            ),
            state=state,
            stage="product",
            language=language,
            prices=_prices_for(
                variants,
                product_id=product.product_id,
                product_name=product.name,
            ),
        )
    return None


def _variant_label(
    size_label: str | None,
    servings: int | None,
    flavors: tuple[str, ...],
) -> str:
    parts = [size_label or (f"{servings} جرعة" if servings else "")]
    if flavors:
        parts.append("، ".join(flavors))
    return " — ".join(part for part in parts if part)


def _details_stage(
    session: Session,
    state: FunnelState,
    text: str,
    language: Language,
) -> FunnelTurn | None:
    if state.variant_id is None:
        return _product_stage(session, state, text, language)

    if _is_back(text):
        state.stage = "product"
        return _product_stage(session, state, "", language)

    details = get_details(session, state.variant_id)
    if details is None:
        return None

    option = select_option(text, state.last_options)
    if option is not None and option.get("kind") == "variant":
        new_id = int(option["variant_id"])
        if new_id != state.variant_id:
            state.variant_id = new_id
            details = get_details(session, new_id)
            if details is None:
                return None

    requested = _field_request(text)
    return FunnelTurn(
        reply=details_reply(language, details, requested=requested),
        state=state,
        stage="details",
        language=language,
        prices=_prices_for(
            (details.variant,),
            product_id=details.product.product_id,
            product_name=details.product.name,
        ),
    )


def resolve(
    session: Session,
    text: str,
    state: FunnelState | None,
    language: Language,
) -> FunnelTurn | None:
    """Return a deterministic reply, or ``None`` when the LLM should answer.

    Policy, availability, comparison, discount, sample, price-challenge and
    injection turns always go to the model (or its guard); the funnel only
    answers ordinary catalog navigation.
    """

    active = (state or FunnelState()).model_copy(deep=True)
    handlers = {
        "discover": _discover,
        "category": _category_stage,
        "brand": _brand_stage,
        "budget": _budget_stage,
        "product": _product_stage,
        "details": _details_stage,
    }
    if _is_start_over(text):
        fresh = FunnelState()
        return _discover(session, fresh, "", language)
    # Vague continuations re-render the current stage deterministically
    # instead of handing the model an intent-free turn it can only roam on.
    if _is_generic_followup(text):
        return handlers.get(active.stage, _discover)(session, active, "", language)
    if _is_thanks(text):
        return FunnelTurn(
            reply=closing_reply(language),
            state=active,
            stage=active.stage,
            language=language,
        )
    # Benefit/usage questions mid-funnel re-render the current stage (the
    # deterministic handler keeps ownership and the state keeps advancing);
    # only the discover stage defers them to the LLM below.
    if active.stage != "discover" and _needs_llm_benefit(text):
        return handlers.get(active.stage, _discover)(session, active, "", language)
    if _needs_llm(text) or (
        active.stage == "discover" and _needs_llm_benefit(text)
    ):
        return None
    if active.stage in ("discover", "category", "brand") and any(
        normalize(word) in normalize(text) for word in PRODUCT_FACT_WORDS
    ):
        return None

    handler = handlers.get(active.stage, _discover)
    return handler(session, active, text, language)


__all__ = ["FunnelTurn", "parse_budget", "resolve", "select_option"]
