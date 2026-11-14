"""Integration test against the committed real product workbook (SID 6.3).

This is the only test that reads the real catalog. It proves that the importer,
not a synthetic fixture, produces the database the demo runs on. It skips with a
clear message when the workbook is absent, so a fresh clone without the data
folder still runs the rest of the suite.

Expected shape of the approved workbook:

* 229 source rows in ``Main Products``
* 197 products after grouping by normalized name + brand + category
* 229 variants (one per source row)
* 10 categories, with counts matching the sheet
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy.orm import Session

from backend.ingestion.product_importer import (
    SOURCE_SHEET,
    import_products,
    load_xlsx_records,
)
from database.models import Product, ProductVariant

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_SOURCE = REPO_ROOT / "Data" / "source" / "ZeroFat_Main_Products.xlsx"

EXPECTED_PRODUCTS = 197
EXPECTED_VARIANTS = 229
EXPECTED_SOURCE_ROWS = 229
EXPECTED_CATEGORY_COUNT = 10

SAMPLE_MARKERS = (
    "عينة",
    "عينه",
    "مجان",
    "sample",
    "free sample",
    "بوكس",
    "bundle",
)

PLACEHOLDERS = (
    "غير متوفر",
    "غير متاح",
    "غير محدد",
    "غير مصنف",
    "لا يوجد",
    "لايوجد",
    "لا ينطبق",
    "لاينطبق",
    "غير معروف",
)

PRODUCT_TEXT_FIELDS = (
    "name",
    "brand",
    "category",
    "description",
    "ingredients",
    "specifications",
    "available_sizes",
    "flavor",
    "suitable_for",
    "warnings",
    "product_url",
)

VARIANT_TEXT_FIELDS = ("option_name", "option_value", "sku", "flavor", "product_url")


pytestmark = pytest.mark.skipif(
    not REAL_SOURCE.exists(),
    reason=f"real source workbook not present at {REAL_SOURCE}",
)


def _sheet_category_counts(path: Path) -> Counter[str]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(workbook[SOURCE_SHEET].iter_rows(values_only=True))
    finally:
        workbook.close()
    header = [
        str(cell).strip() if cell is not None else "" for cell in rows[0]
    ]
    category_index = header.index("Category")
    return Counter(
        str(row[category_index]).strip()
        for row in rows[1:]
        if row and row[category_index] is not None
    )


def test_source_shape_and_grouping() -> None:
    records, metadata = load_xlsx_records(REAL_SOURCE)

    assert metadata.source_rows == EXPECTED_SOURCE_ROWS
    assert len(records) == EXPECTED_PRODUCTS
    assert sum(len(record.variants) for record in records) == EXPECTED_VARIANTS
    assert len(metadata.categories) == EXPECTED_CATEGORY_COUNT


def test_category_counts_match_the_sheet() -> None:
    _, metadata = load_xlsx_records(REAL_SOURCE)

    assert dict(metadata.categories) == dict(_sheet_category_counts(REAL_SOURCE))
    assert metadata.reconciliation["category_counts_match"] is True
    assert metadata.reconciliation["brand_counts_match"] is True
    assert metadata.reconciliation["rows_match_summary"] is True


def test_import_writes_the_expected_catalog(session: Session) -> None:
    report = import_products(session, REAL_SOURCE)
    session.commit()

    assert session.query(Product).count() == EXPECTED_PRODUCTS
    assert session.query(ProductVariant).count() == EXPECTED_VARIANTS
    assert report.source_metadata is not None
    assert report.source_metadata.variants == EXPECTED_VARIANTS

    stored_categories = Counter(
        row.category
        for row in session.query(Product).all()
        for _ in row.variants
    )
    assert dict(stored_categories) == dict(_sheet_category_counts(REAL_SOURCE))


def test_no_sample_or_offer_variants_are_stored(session: Session) -> None:
    import_products(session, REAL_SOURCE)
    session.commit()

    for product in session.query(Product).all():
        haystack = " ".join(
            str(getattr(product, field) or "")
            for field in ("name", "category", "product_url")
        ).lower()
        for marker in SAMPLE_MARKERS:
            assert marker not in haystack, (product.name, marker)

    for variant in session.query(ProductVariant).all():
        haystack = " ".join(
            str(getattr(variant, field) or "")
            for field in ("option_name", "option_value", "sku", "product_url")
        ).lower()
        for marker in SAMPLE_MARKERS:
            assert marker not in haystack, (variant.id, marker)


def test_no_placeholder_text_is_stored(session: Session) -> None:
    import_products(session, REAL_SOURCE)
    session.commit()

    for product in session.query(Product).all():
        for field in PRODUCT_TEXT_FIELDS:
            value = getattr(product, field)
            if not isinstance(value, str):
                continue
            for placeholder in PLACEHOLDERS:
                assert placeholder not in value, (
                    product.external_product_key,
                    field,
                    value,
                )

    for variant in session.query(ProductVariant).all():
        for field in VARIANT_TEXT_FIELDS:
            value = getattr(variant, field)
            if not isinstance(value, str):
                continue
            for placeholder in PLACEHOLDERS:
                assert placeholder not in value, (variant.id, field, value)
