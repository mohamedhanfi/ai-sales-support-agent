"""Seed the anonymized demo knowledge into the database.

Usage (from the repository root)::

    python -m backend.scripts.seed_demo_data

The script imports the committed files under ``Data/demo`` only. It never
invents products or policies and never reads ``Data/private``. Product data is
imported separately with ``backend.scripts.import_products``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from backend.core.config import settings
from backend.ingestion.knowledge_importer import (
    import_knowledge_files,
    report_as_text,
)
from database.session import session_scope

DEFAULT_POLICIES = Path("Data/demo/policies/policies.json")
DEFAULT_FAQS = Path("Data/demo/faqs/faqs.json")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seed demo knowledge from Data/demo.")
    parser.add_argument("--policies", default=str(DEFAULT_POLICIES))
    parser.add_argument("--faqs", default=str(DEFAULT_FAQS))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    with session_scope() as session:
        report = import_knowledge_files(
            session,
            policies_path=args.policies,
            faqs_path=args.faqs,
            max_chars=settings.knowledge_context_max_chars,
        )
    print(report_as_text(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
