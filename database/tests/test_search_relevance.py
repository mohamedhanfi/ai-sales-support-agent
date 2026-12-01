from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from database.models import Product, ProductVariant
from database.search.catalog_config import (
    brand_search_text,
    load_brand_aliases,
    load_subtype_rules,
)
from database.search.normalize import normalize
from database.search.products import (
    search_products,
    search_products_page,
    word_like_pattern,
)

CATEGORY_NORM = {
    "whey_protein": normalize("Whey Protein منتجات واي بروتين"),
    "creatine": normalize("Creatine منتجات الكرياتين"),
    "mass_gainer": normalize("Mass Gainer منتجات الماس جينر"),
    "amino_acids": normalize("Amino Acids منتجات الأحماض الأمينية"),
    "pre_workout_energy": normalize("Pre-Workout & Energy منتجات محفزات الطاقة"),
    "vitamins_minerals": normalize("Vitamins & Minerals منتجات الفيتامينات والمعادن"),
    "snacks": normalize("Snacks منتجات السناكس"),
}

BRANDS = {
    "azgard": ("أزجارد", "Azgard"),
    "muscle_add": ("ماسل ادد", "Muscle Add"),
    "red_rex": ("ريد ريكس", "Red Rex"),
    "novogen": ("نوفوجين", "Novogen"),
    "crea_x": ("كريا إكس", "Crea-X"),
    "mass_maker": ("ماس ميكر", "Mass Maker"),
    "muscle_seed": ("ماسل سيد", "Muscle Seed"),
    "marvelous_nutrition": ("مارفيلوس نيوتريشن", "Marvelous Nutrition"),
    "organic_nation": ("اورجانيك نيشن", "Organic Nation"),
    "yava_labs": ("يافا لابس", "Yava Labs"),
}


def add_product(
    session: Session,
    name: str,
    *,
    brand_key: str = "azgard",
    category_key: str = "whey_protein",
    price: str | None = "100",
) -> Product:
    brand, brand_en = BRANDS[brand_key]
    subtypes, _used_default = load_subtype_rules().derive(category_key, name)
    product = Product(
        external_product_key=f"{brand_key}:{normalize(name)}",
        name=name,
        name_norm=normalize(name),
        brand=brand,
        brand_en=brand_en,
        brand_key=brand_key,
        brand_norm=brand_search_text(
            brand, brand_en, brand_key, load_brand_aliases()
        ),
        category_key=category_key,
        category_ar=None,
        category_norm=CATEGORY_NORM[category_key],
        subtypes=subtypes,
        is_active=True,
        variants=[
            ProductVariant(
                external_variant_key=f"v-{brand_key}:{normalize(name)}",
                size_label="1 kg",
                price=Decimal(price) if price is not None else None,
                currency="EGP",
                flavors=[],
            )
        ],
    )
    session.add(product)
    session.commit()
    return product


@pytest.fixture()
def catalog(session: Session) -> dict[str, Product]:
    """A small synthetic catalog that exercises every relevance rule."""

    return {
        "isolate": add_product(session, "بروتين ايزوليت"),
        "whey": add_product(session, "واي بروتين"),
        "whey_isolate": add_product(
            session, "واي بروتين ايزوليت", brand_key="muscle_add"
        ),
        "beef_isolate": add_product(
            session,
            "بروتين ايزوليت بيف ريدريكس",
            brand_key="red_rex",
        ),
        "beef_protein": add_product(
            session, "بروتين بيف", brand_key="muscle_add"
        ),
        "muscle_add_isolate": add_product(
            session, "بروتين ايزوليت ماصل ادد", brand_key="muscle_add"
        ),
        "muscle_add_whey": add_product(
            session, "واي بروتين ماصل ادد", brand_key="muscle_add"
        ),
        "muscle_add_hydro": add_product(
            session, "بروتين هيدرو ادد", brand_key="muscle_add"
        ),
        "muscle_add_creatine": add_product(
            session,
            "كرياتين HCL ماصل ادد",
            brand_key="muscle_add",
            category_key="creatine",
        ),
        "muscle_add_beta": add_product(
            session,
            "بيتا ألانين ماصل ادد",
            brand_key="muscle_add",
            category_key="pre_workout_energy",
        ),
        "muscle_add_arginine": add_product(
            session,
            "ميجا ارجنين ماصل ادد",
            brand_key="muscle_add",
            category_key="pre_workout_energy",
        ),
        "creatine_mono": add_product(
            session, "كرياتين مونوهيدرات", brand_key="novogen",
            category_key="creatine",
        ),
        "creatine_azgard": add_product(
            session, "كرياتين ازجارد مونوهيدرات", category_key="creatine"
        ),
        "creatine_x": add_product(
            session,
            "X-Triple كرياتين + تورين",
            brand_key="crea_x",
            category_key="creatine",
        ),
        "creatine": add_product(
            session, "كرياتين", brand_key="novogen", category_key="creatine"
        ),
        "red_rex_protein": add_product(
            session, "بروتين ريد ريكس أول إن", brand_key="red_rex"
        ),
        "red_rex_amino": add_product(
            session,
            "امينو حبوب بيف ريدريكس",
            brand_key="red_rex",
            category_key="amino_acids",
        ),
        "red_rex_mass": add_product(
            session,
            "Big Mass",
            brand_key="red_rex",
            category_key="mass_gainer",
        ),
        "mass_azgard": add_product(
            session, "ماس جينر AZGARD", category_key="mass_gainer"
        ),
        "mass_maker": add_product(
            session,
            "ماس ميكر ادفانسيد",
            brand_key="mass_maker",
            category_key="mass_gainer",
        ),
        "pre_workout": add_product(
            session,
            "بيج بانج بري ورك اوت",
            brand_key="muscle_seed",
            category_key="pre_workout_energy",
        ),
        "energy": add_product(
            session,
            "محفز طاقة",
            brand_key="marvelous_nutrition",
            category_key="pre_workout_energy",
        ),
        "spread": add_product(
            session,
            "شوكولاته سبريد",
            brand_key="organic_nation",
            category_key="snacks",
        ),
        "vitamin_c": add_product(
            session,
            "فيتامين C",
            brand_key="muscle_seed",
            category_key="vitamins_minerals",
        ),
        "vitamin_d": add_product(
            session,
            "فيتامين D3 + K2",
            brand_key="organic_nation",
            category_key="vitamins_minerals",
        ),
        "multi_vitamin": add_product(
            session,
            "مالتي فيتامين",
            brand_key="yava_labs",
            category_key="vitamins_minerals",
        ),
        "ashwagandha": add_product(
            session,
            "اشواجاندا",
            brand_key="organic_nation",
            category_key="vitamins_minerals",
        ),
        "amino_combined": add_product(
            session,
            "الاحماض الأمينيه والفيتامينات",
            brand_key="marvelous_nutrition",
            category_key="amino_acids",
        ),
        "amino": add_product(
            session,
            "أحماض أمينية",
            brand_key="muscle_seed",
            category_key="amino_acids",
        ),
    }


def _ids(products) -> set[int]:
    return {
        product.product_id if hasattr(product, "product_id") else product.id
        for product in products
    }


def test_whole_word_matching_never_matches_mid_word(
    session: Session, catalog: dict[str, Product]
) -> None:
    assert _ids(search_products(session, "بري")) == {catalog["pre_workout"].id}


def test_arabic_definite_article_is_tolerated(
    session: Session, catalog: dict[str, Product]
) -> None:
    add_product(session, "الكرياتين مونوهيدرات", category_key="creatine")
    rows = search_products(session, "كرياتين")
    assert any("الكرياتين" in row.name for row in rows)


def test_short_prefix_does_not_match_a_longer_brand_word(
    session: Session, catalog: dict[str, Product]
) -> None:
    add_product(session, "بروتين ماسل تك", brand_key="azgard")
    rows = search_products(session, "ماس")
    assert all("ماسل" not in row.name for row in rows)


def test_english_brand_name_finds_products(
    session: Session, catalog: dict[str, Product]
) -> None:
    rows = search_products(session, "red rex", limit=15)
    assert rows
    assert {row.brand_key for row in rows} == {"red_rex"}


def test_arabic_brand_name_finds_the_same_products(
    session: Session, catalog: dict[str, Product]
) -> None:
    english = search_products(session, "red rex", limit=15)
    arabic = search_products(session, "ريد ريكس", limit=15)
    assert _ids(english) == _ids(arabic)


def test_brand_alias_finds_products(
    session: Session, catalog: dict[str, Product]
) -> None:
    english = search_products(session, "muscle add", limit=15)
    arabic = search_products(session, "ماسل ادد", limit=15)
    assert english
    assert _ids(english) == _ids(arabic)
    assert {row.brand_key for row in english} == {"muscle_add"}


def test_all_token_mode_restricts_and_unmatched_is_reported(
    session: Session, catalog: dict[str, Product]
) -> None:
    complete = search_products_page(session, "كرياتين مونوهيدرات")
    assert complete.matched_all_tokens is True
    assert complete.total == 2
    assert complete.unmatched_tokens == ()
    assert all("مونوهيدرات" in item.name for item in complete.items)

    fallback = search_products_page(session, "كرياتين زانثين")
    assert fallback.matched_all_tokens is False
    assert fallback.total > 0
    assert fallback.unmatched_tokens == ("زانثين",)


def test_unknown_qualifier_is_reported(
    session: Session, catalog: dict[str, Product]
) -> None:
    page = search_products_page(session, "بروتين نباتي")
    assert page.total > 0
    assert page.matched_all_tokens is False
    assert "نباتي" in page.unmatched_tokens


def test_phrase_synonym_avoids_the_chocolate_spread(
    session: Session, catalog: dict[str, Product]
) -> None:
    page = search_products_page(session, "بري ورك", limit=15)
    assert page.total > 0
    assert catalog["spread"].id not in _ids(page.items)
    assert {item.category_key for item in page.items} == {"pre_workout_energy"}


def test_exact_name_phrase_ranks_first(
    session: Session, catalog: dict[str, Product]
) -> None:
    reversed_name = add_product(
        session, "مونوهيدرات كرياتين", category_key="creatine"
    )
    rows = search_products(session, "كرياتين مونوهيدرات", limit=15)
    assert rows[0].product_id == catalog["creatine_mono"].id
    assert reversed_name.id in _ids(rows)


def test_exact_brand_phrase_ranks_first(
    session: Session, catalog: dict[str, Product]
) -> None:
    name_match = add_product(session, "red rex منتج", brand_key="azgard")
    rows = search_products(session, "red rex", limit=15)
    assert rows[0].brand_key == "red_rex"
    assert name_match.id in _ids(rows)


def test_like_wildcards_are_escaped_in_word_patterns() -> None:
    assert word_like_pattern("100%") == "% 100\\%%"
    assert word_like_pattern("a_b") == "% a\\_b %"
    assert word_like_pattern("a\\b") == "% a\\\\b %"


def test_whey_queries_exclude_beef_and_casein(
    session: Session, catalog: dict[str, Product]
) -> None:
    casein = add_product(session, "بروتين كازين", brand_key="muscle_add")
    whey_ids = {
        catalog["isolate"].id,
        catalog["whey"].id,
        catalog["whey_isolate"].id,
        catalog["muscle_add_isolate"].id,
        catalog["muscle_add_whey"].id,
        catalog["muscle_add_hydro"].id,
        catalog["red_rex_protein"].id,
    }
    excluded = {
        catalog["beef_isolate"].id,
        catalog["beef_protein"].id,
        casein.id,
    }

    for query in ("واي", "واي بروتين", "whey protein", "بروتين واي"):
        page = search_products_page(session, query, limit=15)
        ids = _ids(page.items)
        assert page.total == len(whey_ids), query
        assert ids == whey_ids, query
        assert ids.isdisjoint(excluded), query
        assert all("whey" in item.subtypes for item in page.items), query

    # "بروتين" is the whole category: beef and casein are legitimate answers.
    all_protein = search_products_page(session, "بروتين", limit=15)
    assert all_protein.total >= len(whey_ids) + len(excluded)
    assert excluded <= _ids(all_protein.items)


def test_twenty_query_regression(
    session: Session, catalog: dict[str, Product]
) -> None:
    whey = search_products_page(session, "واي بروتين", limit=15)
    assert whey.total > 0
    assert whey.matched_all_tokens is True
    assert {item.category_key for item in whey.items} == {"whey_protein"}

    english_whey = search_products_page(session, "whey protein", limit=15)
    assert english_whey.total == whey.total
    assert _ids(english_whey.items) == _ids(whey.items)

    protein = search_products_page(session, "بروتين", limit=15)
    assert protein.total >= whey.total

    creatine = search_products_page(session, "كرياتين", limit=15)
    assert creatine.total > 0
    assert {item.category_key for item in creatine.items} == {"creatine"}

    english_creatine = search_products_page(session, "creatine", limit=15)
    assert english_creatine.total == creatine.total
    assert _ids(english_creatine.items) == _ids(creatine.items)

    reversed_whey = search_products_page(session, "بروتين واي", limit=15)
    assert reversed_whey.total == whey.total
    assert _ids(reversed_whey.items) == _ids(whey.items)

    typo = search_products_page(session, "واي بروتيين", limit=15)
    assert typo.total > 0
    assert typo.matched_all_tokens is False
    assert "بروتيين" in typo.unmatched_tokens

    beef = search_products_page(session, "بروتين بيف", limit=15)
    assert beef.total > 0
    assert all("بيف" in item.name for item in beef.items)

    red_rex_ar = search_products_page(session, "ريد ريكس", limit=15)
    red_rex_en = search_products_page(session, "red rex", limit=15)
    assert red_rex_ar.total > 0
    assert red_rex_ar.total == red_rex_en.total
    assert _ids(red_rex_ar.items) == _ids(red_rex_en.items)
    assert {item.brand_key for item in red_rex_ar.items} == {"red_rex"}

    muscle_add_ar = search_products_page(session, "ماسل ادد", limit=15)
    muscle_add_en = search_products_page(session, "muscle add", limit=15)
    assert muscle_add_ar.total > 0
    assert muscle_add_ar.total == muscle_add_en.total
    assert {item.brand_key for item in muscle_add_ar.items} == {"muscle_add"}

    mono = search_products_page(session, "كرياتين مونوهيدرات", limit=15)
    assert mono.total > 0
    assert all("مونوهيدرات" in item.name for item in mono.items)
    assert "كرياتين مونوهيدرات" in mono.items[0].name

    mass = search_products_page(session, "ماس جينر", limit=15)
    assert mass.total > 0
    assert {item.category_key for item in mass.items} == {"mass_gainer"}

    pre_workout = search_products_page(session, "بري ورك", limit=15)
    assert pre_workout.total > 0
    assert catalog["spread"].id not in _ids(pre_workout.items)
    assert {item.category_key for item in pre_workout.items} == {
        "pre_workout_energy"
    }

    vitamins = search_products_page(session, "فيتامين د", limit=15)
    assert vitamins.total == 1
    assert vitamins.matched_all_tokens is True
    assert vitamins.items[0].name == "فيتامين D3 + K2"
    assert vitamins.items[0].category_key == "vitamins_minerals"

    english_vitamins = search_products_page(session, "vitamin d", limit=15)
    assert english_vitamins.total == vitamins.total
    assert _ids(english_vitamins.items) == _ids(vitamins.items)

    amino = search_products_page(session, "أحماض أمينية", limit=15)
    assert amino.total > 0
    assert {item.category_key for item in amino.items} == {"amino_acids"}

    plant = search_products_page(session, "بروتين نباتي", limit=15)
    assert plant.total > 0
    assert plant.matched_all_tokens is False
    assert "نباتي" in plant.unmatched_tokens

    priced = search_products_page(session, "سعر واي بروتين", limit=15)
    assert priced.total == whey.total
    assert priced.matched_all_tokens is True
    assert priced.unmatched_tokens == ()

    isolate = search_products_page(session, "واي ايزوليت", limit=15)
    assert isolate.total > 0
    assert all("ايزوليت" in item.name for item in isolate.items)

    missing = search_products_page(session, "زانثين")
    assert missing.total == 0
    assert missing.unmatched_tokens == ("زانثين",)
