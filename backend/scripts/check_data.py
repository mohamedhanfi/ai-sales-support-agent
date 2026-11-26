"""Read-only data health check (SID 6.1, 6.2).

Usage (from the repository root)::

    python -m backend.scripts.check_data

The command never writes to the database. It reports:

* row counts per table;
* orphan rows and broken foreign keys (integrity errors);
* duplicate unique keys (integrity errors);
* NULL rate per column;
* leftover placeholder cells and placeholder substrings;
* price anomalies (zero, negative, per-category outliers);
* variants without a URL, products without an active variant;
* configured brands/categories with no active products;
* subtype distribution and free-sample markers.

A text report and a JSON report are written to ``Data/work/reports/`` together
with ``data_gaps.csv`` (one row per variant). The exit code is non-zero only
for integrity errors: missing optional data is reported, never fatal.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from backend.ingestion.product_importer import _has_sample_marker
from backend.ingestion.values import is_placeholder
from database.models import (
    AiJob,
    AiRun,
    Conversation,
    Customer,
    Faq,
    HandoffEvent,
    Message,
    Product,
    ProductVariant,
    StorePolicy,
    User,
)
from database.models.base import Base
from database.search.catalog_config import load_brand_aliases, load_categories
from database.session import get_engine, get_session_factory
from database.search.normalize import normalize

DEFAULT_REPORT_DIR = Path("Data/work/reports")
DEFAULT_GAPS_CSV = DEFAULT_REPORT_DIR / "data_gaps.csv"

# Only the Arabic placeholders are searched as substrings: the ASCII values
# ("na", "none", "null") would match legitimate English text and URLs.
ARABIC_PLACEHOLDER_MARKERS = (
    "غير متوفر",
    "غير متاح",
    "غير محدد",
    "غير مصنف",
    "لا يوجد",
    "لا ينطبق",
    "غير معروف",
)

TEXT_COLUMNS = {
    "products": ("name", "brand", "brand_en", "category_ar"),
    "product_variants": (
        "size_label",
        "description",
        "ingredients",
        "specifications",
        "suitable_for",
        "warnings",
        "product_url",
    ),
}

UNIQUE_KEYS = (
    ("users", ("email",)),
    ("products", ("external_product_key",)),
    ("product_variants", ("external_variant_key",)),
    ("ai_jobs", ("message_id",)),
    ("messages", ("external_message_id",)),
    ("conversations", ("public_token",)),
    ("store_policies", ("policy_type", "title")),
)

MODELS = (
    User,
    Customer,
    Conversation,
    Message,
    HandoffEvent,
    AiRun,
    AiJob,
    Product,
    ProductVariant,
    StorePolicy,
    Faq,
)


@dataclass(frozen=True)
class IntegrityProblem:
    kind: str
    table: str
    detail: str
    count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "table": self.table,
            "detail": self.detail,
            "count": self.count,
        }


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    return value


def _quantile(values: list[float], fraction: float) -> float:
    """Linear-interpolated quantile on a sorted list."""

    if len(values) == 1:
        return values[0]
    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    weight = position - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def _row_counts(session: Session) -> dict[str, int]:
    counts: dict[str, int] = {}
    for model in MODELS:
        counts[model.__tablename__] = int(
            session.scalar(select(func.count()).select_from(model)) or 0
        )
    return counts


def _null_rates(session: Session) -> dict[str, dict[str, dict[str, Any]]]:
    report: dict[str, dict[str, dict[str, Any]]] = {}
    for model in MODELS:
        table = model.__tablename__
        total = int(session.scalar(select(func.count()).select_from(model)) or 0)
        columns: dict[str, dict[str, Any]] = {}
        for column in model.__table__.columns:
            nulls = int(
                session.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(column.is_(None))
                )
                or 0
            )
            columns[column.name] = {
                "nulls": nulls,
                "total": total,
                "rate": round(nulls / total, 4) if total else 0.0,
            }
        report[table] = columns
    return report


def _orphans(session: Session) -> list[IntegrityProblem]:
    problems: list[IntegrityProblem] = []
    for table in Base.metadata.sorted_tables:
        for foreign_key in table.foreign_key_constraints:
            local_columns = [element.parent for element in foreign_key.elements]
            remote_columns = [element.column for element in foreign_key.elements]
            remote = foreign_key.referred_table
            condition = and_(
                *[
                    local == remote_column
                    for local, remote_column in zip(
                        local_columns, remote_columns
                    )
                ]
            )
            statement = (
                select(func.count())
                .select_from(table)
                .outerjoin(remote, condition)
                .where(
                    and_(*[column.is_not(None) for column in local_columns])
                )
                .where(
                    and_(*[column.is_(None) for column in remote_columns])
                )
            )
            count = int(session.scalar(statement) or 0)
            if count:
                problems.append(
                    IntegrityProblem(
                        kind="orphan_rows",
                        table=table.name,
                        detail=(
                            f"{', '.join(c.name for c in local_columns)} -> "
                            f"{remote.name}."
                            f"{', '.join(c.name for c in remote_columns)}"
                        ),
                        count=count,
                    )
                )
    return problems


def _foreign_key_check(engine: Engine) -> list[dict[str, Any]]:
    """SQLite's own FK checker; empty on other dialects."""

    if engine.dialect.name != "sqlite":
        return []
    with engine.connect() as connection:
        rows = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    return [
        {
            "table": row[0],
            "rowid": row[1],
            "parent": row[2],
            "foreign_key_index": row[3],
        }
        for row in rows
    ]


def _duplicates(session: Session) -> list[IntegrityProblem]:
    problems: list[IntegrityProblem] = []
    for table_name, columns in UNIQUE_KEYS:
        table = Base.metadata.tables[table_name]
        selected = [table.c[name] for name in columns]
        statement = (
            select(*selected, func.count().label("n"))
            .group_by(*selected)
            .having(func.count() > 1)
        )
        # A nullable unique column may hold several NULLs by design.
        if "external_message_id" in columns:
            statement = statement.where(
                table.c.external_message_id.is_not(None)
            )
        if "public_token" in columns:
            statement = statement.where(table.c.public_token.is_not(None))
        rows = session.execute(statement).all()
        for row in rows:
            count = int(row[-1])
            value = " / ".join(
                str(_json_value(item)) for item in row[:-1]
            )
            problems.append(
                IntegrityProblem(
                    kind="duplicate_key",
                    table=table_name,
                    detail=f"{', '.join(columns)} = {value}",
                    count=count,
                )
            )
    return problems


def _placeholder_report(
    session: Session,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    exact: list[dict[str, Any]] = []
    substrings: list[dict[str, Any]] = []

    for table_name, column_names in TEXT_COLUMNS.items():
        model = {
            "products": Product,
            "product_variants": ProductVariant,
        }[table_name]
        for row in session.scalars(select(model)).all():
            for column_name in column_names:
                value = getattr(row, column_name)
                if not isinstance(value, str) or not value.strip():
                    continue
                if is_placeholder(value):
                    exact.append(
                        {
                            "table": table_name,
                            "id": row.id,
                            "column": column_name,
                            "value": value,
                        }
                    )
                    continue
                normalized = normalize(value)
                for marker in ARABIC_PLACEHOLDER_MARKERS:
                    if normalize(marker) in normalized:
                        substrings.append(
                            {
                                "table": table_name,
                                "id": row.id,
                                "column": column_name,
                                "marker": marker,
                                "value": value[:200],
                            }
                        )
                        break
    return exact, substrings


def _sample_markers(session: Session) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for variant in session.scalars(select(ProductVariant)).all():
        product = session.get(Product, variant.product_id)
        if _has_sample_marker(
            product.name if product else None,
            product.category_ar if product else None,
            variant.size_label,
            variant.description,
            variant.product_url,
        ):
            hits.append(
                {
                    "variant_id": variant.id,
                    "external_variant_key": variant.external_variant_key,
                    "product_id": variant.product_id,
                    "name": product.name if product else None,
                }
            )
    return hits


def _price_report(session: Session) -> dict[str, Any]:
    products = {
        product.id: product for product in session.scalars(select(Product))
    }
    variants = session.scalars(select(ProductVariant)).all()

    zero = [
        variant.external_variant_key
        for variant in variants
        if variant.price is not None and variant.price == 0
    ]
    negative = [
        variant.external_variant_key
        for variant in variants
        if variant.price is not None and variant.price < 0
    ]
    missing = [
        variant.external_variant_key
        for variant in variants
        if variant.price is None
    ]

    by_category: dict[str, list[ProductVariant]] = defaultdict(list)
    for variant in variants:
        if variant.price is None:
            continue
        product = products.get(variant.product_id)
        category = product.category_key if product else "unknown"
        by_category[category].append(variant)

    outliers: list[dict[str, Any]] = []
    category_summary: dict[str, dict[str, Any]] = {}
    for category, items in sorted(by_category.items()):
        values = sorted(float(item.price) for item in items if item.price is not None)
        summary: dict[str, Any] = {
            "variants_with_price": len(values),
            "min": values[0] if values else None,
            "median": statistics.median(values) if values else None,
            "max": values[-1] if values else None,
        }
        if len(values) >= 4:
            q1 = _quantile(values, 0.25)
            q3 = _quantile(values, 0.75)
            iqr = q3 - q1
            low = q1 - 1.5 * iqr
            high = q3 + 1.5 * iqr
            summary["outlier_bounds"] = [round(low, 2), round(high, 2)]
            for variant in items:
                price = float(variant.price)  # type: ignore[arg-type]
                if price < low or price > high:
                    outliers.append(
                        {
                            "category": category,
                            "variant_id": variant.id,
                            "external_variant_key": variant.external_variant_key,
                            "price": str(variant.price),
                            "bounds": [round(low, 2), round(high, 2)],
                        }
                    )
        category_summary[category] = summary

    return {
        "zero": zero,
        "negative": negative,
        "missing": missing,
        "outliers": outliers,
        "by_category": category_summary,
    }


def _catalog_shape(session: Session) -> dict[str, Any]:
    products = session.scalars(select(Product)).all()
    variants = session.scalars(select(ProductVariant)).all()

    active_by_product = Counter(
        variant.product_id for variant in variants if variant.is_active
    )
    products_without_active_variant = [
        {
            "product_id": product.id,
            "external_product_key": product.external_product_key,
            "name": product.name,
        }
        for product in products
        if active_by_product.get(product.id, 0) == 0
    ]

    variants_without_url = [
        {
            "variant_id": variant.id,
            "external_variant_key": variant.external_variant_key,
            "product_id": variant.product_id,
        }
        for variant in variants
        if not variant.product_url
    ]

    subtypes: Counter[str] = Counter()
    for product in products:
        for subtype in product.subtypes or ():
            subtypes[str(subtype)] += 1

    db_categories = {
        product.category_key for product in products if product.is_active
    }
    db_brands = {product.brand_key for product in products if product.is_active}
    configured_categories = set(load_categories().by_key)
    configured_brands = set(load_brand_aliases().by_key)

    # Source brands that the alias file does not list are not errors: the
    # importer derives their key from the name. They are reported so the two
    # counts are not read as "37 of 35".
    db_brands_not_configured = sorted(db_brands - configured_brands)
    configured_brands_not_in_db = sorted(configured_brands - db_brands)

    return {
        "products_without_active_variant": products_without_active_variant,
        "variants_without_url": variants_without_url,
        "subtype_distribution": dict(
            sorted(subtypes.items(), key=lambda item: (-item[1], item[0]))
        ),
        "products_without_subtype": sum(
            1 for product in products if not (product.subtypes or ())
        ),
        "categories_without_active_products": sorted(
            configured_categories - db_categories
        ),
        "brands_without_active_products": sorted(
            configured_brands - db_brands
        ),
        "db_brands_not_configured": db_brands_not_configured,
        "configured_brands_not_in_db": configured_brands_not_in_db,
        "db_category_count": len(db_categories),
        "db_brand_count": len(db_brands),
        "configured_category_count": len(configured_categories),
        "configured_brand_count": len(configured_brands),
    }


def _missing_field_counts(session: Session) -> dict[str, int]:
    variants = session.scalars(select(ProductVariant)).all()
    fields = (
        "size_label",
        "servings",
        "price",
        "description",
        "ingredients",
        "specifications",
        "suitable_for",
        "warnings",
        "product_url",
        "flavors",
    )
    return {
        field: sum(
            1 for variant in variants if getattr(variant, field) in (None, "", [])
        )
        for field in fields
    }


def _data_gap_rows(session: Session) -> list[dict[str, Any]]:
    products = {
        product.id: product for product in session.scalars(select(Product))
    }
    rows: list[dict[str, Any]] = []
    for variant in session.scalars(
        select(ProductVariant).order_by(ProductVariant.id)
    ):
        product = products.get(variant.product_id)
        rows.append(
            {
                "variant_id": variant.id,
                "product_id": variant.product_id,
                "product_name": product.name if product else "",
                "brand": product.brand if product else "",
                "external_variant_key": variant.external_variant_key,
                "product_url": variant.product_url or "",
                "missing_ingredients": int(not variant.ingredients),
                "missing_servings": int(variant.servings is None),
                "missing_size_label": int(not variant.size_label),
                "missing_price": int(variant.price is None),
                "missing_suitable_for": int(not variant.suitable_for),
                "missing_warnings": int(not variant.warnings),
                "missing_description": int(not variant.description),
                "missing_specifications": int(not variant.specifications),
                "missing_flavors": int(not (variant.flavors or [])),
            }
        )
    return rows


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _render_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("Data health check (read-only)")
    lines.append(f"generated: {report['generated_at']}")
    lines.append(f"database: {report['database']}")
    lines.append("")
    lines.append("== Row counts ==")
    for table, count in report["row_counts"].items():
        lines.append(f"  {table}: {count}")
    lines.append("")
    lines.append("== Integrity ==")
    if report["integrity_problems"]:
        for problem in report["integrity_problems"]:
            lines.append(
                f"  ERROR {problem['kind']} on {problem['table']}: "
                f"{problem['detail']} ({problem['count']})"
            )
    else:
        lines.append("  no orphans, duplicate keys or broken foreign keys")
    if report["foreign_key_check"]:
        lines.append(
            f"  SQLite foreign_key_check rows: {len(report['foreign_key_check'])}"
        )
    lines.append("")
    lines.append("== NULL rates (only columns with NULLs) ==")
    for table, columns in report["null_rates"].items():
        nulls = {
            name: value
            for name, value in columns.items()
            if value["nulls"]
        }
        if not nulls:
            continue
        lines.append(f"  {table}:")
        for name, value in nulls.items():
            lines.append(
                f"    {name}: {value['nulls']}/{value['total']} "
                f"({value['rate']:.1%})"
            )
    lines.append("")
    lines.append("== Placeholders ==")
    lines.append(
        f"  exact placeholder cells: {len(report['placeholder_cells'])}"
    )
    for hit in report["placeholder_cells"][:10]:
        lines.append(
            f"    {hit['table']}#{hit['id']}.{hit['column']} = {hit['value']!r}"
        )
    lines.append(
        f"  placeholder substrings: {len(report['placeholder_substrings'])}"
    )
    for hit in report["placeholder_substrings"][:10]:
        lines.append(
            f"    {hit['table']}#{hit['id']}.{hit['column']} "
            f"contains {hit['marker']!r}"
        )
    lines.append("")
    lines.append("== Catalog shape ==")
    shape = report["catalog_shape"]
    lines.append(
        f"  active categories: {shape['db_category_count']}/"
        f"{shape['configured_category_count']}; "
        f"active brands: {shape['db_brand_count']}/"
        f"{shape['configured_brand_count']}"
    )
    lines.append(
        f"  categories with no active products: "
        f"{shape['categories_without_active_products'] or 'none'}"
    )
    lines.append(
        f"  brands with no active products: "
        f"{shape['brands_without_active_products'] or 'none'}"
    )
    if shape["db_brands_not_configured"]:
        lines.append(
            f"  source brands missing from the alias file (informational): "
            f"{shape['db_brands_not_configured']}"
        )
    if shape["configured_brands_not_in_db"]:
        lines.append(
            f"  configured brands with no products at all: "
            f"{shape['configured_brands_not_in_db']}"
        )
    lines.append(
        f"  products with no active variant: "
        f"{len(shape['products_without_active_variant'])}"
    )
    lines.append(
        f"  variants with no URL: {len(shape['variants_without_url'])}"
    )
    lines.append(
        f"  products with no subtype: {shape['products_without_subtype']}"
    )
    lines.append("  subtype distribution:")
    for subtype, count in shape["subtype_distribution"].items():
        lines.append(f"    {subtype}: {count}")
    lines.append("")
    lines.append("== Missing fields per variant ==")
    for field, count in report["missing_fields"].items():
        lines.append(f"  {field}: {count}")
    lines.append(
        "  nutrition values: not in the schema (SID 6.1), so not measured"
    )
    lines.append("")
    lines.append("== Prices ==")
    prices = report["prices"]
    lines.append(f"  zero: {len(prices['zero'])}")
    lines.append(f"  negative: {len(prices['negative'])}")
    lines.append(f"  missing: {len(prices['missing'])}")
    for key in prices["missing"]:
        lines.append(f"    missing price: {key}")
    for category, summary in prices["by_category"].items():
        bounds = summary.get("outlier_bounds")
        bounds_text = (
            f" outlier_bounds={bounds}" if bounds is not None else ""
        )
        lines.append(
            f"  {category}: n={summary['variants_with_price']} "
            f"min={summary['min']} median={summary['median']} "
            f"max={summary['max']}{bounds_text}"
        )
    if prices["outliers"]:
        lines.append("  outliers:")
        for item in prices["outliers"]:
            lines.append(
                f"    {item['category']} {item['external_variant_key']} "
                f"price={item['price']} bounds={item['bounds']}"
            )
    lines.append("")
    lines.append("== Free-sample markers ==")
    lines.append(f"  variants: {len(report['sample_markers'])}")
    for hit in report["sample_markers"]:
        lines.append(
            f"    variant {hit['variant_id']} ({hit['external_variant_key']})"
        )
    lines.append("")
    lines.append("== Files ==")
    lines.append(f"  text: {report['files']['text']}")
    lines.append(f"  json: {report['files']['json']}")
    lines.append(f"  gaps: {report['files']['gaps_csv']}")
    lines.append("")
    return "\n".join(lines)


def build_report(session: Session, engine: Engine) -> dict[str, Any]:
    integrity = _orphans(session) + _duplicates(session)
    foreign_key_check = _foreign_key_check(engine)
    if foreign_key_check:
        integrity.append(
            IntegrityProblem(
                kind="foreign_key_check",
                table="*",
                detail="PRAGMA foreign_key_check returned rows",
                count=len(foreign_key_check),
            )
        )

    placeholder_cells, placeholder_substrings = _placeholder_report(session)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "database": str(engine.url),
        "row_counts": _row_counts(session),
        "integrity_problems": [problem.to_dict() for problem in integrity],
        "foreign_key_check": foreign_key_check,
        "null_rates": _null_rates(session),
        "placeholder_cells": placeholder_cells,
        "placeholder_substrings": placeholder_substrings,
        "catalog_shape": _catalog_shape(session),
        "missing_fields": _missing_field_counts(session),
        "prices": _price_report(session),
        "sample_markers": _sample_markers(session),
    }


def _database_exists(engine: Engine) -> bool:
    if engine.dialect.name != "sqlite":
        return True
    database = make_url(str(engine.url)).database
    if not database or database == ":memory:":
        return True
    return Path(database).exists()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only database and catalog health check."
    )
    parser.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR))
    parser.add_argument("--gaps-csv", default=str(DEFAULT_GAPS_CSV))
    args = parser.parse_args(argv)

    engine = get_engine()
    if not _database_exists(engine):
        print(
            f"database not found: {engine.url}\n"
            "Run `alembic upgrade head` and `python -m backend.scripts.seed_data`.",
            file=sys.stderr,
        )
        return 2

    factory = get_session_factory(engine)
    with factory() as session:
        report = build_report(session, engine)
        gap_rows = _data_gap_rows(session)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    text_path = report_dir / f"check_data_{stamp}.txt"
    json_path = report_dir / f"check_data_{stamp}.json"
    gaps_path = Path(args.gaps_csv)
    _write_csv(gaps_path, gap_rows)

    report["files"] = {
        "text": str(text_path),
        "json": str(json_path),
        "gaps_csv": str(gaps_path),
    }
    text = _render_text(report)
    text_path.write_text(text, encoding="utf-8")
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=_json_value),
        encoding="utf-8",
    )

    print(text)
    return 1 if report["integrity_problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
