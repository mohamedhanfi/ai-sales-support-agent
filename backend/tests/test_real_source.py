"""Real-source integration test (SID 6.3, 12.6).

Imports ``Data/source/`` into a temporary SQLite database and pins the real
catalog shape: 197 products, 229 variants, 10 categories, the per-category
counts from the workbook's ``ملخص`` sheet, and no sample or placeholder text.
The source workbook is tracked because the repository is private; the test
skips cleanly when it is missing.
"""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.ingestion.knowledge_importer import import_knowledge_files
from backend.ingestion.product_importer import _has_sample_marker, import_products
from backend.ingestion.values import is_placeholder
from backend.scripts.check_data import ARABIC_PLACEHOLDER_MARKERS
from database.models import Base, Faq, Product, ProductVariant, StorePolicy
from database.search.catalog_config import load_categories
from database.search.normalize import normalize

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = REPO_ROOT / "Data" / "source"
WORKBOOK = SOURCE_DIR / "main_products.xlsx"
POLICIES = SOURCE_DIR / "policies.json"
FAQS = SOURCE_DIR / "faqs.json"

pytestmark = pytest.mark.skipif(
    not WORKBOOK.exists(),
    reason=f"real source workbook not available: {WORKBOOK}",
)

EXPECTED_PRODUCTS = 197
EXPECTED_VARIANTS = 229
EXPECTED_CATEGORIES = 10


def _sheet_category_counts() -> dict[str, int]:
    """Return the variant counts per category from the workbook's summary."""

    workbook = openpyxl.load_workbook(WORKBOOK, read_only=True, data_only=True)
    try:
        counts: dict[str, int] = {}
        for row in workbook["ملخص"].iter_rows(values_only=True):
            if not row or len(row) < 2:
                continue
            name, count = row[0], row[1]
            if not isinstance(name, str) or not isinstance(count, int):
                continue
            category = load_categories().match(name)
            if category is not None:
                counts[category.key] = count
        return counts
    finally:
        workbook.close()


@pytest.fixture(scope="module")
def imported(tmp_path_factory: pytest.TempPathFactory) -> Engine:
    database = tmp_path_factory.mktemp("real_source") / "catalog.db"
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            import_products(
                session,
                WORKBOOK,
                replace=True,
                clean_json_path=None,
                cleaning_report_path=None,
            )
            import_knowledge_files(
                session,
                policies_path=POLICIES,
                faqs_path=FAQS,
                max_chars=1_000_000,
            )
            session.commit()
        yield engine
    finally:
        engine.dispose()


def test_real_catalog_shape(imported: Engine) -> None:
    with Session(imported) as session:
        products = session.scalars(select(Product)).all()
        variants = session.scalars(select(ProductVariant)).all()
        assert len(products) == EXPECTED_PRODUCTS
        assert len(variants) == EXPECTED_VARIANTS
        assert len({product.category_key for product in products}) == (
            EXPECTED_CATEGORIES
        )
        assert all(product.brand_norm for product in products)


def test_per_category_counts_match_the_summary_sheet(imported: Engine) -> None:
    expected = _sheet_category_counts()
    assert sum(expected.values()) == EXPECTED_VARIANTS
    with Session(imported) as session:
        actual = dict(
            session.execute(
                select(Product.category_key, func.count(ProductVariant.id))
                .join(ProductVariant, ProductVariant.product_id == Product.id)
                .group_by(Product.category_key)
            ).all()
        )
    assert actual == expected


def _assert_no_placeholder(value: object, row_id: int) -> None:
    if not isinstance(value, str) or not value.strip():
        return
    assert not is_placeholder(value), (row_id, value)
    normalized = normalize(value)
    for marker in ARABIC_PLACEHOLDER_MARKERS:
        assert normalize(marker) not in normalized, (row_id, value)


def test_no_sample_markers_or_placeholders(imported: Engine) -> None:
    with Session(imported) as session:
        for product in session.scalars(select(Product)).all():
            assert not _has_sample_marker(product.name, product.category_ar)
            for value in (
                product.name,
                product.brand,
                product.brand_en,
                product.category_ar,
            ):
                _assert_no_placeholder(value, product.id)

        for variant in session.scalars(select(ProductVariant)).all():
            product = session.get(Product, variant.product_id)
            assert not _has_sample_marker(
                product.name if product else None,
                product.category_ar if product else None,
                variant.size_label,
                variant.description,
                variant.product_url,
            )
            for value in (
                variant.size_label,
                variant.description,
                variant.specifications,
                variant.suitable_for,
                variant.warnings,
            ):
                _assert_no_placeholder(value, variant.id)


def test_knowledge_files_import(imported: Engine) -> None:
    with Session(imported) as session:
        assert session.scalar(
            select(func.count()).select_from(StorePolicy)
        ) == 3
        assert session.scalar(select(func.count()).select_from(Faq)) == 24


def test_general_policy_holds_customer_care_contacts(imported: Engine) -> None:
    """The dataset keeps the customer-care contact text as store knowledge."""

    with Session(imported) as session:
        general = session.scalars(
            select(StorePolicy).where(StorePolicy.policy_type == "general")
        ).all()
        assert len(general) == 1
        content = general[0].content
        assert "01124994693" in content
        assert "01010830694" in content
