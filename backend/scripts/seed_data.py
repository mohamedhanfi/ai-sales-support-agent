"""Seed the database from the real source files.

Usage (from the repository root)::

    python -m backend.scripts.seed_data
    python -m backend.scripts.seed_data --keep-products

By default the script rebuilds the catalog: it removes existing products and
variants, imports the approved ``Main Products`` workbook, refreshes the clean
<<<<<<< HEAD
catalog files, and imports the policies and FAQs from ``Data/source/``.
=======
catalog files under ``Data/clean/``, and imports the policies and FAQs from
``Data/source/``.
>>>>>>> 60b44864bd015d5fd76138d058efbc119eb605e6
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from backend.core.config import settings
from backend.ingestion.knowledge_importer import (
    import_knowledge_files,
    report_as_text as knowledge_report_as_text,
)
from backend.ingestion.product_importer import (
    import_products,
    report_as_text as product_report_as_text,
)
from database.session import session_scope

DEFAULT_SOURCE = Path("Data/source/main_products.xlsx")
DEFAULT_POLICIES = Path("Data/source/policies.json")
DEFAULT_FAQS = Path("Data/source/faqs.json")
<<<<<<< HEAD
DEFAULT_CLEAN_JSON = Path("Data/private/clean/products_clean.json")
DEFAULT_CLEANING_REPORT = Path("Data/private/clean/cleaning_report.md")
=======
DEFAULT_CLEAN_JSON = Path("Data/clean/products_clean.json")
DEFAULT_CLEANING_REPORT = Path("Data/clean/cleaning_report.md")
>>>>>>> 60b44864bd015d5fd76138d058efbc119eb605e6
DEFAULT_REPORT_DIR = Path("Data/work/reports")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Seed products and knowledge from Data/source."
    )
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--policies", default=str(DEFAULT_POLICIES))
    parser.add_argument("--faqs", default=str(DEFAULT_FAQS))
    parser.add_argument("--clean-json", default=str(DEFAULT_CLEAN_JSON))
    parser.add_argument("--cleaning-report", default=str(DEFAULT_CLEANING_REPORT))
    parser.add_argument(
        "--keep-products",
        action="store_true",
        help="upsert products instead of rebuilding the catalog",
    )
    parser.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    with session_scope() as session:
        product_report = import_products(
            session,
            args.source,
            replace=not args.keep_products,
            clean_json_path=args.clean_json,
            cleaning_report_path=args.cleaning_report,
        )
        knowledge_report = import_knowledge_files(
            session,
            policies_path=args.policies,
            faqs_path=args.faqs,
            max_chars=settings.knowledge_context_max_chars,
        )

    print(product_report_as_text(product_report), end="")
    print(knowledge_report_as_text(knowledge_report), end="")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / f"seed_data_{stamp}.json").write_text(
        json.dumps(
            {
                "products": product_report.to_dict(),
                "knowledge": knowledge_report.to_dict(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"seed report written to {report_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



