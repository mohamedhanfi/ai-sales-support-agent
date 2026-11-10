"""Import the product catalog (SID 6.3).

Usage (from the repository root)::

    python -m backend.scripts.import_products --base PATH [--overlay PATH]

``--base`` must be the JSON export (the base catalog). ``--overlay`` is the
optional curated spreadsheet joined on the product URL. The script never
hardcodes a real file name, so the store's file names stay out of Git.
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

DEFAULT_REPORT_DIR = Path("Data/private/reports")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import products into the database.")
    parser.add_argument("--base", required=True, help="JSON base catalog file")
    parser.add_argument("--overlay", help="optional curated XLSX overlay file")
    parser.add_argument(
        "--dry-run", action="store_true", help="validate without writing rows"
    )
    parser.add_argument(
        "--report-dir",
        default=str(DEFAULT_REPORT_DIR),
        help="directory for the JSON/text report",
    )
    parser.add_argument(
        "--no-report", action="store_true", help="do not write a report file"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    with session_scope() as session:
        report = import_products(
            session,
            args.base,
            overlay_path=args.overlay,
            dry_run=args.dry_run,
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
