import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy.orm import Session

from backend.ingestion.product_importer import (
    SOURCE_SHEET,
    SourceGuardError,
    import_products,
    load_records,
    load_xlsx_records,
    report_as_text,
    write_report,
)
from database.models import Product, ProductVariant


def _write_json(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _file_a_product(**overrides):
    product = {
        "id": "p1",
        "title": "Whey Protein",
        "vendor": "TestLab",
        "description_text": "Whey description",
        "price_min": "900",
        "currency": "EGP",
        "url": "https://example.com/p/1",
        "updated_at": "2026-11-01T10:00:00Z",
        "collections": [{"title": "Home page"}, {"title": "Protein"}],
        "tags": [],
        "options": [{"name": "Size"}],
        "variants": [
            {"title": "1kg", "price": "900", "sku": "W1"},
            {"title": "2kg", "price": "900", "sku": "W2"},
        ],
    }
    product.update(overrides)
    return product


def test_generic_json_import_counts_and_zero_price(
    session: Session, tmp_path: Path
) -> None:
    path = _write_json(
        tmp_path / "generic.json",
        [
            {
                "name": "Creatine",
                "brand": "TestLab",
                "category": "Creatine",
                "price": "1400",
                "currency": "EGP",
            },
            {"name": "Zero Price", "price": "0", "currency": "EGP"},
            {"name": "", "price": "10", "currency": "EGP"},
            {"name": "No Currency", "price": "10"},
        ],
    )

    report = import_products(session, path)
    session.commit()

    totals = report.totals
    assert totals.rows == 4
    assert totals.imported == 2
    assert totals.skipped == 2
    assert totals.errors == 2

    zero = session.query(Product).filter(Product.name == "Zero Price").one()
    assert zero.price is None
    assert zero.raw_price == Decimal("0.00")
    assert zero.price_min is None


def test_file_a_shape_derives_category_and_variants(
    session: Session, tmp_path: Path
) -> None:
    path = _write_json(tmp_path / "file_a.json", {"products": [_file_a_product()]})

    report = import_products(session, path)
    session.commit()

    product = session.query(Product).one()
    assert product.name == "Whey Protein"
    assert product.category == "Protein"
    assert product.external_product_key == "p1"
    assert product.price == Decimal("900.00")
    assert product.price_min == Decimal("900.00")
    assert product.price_max == Decimal("900.00")
    assert product.source_updated_at is not None
    assert len(product.variants) == 2
    assert {variant.option_name for variant in product.variants} == {"Size"}
    assert report.totals.imported == 1


def test_mixed_variant_prices_leave_product_price_null(
    session: Session, tmp_path: Path
) -> None:
    product = _file_a_product(
        variants=[
            {"title": "1kg", "price": "900", "sku": "W1"},
            {"title": "2kg", "price": "1600", "sku": "W2"},
        ]
    )
    path = _write_json(tmp_path / "mixed.json", {"products": [product]})

    report = import_products(session, path)
    session.commit()

    stored = session.query(Product).one()
    assert stored.price is None
    assert stored.price_min == Decimal("900.00")
    assert stored.price_max == Decimal("1600.00")
    assert any("different prices" in issue.message for issue in report.issues)


def test_duplicate_external_key_is_skipped(
    session: Session, tmp_path: Path
) -> None:
    first = _file_a_product()
    duplicate = _file_a_product(title="Whey Duplicate", url="https://example.com/p/2")
    path = _write_json(tmp_path / "dupes.json", {"products": [first, duplicate]})

    report = import_products(session, path)
    session.commit()

    assert report.totals.imported == 1
    assert report.totals.duplicates == 1
    assert session.query(Product).count() == 1


def test_second_import_is_unchanged_then_updates(
    session: Session, tmp_path: Path
) -> None:
    path = _write_json(tmp_path / "upsert.json", {"products": [_file_a_product()]})

    first = import_products(session, path)
    session.commit()
    second = import_products(session, path)
    session.commit()
    assert first.totals.imported == 1
    assert second.totals.unchanged == 1

    changed = _file_a_product(title="Whey Protein Updated")
    _write_json(tmp_path / "upsert.json", {"products": [changed]})
    third = import_products(session, path)
    session.commit()
    assert third.totals.updated == 1
    assert session.query(Product).one().name == "Whey Protein Updated"


def test_dry_run_does_not_write(session: Session, tmp_path: Path) -> None:
    path = _write_json(tmp_path / "dry.json", {"products": [_file_a_product()]})
    report = import_products(session, path, dry_run=True)
    session.commit()
    assert report.totals.imported == 1
    assert session.query(Product).count() == 0


def test_overlay_applies_only_to_url_matches(
    session: Session, tmp_path: Path
) -> None:
    base = [
        _file_a_product(),
        _file_a_product(id="p2", title="Other", url="https://example.com/p/2"),
    ]
    base_path = _write_json(tmp_path / "base.json", {"products": base})

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Main Products"
    sheet.append(
        [
            "Product URL",
            "Specifications",
            "Available Sizes",
            "Flavor",
            "Suitable For",
            "Warnings",
        ]
    )
    sheet.append(
        [
            "https://example.com/p/1",
            "5g creatine",
            "1kg, 2kg",
            "Strawberry",
            "Adults",
            "Keep dry",
        ]
    )
    overlay_path = tmp_path / "overlay.xlsx"
    workbook.save(overlay_path)

    report = import_products(session, base_path, overlay_path=overlay_path)
    session.commit()

    matched = session.query(Product).filter(Product.name == "Whey Protein").one()
    other = session.query(Product).filter(Product.name == "Other").one()
    assert matched.specifications == "5g creatine"
    assert matched.available_sizes == "1kg, 2kg"
    assert matched.flavor == "Strawberry"
    assert matched.suitable_for == "Adults"
    assert matched.warnings == "Keep dry"
    assert other.specifications is None
    assert report.overlay == str(overlay_path)


def test_csv_base_is_supported(session: Session, tmp_path: Path) -> None:
    path = tmp_path / "base.csv"
    path.write_text(
        "name,brand,price,currency,product_url\n"
        "Creatine,TestLab,1400,EGP,https://example.com/p/1\n",
        encoding="utf-8",
    )
    report = import_products(session, path)
    session.commit()
    assert report.totals.imported == 1
    assert session.query(Product).one().name == "Creatine"


def test_load_records_reports_format(tmp_path: Path) -> None:
    path = _write_json(tmp_path / "file_a.json", {"products": [_file_a_product()]})
    records, source_format = load_records(path)
    assert source_format == "json"
    assert records[0].name == "Whey Protein"


def test_report_is_written_as_json_and_text(
    session: Session, tmp_path: Path
) -> None:
    path = _write_json(tmp_path / "report.json", {"products": [_file_a_product()]})
    report = import_products(session, path, dry_run=True)

    json_path = tmp_path / "out" / "report.json"
    text_path = tmp_path / "out" / "report.txt"
    write_report(report, json_path, text_path)

    assert json_path.exists()
    assert text_path.exists()
    assert "rows=1" in report_as_text(report)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["totals"]["imported"] == 1


def test_variant_custom_values_are_kept(session: Session, tmp_path: Path) -> None:
    product = _file_a_product(
        options=[{"name": "Flavor"}],
        variants=[
            {"title": "Default Title", "option1": "Strawberry", "price": "100"},
            {"title": "Chocolate", "price": "100"},
        ],
    )
    path = _write_json(tmp_path / "variants.json", {"products": [product]})
    import_products(session, path)
    session.commit()

    values = {
        variant.option_value
        for variant in session.query(ProductVariant).all()
    }
    assert "Strawberry" in values
    assert "Chocolate" in values


def _overlay_workbook(tmp_path: Path, rows):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Main Products"
    sheet.append(
        [
            "Product URL",
            "Specifications",
            "Available Sizes",
            "Flavor",
            "Suitable For",
            "Warnings",
        ]
    )
    for row in rows:
        sheet.append(row)
    path = tmp_path / "overlay.xlsx"
    workbook.save(path)
    return path


def test_generic_repeated_warning_is_not_imported_per_product(
    session: Session, tmp_path: Path
) -> None:
    base = [
        _file_a_product(),
        _file_a_product(id="p2", title="Other", url="https://example.com/p/2"),
    ]
    base_path = _write_json(tmp_path / "base.json", {"products": base})
    overlay_path = _overlay_workbook(
        tmp_path,
        [
            ["https://example.com/p/1", None, None, None, None, "Same generic warning"],
            ["https://example.com/p/2", None, None, None, None, "Same generic warning"],
        ],
    )

    report = import_products(session, base_path, overlay_path=overlay_path)
    session.commit()

    assert all(product.warnings is None for product in session.query(Product).all())
    assert any(
        "generic repeated warning" in issue.message for issue in report.issues
    )


def test_distinct_warnings_are_imported_per_product(
    session: Session, tmp_path: Path
) -> None:
    base = [
        _file_a_product(),
        _file_a_product(id="p2", title="Other", url="https://example.com/p/2"),
    ]
    base_path = _write_json(tmp_path / "base.json", {"products": base})
    overlay_path = _overlay_workbook(
        tmp_path,
        [
            ["https://example.com/p/1", None, None, None, None, "Keep dry"],
            ["https://example.com/p/2", None, None, None, None, "Keep cold"],
        ],
    )

    import_products(session, base_path, overlay_path=overlay_path)
    session.commit()

    warnings = {
        product.name: product.warnings for product in session.query(Product).all()
    }
    assert warnings == {"Whey Protein": "Keep dry", "Other": "Keep cold"}


SOURCE_COLUMNS = (
    "Product ID",
    "Product Name",
    "Brand",
    "Category",
    "Description",
    "Ingredients",
    "Specifications",
    "Available Sizes",
    "Price",
    "Flavor",
    "Suitable For",
    "Warnings",
    "Product URL",
)


def _source_row(**overrides):
    row = {
        "Product ID": "PROD-001",
        "Product Name": "Creatine",
        "Brand": "TestLab",
        "Category": "Creatine (منتجات الكرياتين)",
        "Description": "Creatine monohydrate",
        "Ingredients": "Creatine",
        "Specifications": "300 g",
        "Available Sizes": "300 g",
        "Price": 500,
        "Flavor": "Unflavored",
        "Suitable For": "Adults",
        "Warnings": None,
        "Product URL": "https://example.com/products/creatine",
    }
    row.update(overrides)
    return row


def _source_workbook(
    tmp_path: Path,
    rows,
    *,
    sheet: str = SOURCE_SHEET,
    include_summary: bool = True,
) -> Path:
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = sheet
    worksheet.append(list(SOURCE_COLUMNS))
    for row in rows:
        worksheet.append([row.get(column) for column in SOURCE_COLUMNS])

    if include_summary:
        summary = workbook.create_sheet("ملخص")
        summary.append(["الملخص", "القيمة"])
        summary.append(["إجمالي المنتجات في المتجر", len(rows)])
        summary.append(["المنتجات الأساسية في الملف", len(rows)])
        summary.append(["مستبعد: عينات/عروض/بوكسات", 0])
        summary.append(["توزيع الأقسام", None])
        for category, count in Counter(row["Category"] for row in rows).items():
            summary.append([category, count])
        summary.append(["ملاحظات", None])

        brands = workbook.create_sheet("Brands")
        brands.append(["Brand", "Count"])
        for brand, count in Counter(row["Brand"] for row in rows).items():
            brands.append([brand, count])

    path = tmp_path / "source.xlsx"
    workbook.save(path)
    return path


def test_xlsx_groups_rows_into_one_product_with_variants(
    session: Session, tmp_path: Path
) -> None:
    rows = [
        _source_row(
            **{
                "Product ID": "PROD-001",
                "Product Name": "Whey",
                "Available Sizes": "1 kg",
                "Price": 900,
                "Flavor": "Vanilla",
                "Product URL": "https://example.com/products/whey-1kg",
            }
        ),
        _source_row(
            **{
                "Product ID": "PROD-002",
                "Product Name": "Whey",
                "Available Sizes": "2 kg",
                "Price": 1600,
                "Flavor": "Chocolate",
                "Product URL": "https://example.com/products/whey-2kg",
            }
        ),
        _source_row(
            **{
                "Product ID": "PROD-003",
                "Product Name": "Shaker",
                "Category": "Sports Accessories (أكسسوارات رياضية)",
                "Available Sizes": "700 ml",
                "Price": 150,
                "Product URL": "https://example.com/products/shaker",
            }
        ),
    ]
    path = _source_workbook(tmp_path, rows)

    report = import_products(session, path)
    session.commit()

    assert session.query(Product).count() == 2
    assert session.query(ProductVariant).count() == 3
    assert report.source_metadata is not None
    assert report.source_metadata.variants == 3

    whey = session.query(Product).filter(Product.name == "Whey").one()
    assert whey.price is None
    assert whey.price_min == Decimal("900.00")
    assert whey.price_max == Decimal("1600.00")
    assert {variant.product_url for variant in whey.variants} == {
        "https://example.com/products/whey-1kg",
        "https://example.com/products/whey-2kg",
    }
    assert {variant.flavor for variant in whey.variants} == {
        "Vanilla",
        "Chocolate",
    }


def test_xlsx_placeholder_values_become_null(
    session: Session, tmp_path: Path
) -> None:
    rows = [
        _source_row(
            **{
                "Description": None,
                "Ingredients": "غير متوفر (المتجر لا ينشر بيانات المكونات)",
                "Specifications": "غير متوفر",
                "Flavor": "غير محدد",
                "Warnings": "لا ينطبق",
            }
        )
    ]
    path = _source_workbook(tmp_path, rows)

    import_products(session, path)
    session.commit()

    product = session.query(Product).one()
    assert product.description is None
    assert product.ingredients is None
    assert product.specifications is None
    assert product.flavor is None
    assert product.warnings is None


def test_xlsx_price_range_is_kept_as_min_max(
    session: Session, tmp_path: Path
) -> None:
    rows = [_source_row(**{"Price": "125 - 140", "Product Name": "Sauce"})]
    path = _source_workbook(tmp_path, rows)

    report = import_products(session, path)
    session.commit()

    product = session.query(Product).one()
    assert product.price is None
    assert product.price_min == Decimal("125.00")
    assert product.price_max == Decimal("140.00")
    assert report.source_metadata is not None
    assert any("price range" in note for note in report.source_metadata.price_warnings)


def test_xlsx_source_guard_requires_main_products_sheet(tmp_path: Path) -> None:
    path = _source_workbook(tmp_path, [_source_row()], sheet="Products")

    with pytest.raises(SourceGuardError, match="Main Products"):
        load_xlsx_records(path)


def test_xlsx_source_guard_requires_columns(tmp_path: Path) -> None:
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = SOURCE_SHEET
    worksheet.append(["Product ID", "Product Name", "Price"])
    worksheet.append(["PROD-001", "Creatine", 500])
    path = tmp_path / "missing-columns.xlsx"
    workbook.save(path)

    with pytest.raises(SourceGuardError, match="missing required columns"):
        load_xlsx_records(path)


def test_xlsx_source_guard_rejects_sample_rows(tmp_path: Path) -> None:
    rows = [_source_row(**{"Product Name": "عينة مجانية بروتين"})]
    path = _source_workbook(tmp_path, rows)

    with pytest.raises(SourceGuardError, match="sample/offer"):
        load_xlsx_records(path)
