import json
from pathlib import Path

import pytest

from backend.ingestion.knowledge_importer import (
    KnowledgeImportError,
    import_knowledge,
    import_knowledge_files,
    load_faqs,
    load_policies,
    validate_knowledge,
)
from database.models import Faq, StorePolicy


def _policies():
    return [
        {"policy_type": "shipping", "title": "Shipping", "content": "Ships in 3 days."},
        {"policy_type": "return", "title": "Returns", "content": "Return in 14 days."},
    ]


def _faqs():
    return [
        {"question": "How long?", "answer": "3 days.", "category": "shipping"},
        {"question": "Can I return?", "answer": "Yes.", "category": "return"},
    ]


def test_import_valid_knowledge(session) -> None:
    report = import_knowledge(
        session, _policies(), _faqs(), max_chars=10_000
    )
    session.commit()

    assert report.totals.policies_imported == 2
    assert report.totals.faqs_imported == 2
    assert session.query(StorePolicy).count() == 2
    assert session.query(Faq).count() == 2


def test_missing_cap_fails_loudly(session) -> None:
    with pytest.raises(KnowledgeImportError, match="not set"):
        import_knowledge(session, _policies(), _faqs(), max_chars=None)


def test_cap_is_enforced(session) -> None:
    with pytest.raises(KnowledgeImportError, match="exceeds"):
        import_knowledge(session, _policies(), _faqs(), max_chars=5)
    assert session.query(StorePolicy).count() == 0


def test_invalid_policy_type_is_rejected(session) -> None:
    policies = [{"policy_type": "warranty", "title": "W", "content": "x"}]
    with pytest.raises(KnowledgeImportError, match="invalid policy_type"):
        import_knowledge(session, policies, [], max_chars=10_000)


def test_duplicate_policy_is_rejected(session) -> None:
    policies = _policies() + [_policies()[0]]
    with pytest.raises(KnowledgeImportError, match="duplicate policy"):
        import_knowledge(session, policies, [], max_chars=10_000)


def test_duplicate_question_is_rejected(session) -> None:
    faqs = _faqs() + [_faqs()[0]]
    with pytest.raises(KnowledgeImportError, match="duplicate question"):
        import_knowledge(session, [], faqs, max_chars=10_000)


def test_second_import_is_unchanged_then_updates(session) -> None:
    import_knowledge(session, _policies(), _faqs(), max_chars=10_000)
    session.commit()

    second = import_knowledge(session, _policies(), _faqs(), max_chars=10_000)
    session.commit()
    assert second.totals.policies_unchanged == 2
    assert second.totals.faqs_unchanged == 2

    changed = [dict(_policies()[0], content="Ships in 5 days.")]
    third = import_knowledge(session, changed, [], max_chars=10_000)
    session.commit()
    assert third.totals.policies_updated == 1
    stored = session.query(StorePolicy).filter_by(policy_type="shipping").one()
    assert stored.content == "Ships in 5 days."


def test_renamed_record_retires_the_old_one(session) -> None:
    import_knowledge(
        session,
        _policies(),
        _faqs(),
        max_chars=10_000,
        retire_policies=True,
        retire_faqs=True,
    )
    session.commit()

    renamed = [
        {"policy_type": "shipping", "title": "Shipping 2", "content": "Ships in 4 days."}
    ]
    report = import_knowledge(
        session,
        renamed,
        [{"question": "How long?", "answer": "4 days.", "category": "shipping"}],
        max_chars=10_000,
        retire_policies=True,
        retire_faqs=True,
    )
    session.commit()

    assert report.totals.policies_imported == 1
    assert report.totals.policies_retired == 2
    assert report.totals.faqs_retired == 1
    active = session.query(StorePolicy).filter_by(is_active=True).all()
    assert [(row.policy_type, row.title) for row in active] == [
        ("shipping", "Shipping 2")
    ]
    assert session.query(StorePolicy).filter_by(is_active=False).count() == 2


def test_validate_reports_missing_fields() -> None:
    total, issues = validate_knowledge(
        [{"policy_type": "shipping", "title": "", "content": ""}],
        [{"question": "", "answer": ""}],
    )
    messages = {issue.message for issue in issues}
    assert "missing title" in messages
    assert "missing content" in messages
    assert "missing question" in messages
    assert "missing answer" in messages
    assert total == 0


def test_import_files_reads_demo_shapes(session, tmp_path: Path) -> None:
    policies_path = tmp_path / "policies.json"
    faqs_path = tmp_path / "faqs.json"
    policies_path.write_text(
        json.dumps({"policies": _policies()}, ensure_ascii=False),
        encoding="utf-8",
    )
    faqs_path.write_text(
        json.dumps({"faqs": _faqs()}, ensure_ascii=False),
        encoding="utf-8",
    )

    assert len(load_policies(policies_path)) == 2
    assert len(load_faqs(faqs_path)) == 2

    report = import_knowledge_files(
        session,
        policies_path=policies_path,
        faqs_path=faqs_path,
        max_chars=10_000,
    )
    assert report.totals.policies_imported == 2
    assert report.totals.faqs_imported == 2
    assert str(policies_path) == report.policies_path


def test_import_files_requires_a_file(session) -> None:
    with pytest.raises(KnowledgeImportError):
        import_knowledge_files(
            session, policies_path=None, faqs_path=None, max_chars=10_000
        )
