"""Synthetic tests for the workbook importer (SID 6.3).

Every fixture here is invented. No test reads the real workbook; that file is
private and untracked.
"""

from __future__ import annotations

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy.orm import Session

from backend.ingestion import product_importer
from backend.ingestion.product_importer import (
    SOURCE_COLUMNS,
    SOURCE_SHEET,
    ReconciliationError,
    SourceGuardError,
    import_products,
    load_xlsx_records,
)
from database.models import Product, ProductVariant

WHEY = "Whey Protein (منتجات واي بروتين)"
CREATINE = "Creatine (منتجات الكرياتين)"
AMINO = "Amino Acids (منتجات الأحماض الأمينية)"


def _row(
    product_id: str,
    name: str,
    *,
    brand: str = "DemoLab (DemoLab)",
    category: str = WHEY,
    description: object = "وصف المنتج",
    ingredients: object = "غير متوفر (المتجر لا ينشر بيانات المكونات)",
    specifications: object = "الوزن 1 كجم",
    sizes: object = "1 كجم",
    price: object = 1000,
    flavor: object = "شوكليت، فراولة",
    suitable_for: object = "للرياضيين",
    warnings: object = "لا يوجد",
    url: str | None = None,
) -> dict[str, object]:
    return {
        "Product ID": product_id,
        "Product Name": name,
        "Brand": brand,
        "Category": category,
        "Description": description,
        "Ingredients": ingredients,
        "Specifications": specifications,
        "Available Sizes": sizes,
        "Price": price,
        "Flavor": flavor,
        "Suitable For": suitable_for,
        "Warnings": warnings,
        "Product URL": url or f"https://example.test/p/{product_id}",
    }


def _write_workbook(
    path: Path,
    rows: list[dict[str, object]],
    *,
    headers: list[str] | None = None,
    sheet_name: str = SOURCE_SHEET,
    excluded: int = 3,
    mismatch: bool = False,
) -> Path:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    sheet.append(headers or list(SOURCE_COLUMNS))
    for row in rows:
        sheet.append([row.get(column) for column in (headers or SOURCE_COLUMNS)])

    categories = Counter(str(row["Category"]) for row in rows)
    brands = Counter(str(row["Brand"]) for row in rows)
    summary = workbook.create_sheet("ملخص")
    summary.append(["Synthetic catalog", None, None])
    summary.append([None, None, None])
    summary.append(["المصدر", "https://example.test", None])
    summary.append(["إجمالي المنتجات في المتجر", len(rows) + excluded, None])
    summary.append(["المنتجات الأساسية في الملف", len(rows), None])
    summary.append(["مستبعد: عينات/عروض/بوكسات", excluded, None])
    summary.append([None, None, None])
    summary.append(["توزيع الأقسام", None, None])
    summary.append(["Category", "عدد المنتجات", "النسبة %"])
    for category, count in categories.items():
        english = category.split(" (")[0]
        summary.append([english, count, 0.0])
    summary.append(["ملاحظات:", None, None])

    brand_sheet = workbook.create_sheet("Brands")
    brand_sheet.append(["Brand", "عدد المنتجات"])
    for brand, count in brands.items():
        brand_sheet.append([brand, count])

    if mismatch:
        brands = Counter({"Unknown (Unknown)": len(rows)})
        brand_sheet.delete_rows(2, brand_sheet.max_row)
        for brand, count in brands.items():
            brand_sheet.append([brand, count])

    workbook.save(path)
    return path


@pytest.fixture()
def workbook(tmp_path: Path) -> Path:
    return _write_workbook(
        tmp_path / "catalog.xlsx",
        [
            _row("1", "واي بروتين", sizes="1 كجم | 2 كجم"),
            _row("2", "واي بروتين", sizes="2 كجم", price=2000),
            _row(
                "3",
                "واي بروتين ايزوليت",
                brand="ماسل ادد (Muscle Add)",
                flavor="شوكليت و فانيليا",
            ),
        ],
    )


def test_load_groups_variants_and_parses_fields(workbook: Path) -> None:
    records, metadata = load_xlsx_records(workbook)

    assert metadata.source_rows == 3
    assert metadata.products == 2
    assert metadata.variants == 3
    assert metadata.reconciliation["ok"] is True

    whey = next(record for record in records if record.name == "واي بروتين")
    assert whey.brand == "DemoLab"
    assert whey.brand_en == "DemoLab"
    assert whey.category_key == "whey_protein"
    assert whey.category_ar == "منتجات واي بروتين"
    assert whey.subtypes == ["whey"]
    assert [variant.size_label for variant in whey.variants] == [
        "1 كجم | 2 كجم",
        "2 كجم",
    ]
    assert [variant.price for variant in whey.variants] == [
        Decimal("1000"),
        Decimal("2000"),
    ]
    assert whey.variants[0].external_variant_key == "1"


def test_brand_alias_merge_and_flavor_split(workbook: Path) -> None:
    records, metadata = load_xlsx_records(workbook)
    isolate = next(record for record in records if "ايزوليت" in record.name)
    assert isolate.brand == "ماسل ادد"
    assert isolate.brand_en == "Muscle Add"
    assert isolate.brand_key == "muscle_add"
    assert isolate.variants[0].flavors == ["شوكليت و فانيليا"]
    assert metadata.brand_merges == []


def test_repeated_brand_labels_are_reported_as_merges(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "merges.xlsx",
        [
            _row("1", "منتج أول", brand="دوريان (DY Nutrition)"),
            _row("2", "منتج ثان", brand="دي واي (DY Nutrition)"),
        ],
    )
    _, metadata = load_xlsx_records(path)
    assert metadata.brand_merges == [
        {
            "brand_key": "dy_nutrition",
            "canonical": "دوريان",
            "canonical_en": "DY Nutrition",
            "source_labels": ["دوريان (DY Nutrition)", "دي واي (DY Nutrition)"],
        }
    ]


def test_placeholder_fields_become_null(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "placeholders.xlsx",
        [
            _row(
                "1",
                "واي بروتين",
                description="غير متوفر",
                ingredients="غير متوفر (المتجر لا ينشر بيانات المكونات)",
                specifications="غير محدد",
                sizes="N/A",
                flavor="-",
                suitable_for="لا ينطبق",
                warnings="",
            )
        ],
    )
    records, metadata = load_xlsx_records(path)
    variant = records[0].variants[0]
    assert variant.description is None
    assert variant.ingredients is None
    assert variant.specifications is None
    assert variant.size_label is None
    assert variant.flavors == []
    assert variant.suitable_for is None
    assert variant.warnings is None
    assert metadata.placeholder_counts == {
        "Available Sizes": 1,
        "Description": 1,
        "Flavor": 1,
        "Ingredients": 1,
        "Specifications": 1,
        "Suitable For": 1,
        "Warnings": 1,
    }


def test_price_range_is_null_with_warning(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "price.xlsx",
        [
            _row("1", "كرياتين", category=CREATINE, price="125 - 140"),
            _row("2", "كرياتين مونو", category=CREATINE, price=0),
        ],
    )
    records, metadata = load_xlsx_records(path)
    prices = {
        variant.external_variant_key: variant.price
        for record in records
        for variant in record.variants
    }
    assert prices == {"1": None, "2": None}
    assert len(metadata.price_warnings) == 2


def test_sizes_and_servings(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "sizes.xlsx",
        [
            _row("1", "واي بروتين", sizes="2 كجم | 30 جرعة"),
            _row("2", "واي بروتين", sizes="عدد جرعات 45"),
            _row("3", "واي بروتين", sizes="500 جم | غير محدد"),
        ],
    )
    records, _ = load_xlsx_records(path)
    variants = {
        variant.external_variant_key: variant
        for record in records
        for variant in record.variants
    }
    assert variants["1"].size_label == "2 كجم | 30 جرعة"
    assert variants["1"].servings == 30
    assert variants["2"].servings == 45
    assert variants["3"].size_label == "500 جم"
    assert variants["3"].servings is None


def test_subtypes_including_beef_isolate(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "subtypes.xlsx",
        [
            _row("1", "واي بروتين", category=WHEY),
            _row("2", "واي بروتين ايزوليت", category=WHEY),
            _row("3", "بروتين ايزوليت بيف", category=WHEY),
            _row("4", "بروتين كازين", category=WHEY),
            _row("5", "كرياتين مونوهيدرات", category=CREATINE),
            _row("6", "كرياتين HCL", category=CREATINE),
        ],
    )
    records, metadata = load_xlsx_records(path)
    subtypes = {record.name: record.subtypes for record in records}
    assert subtypes["واي بروتين"] == ["whey"]
    assert subtypes["واي بروتين ايزوليت"] == ["whey", "isolate"]
    assert subtypes["بروتين ايزوليت بيف"] == ["beef", "isolate"]
    assert subtypes["بروتين كازين"] == ["casein"]
    assert subtypes["كرياتين مونوهيدرات"] == ["monohydrate"]
    assert subtypes["كرياتين HCL"] == ["hcl"]
    assert metadata.ambiguous_subtypes == []


def test_sample_marker_disables_variant_and_product(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "samples.xlsx",
        [
            _row("1", "عينة واي بروتين مجانية", category=WHEY),
            _row("2", "واي بروتين", category=WHEY),
        ],
    )
    records, _ = load_xlsx_records(path)
    sample = next(record for record in records if "عينة" in record.name)
    assert sample.is_active is False
    assert sample.variants[0].is_active is False
    normal = next(record for record in records if record.name == "واي بروتين")
    assert normal.is_active is True


def test_reconciliation_mismatch_fails(tmp_path: Path) -> None:
    path = _write_workbook(
        tmp_path / "mismatch.xlsx",
        [_row("1", "واي بروتين")],
        mismatch=True,
    )
    with pytest.raises(ReconciliationError, match="brand counts"):
        load_xlsx_records(path)


def test_source_guard_rejects_other_files(tmp_path: Path) -> None:
    wrong_sheet = _write_workbook(
        tmp_path / "other.xlsx", [_row("1", "واي بروتين")], sheet_name="Products"
    )
    with pytest.raises(SourceGuardError, match="Main Products"):
        load_xlsx_records(wrong_sheet)

    wrong_headers = _write_workbook(
        tmp_path / "headers.xlsx",
        [_row("1", "واي بروتين")],
        headers=["id", "name"],
    )
    with pytest.raises(SourceGuardError, match="header"):
        load_xlsx_records(wrong_headers)

    with pytest.raises(SourceGuardError, match="only the approved workbook"):
        product_importer.import_products(
            session=None,  # type: ignore[arg-type]
            source_path=tmp_path / "catalog.json",
        )


def test_import_replace_and_dry_run(session: Session, workbook: Path) -> None:
    report = import_products(session, workbook, dry_run=True)
    assert report.totals.rows == 3
    assert session.query(Product).count() == 0

    report = import_products(session, workbook, replace=True)
    session.commit()
    assert report.totals.imported == 2
    assert session.query(Product).count() == 2
    assert session.query(ProductVariant).count() == 3

    report = import_products(session, workbook, replace=True)
    session.commit()
    assert report.totals.imported == 2
    assert session.query(ProductVariant).count() == 3


def test_clean_outputs_are_written(
    session: Session, workbook: Path, tmp_path: Path
) -> None:
    json_path = tmp_path / "clean" / "products_clean.json"
    report_path = tmp_path / "clean" / "cleaning_report.md"
    import_products(
        session,
        workbook,
        clean_json_path=json_path,
        cleaning_report_path=report_path,
    )
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["products"] == 2
    assert payload["variants"] == 3
    assert len(payload["catalog"]) == 2
    assert "Placeholders nulled" in report_path.read_text(encoding="utf-8")


def test_identity_masking(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(
        json.dumps(
            {
                "store_names": ["TestStore", "تست ستور"],
                "domains": ["teststore.test"],
                "phones": ["01000000000"],
                "allow_domains": [],
                "placeholders": {
                    "store": "[STORE]",
                    "domain": "[STORE_DOMAIN]",
                    "url": "[STORE_URL]",
                    "phone": "[PHONE]",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(product_importer, "_IDENTITY_RULES_PATH", rules_path)
    monkeypatch.setenv("MASK_STORE_IDENTITY", "1")

    path = _write_workbook(
        tmp_path / "masked.xlsx",
        [
            _row(
                "1",
                "واي بروتين",
                brand="TestStore (TestStore)",
                description="منتج من TestStore اتصل 01000000000",
                url="https://teststore.test/p/1",
            )
        ],
    )
    records, metadata = load_xlsx_records(path)
    record = records[0]
    assert metadata.masked is True
    assert record.brand == "[STORE]"
    assert record.brand_key == "store_brand_1"
    assert record.variants[0].description == "منتج من [STORE] اتصل [PHONE]"
    assert record.variants[0].product_url == "https://[STORE_DOMAIN]/p/1"
