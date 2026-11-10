from decimal import Decimal

from sqlalchemy.orm import Session

from database.models import Product
from database.search import normalize
from database.search.products import escape_like, search_products


def _add_product(
    session: Session,
    name: str,
    *,
    brand: str | None = None,
    category: str | None = None,
    description: str | None = None,
    price: str = "100",
    flavor: str | None = None,
    is_active: bool = True,
) -> Product:
    amount = Decimal(price)
    product = Product(
        name=name,
        brand=brand,
        category=category,
        description=description,
        price=amount,
        raw_price=amount,
        price_min=amount,
        price_max=amount,
        currency="EGP",
        flavor=flavor,
        is_active=is_active,
        name_norm=normalize(name),
        brand_norm=normalize(brand) if brand else None,
        category_norm=normalize(category) if category else None,
        description_norm=normalize(description) if description else None,
    )
    session.add(product)
    session.commit()
    return product


def test_arabic_query_matches_name(session: Session) -> None:
    product = _add_product(
        session,
        "كرياتين مونوهيدرات",
        brand="CreaLab",
        category="الكرياتين",
        description="بودرة كرياتين",
    )
    rows = search_products(session, "كرياتين")
    assert [row.product_id for row in rows] == [product.id]
    assert rows[0].score == 3


def test_english_synonym_matches_arabic_name(session: Session) -> None:
    product = _add_product(session, "كرياتين مونوهيدرات")
    rows = search_products(session, "creatine")
    assert [row.product_id for row in rows] == [product.id]


def test_diacritics_are_ignored(session: Session) -> None:
    product = _add_product(session, "كرياتين مونوهيدرات")
    rows = search_products(session, "كَرْيَاتِين")
    assert [row.product_id for row in rows] == [product.id]


def test_inactive_products_are_excluded(session: Session) -> None:
    _add_product(session, "كرياتين مونوهيدرات", is_active=False)
    assert search_products(session, "كرياتين") == []


def test_name_match_ranks_above_description_match(session: Session) -> None:
    name_match = _add_product(session, "كرياتين مونوهيدرات")
    description_match = _add_product(
        session,
        "منتج اخر",
        description="يحتوي على كرياتين",
    )
    rows = search_products(session, "كرياتين")
    assert [row.product_id for row in rows] == [name_match.id, description_match.id]
    assert rows[0].score > rows[1].score


def test_price_category_and_flavor_filters(session: Session) -> None:
    cheap = _add_product(
        session,
        "شيكر بوتل",
        category="اكسسوارات",
        price="200",
        flavor="اسود",
    )
    _add_product(
        session,
        "كرياتين مونوهيدرات",
        category="الكرياتين",
        price="1400",
        flavor="فراولة",
    )

    assert [row.product_id for row in search_products(session, "شيكر", max_price=300)] == [
        cheap.id
    ]
    assert [
        row.product_id
        for row in search_products(session, "شيكر", category="اكسسوارات")
    ] == [cheap.id]
    assert [
        row.product_id for row in search_products(session, "شيكر", flavor="اسود")
    ] == [cheap.id]


def test_empty_and_unmatched_queries_return_nothing(session: Session) -> None:
    _add_product(session, "كرياتين مونوهيدرات")
    assert search_products(session, "   ") == []
    assert search_products(session, "nothing-matches-this") == []


def test_limit_is_capped(session: Session) -> None:
    for index in range(60):
        _add_product(session, f"كرياتين منتج {index}")
    assert len(search_products(session, "كرياتين", limit=999)) == 50


def test_like_wildcards_are_escaped() -> None:
    assert escape_like("100%_whey") == "100\\%\\_whey"
