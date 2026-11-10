"""Product importer (SID 6.3).

The base export is authoritative. A curated sheet may be layered on top by
joining on the product URL. Missing values stay ``None``; nothing is guessed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.ingestion.prices import ParsedPrice, parse_price
from backend.ingestion.readers import read_json, read_rows, read_xlsx_rows
from backend.ingestion.urls import validate_product_url
from backend.ingestion.values import (
    category_from_collections,
    clean_text,
    parse_bool,
    parse_datetime,
)
from database.models import Product, ProductVariant
from database.search.normalize import normalize

MAPPING_PATH = Path(__file__).with_name("product_mapping.yaml")
Severity = Literal["error", "warning"]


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

    def as_tuple(self) -> tuple[Any, ...]:
        return (
            self.option_name,
            self.option_value,
            self.price,
            self.currency,
            self.sku,
        )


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "overlay": self.overlay,
            "dry_run": self.dry_run,
            "totals": self.totals.to_dict(),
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
) -> ImportReport:
    """Run the full import and return a structured report (no commit)."""

    records, _ = load_records(base_path)
    overlay_label: str | None = None
    overlay_issue: Issue | None = None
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
    "VariantRecord",
    "apply_overlay",
    "import_products",
    "import_records",
    "load_mapping",
    "load_overlay",
    "load_records",
    "report_as_text",
    "write_report",
]
