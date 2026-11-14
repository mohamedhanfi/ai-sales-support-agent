"""Prepare the committed policy and FAQ source files (SID 6.3).

The raw policy export stores each policy as a nested page object. The knowledge
importer consumes a simple ``{"policies": [...]}`` / ``{"faqs": [...]}`` shape,
so this script flattens the raw file once and writes the two files that live in
``Data/source``. It never calls an LLM and never invents text: titles, bodies,
questions and answers come from the source file.

Usage (from the repository root)::

    python -m backend.scripts.prepare_knowledge_source
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

DEFAULT_SOURCE = Path("Data/source/ZeroFat_Policies.json")
DEFAULT_POLICIES = Path("Data/source/policies.json")
DEFAULT_FAQS = Path("Data/source/faqs.json")

_POLICY_TYPES = {
    "shipping_policy": "shipping",
    "return_policy": "return",
    "exchange_policy": "exchange",
    "general_policy": "general",
}
_WHITESPACE_RE = re.compile(r"[ \t]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_body(value: object) -> str:
    """Collapse page-copy whitespace without changing the meaning."""

    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_WHITESPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def build_records(source: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    raw_policies = source.get("policies")
    if not isinstance(raw_policies, dict):
        raise ValueError("source file has no 'policies' object")

    policies: list[dict[str, str]] = []
    faqs: list[dict[str, str]] = []
    seen_questions: set[str] = set()

    for key, raw in raw_policies.items():
        policy_type = _POLICY_TYPES.get(str(key))
        if policy_type is None or not isinstance(raw, dict):
            continue

        title = clean_body(raw.get("title"))
        body = clean_body(raw.get("full_text"))
        if not title or not body:
            raise ValueError(f"policy {key!r} is missing a title or body")
        policies.append(
            {"policy_type": policy_type, "title": title, "content": body}
        )

        for item in raw.get("faq") or []:
            if not isinstance(item, dict):
                continue
            question = clean_body(item.get("question"))
            answer = clean_body(item.get("answer"))
            if not question or not answer:
                continue
            if question in seen_questions:
                continue
            seen_questions.add(question)
            faqs.append(
                {"question": question, "answer": answer, "category": policy_type}
            )

    if not policies:
        raise ValueError("no supported policies found in the source file")
    return policies, faqs


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Flatten the raw policy export into importer-ready files."
    )
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--policies", default=str(DEFAULT_POLICIES))
    parser.add_argument("--faqs", default=str(DEFAULT_FAQS))
    args = parser.parse_args(argv)

    source = json.loads(Path(args.source).read_text(encoding="utf-8"))
    policies, faqs = build_records(source)
    write_json(Path(args.policies), {"policies": policies})
    write_json(Path(args.faqs), {"faqs": faqs})
    print(f"policies={len(policies)} faqs={len(faqs)}")
    print(f"written: {args.policies}, {args.faqs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
