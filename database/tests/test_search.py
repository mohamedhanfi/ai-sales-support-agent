from decimal import Decimal

from sqlalchemy.orm import Session

from database.models import Product, ProductVariant
from database.search import normalize
from database.search.products import (
    escape_like,
    get_details,
    get_variants,
    list_brands,
    list_products,
    search_products,
)


def _add_product(
    session: Session,
    name: str,
    *,
    brand: str = "DemoLab",
    brand_key: str = "demolab",
    category_key: str = "whey_protein",
    subtypes: tuple[str, ...] = ("whey",),
    price: str | None = "100",
    size_label: str | None = "1 kg",
    flavors: tuple[str, ...] = (),
    is_active: bool = True,
    variant_active: bool = True,
    external_variant_key: str | None = None,
) -> Product:
    product = Product(
        external_product_key=f"{brand_key}:{normalize(name)}",
        name=name,
        brand=brand,
        brand_key=brand_key,
        category_key=category_key,
        category_ar="منتجات واي بروتين",
        subtypes=list(subtypes),
        is_active=is_active,
        name_norm=normalize(name),
        brand_norm=normalize(brand),
        category_norm=normalize(category_key.replace("_", " ")),
        variants=[
            ProductVariant(
                external_variant_key=external_variant_key
                or f"v-{normalize(name)}",
                size_label=size_label,
                price=Decimal(price) if price is not None else None,
                currency="EGP",
                flavors=list(flavors),
                is_active=variant_active,
            )
        ],
    )
    session.add(product)
    session.commit()
    return product


def test_arabic_query_matches_name(session: Session) -> None:
    product = _add_product(session, "كرياتين مونوهيدرات", category_key="creatine")
    rows = search_products(session, "كرياتين")
    assert [row.product_id for row in rows] == [product.id]
    assert rows[0].score == 3


def test_english_synonym_matches_arabic_name(session: Session) -> None:
    product = _add_product(session, "كرياتين مونوهيدرات", category_key="creatine")
    rows = search_products(session, "creatine")
    assert [row.product_id for row in rows] == [product.id]


def test_diacritics_are_ignored(session: Session) -> None:
    product = _add_product(session, "كرياتين مونوهيدرات", category_key="creatine")
    rows = search_products(session, "كَرْيَاتِين")
    assert [row.product_id for row in rows] == [product.id]


def test_inactive_products_are_excluded(session: Session) -> None:
    _add_product(
        session, "كرياتين مونوهيدرات", category_key="creatine", is_active=False
    )
    assert search_products(session, "كرياتين") == []


def test_brand_match_ranks_below_name_match(session: Session) -> None:
    name_match = _add_product(session, "كرياتين مونوهيدرات", category_key="creatine")
    brand_match = _add_product(
        session,
        "منتج اخر",
        brand="كرياتين لاب",
        brand_key="creatine_lab",
        category_key="creatine",
    )
    rows = search_products(session, "كرياتين")
    assert [row.product_id for row in rows] == [name_match.id, brand_match.id]
    assert rows[0].score > rows[1].score


def test_category_and_budget_filters(session: Session) -> None:
    cheap = _add_product(
        session, "شيكر بوتل", category_key="sports_accessories", price="200"
    )
    _add_product(
        session, "كرياتين مونوهيدرات", category_key="creatine", price="1400"
    )

    page = list_products(session, category_key="sports_accessories", max_price=300)
    assert [item.product_id for item in page.items] == [cheap.id]
    assert page.total == 1


def test_subtype_filter(session: Session) -> None:
    isolate = _add_product(
        session, "بروتين ايزوليت", subtypes=("isolate", "whey")
    )
    _add_product(session, "واي بروتين", subtypes=("whey",))

    page = list_products(session, category_key="whey_protein", subtype="isolate")
    assert [item.product_id for item in page.items] == [isolate.id]


def test_brand_listing_counts_active_products(session: Session) -> None:
    _add_product(session, "منتج أ", brand="Alpha", brand_key="alpha")
    _add_product(session, "منتج ب", brand="Alpha", brand_key="alpha")
    _add_product(session, "منتج ج", brand="Beta", brand_key="beta")
    _add_product(
        session,
        "منتج مخفي",
        brand="Beta",
        brand_key="beta",
        is_active=False,
    )

    brands = list_brands(session, category_key="whey_protein")
    assert [(item.brand_key, item.product_count) for item in brands] == [
        ("alpha", 2),
        ("beta", 1),
    ]


def test_pagination_reports_total(session: Session) -> None:
    for index in range(7):
        _add_product(session, f"واي بروتين {index}")

    first = list_products(session, category_key="whey_protein", limit=5)
    second = list_products(
        session, category_key="whey_protein", limit=5, offset=5
    )
    assert first.total == 7
    assert len(first.items) == 5
    assert len(second.items) == 2
    assert {item.product_id for item in first.items}.isdisjoint(
        {item.product_id for item in second.items}
    )


def test_inactive_variants_are_hidden(session: Session) -> None:
    product = _add_product(session, "واي بروتين", variant_active=False)
    assert get_variants(session, product.id) == ()


def test_variant_budget_filter_and_details(session: Session) -> None:
    product = _add_product(
        session,
        "واي بروتين",
        price="4500",
        size_label="2 kg",
        flavors=("شوكليت",),
    )
    assert get_variants(session, product.id, max_price=3000) == ()

    variants = get_variants(session, product.id)
    assert len(variants) == 1
    details = get_details(session, variants[0].variant_id)
    assert details is not None
    assert details.product.name == "واي بروتين"
    assert details.variant.price == Decimal("4500.00")
    assert details.variant.flavors == ("شوكليت",)


def test_empty_and_unmatched_queries_return_nothing(session: Session) -> None:
    _add_product(session, "كرياتين مونوهيدرات", category_key="creatine")
    assert search_products(session, "   ") == []
    assert search_products(session, "nothing-matches-this") == []


def test_limit_is_capped(session: Session) -> None:
    for index in range(20):
        _add_product(session, f"كرياتين منتج {index}", category_key="creatine")
    assert len(search_products(session, "كرياتين", limit=999)) == 10


def test_like_wildcards_are_escaped() -> None:
    assert escape_like("100%_whey") == "100\\%\\_whey"
