"""Twenty-query regression against the local real catalog.

The database file is gitignored, so this module skips when it is absent (CI,
fresh clone). When the seeded database is present it re-runs the audit probes
from ``Docs/audit/PROJECT_AUDIT_REPORT.md`` Appendix B against real data.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from database.search.normalize import normalize
from database.search.products import search_products_page

DB_PATH = Path(__file__).resolve().parents[2] / "database" / "storage" / "app.db"


@pytest.fixture(scope="module")
def real_session():
    if not DB_PATH.exists():
        pytest.skip(f"real catalog not available: {DB_PATH}")
    engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}")
    with Session(engine) as session:
        yield session
    engine.dispose()


def _ids(page) -> set[int]:
    return {item.product_id for item in page.items}


def _names(page) -> list[str]:
    return [normalize(item.name) for item in page.items]


def test_twenty_query_regression_on_real_catalog(real_session: Session) -> None:
    whey = search_products_page(real_session, "واي بروتين", limit=15)
    assert whey.total > 0
    assert whey.matched_all_tokens is True

    english_whey = search_products_page(real_session, "whey protein", limit=15)
    assert english_whey.total == whey.total
    assert _ids(english_whey) == _ids(whey)

    assert search_products_page(real_session, "بروتين").total >= whey.total

    creatine = search_products_page(real_session, "كرياتين", limit=15)
    assert creatine.total > 0
    assert all("كرياتين" in item.name for item in creatine.items)

    english_creatine = search_products_page(real_session, "creatine", limit=15)
    assert english_creatine.total == creatine.total
    assert _ids(english_creatine) == _ids(creatine)

    reversed_whey = search_products_page(real_session, "بروتين واي", limit=15)
    assert reversed_whey.total == whey.total
    assert _ids(reversed_whey) == _ids(whey)

    typo = search_products_page(real_session, "واي بروتيين", limit=15)
    assert typo.total > 0
    assert typo.matched_all_tokens is False
    assert "بروتيين" in typo.unmatched_tokens

    beef = search_products_page(real_session, "بروتين بيف", limit=15)
    assert beef.total > 0
    assert all("بيف" in name for name in _names(beef))

    red_rex_ar = search_products_page(real_session, "ريد ريكس", limit=15)
    red_rex_en = search_products_page(real_session, "red rex", limit=15)
    assert red_rex_ar.total > 0
    assert red_rex_ar.total == red_rex_en.total
    assert _ids(red_rex_ar) == _ids(red_rex_en)
    assert {item.brand_key for item in red_rex_ar.items} == {"red_rex"}

    muscle_add_ar = search_products_page(real_session, "ماسل ادد", limit=15)
    muscle_add_en = search_products_page(real_session, "muscle add", limit=15)
    assert muscle_add_ar.total > 0
    assert muscle_add_ar.total == muscle_add_en.total
    assert _ids(muscle_add_ar) == _ids(muscle_add_en)
    assert {item.brand_key for item in muscle_add_ar.items} == {"muscle_add"}

    mono = search_products_page(real_session, "كرياتين مونوهيدرات", limit=15)
    assert mono.total > 0
    assert all("مونوهيدرات" in name for name in _names(mono))

    mass = search_products_page(real_session, "ماس جينر", limit=15)
    assert mass.total > 0
    assert {item.category_key for item in mass.items} == {"mass_gainer"}

    pre_workout = search_products_page(real_session, "بري ورك", limit=15)
    assert pre_workout.total > 0
    assert {item.category_key for item in pre_workout.items} == {
        "pre_workout_energy"
    }
    assert all("سبريد" not in item.name for item in pre_workout.items)

    vitamin_d = search_products_page(real_session, "فيتامين د", limit=15)
    assert vitamin_d.total > 0
    assert vitamin_d.total <= 5
    assert "D3" in vitamin_d.items[0].name
    assert {item.category_key for item in vitamin_d.items} == {
        "vitamins_minerals"
    }

    amino = search_products_page(real_session, "أحماض أمينية", limit=15)
    assert amino.total > 0
    assert {item.category_key for item in amino.items} == {"amino_acids"}

    plant = search_products_page(real_session, "بروتين نباتي", limit=15)
    assert plant.total > 0
    assert plant.matched_all_tokens is False
    assert "نباتي" in plant.unmatched_tokens

    priced = search_products_page(real_session, "سعر واي بروتين", limit=15)
    assert priced.total == whey.total
    assert priced.matched_all_tokens is True
    assert priced.unmatched_tokens == ()

    isolate = search_products_page(real_session, "واي ايزوليت", limit=15)
    assert isolate.total > 0
    assert all("ايزوليت" in name for name in _names(isolate))

    missing = search_products_page(real_session, "زانثين")
    assert missing.total == 0
    assert missing.unmatched_tokens == ("زانثين",)
