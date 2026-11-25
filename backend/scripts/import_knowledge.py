"""Import policies and FAQs and enforce the context cap (SID 5.5).

Usage (from the repository root)::

    python -m backend.scripts.import_knowledge [--dry-run]

The default source is ``Data/private/source/policies.json`` and
``Data/private/source/faqs.json``. ``KNOWLEDGE_CONTEXT_MAX_CHARS`` must be set in the
environment or ``.env``; the script fails loudly when it is missing or when the
knowledge block is too large.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from backend.core.config import settings
from backend.ingestion.knowledge_importer import (
    import_knowledge_files,
    report_as_text,
)
from database.session import session_scope

DEFAULT_POLICIES = Path("Data/private/source/policies.json")
DEFAULT_FAQS = Path("Data/private/source/faqs.json")
DEFAULT_REPORT_DIR = Path("Data/work/reports")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Import policies/FAQs into the database."
    )
    parser.add_argument("--policies", default=str(DEFAULT_POLICIES))
    parser.add_argument("--faqs", default=str(DEFAULT_FAQS))
    parser.add_argument(
        "--max-chars",
        type=int,
        default=None,
        help="override KNOWLEDGE_CONTEXT_MAX_CHARS",
    )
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
    max_chars = (
        args.max_chars
        if args.max_chars is not None
        else settings.knowledge_context_max_chars
    )

    with session_scope() as session:
        report = import_knowledge_files(
            session,
            policies_path=args.policies,
            faqs_path=args.faqs,
            max_chars=max_chars,
            dry_run=args.dry_run,
        )

    print(report_as_text(report), end="")

    if not args.no_report:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_dir = Path(args.report_dir)
        report_dir.mkdir(parents=True, exist_ok=True)
        json_path = report_dir / f"knowledge_import_{stamp}.json"
        text_path = report_dir / f"knowledge_import_{stamp}.txt"

        json_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        text_path.write_text(report_as_text(report), encoding="utf-8")
        print(f"report written to {report_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
