"""Import the product catalog (SID 6.3).

Usage (from the repository root)::

    python -m backend.scripts.import_products
    python -m backend.scripts.import_products --source Data/source/ZeroFat_Main_Products.xlsx
    python -m backend.scripts.import_products --base fixtures/products.json

The default source is the approved ``Main Products`` workbook under
``Data/source``. Passing ``--base`` keeps the older JSON/CSV path for synthetic
fixtures. The script writes an import report under ``Data/work/reports`` and,
for the workbook, refreshes ``Data/clean/products_clean.json`` and
``Data/clean/cleaning_report.md``.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from backend.ingestion.product_importer import (
    import_products,
    report_as_text,
    write_report,
)
from database.session import session_scope

DEFAULT_SOURCE = Path("Data/source/ZeroFat_Main_Products.xlsx")
DEFAULT_CLEAN_JSON = Path("Data/clean/products_clean.json")
DEFAULT_CLEANING_REPORT = Path("Data/clean/cleaning_report.md")
DEFAULT_REPORT_DIR = Path("Data/work/reports")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import products into the database.")
    parser.add_argument(
        "--source",
        "--base",
        dest="source",
        default=str(DEFAULT_SOURCE),
        help="approved XLSX workbook, or a JSON/CSV fixture",
    )
    parser.add_argument("--overlay", help="optional curated XLSX overlay (JSON/CSV only)")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="delete existing products/variants before importing",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="validate without writing rows"
    )
    parser.add_argument(
        "--clean-json",
        default=str(DEFAULT_CLEAN_JSON),
        help="clean catalog output for workbook sources",
    )
    parser.add_argument(
        "--cleaning-report",
        default=str(DEFAULT_CLEANING_REPORT),
        help="cleaning report output for workbook sources",
    )
    parser.add_argument(
        "--no-clean", action="store_true", help="do not write Data/clean outputs"
    )
    parser.add_argument(
        "--report-dir",
        default=str(DEFAULT_REPORT_DIR),
        help="directory for the JSON/text import report",
    )
    parser.add_argument(
        "--no-report", action="store_true", help="do not write a report file"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    is_workbook = Path(args.source).suffix.lower() in {".xlsx", ".xlsm"}
    write_clean = is_workbook and not args.no_clean

    with session_scope() as session:
        report = import_products(
            session,
            args.source,
            overlay_path=args.overlay,
            dry_run=args.dry_run,
            replace=args.replace,
            clean_json_path=args.clean_json if write_clean else None,
            cleaning_report_path=args.cleaning_report if write_clean else None,
        )

    print(report_as_text(report), end="")

    if not args.no_report:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_dir = Path(args.report_dir)
        write_report(
            report,
            report_dir / f"products_import_{stamp}.json",
            report_dir / f"products_import_{stamp}.txt",
        )
        print(f"report written to {report_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
