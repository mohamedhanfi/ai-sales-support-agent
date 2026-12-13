"""Import policies and FAQs into the database (SID 5.5 / 6.3).

The importer reads the approved structured files in ``Data/source`` and upserts
them. Placeholder values are nulled, whitespace is normalized, and the
context-size cap is enforced. Records that are no longer in the files are
retired (deactivated) so the files stay the single source of truth, and a
renamed title or reworded question never leaves a stale answer active. It
refuses to run when ``KNOWLEDGE_CONTEXT_MAX_CHARS`` is missing and refuses to
write when the active knowledge block is larger than that cap. The repository is
private, so the approved source files are tracked; raw exports and backups stay
untracked under ``Data/private``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.ingestion.values import is_placeholder
from database.models import Faq, StorePolicy

POLICY_TYPES = frozenset({"shipping", "return", "exchange", "general"})
_BLANK_LINES_RE = re.compile(r"\n{3,}")


class KnowledgeImportError(RuntimeError):
    """Raised when the source knowledge files are invalid or too large."""


@dataclass(frozen=True)
class KnowledgeIssue:
    record: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"record": self.record, "message": self.message}


@dataclass
class KnowledgeTotals:
    policies_imported: int = 0
    policies_updated: int = 0
    policies_unchanged: int = 0
    policies_retired: int = 0
    faqs_imported: int = 0
    faqs_updated: int = 0
    faqs_unchanged: int = 0
    faqs_retired: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "policies_imported": self.policies_imported,
            "policies_updated": self.policies_updated,
            "policies_unchanged": self.policies_unchanged,
            "policies_retired": self.policies_retired,
            "faqs_imported": self.faqs_imported,
            "faqs_updated": self.faqs_updated,
            "faqs_unchanged": self.faqs_unchanged,
            "faqs_retired": self.faqs_retired,
        }


@dataclass
class KnowledgeReport:
    policies_path: str | None
    faqs_path: str | None
    dry_run: bool
    total_chars: int
    max_chars: int
    totals: KnowledgeTotals = field(default_factory=KnowledgeTotals)
    issues: list[KnowledgeIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "policies_path": self.policies_path,
            "faqs_path": self.faqs_path,
            "dry_run": self.dry_run,
            "total_chars": self.total_chars,
            "max_chars": self.max_chars,
            "totals": self.totals.to_dict(),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _records(data: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(data, dict) and isinstance(data.get(key), list):
        return [item for item in data[key] if isinstance(item, dict)]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    raise KnowledgeImportError(f"expected a '{key}' list")


def load_policies(path: Path | str) -> list[dict[str, Any]]:
    return _records(_read_json(Path(path)), "policies")


def load_faqs(path: Path | str) -> list[dict[str, Any]]:
    return _records(_read_json(Path(path)), "faqs")


def _text(record: dict[str, Any], field_name: str) -> str:
    value = record.get(field_name)
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = _BLANK_LINES_RE.sub("\n\n", text).strip()
    return "" if is_placeholder(text) else text


def context_size(
    policies: list[dict[str, Any]],
    faqs: list[dict[str, Any]],
) -> int:
    """Size of the knowledge block: policy titles/content plus FAQ Q/A."""

    return sum(
        len(str(policy.get("title") or "")) + len(str(policy.get("content") or ""))
        for policy in policies
    ) + sum(
        len(str(faq.get("question") or "")) + len(str(faq.get("answer") or ""))
        for faq in faqs
    )


def validate_knowledge(
    policies: list[dict[str, Any]],
    faqs: list[dict[str, Any]],
) -> tuple[int, list[KnowledgeIssue]]:
    """Validate records and return ``(context_size, issues)``."""

    issues: list[KnowledgeIssue] = []
    seen_policies: set[tuple[str, str]] = set()
    seen_questions: set[str] = set()

    normalized_policies: list[dict[str, Any]] = []
    for index, policy in enumerate(policies, start=1):
        policy_type = _text(policy, "policy_type").lower()
        title = _text(policy, "title")
        content = _text(policy, "content")
        label = f"policy[{index}]"
        if policy_type not in POLICY_TYPES:
            issues.append(
                KnowledgeIssue(label, f"invalid policy_type {policy_type!r}")
            )
        if not title:
            issues.append(KnowledgeIssue(label, "missing title"))
        if not content:
            issues.append(KnowledgeIssue(label, "missing content"))
        key = (policy_type, title)
        if key in seen_policies:
            issues.append(KnowledgeIssue(label, "duplicate policy in file"))
        seen_policies.add(key)
        normalized_policies.append(
            {"policy_type": policy_type, "title": title, "content": content}
        )

    normalized_faqs: list[dict[str, Any]] = []
    for index, faq in enumerate(faqs, start=1):
        question = _text(faq, "question")
        answer = _text(faq, "answer")
        category = _text(faq, "category") or None
        label = f"faq[{index}]"
        if not question:
            issues.append(KnowledgeIssue(label, "missing question"))
        if not answer:
            issues.append(KnowledgeIssue(label, "missing answer"))
        if question in seen_questions:
            issues.append(KnowledgeIssue(label, "duplicate question in file"))
        seen_questions.add(question)
        normalized_faqs.append(
            {"question": question, "answer": answer, "category": category}
        )

    if not normalized_policies and not normalized_faqs:
        issues.append(KnowledgeIssue("knowledge", "no records found"))

    total = context_size(normalized_policies, normalized_faqs)
    return total, issues


def import_knowledge(
    session: Session,
    policies: list[dict[str, Any]],
    faqs: list[dict[str, Any]],
    *,
    max_chars: int | None,
    dry_run: bool = False,
    retire_policies: bool = False,
    retire_faqs: bool = False,
) -> KnowledgeReport:
    """Validate and upsert policies/FAQs. The caller owns the transaction.

    ``retire_policies`` / ``retire_faqs`` deactivate records that are active in
    the database but no longer present in the source file. The files are the
    single source of truth, so a renamed title or reworded question must not
    leave a stale, still-active answer behind.
    """

    if max_chars is None or max_chars <= 0:
        raise KnowledgeImportError(
            "KNOWLEDGE_CONTEXT_MAX_CHARS is not set; refusing to import knowledge"
        )

    total, issues = validate_knowledge(policies, faqs)
    if issues:
        summary = "; ".join(f"{issue.record}: {issue.message}" for issue in issues)
        raise KnowledgeImportError(f"invalid knowledge files: {summary}")
    if total > max_chars:
        raise KnowledgeImportError(
            f"knowledge block is {total} chars, which exceeds "
            f"KNOWLEDGE_CONTEXT_MAX_CHARS={max_chars}"
        )

    report = KnowledgeReport(
        policies_path=None,
        faqs_path=None,
        dry_run=dry_run,
        total_chars=total,
        max_chars=max_chars,
    )

    for policy in policies:
        policy_type = _text(policy, "policy_type").lower()
        title = _text(policy, "title")
        content = _text(policy, "content")
        existing = session.scalar(
            select(StorePolicy).where(
                StorePolicy.policy_type == policy_type,
                StorePolicy.title == title,
            )
        )
        if existing is None:
            report.totals.policies_imported += 1
            if not dry_run:
                session.add(
                    StorePolicy(
                        policy_type=policy_type,
                        title=title,
                        content=content,
                        is_active=True,
                    )
                )
        elif existing.content == content and existing.is_active:
            report.totals.policies_unchanged += 1
        else:
            report.totals.policies_updated += 1
            if not dry_run:
                existing.content = content
                existing.is_active = True

    for faq in faqs:
        question = _text(faq, "question")
        answer = _text(faq, "answer")
        category = _text(faq, "category") or None
        existing = session.scalar(select(Faq).where(Faq.question == question))
        if existing is None:
            report.totals.faqs_imported += 1
            if not dry_run:
                session.add(
                    Faq(
                        question=question,
                        answer=answer,
                        category=category,
                        is_active=True,
                    )
                )
        elif (
            existing.answer == answer
            and existing.category == category
            and existing.is_active
        ):
            report.totals.faqs_unchanged += 1
        else:
            report.totals.faqs_updated += 1
            if not dry_run:
                existing.answer = answer
                existing.category = category
                existing.is_active = True

    if retire_policies:
        keep = {(_text(p, "policy_type").lower(), _text(p, "title")) for p in policies}
        for stale in session.scalars(
            select(StorePolicy).where(StorePolicy.is_active.is_(True))
        ).all():
            if (stale.policy_type, stale.title) in keep:
                continue
            report.totals.policies_retired += 1
            if not dry_run:
                stale.is_active = False

    if retire_faqs:
        keep_questions = {_text(f, "question") for f in faqs}
        for stale in session.scalars(
            select(Faq).where(Faq.is_active.is_(True))
        ).all():
            if stale.question in keep_questions:
                continue
            report.totals.faqs_retired += 1
            if not dry_run:
                stale.is_active = False

    return report


def import_knowledge_files(
    session: Session,
    *,
    policies_path: Path | str | None,
    faqs_path: Path | str | None,
    max_chars: int | None,
    dry_run: bool = False,
) -> KnowledgeReport:
    if policies_path is None and faqs_path is None:
        raise KnowledgeImportError("provide at least one knowledge file")

    policies = load_policies(policies_path) if policies_path else []
    faqs = load_faqs(faqs_path) if faqs_path else []
    report = import_knowledge(
        session,
        policies,
        faqs,
        max_chars=max_chars,
        dry_run=dry_run,
        retire_policies=policies_path is not None,
        retire_faqs=faqs_path is not None,
    )
    report.policies_path = str(policies_path) if policies_path else None
    report.faqs_path = str(faqs_path) if faqs_path else None
    return report


def report_as_text(report: KnowledgeReport) -> str:
    totals = report.totals
    lines = [
        f"Knowledge import report (dry_run={report.dry_run})",
        f"policies: {report.policies_path or '-'}",
        f"faqs: {report.faqs_path or '-'}",
        f"context chars: {report.total_chars}/{report.max_chars}",
        "",
        f"policies imported={totals.policies_imported} "
        f"updated={totals.policies_updated} "
        f"unchanged={totals.policies_unchanged} "
        f"retired={totals.policies_retired}",
        f"faqs imported={totals.faqs_imported} "
        f"updated={totals.faqs_updated} "
        f"unchanged={totals.faqs_unchanged} "
        f"retired={totals.faqs_retired}",
    ]
    if report.issues:
        lines.append("")
        lines.append("Issues:")
        for issue in report.issues:
            lines.append(f"  {issue.record}: {issue.message}")
    return "\n".join(lines) + "\n"


__all__ = [
    "KnowledgeImportError",
    "KnowledgeIssue",
    "KnowledgeReport",
    "KnowledgeTotals",
    "POLICY_TYPES",
    "import_knowledge",
    "import_knowledge_files",
    "load_faqs",
    "load_policies",
    "report_as_text",
    "validate_knowledge",
]
