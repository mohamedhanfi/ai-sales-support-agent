"""Product importer for the approved workbook (SID 6.3).

The only catalog source is the workbook whose sheets are ``Main Products``,
``ملخص`` and ``Brands``. One source row becomes one variant; rows that share a
canonical brand and a normalized product name become one product. Missing or
placeholder values stay ``NULL``; ambiguity is reported, never guessed.

The importer refuses any other product file: the sheet name and all 13 headers
must match exactly, and the totals are reconciled against the workbook's own
summary sheets before a single row is written.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import openpyxl
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.ingestion.prices import parse_price
from backend.ingestion.urls import validate_product_url
from backend.ingestion.values import clean_text, is_placeholder
from database.models import Product, ProductVariant
from database.search.catalog_config import (
    CategoryIndex,
    load_brand_aliases,
    load_categories,
    load_subtype_rules,
)
from database.search.normalize import normalize

SOURCE_SHEET = "Main Products"
SOURCE_SUMMARY_SHEET = "ملخص"
SOURCE_BRANDS_SHEET = "Brands"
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
    "offer",
)
PLACEHOLDER_FIELDS = (
    "Description",
    "Ingredients",
    "Specifications",
    "Available Sizes",
    "Flavor",
    "Suitable For",
    "Warnings",
)
_SERVINGS_RE = re.compile(r"(\d+)\s*جرع(?:[هة]|ات)")
_SERVINGS_AFTER_RE = re.compile(r"جرع(?:[هة]|ات)\s*(\d+)")
_BRAND_RE = re.compile(r"^(?P<ar>.*?)\s*\((?P<en>[^()]*)\)\s*$")
_IDENTITY_RULES_PATH = Path("Data/private/anonymization_rules.json")

Severity = Literal["error", "warning"]


class SourceGuardError(ValueError):
    """The workbook is not the approved main-products source."""


class ReconciliationError(SourceGuardError):
    """The workbook totals disagree with its own summary sheets."""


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
    external_variant_key: str
    size_label: str | None
    servings: int | None
    price: Decimal | None
    currency: str
    flavors: list[str]
    flavors_norm: str | None
    description: str | None
    ingredients: str | None
    specifications: str | None
    suitable_for: str | None
    warnings: str | None
    product_url: str | None
    is_active: bool


@dataclass
class ProductRecord:
    row: int
    external_product_key: str
    name: str
    name_norm: str
    brand: str
    brand_en: str | None
    brand_key: str
    category_key: str
    category_ar: str | None
    category_norm: str | None
    subtypes: list[str]
    is_active: bool
    variants: list[VariantRecord] = field(default_factory=list)

    def fields(self) -> dict[str, Any]:
        return {
            "external_product_key": self.external_product_key,
            "name": self.name,
            "name_norm": self.name_norm,
            "brand": self.brand,
            "brand_en": self.brand_en,
            "brand_key": self.brand_key,
            "category_key": self.category_key,
            "category_ar": self.category_ar,
            "category_norm": self.category_norm,
            "subtypes": list(self.subtypes),
            "is_active": self.is_active,
        }


@dataclass
class SourceMetadata:
    source: str
    sheet: str
    source_rows: int
    products: int
    variants: int
    categories: dict[str, int] = field(default_factory=dict)
    product_categories: dict[str, int] = field(default_factory=dict)
    brands: dict[str, int] = field(default_factory=dict)
    product_brands: dict[str, int] = field(default_factory=dict)
    placeholder_counts: dict[str, int] = field(default_factory=dict)
    brand_merges: list[dict[str, Any]] = field(default_factory=list)
    price_warnings: list[str] = field(default_factory=list)
    subtype_counts: dict[str, int] = field(default_factory=dict)
    subtype_assignments: dict[str, list[str]] = field(default_factory=dict)
    ambiguous_subtypes: list[dict[str, str]] = field(default_factory=list)
    reconciliation: dict[str, Any] = field(default_factory=dict)
    masked: bool = False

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
            "placeholder_counts": self.placeholder_counts,
            "brand_merges": self.brand_merges,
            "price_warnings": self.price_warnings,
            "subtype_counts": self.subtype_counts,
            "subtype_assignments": self.subtype_assignments,
            "ambiguous_subtypes": self.ambiguous_subtypes,
            "reconciliation": self.reconciliation,
            "masked": self.masked,
        }


@dataclass
class ImportTotals:
    rows: int = 0
    imported: int = 0
    updated: int = 0
    skipped: int = 0
    errors: int = 0
    warnings: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "rows": self.rows,
            "imported": self.imported,
            "updated": self.updated,
            "skipped": self.skipped,
            "errors": self.errors,
            "warnings": self.warnings,
        }


@dataclass
class ImportReport:
    source: str
    dry_run: bool
    totals: ImportTotals
    issues: list[Issue]
    source_metadata: SourceMetadata | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "dry_run": self.dry_run,
            "totals": self.totals.to_dict(),
            "source_metadata": (
                self.source_metadata.to_dict() if self.source_metadata else None
            ),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def _slug(value: str) -> str:
    normalized = normalize(value)
    slug = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    if slug:
        return slug
    # Arabic-only labels keep their normalized words as the key.
    return re.sub(r"\s+", "_", normalized) or "unknown"


def _parse_brand_natural(raw: str) -> tuple[str, str | None, str]:
    """Parse ``Arabic (English)`` without consulting the alias file."""

    text = raw.strip()
    match = _BRAND_RE.match(text)
    arabic = clean_text(match.group("ar")) if match else clean_text(text)
    english = clean_text(match.group("en")) if match else None
    brand = arabic or text
    key = _slug(english) if english else _slug(brand)
    return brand, english, key


def _parse_brand(
    raw: str,
    aliases: Any,
) -> tuple[str, str | None, str]:
    """Return ``(brand, brand_en, brand_key)`` for one source label."""

    text = raw.strip()
    match = _BRAND_RE.match(text)
    arabic = clean_text(match.group("ar")) if match else clean_text(text)
    english = clean_text(match.group("en")) if match else None

    alias = aliases.match(text)
    if alias is None and english:
        alias = aliases.match(english)
    if alias is not None:
        return alias.brand, alias.brand_en, alias.key

    brand = arabic or text
    brand_en = english
    key = _slug(brand_en) if brand_en else _slug(brand)
    return brand, brand_en, key


def _parse_category(
    raw: str,
    categories: CategoryIndex,
) -> tuple[str, str | None, str]:
    text = raw.strip()
    match = re.match(r"^(?P<en>.*?)\s*\((?P<ar>[^()]*)\)\s*$", text)
    english = clean_text(match.group("en")) if match else clean_text(text)
    arabic = clean_text(match.group("ar")) if match else None

    configured = categories.match(english or text)
    if configured is not None:
        return configured.key, configured.name_ar, normalize(
            f"{configured.name} {configured.name_ar}"
        )
    return _slug(english or text), arabic, normalize(f"{english or ''} {arabic or ''}")


def _clean_size(raw: object) -> str | None:
    if is_placeholder(raw):
        return None
    text = clean_text(raw)
    if text is None:
        return None
    parts = [
        part.strip()
        for part in text.split("|")
        if part.strip() and not is_placeholder(part)
    ]
    return " | ".join(parts) or None


def _parse_servings(label: str | None) -> int | None:
    if not label:
        return None
    found = {
        int(value)
        for pattern in (_SERVINGS_RE, _SERVINGS_AFTER_RE)
        for value in pattern.findall(label)
    }
    return found.pop() if len(found) == 1 else None


def _split_flavors(raw: object) -> list[str]:
    if is_placeholder(raw):
        return []
    text = clean_text(raw)
    if text is None:
        return []
    values: list[str] = []
    for part in re.split(r"[،,]", text):
        cleaned = part.strip()
        if cleaned and not is_placeholder(cleaned) and cleaned not in values:
            values.append(cleaned)
    return values


def _has_sample_marker(*values: object) -> bool:
    haystack = " ".join(str(value or "") for value in values).lower()
    return any(marker in haystack for marker in SAMPLE_MARKERS)


def _parse_price(
    value: object,
    row: int,
    warnings: list[str],
) -> Decimal | None:
    parsed = parse_price(value)
    if parsed.value is not None and parsed.value > 0:
        return parsed.value
    reason = parsed.error or "not a positive number"
    warnings.append(f"row {row}: price {value!r} stored as NULL ({reason})")
    return None


def _source_rows(path: Path) -> list[tuple[int, dict[str, object]]]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if SOURCE_SHEET not in workbook.sheetnames:
            raise SourceGuardError(
                f"source workbook has no {SOURCE_SHEET!r} sheet; "
                f"found {workbook.sheetnames}"
            )
        rows = list(workbook[SOURCE_SHEET].iter_rows(values_only=True))
    finally:
        workbook.close()

    if not rows:
        raise SourceGuardError("source workbook is empty")

    header = [
        str(cell).strip() if cell is not None else "" for cell in rows[0]
    ]
    if tuple(header) != SOURCE_COLUMNS:
        raise SourceGuardError(
            "source sheet header does not match the approved 13 columns: "
            f"{header}"
        )

    result: list[tuple[int, dict[str, object]]] = []
    for offset, row in enumerate(rows[1:], start=2):
        if not any(cell is not None and str(cell).strip() for cell in row):
            continue
        result.append(
            (
                offset,
                {
                    header[index]: row[index] if index < len(row) else None
                    for index in range(len(header))
                },
            )
        )
    if not result:
        raise SourceGuardError("source sheet has no data rows")
    return result


def _read_summary(path: Path) -> dict[str, Any]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in (SOURCE_SUMMARY_SHEET, SOURCE_BRANDS_SHEET):
            if sheet not in workbook.sheetnames:
                raise ReconciliationError(
                    f"source workbook has no {sheet!r} sheet; cannot reconcile"
                )
        summary_rows = list(
            workbook[SOURCE_SUMMARY_SHEET].iter_rows(values_only=True)
        )
        brand_rows = list(workbook[SOURCE_BRANDS_SHEET].iter_rows(values_only=True))
    finally:
        workbook.close()

    summary: dict[str, Any] = {
        "total_store": None,
        "file_rows": None,
        "excluded": None,
        "categories": {},
        "brands": {},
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
            if not label or label in {"Category", "توزيع الأقسام"}:
                continue
            if label.startswith("ملاحظات"):
                break
            if row[1] is not None:
                summary["categories"][label] = int(row[1])

    for row in brand_rows[1:]:
        if not row or row[0] is None or row[1] is None:
            continue
        summary["brands"][str(row[0]).strip()] = int(row[1])
    return summary


def _summary_category_label(value: object) -> str:
    """Return the English part of an ``English (Arabic)`` category label.

    ``Main Products`` writes ``Whey Protein (منتجات واي بروتين)`` while the
    ``ملخص`` sheet lists only ``Whey Protein``. The label is only normalized for
    the cross-check; the stored ``category_ar`` keeps the Arabic part.
    """

    text = str(value or "").strip()
    match = re.match(r"^(?P<en>.*?)\s*\((?P<ar>[^()]*)\)\s*$", text)
    return (match.group("en") if match else text).strip()


def _reconcile(
    path: Path,
    rows: list[tuple[int, dict[str, object]]],
) -> dict[str, Any]:
    summary = _read_summary(path)
    category_counts = Counter(
        _summary_category_label(row.get("Category")) for _number, row in rows
    )
    brand_counts = Counter(
        str(row.get("Brand") or "").strip() for _number, row in rows
    )

    problems: list[str] = []
    if summary["file_rows"] != len(rows):
        problems.append(
            f"rows {len(rows)} != summary {summary['file_rows']}"
        )
    if summary["total_store"] is not None and summary["excluded"] is not None:
        if len(rows) + summary["excluded"] != summary["total_store"]:
            problems.append(
                "rows + excluded != store total "
                f"({len(rows)} + {summary['excluded']} != {summary['total_store']})"
            )
    if dict(category_counts) != summary["categories"]:
        problems.append(
            f"category counts {dict(category_counts)} != "
            f"{summary['categories']}"
        )
    if dict(brand_counts) != summary["brands"]:
        problems.append(
            f"brand counts {dict(brand_counts)} != {summary['brands']}"
        )

    result = {
        "summary_total_store": summary["total_store"],
        "summary_file_rows": summary["file_rows"],
        "summary_excluded": summary["excluded"],
        "source_rows": len(rows),
        "category_expected": summary["categories"],
        "category_actual": dict(category_counts),
        "brand_expected": summary["brands"],
        "brand_actual": dict(brand_counts),
        "rows_match_summary": summary["file_rows"] == len(rows),
        "excluded_plus_rows_match_total": (
            summary["total_store"] is not None
            and summary["excluded"] is not None
            and len(rows) + summary["excluded"] == summary["total_store"]
        ),
        "category_counts_match": dict(category_counts) == summary["categories"],
        "brand_counts_match": dict(brand_counts) == summary["brands"],
        "ok": not problems,
    }
    if problems:
        raise ReconciliationError(
            "source totals do not reconcile with the summary sheets: "
            + "; ".join(problems)
        )
    return result


def _load_identity_rules() -> dict[str, Any] | None:
    if not _IDENTITY_RULES_PATH.exists():
        return None
    try:
        data = json.loads(_IDENTITY_RULES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _mask_identity_enabled() -> bool:
    return os.environ.get("MASK_STORE_IDENTITY", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _mask_text(value: str | None, rules: dict[str, Any]) -> str | None:
    if value is None:
        return None
    masked = value
    for name in rules.get("store_names") or []:
        if name:
            masked = masked.replace(str(name), str(rules["placeholders"]["store"]))
    for phone in rules.get("phones") or []:
        if phone:
            masked = masked.replace(str(phone), str(rules["placeholders"]["phone"]))
    return masked


def _mask_url(value: str | None, rules: dict[str, Any]) -> str | None:
    if value is None:
        return None
    masked = value
    for domain in rules.get("domains") or []:
        if domain:
            masked = masked.replace(str(domain), str(rules["placeholders"]["domain"]))
    return masked


def _is_store_brand(
    brand: str,
    brand_en: str | None,
    rules: dict[str, Any],
) -> bool:
    names = [str(value) for value in rules.get("store_names") or [] if value]
    for name in names:
        if name == brand or (brand_en and name.lower() == brand_en.lower()):
            return True
    return False


def load_xlsx_records(
    path: Path | str,
) -> tuple[list[ProductRecord], SourceMetadata]:
    """Read, clean, group and reconcile one approved workbook."""

    source_path = Path(path)
    rows = _source_rows(source_path)
    reconciliation = _reconcile(source_path, rows)

    categories = load_categories()
    subtypes = load_subtype_rules()
    aliases = load_brand_aliases()
    mask = _mask_identity_enabled()
    rules = _load_identity_rules() if mask else None
    if mask and rules is None:
        raise SourceGuardError(
            "MASK_STORE_IDENTITY is on but Data/private/anonymization_rules.json "
            "is missing or invalid"
        )

    placeholders: Counter[str] = Counter()
    price_warnings: list[str] = []
    brand_raw_by_key: dict[str, set[str]] = {}
    brand_display: dict[str, tuple[str, str | None]] = {}
    store_brand_keys: dict[str, str] = {}
    grouped: OrderedDict[tuple[str, str], list[dict[str, Any]]] = OrderedDict()
    subtype_assignments: dict[str, list[str]] = {}
    ambiguous: list[dict[str, str]] = []
    ambiguous_seen: set[tuple[str, str, str]] = set()
    used_alias: dict[str, set[str]] = {}

    for row_number, raw in rows:
        product_id = clean_text(raw.get("Product ID"))
        name = clean_text(raw.get("Product Name"))
        raw_brand = clean_text(raw.get("Brand"))
        raw_category = clean_text(raw.get("Category"))
        if not product_id or not name or not raw_brand or not raw_category:
            raise SourceGuardError(
                f"row {row_number}: Product ID, Product Name, Brand and Category "
                "are required"
            )

        brand, brand_en, brand_key = _parse_brand(raw_brand, aliases)
        if mask and rules is not None and _is_store_brand(
            brand, brand_en, rules
        ):
            generic = store_brand_keys.setdefault(
                brand_key, f"store_brand_{len(store_brand_keys) + 1}"
            )
            brand_key = generic
            brand = str(rules["placeholders"]["store"])
            brand_en = "Store brand"
        brand_raw_by_key.setdefault(brand_key, set()).add(raw_brand)
        brand_display.setdefault(brand_key, (brand, brand_en))
        alias = aliases.match(raw_brand)
        if alias is not None:
            natural = _parse_brand_natural(raw_brand)
            if (alias.brand, alias.brand_en) != (natural[0], natural[1]):
                used_alias.setdefault(alias.key, set()).add(raw_brand)

        category_key, category_ar, category_norm = _parse_category(
            raw_category, categories
        )

        values: dict[str, Any] = {}
        for field_name in PLACEHOLDER_FIELDS:
            raw_value = raw.get(field_name)
            if is_placeholder(raw_value):
                placeholders[field_name] += 1
            values[field_name] = clean_text(raw_value)

        size_label = _clean_size(raw.get("Available Sizes"))
        flavors = _split_flavors(raw.get("Flavor"))
        price = _parse_price(raw.get("Price"), row_number, price_warnings)
        url, url_error = validate_product_url(raw.get("Product URL"))
        if url_error or url is None:
            raise SourceGuardError(
                f"row {row_number}: invalid Product URL "
                f"({url_error or 'missing'})"
            )

        name_norm = normalize(name)
        subtype_tags, used_default = subtypes.derive(category_key, name)
        if mask and rules is not None:
            for field_name, value in values.items():
                values[field_name] = _mask_text(value, rules)
            size_label = _mask_text(size_label, rules)
            url = _mask_url(url, rules)

        sample = _has_sample_marker(name, raw_category, url)
        item = {
            "row": row_number,
            "product_id": product_id,
            "name": name,
            "name_norm": name_norm,
            "brand": brand,
            "brand_en": brand_en,
            "brand_key": brand_key,
            "category_key": category_key,
            "category_ar": category_ar,
            "category_norm": category_norm,
            "subtypes": subtype_tags,
            "size_label": size_label,
            "servings": _parse_servings(size_label),
            "price": price,
            "flavors": flavors,
            "url": url,
            "sample": sample,
            "values": values,
        }
        grouped.setdefault((brand_key, name_norm), []).append(item)

        subtype_assignments.setdefault(name, subtype_tags)
        entry: dict[str, str] | None = None
        if category_key == "whey_protein" and used_default and subtype_tags == ["whey"]:
            entry = {
                "name": name,
                "brand_key": brand_key,
                "category_key": category_key,
                "subtypes": ", ".join(subtype_tags),
                "reason": "no explicit protein keyword; whey inferred from category",
            }
        elif category_key == "creatine" and not subtype_tags:
            entry = {
                "name": name,
                "brand_key": brand_key,
                "category_key": category_key,
                "subtypes": "",
                "reason": "creatine form not stated in the name",
            }
        if entry is not None:
            seen_key = (entry["brand_key"], entry["name"], entry["reason"])
            if seen_key not in ambiguous_seen:
                ambiguous_seen.add(seen_key)
                ambiguous.append(entry)

    records: list[ProductRecord] = []
    for (_brand_key, _name_norm), group in grouped.items():
        first = group[0]
        base_key = f"{first['brand_key']}:{first['name_norm']}"
        if len(base_key) > 255:
            digest = hashlib.sha1(
                first["name_norm"].encode("utf-8")
            ).hexdigest()[:10]
            base_key = f"{first['brand_key'][:60]}:{digest}"
        variants: list[VariantRecord] = []
        for item in group:
            values = item["values"]
            variants.append(
                VariantRecord(
                    external_variant_key=item["product_id"],
                    size_label=item["size_label"],
                    servings=item["servings"],
                    price=item["price"],
                    currency=SOURCE_CURRENCY,
                    flavors=item["flavors"],
                    flavors_norm=(
                        " | ".join(normalize(value) for value in item["flavors"])
                        or None
                    ),
                    description=values["Description"],
                    ingredients=values["Ingredients"],
                    specifications=values["Specifications"],
                    suitable_for=values["Suitable For"],
                    warnings=values["Warnings"],
                    product_url=item["url"],
                    is_active=not item["sample"],
                )
            )
        records.append(
            ProductRecord(
                row=first["row"],
                external_product_key=base_key,
                name=first["name"],
                name_norm=first["name_norm"],
                brand=brand_display[first["brand_key"]][0],
                brand_en=brand_display[first["brand_key"]][1],
                brand_key=first["brand_key"],
                category_key=first["category_key"],
                category_ar=first["category_ar"],
                category_norm=first["category_norm"],
                subtypes=first["subtypes"],
                is_active=any(variant.is_active for variant in variants),
                variants=variants,
            )
        )

    merges: list[dict[str, Any]] = []
    for key, raw_labels in sorted(brand_raw_by_key.items()):
        if len(raw_labels) > 1 or used_alias.get(key):
            merges.append(
                {
                    "brand_key": key,
                    "canonical": brand_display[key][0],
                    "canonical_en": brand_display[key][1],
                    "source_labels": sorted(raw_labels),
                }
            )

    metadata = SourceMetadata(
        source=str(source_path).replace("\\", "/"),
        sheet=SOURCE_SHEET,
        source_rows=len(rows),
        products=len(records),
        variants=sum(len(record.variants) for record in records),
        categories=dict(
            sorted(
                Counter(
                    record.category_key
                    for record in records
                    for _variant in record.variants
                ).items()
            )
        ),
        product_categories=dict(
            sorted(Counter(record.category_key for record in records).items())
        ),
        brands=dict(
            sorted(
                Counter(
                    record.brand for record in records
                    for _variant in record.variants
                ).items()
            )
        ),
        product_brands=dict(
            sorted(Counter(record.brand for record in records).items())
        ),
        placeholder_counts=dict(sorted(placeholders.items())),
        brand_merges=merges,
        price_warnings=price_warnings,
        subtype_counts=dict(
            sorted(
                Counter(
                    tag for record in records for tag in record.subtypes
                ).items()
            )
        ),
        subtype_assignments=dict(sorted(subtype_assignments.items())),
        ambiguous_subtypes=ambiguous,
        reconciliation=reconciliation,
        masked=mask,
    )
    return records, metadata


def _json_value(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _clean_product(record: ProductRecord, masked: bool) -> dict[str, Any]:
    return {
        "external_product_key": record.external_product_key,
        "name": record.name,
        "brand": record.brand,
        "brand_en": record.brand_en,
        "brand_key": record.brand_key,
        "category_key": record.category_key,
        "category_ar": record.category_ar,
        "subtypes": record.subtypes,
        "is_active": record.is_active,
        "variants": [
            {
                "external_variant_key": variant.external_variant_key,
                "size_label": variant.size_label,
                "servings": variant.servings,
                "price": _json_value(variant.price),
                "currency": variant.currency,
                "flavors": variant.flavors,
                "description": variant.description,
                "ingredients": variant.ingredients,
                "specifications": variant.specifications,
                "suitable_for": variant.suitable_for,
                "warnings": variant.warnings,
                "product_url": variant.product_url,
                "is_active": variant.is_active,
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
    json_target = Path(json_path)
    json_target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        **metadata.to_dict(),
        "catalog": [
            _clean_product(record, metadata.masked) for record in records
        ],
    }
    json_target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# Product cleaning report",
        "",
        f"- Source sheet: `{metadata.sheet}`",
        f"- Source rows: **{metadata.source_rows}**",
        f"- Products: **{metadata.products}**",
        f"- Variants: **{metadata.variants}**",
        f"- Categories: **{len(metadata.categories)}**",
        f"- Store-identity masking: **{'on' if metadata.masked else 'off'}**",
        "",
        "## Grouping",
        "",
        "Rows sharing a canonical brand key and a normalized product name become "
        "one product. Each source row is one variant and keeps its own size, "
        "price, flavors and URL.",
        "",
        "## Placeholders nulled",
        "",
        "| Field | Cells |",
        "| --- | ---: |",
    ]
    for field_name, count in metadata.placeholder_counts.items():
        lines.append(f"| {field_name} | {count} |")
    lines.extend(
        [
            "",
            "## Reconciliation against `ملخص` and `Brands`",
            "",
            "| Check | Result |",
            "| --- | --- |",
            f"| Source rows = summary file rows | "
            f"{'OK' if metadata.reconciliation.get('rows_match_summary') else 'FAIL'} |",
            f"| Rows + excluded = store total | "
            f"{'OK' if metadata.reconciliation.get('excluded_plus_rows_match_total') else 'FAIL'} |",
            f"| Per-category counts | "
            f"{'OK' if metadata.reconciliation.get('category_counts_match') else 'FAIL'} |",
            f"| Per-brand counts | "
            f"{'OK' if metadata.reconciliation.get('brand_counts_match') else 'FAIL'} |",
            "",
            "## Products per category",
            "",
            "| Category | Products | Variants |",
            "| --- | ---: | ---: |",
        ]
    )
    for key in sorted(metadata.product_categories):
        lines.append(
            f"| {key} | {metadata.product_categories[key]} | "
            f"{metadata.categories.get(key, 0)} |"
        )
    lines.extend(
        [
            "",
            "## Brands after canonicalization",
            "",
            "| Brand | Products | Variants |",
            "| --- | ---: | ---: |",
        ]
    )
    for brand in sorted(metadata.product_brands):
        lines.append(
            f"| {brand} | {metadata.product_brands[brand]} | "
            f"{metadata.brands.get(brand, 0)} |"
        )
    if metadata.brand_merges:
        lines.extend(["", "## Brand merges", ""])
        for merge in metadata.brand_merges:
            lines.append(
                f"- `{merge['brand_key']}` ← {merge['source_labels']} "
                f"(canonical: {merge['canonical']} / {merge['canonical_en']})"
            )
    if metadata.price_warnings:
        lines.extend(["", "## Price warnings", ""])
        lines.extend(f"- {note}" for note in metadata.price_warnings)
    lines.extend(
        [
            "",
            "## Subtypes",
            "",
            "| Subtype | Products |",
            "| --- | ---: |",
        ]
    )
    for tag, count in metadata.subtype_counts.items():
        lines.append(f"| {tag} | {count} |")
    if metadata.ambiguous_subtypes:
        lines.extend(["", "## Ambiguous subtype assignments (for review)", ""])
        for item in metadata.ambiguous_subtypes:
            lines.append(
                f"- {item['name']} (`{item['brand_key']}`): "
                f"{item['reason']} → {item['subtypes'] or '-'}"
            )
    lines.append("")
    Path(report_path).write_text("\n".join(lines), encoding="utf-8")


def _variant_values(variant: VariantRecord) -> dict[str, Any]:
    return {
        "external_variant_key": variant.external_variant_key,
        "size_label": variant.size_label,
        "servings": variant.servings,
        "price": variant.price,
        "currency": variant.currency,
        "flavors": list(variant.flavors),
        "flavors_norm": variant.flavors_norm,
        "description": variant.description,
        "ingredients": variant.ingredients,
        "specifications": variant.specifications,
        "suitable_for": variant.suitable_for,
        "warnings": variant.warnings,
        "product_url": variant.product_url,
        "is_active": variant.is_active,
    }


def import_records(
    session: Session,
    records: list[ProductRecord],
    *,
    dry_run: bool = False,
) -> ImportTotals:
    totals = ImportTotals(rows=len(records))

    for record in records:
        existing = session.scalar(
            select(Product).where(
                Product.external_product_key == record.external_product_key
            )
        )
        if existing is None:
            totals.imported += 1
            if dry_run:
                continue
            product = Product(**record.fields())
            session.add(product)
        else:
            totals.updated += 1
            if dry_run:
                continue
            for key, value in record.fields().items():
                setattr(existing, key, value)
            session.execute(
                delete(ProductVariant).where(
                    ProductVariant.product_id == existing.id
                )
            )
            product = existing

        if not dry_run:
            session.flush()
            for variant in record.variants:
                session.add(
                    ProductVariant(
                        product_id=product.id, **_variant_values(variant)
                    )
                )

    return totals


def import_products(
    session: Session,
    source_path: Path | str,
    *,
    dry_run: bool = False,
    replace: bool = False,
    clean_json_path: Path | str | None = None,
    cleaning_report_path: Path | str | None = None,
) -> ImportReport:
    """Run the full import. The caller owns the transaction."""

    path = Path(source_path)
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise SourceGuardError(
            "the product importer accepts only the approved workbook; "
            f"got {path.suffix or path.name!r}"
        )

    records, metadata = load_xlsx_records(path)
    if clean_json_path is not None or cleaning_report_path is not None:
        write_clean_outputs(
            records,
            metadata,
            json_path=clean_json_path
            or "Data/private/clean/products_clean.json",
            report_path=cleaning_report_path
            or "Data/private/clean/cleaning_report.md",
        )

    if replace and not dry_run:
        session.execute(delete(ProductVariant))
        session.execute(delete(Product))
        session.flush()

    totals = import_records(session, records, dry_run=dry_run)
    totals.rows = metadata.source_rows
    totals.warnings = len(metadata.price_warnings)
    return ImportReport(
        source=str(path),
        dry_run=dry_run,
        totals=totals,
        issues=[],
        source_metadata=metadata,
    )


def report_as_text(report: ImportReport) -> str:
    lines = [
        f"Product import report (dry_run={report.dry_run})",
        f"source: {report.source}",
        "",
        f"rows={report.totals.rows} imported={report.totals.imported} "
        f"updated={report.totals.updated} skipped={report.totals.skipped} "
        f"errors={report.totals.errors} warnings={report.totals.warnings}",
    ]
    if report.source_metadata is not None:
        meta = report.source_metadata
        lines.extend(
            [
                "",
                f"source rows={meta.source_rows} products={meta.products} "
                f"variants={meta.variants} categories={len(meta.categories)}",
                "reconciliation: "
                f"rows={'OK' if meta.reconciliation.get('rows_match_summary') else 'FAIL'} "
                f"categories={'OK' if meta.reconciliation.get('category_counts_match') else 'FAIL'} "
                f"brands={'OK' if meta.reconciliation.get('brand_counts_match') else 'FAIL'}",
            ]
        )
    return "\n".join(lines) + "\n"


def write_report(
    report: ImportReport,
    json_path: Path | str,
    text_path: Path | str | None = None,
) -> None:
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
    "ProductRecord",
    "ReconciliationError",
    "SOURCE_COLUMNS",
    "SOURCE_CURRENCY",
    "SOURCE_SHEET",
    "SourceGuardError",
    "SourceMetadata",
    "VariantRecord",
    "import_products",
    "import_records",
    "load_xlsx_records",
    "report_as_text",
    "write_clean_outputs",
    "write_report",
]
