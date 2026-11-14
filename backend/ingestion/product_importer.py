"""Product importer (SID 6.3).

The approved catalog source is the ``Main Products`` sheet of the real store
workbook. The importer guards that source, cleans placeholders, groups rows
that describe the same product into one product with one variant per row, and
reconciles the result against the workbook's own ``ملخص`` and ``Brands``
sheets. The older JSON/CSV path remains for synthetic unit fixtures only.

Missing values stay ``None``; nothing is guessed.
"""

from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import openpyxl
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.ingestion.prices import ParsedPrice, parse_price
from backend.ingestion.readers import read_json, read_rows, read_xlsx_rows
from backend.ingestion.urls import validate_product_url
from backend.ingestion.values import (
    category_from_collections,
    clean_text,
    is_placeholder,
    normalize_price_text,
    parse_bool,
    parse_datetime,
)
from database.models import Product, ProductVariant
from database.search.normalize import normalize

SOURCE_SHEET = "Main Products"
SOURCE_REQUIRED_COLUMNS = (
    "Product ID",
    "Product Name",
    "Brand",
    "Category",
    "Price",
    "Product URL",
)
SOURCE_CURRENCY = "EGP"
SAMPLE_MARKERS = (
    "عينة",
    "عينه",
    "مجان",
    "مجاني",
    "sample",
    "free sample",
    "بوكس",
    "bundle",
    "عرض",
    "offer",
)
_PRICE_RANGE_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*$"
)

MAPPING_PATH = Path(__file__).with_name("product_mapping.yaml")
Severity = Literal["error", "warning"]


class SourceGuardError(ValueError):
    """Raised when a workbook is not the approved main-products source."""


@dataclass(frozen=True)
class Issue:
    row: int
    field: str
    severity: Severity
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "field": self.field,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass
class VariantRecord:
    option_name: str | None
    option_value: str | None
    price: Decimal | None
    currency: str
    sku: str | None
    flavor: str | None = None
    product_url: str | None = None

    def as_tuple(self) -> tuple[Any, ...]:
        return (
            self.option_name,
            self.option_value,
            self.price,
            self.currency,
            self.sku,
            self.flavor,
            self.product_url,
        )


@dataclass
class SourceMetadata:
    """Facts about one source workbook, used by the reports and tests."""

    source: str
    sheet: str
    source_rows: int
    products: int
    variants: int
    categories: dict[str, int] = field(default_factory=dict)
    product_categories: dict[str, int] = field(default_factory=dict)
    brands: dict[str, int] = field(default_factory=dict)
    product_brands: dict[str, int] = field(default_factory=dict)
    placeholders_cleared: dict[str, int] = field(default_factory=dict)
    price_warnings: list[str] = field(default_factory=list)
    reconciliation: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "sheet": self.sheet,
            "source_rows": self.source_rows,
            "products": self.products,
            "variants": self.variants,
            "categories": self.categories,
            "product_categories": self.product_categories,
            "brands": self.brands,
            "product_brands": self.product_brands,
            "placeholders_cleared": self.placeholders_cleared,
            "price_warnings": self.price_warnings,
            "reconciliation": self.reconciliation,
        }


@dataclass
class OverlayResult:
    """Outcome of applying the curated sheet to the base records."""

    matched: int = 0
    generic_warnings: list[str] = field(default_factory=list)


@dataclass
class ProductRecord:
    row: int
    external_product_key: str | None
    name: str
    name_norm: str
    brand: str | None
    brand_norm: str | None
    category: str | None
    category_norm: str | None
    description: str | None
    description_norm: str | None
    ingredients: str | None
    specifications: str | None
    available_sizes: str | None
    price: Decimal | None
    raw_price: Decimal | None
    price_min: Decimal | None
    price_max: Decimal | None
    currency: str
    flavor: str | None
    suitable_for: str | None
    warnings: str | None
    product_url: str | None
    is_active: bool
    source_updated_at: datetime | None
    variants: list[VariantRecord] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    skipped: bool = False

    def fields(self) -> dict[str, Any]:
        return {
            "external_product_key": self.external_product_key,
            "name": self.name,
            "brand": self.brand,
            "category": self.category,
            "description": self.description,
            "ingredients": self.ingredients,
            "specifications": self.specifications,
            "available_sizes": self.available_sizes,
            "price": self.price,
            "raw_price": self.raw_price,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "currency": self.currency,
            "flavor": self.flavor,
            "suitable_for": self.suitable_for,
            "warnings": self.warnings,
            "product_url": self.product_url,
            "is_active": self.is_active,
            "source_updated_at": self.source_updated_at,
            "name_norm": self.name_norm,
            "brand_norm": self.brand_norm,
            "category_norm": self.category_norm,
            "description_norm": self.description_norm,
        }


@dataclass
class ImportTotals:
    rows: int = 0
    imported: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    errors: int = 0
    warnings: int = 0
    duplicates: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "rows": self.rows,
            "imported": self.imported,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "errors": self.errors,
            "warnings": self.warnings,
            "duplicates": self.duplicates,
        }


@dataclass
class ImportReport:
    source: str
    overlay: str | None
    dry_run: bool
    totals: ImportTotals
    issues: list[Issue]
    source_metadata: SourceMetadata | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "overlay": self.overlay,
            "dry_run": self.dry_run,
            "totals": self.totals.to_dict(),
            "source_metadata": (
                self.source_metadata.to_dict() if self.source_metadata else None
            ),
            "issues": [issue.to_dict() for issue in self.issues],
        }


@lru_cache(maxsize=1)
def load_mapping(path: Path | str = MAPPING_PATH) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def _url_key(value: object) -> str | None:
    text = clean_text(value)
    return text.rstrip("/") if text else None


def _external_key(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        text = str(int(value))
    else:
        text = str(value).strip()
    return text or None


def _price_issue(
    parsed: ParsedPrice,
    row: int,
    field_name: str,
    issues: list[Issue],
) -> None:
    if parsed.error:
        issues.append(
            Issue(row, field_name, "warning", f"price ignored: {parsed.error}")
        )


def _variant_records(
    raw_variants: object,
    options: object,
    currency: str,
    row: int,
    issues: list[Issue],
) -> list[VariantRecord]:
    if not isinstance(raw_variants, list):
        return []

    option_names: list[str] = []
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict):
                name = clean_text(option.get("name"))
                if name and normalize(name) != "title":
                    option_names.append(name)
    combined_name = " / ".join(option_names) if len(option_names) > 1 else (
        option_names[0] if option_names else None
    )

    records: list[VariantRecord] = []
    for variant in raw_variants:
        if not isinstance(variant, dict):
            continue
        parsed = parse_price(variant.get("price"))
        _price_issue(parsed, row, "variant.price", issues)

        value = clean_text(variant.get("title"))
        if value is None or normalize(value) == "default title":
            parts = [
                clean_text(variant.get(f"option{index}"))
                for index in (1, 2, 3)
            ]
            joined = " / ".join(part for part in parts if part)
            value = joined or None

        option_name = combined_name
        if option_name and normalize(option_name) == "title":
            option_name = None
        if value and normalize(value) in {"default title", "افتراضي"}:
            value = None

        price = parsed.value
        if price is not None and price == 0:
            issues.append(
                Issue(
                    row,
                    "variant.price",
                    "warning",
                    "zero variant price stored as NULL",
                )
            )
            price = None

        records.append(
            VariantRecord(
                option_name=option_name,
                option_value=value,
                price=price,
                currency=currency,
                sku=clean_text(variant.get("sku")),
            )
        )
    return records


def _decide_price(
    variants: list[VariantRecord],
    parsed: ParsedPrice,
    row: int,
    issues: list[Issue],
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    valid_variant_prices = [
        variant.price
        for variant in variants
        if variant.price is not None and variant.price > 0
    ]
    if valid_variant_prices:
        low = min(valid_variant_prices)
        high = max(valid_variant_prices)
        if low == high:
            return low, low, high
        issues.append(
            Issue(
                row,
                "price",
                "warning",
                "variants carry different prices; products.price stays NULL",
            )
        )
        return None, low, high

    if parsed.value is not None and parsed.value > 0:
        return parsed.value, parsed.value, parsed.value
    return None, None, None


def _record_from_json(
    raw: dict[str, Any],
    index: int,
    mapping: dict[str, Any],
    skip_titles: frozenset[str],
) -> ProductRecord:
    fields = mapping["json_product"]
    issues: list[Issue] = []
    row = index

    name = clean_text(raw.get(fields["name"]))
    if not name:
        return ProductRecord(
            row=row,
            external_product_key=None,
            name="",
            name_norm="",
            brand=None,
            brand_norm=None,
            category=None,
            category_norm=None,
            description=None,
            description_norm=None,
            ingredients=None,
            specifications=None,
            available_sizes=None,
            price=None,
            raw_price=None,
            price_min=None,
            price_max=None,
            currency="",
            flavor=None,
            suitable_for=None,
            warnings=None,
            product_url=None,
            is_active=True,
            source_updated_at=None,
            issues=[Issue(row, "name", "error", "missing product name")],
            skipped=True,
        )

    currency = clean_text(raw.get(fields["currency"]))
    if not currency:
        issues.append(Issue(row, "currency", "error", "missing currency"))
        currency = ""

    parsed = parse_price(raw.get(fields["price"]))
    _price_issue(parsed, row, "price", issues)

    product_url, url_error = validate_product_url(raw.get(fields["product_url"]))
    if url_error:
        issues.append(Issue(row, "product_url", "warning", url_error))

    category = category_from_collections(
        raw.get(fields.get("collections", "collections")),
        raw.get(fields.get("tags", "tags")),
        skip_titles,
    )
    brand = clean_text(raw.get(fields["brand"]))
    description = clean_text(raw.get(fields["description"]))
    variants = _variant_records(
        raw.get(fields.get("variants", "variants")),
        raw.get(fields.get("options", "options")),
        currency,
        row,
        issues,
    )
    price, price_min, price_max = _decide_price(variants, parsed, row, issues)

    raw_price = parsed.value
    if raw_price == 0:
        issues.append(
            Issue(
                row,
                "price",
                "warning",
                "zero price stored as NULL; raw_price keeps the source value",
            )
        )

    return ProductRecord(
        row=row,
        external_product_key=_external_key(raw.get(fields["external_product_key"])),
        name=name,
        name_norm=normalize(name),
        brand=brand,
        brand_norm=normalize(brand) if brand else None,
        category=category,
        category_norm=normalize(category) if category else None,
        description=description,
        description_norm=normalize(description) if description else None,
        ingredients=None,
        specifications=None,
        available_sizes=None,
        price=price,
        raw_price=raw_price,
        price_min=price_min,
        price_max=price_max,
        currency=currency,
        flavor=None,
        suitable_for=None,
        warnings=None,
        product_url=product_url,
        is_active=True,
        source_updated_at=parse_datetime(raw.get(fields["source_updated_at"])),
        variants=variants,
        issues=issues,
        skipped=bool(currency == ""),
    )


def _record_from_generic(
    raw: dict[str, Any],
    row: int,
    mapping: dict[str, Any],
) -> ProductRecord:
    columns = mapping["generic_columns"]
    issues: list[Issue] = []

    def value(name: str) -> Any:
        return raw.get(columns.get(name, name))

    name = clean_text(value("name"))
    if not name:
        return ProductRecord(
            row=row,
            external_product_key=None,
            name="",
            name_norm="",
            brand=None,
            brand_norm=None,
            category=None,
            category_norm=None,
            description=None,
            description_norm=None,
            ingredients=None,
            specifications=None,
            available_sizes=None,
            price=None,
            raw_price=None,
            price_min=None,
            price_max=None,
            currency="",
            flavor=None,
            suitable_for=None,
            warnings=None,
            product_url=None,
            is_active=True,
            source_updated_at=None,
            issues=[Issue(row, "name", "error", "missing product name")],
            skipped=True,
        )

    currency = clean_text(value("currency"))
    if not currency:
        issues.append(Issue(row, "currency", "error", "missing currency"))
        currency = ""

    parsed = parse_price(value("price"))
    _price_issue(parsed, row, "price", issues)
    product_url, url_error = validate_product_url(value("product_url"))
    if url_error:
        issues.append(Issue(row, "product_url", "warning", url_error))

    category = clean_text(value("category"))
    brand = clean_text(value("brand"))
    description = clean_text(value("description"))
    variants = _variant_records(raw.get("variants"), raw.get("options"), currency, row, issues)

    if variants:
        price, price_min, price_max = _decide_price(variants, parsed, row, issues)
    else:
        price = parsed.value if parsed.value and parsed.value > 0 else None
        price_min = price
        price_max = price

    raw_price = parsed.value
    if raw_price == 0:
        issues.append(
            Issue(
                row,
                "price",
                "warning",
                "zero price stored as NULL; raw_price keeps the source value",
            )
        )

    return ProductRecord(
        row=row,
        external_product_key=_external_key(value("external_product_key")),
        name=name,
        name_norm=normalize(name),
        brand=brand,
        brand_norm=normalize(brand) if brand else None,
        category=category,
        category_norm=normalize(category) if category else None,
        description=description,
        description_norm=normalize(description) if description else None,
        ingredients=clean_text(value("ingredients")),
        specifications=clean_text(value("specifications")),
        available_sizes=clean_text(value("available_sizes")),
        price=price,
        raw_price=raw_price,
        price_min=price_min,
        price_max=price_max,
        currency=currency,
        flavor=clean_text(value("flavor")),
        suitable_for=clean_text(value("suitable_for")),
        warnings=clean_text(value("warnings")),
        product_url=product_url,
        is_active=parse_bool(value("is_active"), default=True) or False,
        source_updated_at=parse_datetime(value("source_updated_at")),
        variants=variants,
        issues=issues,
        skipped=bool(currency == ""),
    )


def load_records(base_path: Path | str) -> tuple[list[ProductRecord], str]:
    """Load the base catalog. Returns ``(records, format)``."""

    path = Path(base_path)
    mapping = load_mapping()
    skip_titles = frozenset(
        normalize(title) for title in mapping["category"]["skip_titles"]
    )
    suffix = path.suffix.lower()

    if suffix == ".json":
        data = read_json(path)
        if isinstance(data, dict) and isinstance(data.get("products"), list):
            # Base export shape (File A): product objects keyed by JSON fields.
            raw_products = [item for item in data["products"] if isinstance(item, dict)]
            records = [
                _record_from_json(raw, index, mapping, skip_titles)
                for index, raw in enumerate(raw_products, start=1)
            ]
            return records, "json"
        if isinstance(data, list):
            # Generic shape: each item already uses the SID/sheet field names.
            records = [
                _record_from_generic(raw, index + 2, mapping)
                for index, raw in enumerate(data)
                if isinstance(raw, dict)
            ]
            return records, "json"
        raise ValueError(
            "JSON base must be a list or an object with a 'products' list"
        )

    if suffix == ".csv":
        rows = read_rows(path)
        records = [
            _record_from_generic(raw, index + 2, mapping)
            for index, raw in enumerate(rows)
        ]
        return records, "csv"

    raise ValueError("base catalog must be JSON or CSV (xlsx is an overlay)")


def _json_value(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _parse_source_price(
    value: object,
    row_number: int,
    issues: list[Issue],
    price_warnings: list[str],
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Return ``(price, price_min, price_max)`` for one source row."""

    parsed = parse_price(value)
    if parsed.value is not None:
        return parsed.value, parsed.value, parsed.value

    text = normalize_price_text(str(value or ""))
    match = _PRICE_RANGE_RE.match(text)
    if match:
        low = Decimal(match.group(1).replace(",", "."))
        high = Decimal(match.group(2).replace(",", "."))
        if low > high:
            low, high = high, low
        price_warnings.append(
            f"row {row_number}: price range {value!r} kept as min/max"
        )
        return None, low, high

    if parsed.error:
        message = f"price ignored: {parsed.error}"
        price_warnings.append(f"row {row_number}: {message}")
        issues.append(Issue(row_number, "price", "warning", message))
    return None, None, None


def _source_rows(path: Path) -> list[tuple[int, dict[str, object]]]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if SOURCE_SHEET not in workbook.sheetnames:
            raise SourceGuardError(
                f"source workbook has no {SOURCE_SHEET!r} sheet; "
                f"found {workbook.sheetnames}"
            )
        worksheet = workbook[SOURCE_SHEET]
        rows = list(worksheet.iter_rows(values_only=True))
    finally:
        workbook.close()

    if not rows:
        raise SourceGuardError("source workbook is empty")

    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if any(cell is not None and str(cell).strip() for cell in row)
        ),
        None,
    )
    if header_index is None:
        raise SourceGuardError("source workbook has no header row")

    header = [
        str(cell).strip() if cell is not None else ""
        for cell in rows[header_index]
    ]
    missing = [name for name in SOURCE_REQUIRED_COLUMNS if name not in header]
    if missing:
        raise SourceGuardError(
            f"source sheet is missing required columns: {', '.join(missing)}"
        )

    result: list[tuple[int, dict[str, object]]] = []
    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if not any(cell is not None and str(cell).strip() for cell in row):
            continue
        result.append(
            (
                offset,
                {
                    header[index]: row[index] if index < len(row) else None
                    for index in range(len(header))
                    if header[index]
                },
            )
        )
    return result


def _guard_source_rows(
    rows: list[tuple[int, dict[str, object]]],
) -> dict[str, int]:
    """Validate structure and refuse sample/offer rows outright."""

    if not rows:
        raise SourceGuardError("source sheet has no data rows")

    problems: list[str] = []
    seen_ids: set[str] = set()
    sample_rows: list[int] = []
    for row_number, row in rows:
        product_id = clean_text(row.get("Product ID"))
        if not product_id:
            problems.append(f"row {row_number}: missing Product ID")
        elif product_id in seen_ids:
            problems.append(f"row {row_number}: duplicate Product ID {product_id}")
        else:
            seen_ids.add(product_id)

        for field in ("Product Name", "Brand", "Category"):
            if not clean_text(row.get(field)):
                problems.append(f"row {row_number}: missing {field}")

        if clean_text(row.get("Price")) is None:
            problems.append(f"row {row_number}: missing Price")

        url, error = validate_product_url(row.get("Product URL"))
        if error or url is None:
            problems.append(
                f"row {row_number}: invalid Product URL "
                f"({error or 'missing'})"
            )

        haystack = " ".join(
            str(row.get(field) or "")
            for field in ("Product Name", "Category", "Product URL")
        ).lower()
        if any(marker in haystack for marker in SAMPLE_MARKERS):
            sample_rows.append(row_number)

    if sample_rows:
        problems.append(
            "sample/offer rows found at rows "
            + ", ".join(str(number) for number in sample_rows)
        )
    if problems:
        raise SourceGuardError("; ".join(problems))
    return {"rows": len(rows), "sample_markers": 0}


def _read_source_summary(path: Path) -> dict[str, Any]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        summary_rows = list(workbook["ملخص"].iter_rows(values_only=True))
        brand_rows = list(workbook["Brands"].iter_rows(values_only=True))
    finally:
        workbook.close()

    summary: dict[str, Any] = {
        "total_store": None,
        "file_rows": None,
        "excluded": None,
        "categories": {},
    }
    category_start: int | None = None
    for index, row in enumerate(summary_rows):
        label = str(row[0]).strip() if row and row[0] is not None else ""
        if label == "إجمالي المنتجات في المتجر":
            summary["total_store"] = int(row[1])
        elif label == "المنتجات الأساسية في الملف":
            summary["file_rows"] = int(row[1])
        elif label == "مستبعد: عينات/عروض/بوكسات":
            summary["excluded"] = int(row[1])
        elif label == "توزيع الأقسام":
            category_start = index
    if category_start is not None:
        for row in summary_rows[category_start + 1 :]:
            label = str(row[0]).strip() if row and row[0] is not None else ""
            if not label:
                continue
            if label in {"Category", "توزيع الأقسام"}:
                continue
            if label.startswith("ملاحظات"):
                break
            if row[1] is not None:
                summary["categories"][label] = int(row[1])

    brands: dict[str, int] = {}
    for row in brand_rows[1:]:
        if not row or row[0] is None or row[1] is None:
            continue
        brands[str(row[0]).strip()] = int(row[1])
    summary["brands"] = brands
    return summary


def _category_short(label: str) -> str:
    return normalize(label.split("(", 1)[0])


def _reconcile(
    path: Path,
    *,
    source_rows: int,
    products: int,
    variants: int,
    category_counts: dict[str, int],
    brand_counts: dict[str, int],
) -> dict[str, Any]:
    summary = _read_source_summary(path)
    actual_categories: Counter[str] = Counter()
    for category, count in category_counts.items():
        actual_categories[_category_short(category)] += count
    expected_categories = {
        _category_short(category): count
        for category, count in summary["categories"].items()
    }
    actual_brands = Counter(
        {normalize(brand): count for brand, count in brand_counts.items()}
    )
    expected_brands = Counter(
        {normalize(brand): count for brand, count in summary["brands"].items()}
    )
    return {
        "summary_total_store": summary["total_store"],
        "summary_file_rows": summary["file_rows"],
        "summary_excluded": summary["excluded"],
        "source_rows": source_rows,
        "products": products,
        "variants": variants,
        "rows_match_summary": source_rows == summary["file_rows"],
        "excluded_plus_rows_match_total": (
            summary["total_store"] is not None
            and summary["excluded"] is not None
            and source_rows + summary["excluded"] == summary["total_store"]
        ),
        "category_expected": expected_categories,
        "category_actual": dict(sorted(actual_categories.items())),
        "category_counts_match": dict(actual_categories) == expected_categories,
        "brand_expected": dict(sorted(expected_brands.items())),
        "brand_actual": dict(sorted(actual_brands.items())),
        "brand_counts_match": dict(actual_brands) == dict(expected_brands),
        "sample_markers_found": 0,
    }


def load_xlsx_records(
    path: Path | str,
) -> tuple[list[ProductRecord], SourceMetadata]:
    """Read the approved workbook, clean it, and group rows into products.

    One source row is one variant. Rows with the same normalized name, brand
    and category become one product; the first row supplies the product-level
    fields and every row keeps its own price, flavor and URL on the variant.
    """

    source_path = Path(path)
    rows = _source_rows(source_path)
    _guard_source_rows(rows)

    placeholders: Counter[str] = Counter()
    price_warnings: list[str] = []
    records: list[ProductRecord] = []
    grouped: OrderedDict[
        tuple[str, str, str], list[dict[str, Any]]
    ] = OrderedDict()

    for row_number, raw in rows:
        name = clean_text(raw.get("Product Name"))
        brand = clean_text(raw.get("Brand"))
        category = clean_text(raw.get("Category"))
        product_id = clean_text(raw.get("Product ID"))
        # The guard already guarantees these are present.
        assert name and brand and category and product_id

        cleaned: dict[str, Any] = {
            "row": row_number,
            "product_id": product_id,
            "name": name,
            "brand": brand,
            "category": category,
        }
        for field_name in (
            "Description",
            "Ingredients",
            "Specifications",
            "Available Sizes",
            "Flavor",
            "Suitable For",
            "Warnings",
        ):
            raw_value = raw.get(field_name)
            if raw_value is not None and is_placeholder(raw_value):
                placeholders[field_name] += 1
            cleaned[field_name] = clean_text(raw_value)

        price, price_min, price_max = _parse_source_price(
            raw.get("Price"), row_number, [], price_warnings
        )
        cleaned.update(price=price, price_min=price_min, price_max=price_max)

        url, url_error = validate_product_url(raw.get("Product URL"))
        if url_error or url is None:
            raise SourceGuardError(
                f"row {row_number}: invalid Product URL ({url_error or 'missing'})"
            )
        cleaned["product_url"] = url

        key = (normalize(name), normalize(brand), normalize(category))
        grouped.setdefault(key, []).append(cleaned)

    for rows_in_group in grouped.values():
        first = rows_in_group[0]
        issues: list[Issue] = []

        lows: list[Decimal] = []
        highs: list[Decimal] = []
        has_range = False
        for item in rows_in_group:
            if item["price"] is not None:
                lows.append(item["price"])
                highs.append(item["price"])
            elif item["price_min"] is not None and item["price_max"] is not None:
                lows.append(item["price_min"])
                highs.append(item["price_max"])
                has_range = True

        if not lows:
            price = price_min = price_max = None
        elif not has_range and len(set(lows)) == 1:
            price = price_min = price_max = lows[0]
        else:
            # A single source row may itself be a range; keep it a range.
            price = None
            price_min = min(lows)
            price_max = max(highs)
            if len(set(lows)) > 1 or len(set(highs)) > 1:
                issues.append(
                    Issue(
                        first["row"],
                        "price",
                        "warning",
                        "variants carry different prices; products.price stays NULL",
                    )
                )

        sizes = list(
            dict.fromkeys(
                item["Available Sizes"]
                for item in rows_in_group
                if item["Available Sizes"]
            )
        )
        flavors = list(
            dict.fromkeys(
                item["Flavor"] for item in rows_in_group if item["Flavor"]
            )
        )
        seen_values: Counter[str] = Counter()
        variants: list[VariantRecord] = []
        for item in rows_in_group:
            size = item["Available Sizes"]
            flavor = item["Flavor"]
            if size:
                option_name, option_value = "الحجم", size
            elif flavor:
                option_name, option_value = "النكهة", flavor
            else:
                option_name, option_value = "معرّف المنتج", item["product_id"]
            seen_values[option_value] += 1
            if seen_values[option_value] > 1:
                suffix = flavor or item["product_id"]
                option_value = f"{option_value} · {suffix}"
            variants.append(
                VariantRecord(
                    option_name=option_name,
                    option_value=option_value,
                    price=item["price"],
                    currency=SOURCE_CURRENCY,
                    sku=item["product_id"],
                    flavor=flavor,
                    product_url=item["product_url"],
                )
            )

        record = ProductRecord(
            row=first["row"],
            external_product_key=first["product_id"],
            name=first["name"],
            name_norm=normalize(first["name"]),
            brand=first["brand"],
            brand_norm=normalize(first["brand"]),
            category=first["category"],
            category_norm=normalize(first["category"]),
            description=first["Description"],
            description_norm=(
                normalize(first["Description"]) if first["Description"] else None
            ),
            ingredients=first["Ingredients"],
            specifications=first["Specifications"],
            available_sizes="، ".join(sizes) if sizes else None,
            price=price,
            raw_price=price,
            price_min=price_min,
            price_max=price_max,
            currency=SOURCE_CURRENCY,
            flavor="، ".join(flavors) if flavors else None,
            suitable_for=first["Suitable For"],
            warnings=first["Warnings"],
            product_url=first["product_url"],
            is_active=True,
            source_updated_at=None,
            variants=variants,
            issues=issues,
        )
        records.append(record)

    metadata = SourceMetadata(
        source=str(source_path),
        sheet=SOURCE_SHEET,
        source_rows=len(rows),
        products=len(records),
        variants=sum(len(record.variants) for record in records),
        categories=dict(
            sorted(
                Counter(
                    record.category for record in records
                    for _ in record.variants
                ).items()
            )
        ),
        product_categories=dict(
            sorted(Counter(record.category for record in records).items())
        ),
        brands=dict(
            sorted(
                Counter(
                    record.brand for record in records for _ in record.variants
                ).items()
            )
        ),
        product_brands=dict(
            sorted(Counter(record.brand for record in records).items())
        ),
        placeholders_cleared=dict(sorted(placeholders.items())),
        price_warnings=price_warnings,
    )
    metadata.reconciliation = _reconcile(
        source_path,
        source_rows=metadata.source_rows,
        products=metadata.products,
        variants=metadata.variants,
        category_counts=metadata.categories,
        brand_counts=metadata.brands,
    )
    return records, metadata


def _clean_product(record: ProductRecord) -> dict[str, Any]:
    return {
        "external_product_key": record.external_product_key,
        "name": record.name,
        "brand": record.brand,
        "category": record.category,
        "description": record.description,
        "ingredients": record.ingredients,
        "specifications": record.specifications,
        "available_sizes": record.available_sizes,
        "price": _json_value(record.price),
        "price_min": _json_value(record.price_min),
        "price_max": _json_value(record.price_max),
        "currency": record.currency,
        "flavor": record.flavor,
        "suitable_for": record.suitable_for,
        "warnings": record.warnings,
        "product_url": record.product_url,
        "is_active": record.is_active,
        "variants": [
            {
                "option_name": variant.option_name,
                "option_value": variant.option_value,
                "price": _json_value(variant.price),
                "currency": variant.currency,
                "sku": variant.sku,
                "flavor": variant.flavor,
                "product_url": variant.product_url,
            }
            for variant in record.variants
        ],
    }


def write_clean_outputs(
    records: list[ProductRecord],
    metadata: SourceMetadata,
    *,
    json_path: Path | str,
    report_path: Path | str,
) -> None:
    """Write the committed clean catalog and its human-readable report."""

    json_target = Path(json_path)
    json_target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": metadata.source,
        "sheet": metadata.sheet,
        "source_rows": metadata.source_rows,
        "products": metadata.products,
        "variants": metadata.variants,
        "categories": metadata.categories,
        "brands": metadata.brands,
        "placeholders_cleared": metadata.placeholders_cleared,
        "price_warnings": metadata.price_warnings,
        "reconciliation": metadata.reconciliation,
        "catalog": [_clean_product(record) for record in records],
    }
    json_target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# Product cleaning report",
        "",
        f"- Source: `{metadata.source}`",
        f"- Sheet: `{metadata.sheet}`",
        f"- Source rows: **{metadata.source_rows}**",
        f"- Products: **{metadata.products}**",
        f"- Variants: **{metadata.variants}**",
        f"- Categories: **{len(metadata.categories)}**",
        "",
        "## Grouping rule",
        "",
        "Rows with the same normalized product name, brand and category become "
        "one product. Each source row is kept as a variant with its own price, "
        "size, flavor, SKU and product URL.",
        "",
        "## Placeholders cleared",
        "",
        "| Field | Cells |",
        "| --- | ---: |",
    ]
    for field_name, count in metadata.placeholders_cleared.items():
        lines.append(f"| {field_name} | {count} |")
    lines.extend(
        [
            "",
            "## Reconciliation",
            "",
            "| Check | Expected | Actual | Result |",
            "| --- | ---: | ---: | --- |",
            f"| Source rows | {metadata.reconciliation.get('summary_file_rows')} | "
            f"{metadata.source_rows} | "
            f"{'OK' if metadata.reconciliation.get('rows_match_summary') else 'FAIL'} |",
            f"| Excluded + rows = store total | "
            f"{metadata.reconciliation.get('summary_total_store')} | "
            f"{metadata.source_rows + (metadata.reconciliation.get('summary_excluded') or 0)} | "
            f"{'OK' if metadata.reconciliation.get('excluded_plus_rows_match_total') else 'FAIL'} |",
            f"| Category counts | - | - | "
            f"{'OK' if metadata.reconciliation.get('category_counts_match') else 'FAIL'} |",
            f"| Brand counts | - | - | "
            f"{'OK' if metadata.reconciliation.get('brand_counts_match') else 'FAIL'} |",
            "",
            "## Products per category",
            "",
            "| Category | Products | Variants |",
            "| --- | ---: | ---: |",
        ]
    )
    for category in sorted(metadata.product_categories):
        lines.append(
            f"| {category} | {metadata.product_categories[category]} | "
            f"{metadata.categories.get(category, 0)} |"
        )
    lines.extend(["", "## Products per brand", "", "| Brand | Products |", "| --- | ---: |"])
    for brand in sorted(metadata.product_brands):
        lines.append(f"| {brand} | {metadata.product_brands[brand]} |")
    if metadata.price_warnings:
        lines.extend(["", "## Price notes", ""])
        lines.extend(f"- {note}" for note in metadata.price_warnings)
    lines.append("")
    Path(report_path).write_text("\n".join(lines), encoding="utf-8")


def load_overlay(path: Path | str) -> dict[str, dict[str, str | None]]:
    """Load the curated sheet keyed by normalized product URL."""

    mapping = load_mapping()["curated_overlay"]
    rows = read_xlsx_rows(path, sheet=mapping["sheet"])
    key_column = mapping["key"]
    fields: dict[str, str] = mapping["fields"]

    overlay: dict[str, dict[str, str | None]] = {}
    for row in rows:
        key = _url_key(row.get(key_column))
        if not key:
            continue
        overlay[key] = {target: clean_text(row.get(source)) for target, source in fields.items()}
    return overlay


def apply_overlay(
    records: list[ProductRecord],
    overlay: dict[str, dict[str, str | None]],
) -> OverlayResult:
    """Overlay curated fields on URL matches.

    A warning that repeats identically across rows is a generic store warning,
    not a product warning, so it is left out of ``products.warnings`` and
    returned in the result for the private review report (SID 6.3).
    """

    warning_values = [
        value
        for values in overlay.values()
        if (value := values.get("warnings"))
    ]
    warning_counts = Counter(warning_values)
    generic_warnings: list[str] = []
    if len(warning_counts) == 1 and sum(warning_counts.values()) > 1:
        generic_warnings.append(next(iter(warning_counts)))

    matched = 0
    for record in records:
        key = record.product_url.rstrip("/") if record.product_url else None
        if not key or key not in overlay:
            continue
        values = overlay[key]
        record.specifications = values.get("specifications")
        record.available_sizes = values.get("available_sizes")
        record.flavor = values.get("flavor")
        record.suitable_for = values.get("suitable_for")
        record.warnings = None if generic_warnings else values.get("warnings")
        matched += 1
    return OverlayResult(matched=matched, generic_warnings=generic_warnings)


def _existing(session: Session, record: ProductRecord) -> Product | None:
    if record.external_product_key:
        return session.scalar(
            select(Product).where(
                Product.external_product_key == record.external_product_key
            )
        )
    return session.scalar(
        select(Product).where(Product.name_norm == record.name_norm).order_by(Product.id)
    )


def _is_unchanged(existing: Product, record: ProductRecord) -> bool:
    for key, value in record.fields().items():
        if getattr(existing, key) != value:
            return False
    current = tuple(
        (
            variant.option_name,
            variant.option_value,
            variant.price,
            variant.currency,
            variant.sku,
            variant.flavor,
            variant.product_url,
        )
        for variant in existing.variants
    )
    return current == tuple(variant.as_tuple() for variant in record.variants)


def _write_product(session: Session, record: ProductRecord, existing: Product | None) -> None:
    values = record.fields()
    if existing is None:
        product = Product(**values)
        session.add(product)
        session.flush()
    else:
        product = existing
        for key, value in values.items():
            setattr(product, key, value)
        product.variants.clear()
        session.flush()

    for variant in record.variants:
        product.variants.append(
            ProductVariant(
                option_name=variant.option_name,
                option_value=variant.option_value,
                price=variant.price,
                currency=variant.currency,
                sku=variant.sku,
                flavor=variant.flavor,
                product_url=variant.product_url,
            )
        )


def import_records(
    session: Session,
    records: list[ProductRecord],
    *,
    dry_run: bool = False,
) -> ImportTotals:
    """Upsert records and return totals. The caller owns the transaction."""

    totals = ImportTotals(rows=len(records))
    seen_keys: set[str] = set()
    seen_names: set[str] = set()

    for record in records:
        totals.errors += sum(1 for issue in record.issues if issue.severity == "error")
        totals.warnings += sum(1 for issue in record.issues if issue.severity == "warning")

        if record.skipped:
            totals.skipped += 1
            continue

        duplicate = False
        if record.external_product_key:
            if record.external_product_key in seen_keys:
                duplicate = True
            seen_keys.add(record.external_product_key)
        if record.name_norm in seen_names:
            if not record.external_product_key:
                duplicate = True
        seen_names.add(record.name_norm)

        if duplicate:
            totals.duplicates += 1
            totals.skipped += 1
            record.issues.append(
                Issue(record.row, "name", "error", "duplicate product in file")
            )
            totals.errors += 1
            continue

        existing = _existing(session, record)
        if existing is None:
            totals.imported += 1
            if not dry_run:
                _write_product(session, record, None)
        elif _is_unchanged(existing, record):
            totals.unchanged += 1
        else:
            totals.updated += 1
            if not dry_run:
                _write_product(session, record, existing)

    return totals


def import_products(
    session: Session,
    base_path: Path | str,
    *,
    overlay_path: Path | str | None = None,
    dry_run: bool = False,
    replace: bool = False,
    clean_json_path: Path | str | None = None,
    cleaning_report_path: Path | str | None = None,
) -> ImportReport:
    """Run the full import and return a structured report (no commit).

    ``.xlsx`` paths use the guarded real-source funnel. JSON/CSV paths remain
    available for synthetic unit fixtures and keep the older overlay behaviour.
    """

    source_metadata: SourceMetadata | None = None
    if Path(base_path).suffix.lower() in {".xlsx", ".xlsm"}:
        records, source_metadata = load_xlsx_records(base_path)
        if clean_json_path is not None or cleaning_report_path is not None:
            write_clean_outputs(
                records,
                source_metadata,
                json_path=clean_json_path or "Data/clean/products_clean.json",
                report_path=(
                    cleaning_report_path or "Data/clean/cleaning_report.md"
                ),
            )
        overlay_label = None
        overlay_issue = None
        if overlay_path is not None:
            overlay_label = str(overlay_path)
            overlay_issue = Issue(
                0,
                "overlay",
                "warning",
                "overlay is ignored for the approved workbook source",
            )
    else:
        records, _ = load_records(base_path)
        overlay_label = None
        overlay_issue = None
        if overlay_path is not None:
            overlay = load_overlay(overlay_path)
            overlay_result = apply_overlay(records, overlay)
            overlay_label = str(overlay_path)
            if overlay_result.generic_warnings:
                overlay_issue = Issue(
                    0,
                    "warnings",
                    "warning",
                    "generic repeated warning not imported per product; "
                    "kept in the source for review",
                )

    if replace and not dry_run:
        session.query(ProductVariant).delete()
        session.query(Product).delete()
        session.flush()

    totals = import_records(session, records, dry_run=dry_run)
    issues = [issue for record in records for issue in record.issues]
    if overlay_issue is not None:
        issues.append(overlay_issue)
        totals.warnings += 1
    return ImportReport(
        source=str(base_path),
        overlay=overlay_label,
        dry_run=dry_run,
        totals=totals,
        issues=issues,
        source_metadata=source_metadata,
    )


def report_as_text(report: ImportReport) -> str:
    lines = [
        f"Product import report (dry_run={report.dry_run})",
        f"source: {report.source}",
        f"overlay: {report.overlay or '-'}",
        "",
        f"rows={report.totals.rows} imported={report.totals.imported} "
        f"updated={report.totals.updated} unchanged={report.totals.unchanged} "
        f"skipped={report.totals.skipped} errors={report.totals.errors} "
        f"warnings={report.totals.warnings} duplicates={report.totals.duplicates}",
    ]
    if report.source_metadata is not None:
        meta = report.source_metadata
        lines.extend(
            [
                "",
                f"source rows={meta.source_rows} products={meta.products} "
                f"variants={meta.variants} categories={len(meta.categories)}",
                f"reconciliation: rows={'OK' if meta.reconciliation.get('rows_match_summary') else 'FAIL'} "
                f"categories={'OK' if meta.reconciliation.get('category_counts_match') else 'FAIL'} "
                f"brands={'OK' if meta.reconciliation.get('brand_counts_match') else 'FAIL'}",
            ]
        )
    if report.issues:
        lines.append("")
        lines.append("Issues:")
        for issue in report.issues:
            lines.append(
                f"  row {issue.row} [{issue.severity}] {issue.field}: {issue.message}"
            )
    return "\n".join(lines) + "\n"


def write_report(
    report: ImportReport,
    json_path: Path | str,
    text_path: Path | str | None = None,
) -> None:
    import json

    json_target = Path(json_path)
    json_target.parent.mkdir(parents=True, exist_ok=True)
    json_target.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    text_target = Path(text_path) if text_path else json_target.with_suffix(".txt")
    text_target.write_text(report_as_text(report), encoding="utf-8")


__all__ = [
    "ImportReport",
    "ImportTotals",
    "Issue",
    "MAPPING_PATH",
    "OverlayResult",
    "ProductRecord",
    "SOURCE_CURRENCY",
    "SOURCE_REQUIRED_COLUMNS",
    "SOURCE_SHEET",
    "SourceGuardError",
    "SourceMetadata",
    "VariantRecord",
    "apply_overlay",
    "import_products",
    "import_records",
    "load_mapping",
    "load_overlay",
    "load_records",
    "load_xlsx_records",
    "report_as_text",
    "write_clean_outputs",
    "write_report",
]
