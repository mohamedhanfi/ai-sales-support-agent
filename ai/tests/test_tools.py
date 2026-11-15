from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ai.tools import (
    HARD_LIMIT,
    TOOL_SCHEMAS,
    compare_variants,
    execute_tool,
    find_products,
    get_details,
    get_variants,
    list_brands,
    list_products,
    request_human_handoff,
)
from database.models import Product, ProductVariant
from database.search.normalize import normalize


def make_product(
    session: Session,
    name: str,
    *,
    price: str | None = "1500",
    currency: str = "EGP",
    brand: str = "DemoLab",
    brand_key: str = "demolab",
    category_key: str = "whey_protein",
    subtypes: tuple[str, ...] = ("whey",),
    size_label: str | None = "2 kg",
    servings: int | None = None,
    flavors: tuple[str, ...] = (),
    description: str | None = None,
    specifications: str | None = None,
    suitable_for: str | None = None,
    warnings: str | None = None,
    ingredients: str | None = None,
    product_url: str | None = "https://example.test/p",
    is_active: bool = True,
    variant_active: bool = True,
) -> Product:
    key = f"{brand_key}:{normalize(name)}"
    product = Product(
        external_product_key=key,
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
                external_variant_key=f"v-{key}",
                size_label=size_label,
                servings=servings,
                price=Decimal(price) if price is not None else None,
                currency=currency,
                flavors=list(flavors),
                description=description,
                specifications=specifications,
                suitable_for=suitable_for,
                warnings=warnings,
                ingredients=ingredients,
                product_url=product_url,
                is_active=variant_active,
            )
        ],
    )
    session.add(product)
    session.flush()
    return product


def add_variant(
    session: Session,
    product: Product,
    key: str,
    *,
    price: str | None = "1000",
    size_label: str | None = None,
    flavors: tuple[str, ...] = (),
) -> ProductVariant:
    variant = ProductVariant(
        product_id=product.id,
        external_variant_key=key,
        size_label=size_label,
        price=Decimal(price) if price is not None else None,
        currency="EGP",
        flavors=list(flavors),
    )
    session.add(variant)
    session.flush()
    return variant


def test_find_products_reports_pagination_and_prices(session: Session) -> None:
    product = make_product(session, "واي بروتين")
    session.commit()

    result = find_products(session, "واي")

    assert result.name == "find_products"
    assert result.data["total_matches"] == 1
    assert result.data["returned"] == 1
    assert result.data["truncated"] is False
    assert result.data["next_offset"] is None
    assert result.data["match_mode"] == "all"
    row = result.data["items"][0]
    assert row["product_id"] == product.id
    assert row["variant_count"] == 1
    assert "ingredients" not in row
    assert result.prices[0].amount == Decimal("1500")
    assert result.source["table"] == "products"


def test_find_products_pages_and_flags_truncation(session: Session) -> None:
    for index in range(7):
        make_product(
            session,
            f"واي بروتين {index}",
            brand_key=f"brand{index}",
            brand=f"Brand {index}",
        )
    session.commit()

    first = find_products(session, "واي", limit=5)
    second = find_products(session, "واي", offset=5, limit=5)

    assert first.data["total_matches"] == 7
    assert first.data["returned"] == 5
    assert first.data["truncated"] is True
    assert first.data["next_offset"] == 5
    assert second.data["returned"] == 2
    assert second.data["truncated"] is False
    assert second.data["next_offset"] is None
    ids = {row["product_id"] for row in first.data["items"]}
    assert ids.isdisjoint({row["product_id"] for row in second.data["items"]})


def test_find_products_with_no_match_returns_empty(session: Session) -> None:
    result = find_products(session, "حاجة غير موجودة")
    assert result.data["total_matches"] == 0
    assert result.data["items"] == []
    assert result.prices == ()


def test_list_brands_paginates(session: Session) -> None:
    for index in range(3):
        make_product(
            session,
            f"منتج {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    result = list_brands(session, limit=2)

    assert result.data["total_matches"] == 3
    assert result.data["returned"] == 2
    assert result.data["truncated"] is True
    assert result.data["next_offset"] == 2
    assert result.data["items"][0]["variant_count"] == 1


def test_list_products_stays_compact(session: Session) -> None:
    make_product(session, "واي بروتين", ingredients="غير متوفر")
    session.commit()

    result = list_products(session)

    assert result.data["total_matches"] == 1
    row = result.data["items"][0]
    assert set(row) == {
        "product_id",
        "name",
        "brand",
        "brand_en",
        "category_key",
        "subtypes",
        "variant_count",
    }
    assert result.prices[0].amount == Decimal("1500")


def test_get_variants_filters_budget_and_keeps_null_price(session: Session) -> None:
    expensive = make_product(session, "واي بروتين غالي", price="4500")
    add_variant(session, expensive, "cheap", price="2500", size_label="1 kg")
    add_variant(session, expensive, "unknown", price=None, size_label="500 g")
    session.commit()

    all_variants = get_variants(session, expensive.id)
    assert all_variants.data["returned"] == 3
    assert [item["size_label"] for item in all_variants.data["variants"]] == [
        "2 kg",
        "1 kg",
        "500 g",
    ]
    assert all_variants.data["variants"][2]["price"] is None
    assert len(all_variants.prices) == 2

    filtered = get_variants(session, expensive.id, max_price=3000)
    assert filtered.data["total_matches"] == 1
    assert filtered.data["variants"][0]["size_label"] == "1 kg"


def test_get_variants_not_found(session: Session) -> None:
    result = get_variants(session, 999)
    assert result.data == {"found": False, "product_id": 999}


def test_get_details_marks_missing_fields(session: Session) -> None:
    product = make_product(
        session,
        "كرياتين",
        price="800",
        size_label=None,
        category_key="creatine",
        subtypes=("monohydrate",),
        description=None,
        specifications="الوزن 300 جم",
        product_url=None,
    )
    session.commit()
    variant_id = product.variants[0].id

    result = get_details(session, variant_id)

    assert result.data["found"] is True
    details = result.data["details"]
    assert details["price"] == 800.0
    assert details["specifications"] == "الوزن 300 جم"
    assert "description" in details["missing_fields"]
    assert "product_url" in details["missing_fields"]
    assert details["warnings"] == []


def test_get_details_not_found(session: Session) -> None:
    result = get_details(session, 999)
    assert result.data == {"found": False, "variant_id": 999}


def test_compare_uses_only_available_fields(session: Session) -> None:
    first = make_product(session, "منتج أول", price="100", description="وصف")
    second = make_product(
        session,
        "منتج تاني",
        price="200",
        brand="Beta",
        brand_key="beta",
        description=None,
    )
    session.commit()

    result = compare_variants(
        session, [first.variants[0].id, second.variants[0].id]
    )

    assert "description" in result.data["fields"]
    assert len(result.data["variants"]) == 2
    assert {price.amount for price in result.prices} == {
        Decimal("100"),
        Decimal("200"),
    }


def test_compare_requires_two_to_four_ids(session: Session) -> None:
    with pytest.raises(ValueError):
        compare_variants(session, [1])
    with pytest.raises(ValueError):
        compare_variants(session, [1, 2, 3, 4, 5])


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
        "get_details",
        {"variant_id": product.variants[0].id},
    )
    assert result.name == "get_details"
    assert result.data["found"] is True


def test_execute_tool_rejects_unknown_name(session: Session) -> None:
    with pytest.raises(ValueError):
        execute_tool(session, "delete_everything", {})


def test_tool_schemas_cover_the_seven_tools() -> None:
    names = [schema["function"]["name"] for schema in TOOL_SCHEMAS]
    assert names == [
        "find_products",
        "list_brands",
        "list_products",
        "get_variants",
        "get_details",
        "compare_variants",
        "request_human_handoff",
    ]


def test_list_tool_descriptions_forbid_calling_truncation_complete() -> None:
    by_name = {schema["function"]["name"]: schema for schema in TOOL_SCHEMAS}
    for name in ("find_products", "list_brands", "list_products"):
        description = by_name[name]["function"]["description"].lower()
        assert "truncated" in description
        assert "complete" in description
    assert HARD_LIMIT == 10
