from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ai.agent import AgentRun
from ai.tools import (
    BRAND_HARD_LIMIT,
    DEFAULT_LIMIT,
    HARD_LIMIT,
    TOOL_SCHEMAS,
    VARIANT_HARD_LIMIT,
    ToolArgumentError,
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
from database.search.products import MAX_LIMIT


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
        "min_price",
        "max_price",
        "currency",
        "product_url",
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


def test_tool_schemas_cover_the_eight_tools() -> None:
    names = [schema["function"]["name"] for schema in TOOL_SCHEMAS]
    assert names == [
        "find_products",
        "list_brands",
        "list_products",
        "get_variants",
        "get_details",
        "compare_variants",
        "get_store_info",
        "request_human_handoff",
    ]


def test_every_schema_has_a_dispatch_binding(session: Session) -> None:
    # The registry builds both lists from one table, so this would only fail if
    # a schema name stopped matching the module binding.
    for schema in TOOL_SCHEMAS:
        name = schema["function"]["name"]
        try:
            execute_tool(session, name, {})
        except ValueError as error:
            assert "unknown tool" not in str(error), name
        except (KeyError, TypeError):
            # A missing required argument is a binding error, not a missing tool.
            pass


def test_list_tool_descriptions_forbid_calling_truncation_complete() -> None:
    by_name = {schema["function"]["name"]: schema for schema in TOOL_SCHEMAS}
    for name in ("find_products", "list_brands", "list_products"):
        description = by_name[name]["function"]["description"].lower()
        assert "truncated" in description
        assert "complete" in description


def test_limits_are_the_reviewed_values() -> None:
    assert DEFAULT_LIMIT == 5
    assert HARD_LIMIT == 15
    assert MAX_LIMIT == HARD_LIMIT
    assert BRAND_HARD_LIMIT == 10
    assert VARIANT_HARD_LIMIT >= 4


def test_schemas_publish_the_same_limits() -> None:
    by_name = {schema["function"]["name"]: schema for schema in TOOL_SCHEMAS}
    for name in ("find_products", "list_products"):
        limit = by_name[name]["function"]["parameters"]["properties"]["limit"]
        assert limit["maximum"] == HARD_LIMIT
    brands = by_name["list_brands"]["function"]["parameters"]["properties"]["limit"]
    assert brands["maximum"] == BRAND_HARD_LIMIT
    variants = by_name["get_variants"]["function"]["parameters"]["properties"]
    assert variants["limit"]["maximum"] == VARIANT_HARD_LIMIT

    compare = by_name["compare_variants"]["function"]["parameters"]["properties"][
        "variant_ids"
    ]
    assert (compare["minItems"], compare["maxItems"]) == (2, 4)
    assert compare["uniqueItems"] is True


def test_find_products_defaults_to_five(session: Session) -> None:
    for index in range(7):
        make_product(
            session,
            f"واي بروتين {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    result = find_products(session, "واي")

    assert result.data["total_matches"] == 7
    assert result.data["returned"] == 5
    assert result.data["offset"] == 0
    assert result.data["truncated"] is True
    assert result.data["next_offset"] == 5


def test_find_products_accepts_fifteen_and_caps_above(session: Session) -> None:
    for index in range(20):
        make_product(
            session,
            f"واي بروتين {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    fifteen = find_products(session, "واي", limit=15)
    assert fifteen.data["returned"] == 15
    assert fifteen.data["total_matches"] == 20
    assert fifteen.data["truncated"] is True
    assert fifteen.data["next_offset"] == 15

    capped = find_products(session, "واي", limit=999)
    assert capped.data["returned"] == 15


def test_find_products_final_page_is_not_truncated(session: Session) -> None:
    for index in range(7):
        make_product(
            session,
            f"واي بروتين {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    first = find_products(session, "واي", limit=5)
    second = find_products(session, "واي", offset=5, limit=5)

    assert second.data["total_matches"] == first.data["total_matches"] == 7
    assert second.data["returned"] == 2
    assert second.data["offset"] == 5
    assert second.data["truncated"] is False
    assert second.data["next_offset"] is None


def test_find_products_reports_match_mode_from_the_search_layer(
    session: Session,
) -> None:
    make_product(session, "كرياتين مونوهيدرات", category_key="creatine")
    make_product(
        session,
        "كرياتين",
        category_key="creatine",
        brand="Beta",
        brand_key="beta",
    )
    session.commit()

    # All-token first: the partial match is dropped while a complete match
    # exists, so the page reports "all" even with limit=1.
    partial = find_products(session, "كرياتين مونوهيدرات", limit=1)
    assert partial.data["match_mode"] == "all"
    assert partial.data["total_matches"] == 1
    assert partial.data["unmatched_tokens"] == []

    complete = find_products(session, "كرياتين مونوهيدرات")
    assert complete.data["match_mode"] == "all"

    single = find_products(session, "مونوهيدرات")
    assert single.data["match_mode"] == "all"

    # No product matches every concept, so the search falls back to any-token
    # matches and names the qualifier it could not use.
    fallback = find_products(session, "كرياتين زانثين")
    assert fallback.data["match_mode"] == "any"
    assert fallback.data["unmatched_tokens"] == ["زانثين"]


def test_list_products_default_fifteen_and_final_page(session: Session) -> None:
    for index in range(20):
        make_product(
            session,
            f"واي بروتين {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    default = list_products(session)
    assert default.data["returned"] == 5

    fifteen = list_products(session, limit=15)
    assert fifteen.data["returned"] == 15
    assert fifteen.data["total_matches"] == 20
    assert fifteen.data["truncated"] is True
    assert fifteen.data["next_offset"] == 15

    final = list_products(session, offset=15, limit=15)
    assert final.data["returned"] == 5
    assert final.data["truncated"] is False
    assert final.data["next_offset"] is None


def test_list_products_pages_do_not_overlap(session: Session) -> None:
    for index in range(12):
        make_product(
            session,
            f"واي بروتين {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    first = list_products(session, offset=0, limit=10)
    second = list_products(session, offset=10, limit=10)

    assert first.data["total_matches"] == second.data["total_matches"] == 12
    assert {
        row["product_id"] for row in first.data["items"]
    }.isdisjoint({row["product_id"] for row in second.data["items"]})


def test_list_products_count_excludes_inactive_products(session: Session) -> None:
    visible = make_product(session, "منتج ظاهر")
    make_product(session, "منتج مخفي", is_active=False)
    session.commit()

    result = list_products(session, brand_key="demolab")

    assert result.data["total_matches"] == 1
    assert [row["product_id"] for row in result.data["items"]] == [visible.id]


def test_list_brands_defaults_to_five_and_caps_at_ten(session: Session) -> None:
    for index in range(12):
        make_product(
            session,
            f"منتج {index}",
            brand=f"Brand {index}",
            brand_key=f"brand{index}",
        )
    session.commit()

    default = list_brands(session)
    assert default.data["returned"] == 5
    assert default.data["total_matches"] == 12
    assert default.data["next_offset"] == 5

    capped = list_brands(session, limit=999)
    assert capped.data["returned"] == BRAND_HARD_LIMIT
    assert capped.data["truncated"] is True


def test_get_variants_paginates(session: Session) -> None:
    product = make_product(session, "واي بروتين")
    add_variant(session, product, "one", size_label="1 kg")
    add_variant(session, product, "three", size_label="3 kg")
    session.commit()

    first = get_variants(session, product.id, limit=2)
    assert first.data["total_matches"] == 3
    assert first.data["returned"] == 2
    assert first.data["offset"] == 0
    assert first.data["truncated"] is True
    assert first.data["next_offset"] == 2

    second = get_variants(session, product.id, offset=2, limit=2)
    assert second.data["returned"] == 1
    assert second.data["truncated"] is False
    assert second.data["next_offset"] is None
    assert {
        row["variant_id"] for row in first.data["variants"]
    }.isdisjoint({row["variant_id"] for row in second.data["variants"]})


def test_get_variants_hides_inactive_product_and_variant(session: Session) -> None:
    hidden_product = make_product(session, "منتج مخفي", is_active=False)
    hidden_variant = make_product(session, "منتج ظاهر", variant_active=False)
    session.commit()

    assert get_variants(session, hidden_product.id).data["found"] is False
    assert get_variants(session, hidden_variant.id).data["total_matches"] == 0


def test_prices_carry_the_owning_product(session: Session) -> None:
    product = make_product(session, "واي بروتين")
    session.commit()

    for result in (
        find_products(session, "واي"),
        list_products(session),
        get_variants(session, product.id),
        get_details(session, product.variants[0].id),
    ):
        assert result.prices, result.name
        price = result.prices[0]
        assert price.product_id == product.id
        assert price.variant_id == product.variants[0].id
        assert price.product_name == "واي بروتين"


def test_compare_keeps_requested_order_and_reports_missing(session: Session) -> None:
    first = make_product(session, "منتج أول", price="100")
    second = make_product(
        session,
        "منتج تاني",
        price="200",
        brand="Beta",
        brand_key="beta",
    )
    session.commit()
    first_id = first.variants[0].id
    second_id = second.variants[0].id

    result = compare_variants(session, [second_id, first_id, 9999])

    assert result.data["status"] == "partial"
    assert result.data["requested"] == 3
    assert result.data["found"] == 2
    assert result.data["missing_variant_ids"] == [9999]
    assert [row["name"] for row in result.data["variants"]] == [
        "منتج تاني",
        "منتج أول",
    ]
    assert {price.variant_id for price in result.prices} == {
        first_id,
        second_id,
    }
    assert {price.product_name for price in result.prices} == {
        "منتج أول",
        "منتج تاني",
    }


def test_compare_is_complete_when_all_ids_exist(session: Session) -> None:
    first = make_product(session, "منتج أول", price="100")
    second = make_product(
        session,
        "منتج تاني",
        price="200",
        brand="Beta",
        brand_key="beta",
    )
    session.commit()

    result = compare_variants(
        session, [first.variants[0].id, second.variants[0].id]
    )

    assert result.data["status"] == "complete"
    assert result.data["missing_variant_ids"] == []


def test_compare_does_not_compare_when_only_one_variant_is_found(
    session: Session,
) -> None:
    product = make_product(session, "منتج أول", price="100")
    session.commit()

    result = compare_variants(session, [product.variants[0].id, 9999])

    assert result.data["status"] == "insufficient"
    assert result.data["found"] == 1
    assert result.data["fields"] == []
    # The one found variant is still returned so the reply can mention it.
    assert len(result.data["variants"]) == 1


def test_compare_rejects_duplicate_ids(session: Session) -> None:
    product = make_product(session, "منتج أول")
    session.commit()
    variant_id = product.variants[0].id

    with pytest.raises(ToolArgumentError):
        compare_variants(session, [variant_id, variant_id])


INVALID_TOOL_ARGUMENTS = [
    ("find_products", {"query": ""}),
    ("find_products", {"query": "   "}),
    ("find_products", {"query": 123}),
    ("find_products", {"query": "x" * 201}),
    ("find_products", {"query": "واي", "offset": True}),
    ("find_products", {"query": "واي", "offset": 1.5}),
    ("find_products", {"query": "واي", "offset": -1}),
    ("find_products", {"query": "واي", "limit": 0}),
    ("find_products", {"query": "واي", "limit": True}),
    ("find_products", {"query": "واي", "limit": 2.5}),
    ("find_products", {"query": "واي", "max_price": "free"}),
    ("find_products", {"query": "واي", "max_price": -5}),
    ("find_products", {"query": "واي", "max_price": True}),
    ("find_products", {"query": "واي", "category_key": 7}),
    ("list_products", {"max_price": 0}),
    ("list_products", {"offset": -1}),
    ("list_products", {"limit": 0}),
    ("list_brands", {"offset": 1.5}),
    ("list_brands", {"limit": True}),
    ("get_variants", {"product_id": True}),
    ("get_variants", {"product_id": 1.0}),
    ("get_variants", {"product_id": 0}),
    ("get_variants", {"product_id": "abc"}),
    ("get_variants", {"product_id": 1, "max_price": "free"}),
    ("get_details", {"variant_id": False}),
    ("get_details", {"variant_id": 2.0}),
    ("get_details", {"variant_id": -2}),
    ("compare_variants", {"variant_ids": [1]}),
    ("compare_variants", {"variant_ids": [1, 2, 3, 4, 5]}),
    ("compare_variants", {"variant_ids": [1, 1]}),
    ("compare_variants", {"variant_ids": [True, 2]}),
    ("compare_variants", {"variant_ids": [1.0, 2]}),
    ("compare_variants", {"variant_ids": "1,2"}),
    ("request_human_handoff", {"reason": "not_a_reason"}),
    ("request_human_handoff", {"reason": ""}),
    ("request_human_handoff", {"reason": 5}),
]


@pytest.mark.parametrize(("tool", "arguments"), INVALID_TOOL_ARGUMENTS)
def test_invalid_arguments_are_rejected(
    session: Session, tool: str, arguments: dict[str, object]
) -> None:
    with pytest.raises(ToolArgumentError):
        execute_tool(session, tool, arguments)


def test_arguments_must_be_an_object(session: Session) -> None:
    with pytest.raises(ToolArgumentError):
        execute_tool(session, "find_products", ["واي"])  # type: ignore[arg-type]


def test_unknown_tool_error_names_the_available_tools(session: Session) -> None:
    with pytest.raises(ToolArgumentError) as error:
        execute_tool(session, "delete_everything", {})
    message = str(error.value)
    assert "unknown tool" in message
    assert "find_products" in message


def test_handoff_description_covers_supplement_safety(session: Session) -> None:
    schema = next(
        item
        for item in TOOL_SCHEMAS
        if item["function"]["name"] == "request_human_handoff"
    )
    description = schema["function"]["description"].lower()
    for phrase in (
        "side effects",
        "medication",
        "pregnan",
        "chronic",
        "complaint",
    ):
        assert phrase in description

    result = request_human_handoff("health_referral")
    assert result.data == {"requested": True, "reason": "health_referral"}


def test_tool_json_omits_prices_but_the_run_keeps_them(session: Session) -> None:
    product = make_product(session, "واي بروتين")
    session.commit()

    result = find_products(session, "واي")
    assert "prices" not in result.to_dict()

    run = AgentRun(text="", tool_results=[result])
    assert run.prices == list(result.prices)
    assert run.prices[0].product_name == product.name
