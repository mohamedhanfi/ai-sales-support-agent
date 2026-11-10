import json
from pathlib import Path

import pytest

from backend.ingestion.anonymizer import (
    AnonymizationError,
    anonymize_policies,
    anonymize_text,
    context_size,
    derive_rules,
    find_leaks,
    load_rules,
    save_rules,
)


def _source() -> dict:
    return {
        "store": "Demo Store",
        "website": "https://demo-store.example",
        "policies": {
            "shipping_policy": {
                "title": "Shipping policy",
                "eyebrow": "سياسة شحن Demo Store",
                "full_text": (
                    "Demo Store ships everywhere. Call 01012345678 or "
                    "https://wa.me/201012345678. See https://demo-store.example/shipping"
                ),
                "faq": [{"question": "How long?", "answer": "3 to 5 days."}],
            },
            "return_policy": {
                "title": "Return policy",
                "eyebrow": "سياسة Demo Store الرسمية",
                "full_text": "Return within 14 days to Demo Store.",
                "faq": [{"question": "Can I return?", "answer": "Yes."}],
            },
        },
    }


def test_derive_rules_extracts_names_domains_and_phones() -> None:
    rules = derive_rules(_source())
    assert "Demo Store" in rules.store_names
    assert "demo-store.example" in rules.domains
    assert "01012345678" in rules.phones
    assert "201012345678" in rules.phones


def test_anonymize_text_removes_all_identifiers() -> None:
    rules = derive_rules(_source())
    text = (
        "Demo Store, call 01012345678, visit "
        "https://demo-store.example/shipping or demo-store.example"
    )
    result = anonymize_text(text, rules)

    assert "Demo Store" not in result
    assert "01012345678" not in result
    assert "demo-store.example" not in result
    assert "[STORE]" in result
    assert "[PHONE]" in result
    assert "[STORE_URL]" in result
    assert "[STORE_DOMAIN]" in result
    assert find_leaks(result, rules) == []


def test_allowed_whatsapp_url_keeps_host_and_masks_number() -> None:
    rules = derive_rules(_source())
    result = anonymize_text("https://wa.me/201012345678", rules)
    assert result == "https://wa.me/[PHONE]"
    assert find_leaks(result, rules) == []


def test_anonymize_policies_builds_policy_and_faq_records() -> None:
    rules = derive_rules(_source())
    policies, faqs = anonymize_policies(_source(), rules)

    assert [policy["policy_type"] for policy in policies] == ["shipping", "return"]
    assert all("[STORE]" not in policy["title"] for policy in policies)
    assert len(faqs) == 2
    assert {faq["category"] for faq in faqs} == {"shipping", "return"}
    assert find_leaks(json.dumps(policies, ensure_ascii=False), rules) == []
    assert find_leaks(json.dumps(faqs, ensure_ascii=False), rules) == []


def test_emails_and_social_handles_are_redacted() -> None:
    rules = derive_rules(_source())
    result = anonymize_text("mail info@example.com or @demostore", rules)
    assert result == "mail [EMAIL] or [HANDLE]"
    assert find_leaks(result, rules) == []


def test_find_leaks_detects_unredacted_identifiers() -> None:
    rules = derive_rules(_source())
    assert "store_name" in find_leaks("Demo Store", rules)
    assert "domain" in find_leaks("demo-store.example", rules)
    assert "phone" in find_leaks("01012345678", rules)
    assert "email" in find_leaks("info@example.com", rules)
    assert "social_handle" in find_leaks("@demostore", rules)


def test_context_size_counts_titles_content_and_faqs() -> None:
    policies = [{"title": "12", "content": "123"}]
    faqs = [{"question": "12", "answer": "123"}]
    assert context_size(policies, faqs) == 10


def test_rules_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    rules = derive_rules(_source())
    save_rules(rules, path)
    loaded = load_rules(path)
    assert loaded == rules


def test_derive_rules_requires_store_and_website() -> None:
    with pytest.raises(AnonymizationError):
        derive_rules({"policies": {}})


def test_load_rules_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(AnonymizationError):
        load_rules(tmp_path / "missing.json")
