"""Reply template tests (SID 5.2): plain text, real prices, no Markdown."""

from decimal import Decimal

from ai.render import (
    CATALOG_PHRASE,
    PRICE_MISSING,
    brand_list,
    budget_question,
    details_reply,
    discover_question,
    format_price,
    not_found,
    product_list,
    start_over,
    variant_list,
)
from database.search.products import (
    BrandSummary,
    CategorySummary,
    ProductResult,
    VariantDetails,
    VariantResult,
)

FORBIDDEN = ("**", "##", " | ", "```")


def variant(
    *,
    price: str | None = "1500",
    size_label: str | None = "2 kg",
    servings: int | None = None,
    flavors: tuple[str, ...] = ("شوكليت",),
) -> VariantResult:
    return VariantResult(
        variant_id=1,
        external_variant_key="v1",
        size_label=size_label,
        servings=servings,
        price=Decimal(price) if price is not None else None,
        currency="EGP",
        flavors=flavors,
        product_url="https://example.test/p",
    )


def product(name: str = "واي بروتين") -> ProductResult:
    return ProductResult(
        product_id=1,
        name=name,
        brand="DemoLab",
        brand_en="DemoLab",
        brand_key="demolab",
        category_key="whey_protein",
        category_ar="منتجات واي بروتين",
        subtypes=("whey",),
    )


def details(item: VariantResult | None = None) -> VariantDetails:
    return VariantDetails(
        product=product(),
        variant=item or variant(),
        description="وصف المنتج",
        ingredients=None,
        specifications="الوزن 2 كجم",
        suitable_for=None,
        warnings=None,
    )


def test_format_price() -> None:
    assert format_price(None, "EGP", "ar") == PRICE_MISSING["ar"]
    assert format_price(None, "EGP", "en") == PRICE_MISSING["en"]
    assert format_price(Decimal("1500"), "EGP", "ar") == "1,500 EGP"
    assert format_price(Decimal("1499.50"), "EGP", "en") == "1,499.50 EGP"


def test_variant_list_uses_one_plain_line_per_variant() -> None:
    reply = variant_list("ar", product("واي بروتين"), (variant(),), budget=None)

    assert "• 1. واي بروتين — 2 kg — 1,500 EGP" in reply
    assert "اختار مقاس" in reply
    for token in FORBIDDEN:
        assert token not in reply


def test_variant_list_missing_price_is_explicit() -> None:
    reply = variant_list(
        "ar", product(), (variant(price=None),), budget=None
    )

    assert PRICE_MISSING["ar"] in reply
    assert "0 EGP" not in reply


def test_variant_list_without_affordable_variants_is_honest() -> None:
    reply = variant_list("ar", product(), (), budget=1000)

    assert "لا يوجد مقاس مسجل بسعر مؤكد" in reply
    assert "السعر غير متوفر" not in reply
    assert "رجوع" in reply


def test_empty_brand_list_is_honest() -> None:
    arabic = brand_list(
        "ar", "منتجات واي بروتين", "whey_protein", (), offset=0, total=0, budget=100
    )
    assert "مفيش براند" in arabic
    assert "رقم أكبر" in arabic
    assert "None" not in arabic

    english = brand_list(
        "en", "Whey Protein", "whey_protein", (), offset=0, total=0, budget=100
    )
    assert "No brands" in english
    assert "start over" in english


def test_product_and_brand_lists_report_pages() -> None:
    brands = (
        BrandSummary("alpha", "Alpha", "Alpha", 2, 3),
        BrandSummary("beta", "Beta", "Beta", 1, 1),
    )
    brand_reply = brand_list(
        "ar",
        "منتجات واي بروتين",
        "whey_protein",
        brands,
        offset=0,
        total=10,
    )
    assert "• 1. Alpha — 2 منتج" in brand_reply
    assert "عرض 1-2 من 10 براند" in brand_reply
    assert "المزيد" in brand_reply

    products = (product("منتج أول"), product("منتج تاني"))
    product_reply = product_list(
        "ar", "DemoLab", products, offset=5, total=7
    )
    assert "• 1. منتج أول" in product_reply
    assert "عرض 6-7 من 7 منتج" in product_reply
    assert "EGP" not in product_reply


def test_details_show_only_available_fields_and_the_link() -> None:
    reply = details_reply("ar", details())

    assert "تفاصيل واي بروتين" in reply
    assert "المقاس: 2 kg" in reply
    assert "السعر: 1,500 EGP" in reply
    assert "الطعم: شوكليت" in reply
    assert "الوصف: وصف المنتج" in reply
    assert "الرابط: https://example.test/p" in reply
    assert "المكونات" not in reply
    assert "None" not in reply
    for token in FORBIDDEN:
        assert token not in reply


def test_details_can_answer_one_requested_field() -> None:
    reply = details_reply("ar", details(), requested=("price",))

    assert "السعر: 1,500 EGP" in reply
    assert "المقاس:" not in reply
    assert "الوصف:" not in reply
    assert "الرابط: https://example.test/p" in reply


def test_discover_and_budget_questions() -> None:
    categories = (
        CategorySummary("whey_protein", "Whey Protein", "منتجات واي بروتين", 12),
        CategorySummary("creatine", "Creatine", "منتجات الكرياتين", 1),
    )
    arabic = discover_question("ar", categories)
    assert "اختار قسم" in arabic
    assert "• 1. منتجات واي بروتين — 12 منتج" in arabic

    english = discover_question("en", categories)
    assert "Pick a category" in english
    assert "• 2. Creatine — 1 product" in english

    assert "ميزانيتك" in budget_question("ar", "منتجات واي بروتين")
    assert "maximum budget" in budget_question("en", "Whey Protein")


def test_not_found_and_start_over() -> None:
    assert "براند" in not_found("ar", "brand")
    assert "brand" in not_found("en", "brand").lower()
    assert "starting over" in start_over("en").lower()
    assert "هنبدأ" in start_over("ar")


def test_brand_list_shows_min_price_only_with_budget() -> None:
    brands = (
        BrandSummary(
            brand_key="demolab",
            brand="DemoLab",
            brand_en="DemoLab",
            product_count=3,
            variant_count=3,
            min_price=Decimal("800"),
            min_currency="EGP",
        ),
    )

    with_budget = brand_list(
        "ar", "منتجات واي بروتين", "whey_protein", brands, offset=0, total=1, budget=2000
    )
    assert "ابتداءً من 800" in with_budget

    without_budget = brand_list(
        "ar", "منتجات واي بروتين", "whey_protein", brands, offset=0, total=1
    )
    assert "ابتداءً من" not in without_budget
