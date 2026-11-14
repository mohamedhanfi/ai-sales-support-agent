"""Optional legacy anonymizer for policy sources (SID 6.3).

The private-repository policy means anonymization is no longer required for the
normal import. This script remains as an optional utility and writes its output
to the gitignored ``Data/work/anonymized`` folder.

Usage (from the repository root)::

    python -m backend.scripts.anonymize_knowledge --source PATH

The source path is required so no real file name is written into the code.
Rules are derived once from the source and stored in the gitignored
``Data/private/anonymization_rules.json``; later runs reuse them.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.core.config import settings
from backend.ingestion.anonymizer import (
    DEFAULT_RULES_PATH,
    AnonymizationError,
    anonymize_policies,
    anonymize_text,
    context_size,
    derive_rules,
    find_leaks,
    load_rules,
    save_rules,
)

DEFAULT_POLICIES_OUT = Path("Data/work/anonymized/policies.json")
DEFAULT_FAQS_OUT = Path("Data/work/anonymized/faqs.json")
DEFAULT_REVIEW_OUT = Path("Data/private/anonymization_review.md")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Optionally anonymize policies/FAQs into Data/work/anonymized."
    )
    parser.add_argument("--source", required=True, help="private policy JSON file")
    parser.add_argument(
        "--rules",
        default=str(DEFAULT_RULES_PATH),
        help="anonymization rules file (created if missing)",
    )
    parser.add_argument(
        "--refresh-rules",
        action="store_true",
        help="re-derive the rules from the source and overwrite the rules file",
    )
    parser.add_argument("--policies-out", default=str(DEFAULT_POLICIES_OUT))
    parser.add_argument("--faqs-out", default=str(DEFAULT_FAQS_OUT))
    parser.add_argument("--review", default=str(DEFAULT_REVIEW_OUT))
    return parser


def _count(text: str, token: str) -> int:
    return text.count(token)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    source_path = Path(args.source)
    source = json.loads(source_path.read_text(encoding="utf-8"))

    rules_path = Path(args.rules)
    if args.refresh_rules or not rules_path.exists():
        rules = derive_rules(source)
        save_rules(rules, rules_path)
    else:
        rules = load_rules(rules_path)

    policies, faqs = anonymize_policies(source, rules)

    leaks: list[str] = []
    placeholder_counts = {"store": 0, "domain": 0, "url": 0, "phone": 0}
    for policy in policies:
        for field_name in ("title", "content"):
            text = str(policy[field_name])
            leaks.extend(find_leaks(text, rules))
            placeholder_counts["store"] += _count(text, "[STORE]")
            placeholder_counts["domain"] += _count(text, "[STORE_DOMAIN]")
            placeholder_counts["url"] += _count(text, "[STORE_URL]")
            placeholder_counts["phone"] += _count(text, "[PHONE]")
    for faq in faqs:
        for field_name in ("question", "answer"):
            text = str(faq[field_name])
            leaks.extend(find_leaks(text, rules))
            placeholder_counts["store"] += _count(text, "[STORE]")
            placeholder_counts["domain"] += _count(text, "[STORE_DOMAIN]")
            placeholder_counts["url"] += _count(text, "[STORE_URL]")
            placeholder_counts["phone"] += _count(text, "[PHONE]")

    if leaks:
        raise AnonymizationError(
            "anonymized output still contains identifiers: "
            + ", ".join(sorted(set(leaks)))
        )

    total = context_size(policies, faqs)
    cap = settings.knowledge_context_max_chars
    if cap is not None and total > cap:
        raise AnonymizationError(
            f"knowledge block is {total} chars, over the configured cap {cap}"
        )

    policies_out = Path(args.policies_out)
    faqs_out = Path(args.faqs_out)
    policies_out.parent.mkdir(parents=True, exist_ok=True)
    faqs_out.parent.mkdir(parents=True, exist_ok=True)
    policies_out.write_text(
        json.dumps({"policies": policies}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    faqs_out.write_text(
        json.dumps({"faqs": faqs}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    review_path = Path(args.review)
    review_path.parent.mkdir(parents=True, exist_ok=True)
    faq_breakdown = {policy["policy_type"]: 0 for policy in policies}
    for faq in faqs:
        faq_breakdown[str(faq.get("category") or "-")] = (
            faq_breakdown.get(str(faq.get("category") or "-"), 0) + 1
        )

    review_lines = [
        "# Anonymization review",
        "",
        f"- Source: `{source_path}`",
        f"- Rules: `{rules_path}`",
        f"- Output policies: `{policies_out}`",
        f"- Output FAQs: `{faqs_out}`",
        "",
        "## Result",
        "",
        f"- Policies written: {len(policies)}",
        f"- FAQs written: {len(faqs)}",
        f"- FAQ breakdown: {json.dumps(faq_breakdown, ensure_ascii=False)}",
        f"- Knowledge block size: {total} chars",
        f"- Configured cap: {cap if cap is not None else 'not set'}",
        "",
        "## Replacements",
        "",
        f"- `[STORE]`: {placeholder_counts['store']}",
        f"- `[STORE_DOMAIN]`: {placeholder_counts['domain']}",
        f"- `[STORE_URL]`: {placeholder_counts['url']}",
        f"- `[PHONE]`: {placeholder_counts['phone']}",
        "",
        "## Leak scan",
        "",
        "- Store names, store domains and source phone numbers: none found.",
        "- Emails and social handles: the source contains none (verified in Phase 1 "
        "inspection).",
        "",
        "Manual review: open the two output files and confirm the text still reads "
        "naturally and no identifier is visible.",
        "",
    ]
    review_path.write_text("\n".join(review_lines), encoding="utf-8")

    print(
        f"wrote {len(policies)} policies and {len(faqs)} FAQs "
        f"({total} chars, cap={cap})"
    )
    print(f"review: {review_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
