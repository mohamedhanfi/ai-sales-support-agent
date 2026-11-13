from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ai.tools import (
    compare_products,
    execute_tool,
    get_product_details,
    request_human_handoff,
    search_products,
)
from database.models import Product, ProductVariant
from database.search.normalize import normalize


def make_product(
    session: Session,
    name: str,
    *,
    price: str | None = "1500",
    price_min: str | None = None,
    price_max: str | None = None,
    currency: str = "EGP",
    brand: str | None = "Brand A",
    category: str | None = "بروتين",
    description: str | None = None,
    product_url: str | None = "https://example.com/p",
) -> Product:
    product = Product(
        name=name,
        name_norm=normalize(name),
        brand=brand,
        brand_norm=normalize(brand) if brand else None,
        category=category,
        category_norm=normalize(category) if category else None,
        description=description,
        price=Decimal(price) if price is not None else None,
        price_min=Decimal(price_min) if price_min is not None else None,
        price_max=Decimal(price_max) if price_max is not None else None,
        currency=currency,
        product_url=product_url,
        is_active=True,
    )
    session.add(product)
    session.flush()
    return product


def test_search_returns_matching_products_with_structured_price(
    session: Session,
) -> None:
    product = make_product(session, "واي بروتين 2 كجم")
    session.commit()

    result = search_products(session, "واي")

    assert result.data["count"] == 1
    row = result.data["products"][0]
    assert row["product_id"] == product.id
    assert row["price"] == 1500.0
    assert row["currency"] == "EGP"
    assert result.prices[0].amount == Decimal("1500")
    assert result.source["table"] == "products"


def test_search_with_no_match_returns_empty(session: Session) -> None:
    result = search_products(session, "حاجة غير موجودة")
    assert result.data["count"] == 0
    assert result.prices == ()


def test_product_details_marks_missing_fields(session: Session) -> None:
    product = make_product(
        session,
        "كرياتين",
        price="800",
        description=None,
        product_url=None,
    )
    session.commit()

    result = get_product_details(session, product.id)

    assert result.data["found"] is True
    details = result.data["product"]
    assert "description" in details["missing_fields"]
    assert "product_url" in details["missing_fields"]
    assert details["price"] == 800.0


def test_product_details_includes_range_and_variants(session: Session) -> None:
    product = make_product(
        session,
        "منتج متعدد",
        price=None,
        price_min="125",
        price_max="140",
    )
    session.add_all(
        [
            ProductVariant(
                product_id=product.id,
                option_name="الحجم",
                option_value="صغير",
                price=Decimal("125"),
                currency="EGP",
            ),
            ProductVariant(
                product_id=product.id,
                option_name="الحجم",
                option_value="كبير",
                price=Decimal("140"),
                currency="EGP",
            ),
        ]
    )
    session.commit()

    result = get_product_details(session, product.id)

    assert result.data["product"]["price"] is None
    assert result.data["product"]["price_min"] == 125.0
    assert result.data["product"]["price_max"] == 140.0
    assert len(result.data["product"]["variants"]) == 2
    assert {price.amount for price in result.prices} == {
        Decimal("125"),
        Decimal("140"),
    }


def test_product_details_not_found(session: Session) -> None:
    result = get_product_details(session, 999)
    assert result.data == {"found": False, "product_id": 999}


def test_compare_uses_only_available_fields(session: Session) -> None:
    first = make_product(session, "منتج أول", price="100", description="وصف")
    second = make_product(session, "منتج تاني", price="200", description=None)
    session.commit()

    result = compare_products(session, [first.id, second.id])

    assert result.data["fields"]
    assert "description" in result.data["fields"]
    assert len(result.data["products"]) == 2
    assert {price.amount for price in result.prices} == {
        Decimal("100"),
        Decimal("200"),
    }


def test_compare_requires_two_to_four_ids(session: Session) -> None:
    with pytest.raises(ValueError):
        compare_products(session, [1])
    with pytest.raises(ValueError):
        compare_products(session, [1, 2, 3, 4, 5])


def test_handoff_tool_records_reason_without_side_effects() -> None:
    result = request_human_handoff("complaint")
    assert result.data == {"requested": True, "reason": "complaint"}
    assert result.source["table"] == "none"


def test_handoff_tool_rejects_unknown_reason() -> None:
    with pytest.raises(ValueError):
        request_human_handoff("not_a_reason")


def test_execute_tool_dispatches(session: Session) -> None:
    product = make_product(session, "منتج للتنفيذ")
    session.commit()

    result = execute_tool(
        session,
        "get_product_details",
        {"product_id": product.id},
    )
    assert result.name == "get_product_details"
    assert result.data["found"] is True


def test_execute_tool_rejects_unknown_name(session: Session) -> None:
    with pytest.raises(ValueError):
        execute_tool(session, "delete_everything", {})
