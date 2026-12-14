"""Deterministic reply templates for the product funnel (SID 5.2).

All funnel text is plain chat text: no Markdown, no tables, no internals.
Prices come from the database; a missing price is never filled in.
"""

from __future__ import annotations

from decimal import Decimal

from ai.contract import FunnelState, Language
from database.search.products import (
    BrandSummary,
    CategorySummary,
    ProductResult,
    VariantDetails,
    VariantResult,
)

BRAND_PAGE_SIZE = 8
PRODUCT_PAGE_SIZE = 5
PRICE_MISSING = {
    "ar": "السعر غير متوفر",
    "en": "price not available",
}
CATALOG_PHRASE = {
    "ar": "موجود في الكتالوج",
    "en": "listed in the catalog",
}


def format_price(
    price: Decimal | float | None,
    currency: str | None,
    language: Language,
) -> str:
    if price is None:
        return PRICE_MISSING[language]
    amount = Decimal(str(price))
    if amount == amount.to_integral_value():
        rendered = f"{amount:,.0f}"
    else:
        rendered = f"{amount:,.2f}"
    return f"{rendered} {currency or ''}".strip()


def _count(language: Language, value: int, singular: str, plural: str) -> str:
    return f"{value} {singular if value == 1 else plural}"


def discover_question(
    language: Language,
    categories: tuple[CategorySummary, ...],
) -> str:
    if language == "en":
        lines = ["What are you looking for? Pick a category:"]
        lines.extend(
            f"• {index}. {category.name} — {_count(language, category.product_count, 'product', 'products')}"
            for index, category in enumerate(categories, start=1)
        )
        lines.append("Type the number or the category name.")
        return "\n".join(lines)
    lines = ["بتدور على إيه؟ اختار قسم:"]
    lines.extend(
        f"• {index}. {category.name_ar} — {_count(language, category.product_count, 'منتج', 'منتج')}"
        for index, category in enumerate(categories, start=1)
    )
    lines.append("اكتب الرقم أو اسم القسم.")
    return "\n".join(lines)


def greeting_reply(language: Language) -> str:
    """A short, human greeting instead of the full category menu.

    A visitor who says "hello" wants a welcome and an opening question, not a
    wall of ten categories. The menu is still one "what do you have" away.
    """

    if language == "en":
        return (
            "Hi! I'm the store assistant. How can I help?\n"
            "Tell me what you're looking for and I'll suggest the best fit."
        )
    return (
        "أهلاً بيك! أنا مساعد المتجر، أقدر أساعدك إزاي؟\n"
        "قولي بتدور على إيه، وأنا أرشحلك الأنسب."
    )


def budget_question(language: Language, category_name: str) -> str:
    if language == "en":
        return (
            f"Got it — {category_name}. What is your maximum budget? "
            'Type a number, or "no limit".'
        )
    return (
        f"تمام — {category_name}. ميزانيتك القصوى كام؟ "
        'اكتب رقم، أو "مش مهم".'
    )


def brand_list(
    language: Language,
    category_name: str,
    category_key: str,
    brands: tuple[BrandSummary, ...],
    *,
    offset: int,
    total: int,
    budget: float | Decimal | None = None,
) -> str:
    if not brands:
        if language == "en":
            if budget is None:
                return (
                    f"No brands in {category_name}.\n"
                    'Try another category, or type "start over".'
                )
            return (
                f"No brands in {category_name} under "
                f"{format_price(budget, None, language)}.\n"
                'Type a higher number, or "start over".'
            )
        if budget is None:
            return (
                f"لا توجد براندات مسجلة في {category_name}.\n"
                'جرّب قسم تاني، أو اكتب "من الأول".'
            )
        return (
            f"مفيش براند في {category_name} في حدود "
            f"{format_price(budget, None, language)}.\n"
            'اكتب رقم أكبر، أو "من الأول".'
        )

    def _min_suffix(brand: BrandSummary) -> str:
        if budget is None or brand.min_price is None:
            return ""
        rendered = format_price(brand.min_price, brand.min_currency, language)
        return f" — from {rendered}" if language == "en" else f" — ابتداءً من {rendered}"

    shown = brands[:BRAND_PAGE_SIZE]
    if language == "en":
        lines = [f"Brands with products in {category_name}:"]
        lines.extend(
            f"• {index}. {brand.brand_en or brand.brand} — "
            f"{_count(language, brand.product_count, 'product', 'products')}"
            f"{_min_suffix(brand)}"
            for index, brand in enumerate(shown, start=1)
        )
        lines.append(
            f"Showing {offset + 1}-{offset + len(shown)} of {total} brands."
        )
        if offset + len(shown) < total:
            lines.append('Type "more" for the next brands, or pick a number.')
        else:
            lines.append("Pick a brand by number or name.")
        return "\n".join(lines)

    lines = [f"البراندات الموجودة في {category_name}:"]
    lines.extend(
        f"• {index}. {brand.brand} — "
        f"{_count(language, brand.product_count, 'منتج', 'منتج')}"
        f"{_min_suffix(brand)}"
        for index, brand in enumerate(shown, start=1)
    )
    lines.append(f"عرض {offset + 1}-{offset + len(shown)} من {total} براند.")
    if offset + len(shown) < total:
        lines.append('اكتب "المزيد" لباقي البراندات، أو اختار رقم.')
    else:
        lines.append("اختار براند بالرقم أو الاسم.")
    return "\n".join(lines)


def product_list(
    language: Language,
    brand_name: str,
    products: tuple[ProductResult, ...],
    *,
    offset: int,
    total: int,
) -> str:
    def _url(product: ProductResult) -> str | None:
        priced = [v for v in product.variants if v.price is not None]
        rep = min(priced, key=lambda v: v.price) if priced else (
            product.variants[0] if product.variants else None
        )
        return rep.product_url if rep is not None else None

    def _price_range(product: ProductResult) -> str:
        prices = [v.price for v in product.variants if v.price is not None]
        if not prices:
            return ""
        currency = product.variants[0].currency if product.variants else "EGP"
        lo, hi = min(prices), max(prices)
        if lo == hi:
            return f" — {format_price(lo, currency, language)}"
        return (
            f" — من {format_price(lo, currency, language)} "
            f"إلى {format_price(hi, currency, language)}"
            if language == "ar"
            else f" — {format_price(lo, currency, language)} to {format_price(hi, currency, language)}"
        )

    if language == "en":
        lines = [f"Products from {brand_name}:"]
        for index, product in enumerate(products, start=1):
            lines.append(f"• {index}. {product.name}{_price_range(product)}")
            url = _url(product)
            if url:
                lines.append(f"  {url}")
        lines.append(
            f"Showing {offset + 1}-{offset + len(products)} of {total} products."
        )
        if offset + len(products) < total:
            lines.append('Type "more" for the next products, or pick a number.')
        else:
            lines.append("Pick a product by number or name.")
        return "\n".join(lines)

    lines = [f"منتجات {brand_name}:"]
    for index, product in enumerate(products, start=1):
        lines.append(f"• {index}. {product.name}{_price_range(product)}")
        url = _url(product)
        if url:
            lines.append(f"  {url}")
    lines.append(f"عرض {offset + 1}-{offset + len(products)} من {total} منتج.")
    if offset + len(products) < total:
        lines.append('اكتب "المزيد" لباقي المنتجات، أو اختار رقم.')
    else:
        lines.append("اختار منتج بالرقم أو الاسم.")
    return "\n".join(lines)


def budget_product_list(
    language: Language,
    products: tuple[ProductResult, ...],
    *,
    offset: int,
    total: int,
    budget: float | Decimal | None,
) -> str:
    """Cross-category product list for a budget-only request."""

    def _url(product: ProductResult) -> str | None:
        priced = [v for v in product.variants if v.price is not None]
        rep = min(priced, key=lambda v: v.price) if priced else (
            product.variants[0] if product.variants else None
        )
        return rep.product_url if rep is not None else None

    def _price_range(product: ProductResult) -> str:
        prices = [v.price for v in product.variants if v.price is not None]
        if not prices:
            return ""
        currency = product.variants[0].currency if product.variants else "EGP"
        lo, hi = min(prices), max(prices)
        if lo == hi:
            return f" — {format_price(lo, currency, language)}"
        return (
            f" — من {format_price(lo, currency, language)} "
            f"إلى {format_price(hi, currency, language)}"
            if language == "ar"
            else f" — {format_price(lo, currency, language)} to {format_price(hi, currency, language)}"
        )

    if not products:
        if language == "en":
            return (
                f"No products under {format_price(budget, None, language)}.\n"
                'Type a higher number, or "start over".'
            )
        return (
            f"مفيش منتجات في حدود {format_price(budget, None, language)}.\n"
            'اكتب رقم أكبر، أو "من الأول".'
        )

    if language == "en":
        lines = [f"Products under {format_price(budget, None, language)}:"]
        for index, product in enumerate(products, start=1):
            brand = product.brand_en or product.brand
            lines.append(
                f"• {index}. {product.name} ({brand}){_price_range(product)}"
            )
            url = _url(product)
            if url:
                lines.append(f"  {url}")
        lines.append(
            f"Showing {offset + 1}-{offset + len(products)} of {total} products."
        )
        if offset + len(products) < total:
            lines.append('Type "more" for the next products, or pick a number.')
        else:
            lines.append("Pick a product by number or name.")
        return "\n".join(lines)

    lines = [f"منتجات في حدود {format_price(budget, None, language)}:"]
    for index, product in enumerate(products, start=1):
        lines.append(
            f"• {index}. {product.name} ({product.brand}){_price_range(product)}"
        )
        url = _url(product)
        if url:
            lines.append(f"  {url}")
    lines.append(f"عرض {offset + 1}-{offset + len(products)} من {total} منتج.")
    if offset + len(products) < total:
        lines.append('اكتب "المزيد" لباقي المنتجات، أو اختار رقم.')
    else:
        lines.append("اختار منتج بالرقم أو الاسم.")
    return "\n".join(lines)


def variant_list(
    language: Language,
    product: ProductResult,
    variants: tuple[VariantResult, ...],
    *,
    budget: float | None,
) -> str:
    if not variants:
        if language == "en":
            suffix = (
                f" under {format_price(budget, None, language)}"
                if budget is not None
                else ""
            )
            return (
                f"No size for {product.name}{suffix} "
                "has a confirmed price.\n"
                'Type "back" to choose another product.'
            )
        suffix = (
            f" في حدود {format_price(budget, None, language)}"
            if budget is not None
            else ""
        )
        return (
            f"لا يوجد مقاس مسجل بسعر مؤكد لـ {product.name}{suffix}.\n"
            'اكتب "رجوع" لاختيار منتج تاني.'
        )

    if language == "en":
        lines = [f"Options for {product.name}:"]
        for index, variant in enumerate(variants, start=1):
            size = variant.size_label or ("size not listed" if not variant.servings else f"{variant.servings} servings")
            price = format_price(variant.price, variant.currency, language)
            lines.append(f"• {index}. {product.name} — {size} — {price}")
        lines.append("Pick an option by number, or ask for details.")
        return "\n".join(lines)

    lines = [f"مقاسات {product.name}:"]
    for index, variant in enumerate(variants, start=1):
        size = variant.size_label or (
            f"{variant.servings} جرعة" if variant.servings else "المقاس غير مذكور"
        )
        price = format_price(variant.price, variant.currency, language)
        lines.append(f"• {index}. {product.name} — {size} — {price}")
    lines.append("اختار مقاس بالرقم، أو اطلب التفاصيل.")
    return "\n".join(lines)


_FIELD_LABELS = {
    "ar": {
        "size": "المقاس",
        "servings": "عدد الجرعات",
        "price": "السعر",
        "flavors": "الطعم",
        "description": "الوصف",
        "specifications": "المواصفات",
        "suitable_for": "مناسب لمين",
        "warnings": "تحذيرات",
        "ingredients": "المكونات",
    },
    "en": {
        "size": "Size",
        "servings": "Servings",
        "price": "Price",
        "flavors": "Flavor",
        "description": "Description",
        "specifications": "Specifications",
        "suitable_for": "Suitable for",
        "warnings": "Warnings",
        "ingredients": "Ingredients",
    },
}

DETAIL_FIELD_ORDER = (
    "size",
    "servings",
    "price",
    "flavors",
    "description",
    "specifications",
    "suitable_for",
    "warnings",
    "ingredients",
)


def detail_values(
    language: Language,
    details: VariantDetails,
) -> dict[str, str | None]:
    variant = details.variant
    values: dict[str, str | None] = {
        "size": variant.size_label,
        "servings": str(variant.servings) if variant.servings is not None else None,
        "price": (
            format_price(variant.price, variant.currency, language)
            if variant.price is not None
            else None
        ),
        "flavors": "، ".join(variant.flavors) if variant.flavors else None,
        "description": details.description,
        "specifications": details.specifications,
        "suitable_for": details.suitable_for,
        "warnings": details.warnings,
        "ingredients": details.ingredients,
    }
    return {key: (value.strip() if value else None) for key, value in values.items()}


def details_reply(
    language: Language,
    details: VariantDetails,
    *,
    requested: tuple[str, ...] = (),
) -> str:
    labels = _FIELD_LABELS[language]
    values = detail_values(language, details)
    fields = requested or DETAIL_FIELD_ORDER
    lines: list[str] = []
    if language == "en":
        lines.append(f"Details for {details.product.name}:")
    else:
        lines.append(f"تفاصيل {details.product.name}:")

    for field_name in fields:
        value = values.get(field_name)
        if value:
            lines.append(f"• {labels[field_name]}: {value}")

    if details.variant.product_url:
        lines.append(
            f"• {'Link' if language == 'en' else 'الرابط'}: "
            f"{details.variant.product_url}"
        )

    if language == "en":
        lines.append(
            'Want another size? Type "back" for the sizes, or "start over".'
        )
    else:
        lines.append(
            'تحب مقاس تاني؟ اكتب "رجوع" للمقاسات، أو "من الأول".'
        )
    return "\n".join(lines)


def closing_reply(language: Language) -> str:
    if language == "en":
        return "You're welcome — I'm here if you need anything else."
    return "العفو، في أي وقت محتاج مساعدة تانية أنا هنا."


def not_found(language: Language, kind: str) -> str:
    labels = {
        "ar": {
            "brand": "مفيش براند بالاسم ده في القسم. اختار رقم من القائمة.",
            "product": "مفيش منتج بالاسم ده. اختار رقم من القائمة.",
            "variant": "مفيش مقاس بالاسم ده. اختار رقم من القائمة.",
            "category": "مفيش قسم بالاسم ده. اختار رقم من القائمة.",
        },
        "en": {
            "brand": "No brand with that name here. Pick a number from the list.",
            "product": "No product with that name here. Pick a number from the list.",
            "variant": "No option with that name here. Pick a number from the list.",
            "category": "No category with that name. Pick a number from the list.",
        },
    }
    return labels[language][kind]


def start_over(language: Language) -> str:
    if language == "en":
        return "Okay, starting over. What are you looking for?"
    return "تمام، هنبدأ من الأول. بتدور على إيه؟"


def reset_for_language(language: Language, state: FunnelState) -> str:
    if language == "en":
        return 'Type "start over" to search for something else.'
    return 'اكتب "من الأول" لو عايز تدور على حاجة تانية.'


__all__ = [
    "BRAND_PAGE_SIZE",
    "CATALOG_PHRASE",
    "DETAIL_FIELD_ORDER",
    "PRODUCT_PAGE_SIZE",
    "PRICE_MISSING",
    "brand_list",
    "budget_question",
    "closing_reply",
    "detail_values",
    "details_reply",
    "discover_question",
    "format_price",
    "greeting_reply",
    "not_found",
    "product_list",
    "reset_for_language",
    "start_over",
    "variant_list",
]
