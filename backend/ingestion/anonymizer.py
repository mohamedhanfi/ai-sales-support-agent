"""Optional anonymizer for policies and FAQs (SID 6.3).

Anonymization is no longer part of the normal import: the repository is private
and the real catalog is the dataset. This module remains as an optional utility
whose output goes to the gitignored ``Data/work/anonymized`` folder.

The real store identifiers live only in ``Data/private/anonymization_rules.json``
(which is gitignored). This module never embeds a store name, domain, phone
number, email or social handle.

The anonymizer is deterministic:

* URLs on a store domain become ``[STORE_URL]``.
* Bare store domains become ``[STORE_DOMAIN]``.
* Full store names become ``[STORE]``.
* Phone numbers become ``[PHONE]`` (inside an allowed URL only the digits are
  masked, so a generic WhatsApp link stays usable).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

DEFAULT_RULES_PATH = Path("Data/private/anonymization_rules.json")

STORE_PLACEHOLDER = "[STORE]"
DOMAIN_PLACEHOLDER = "[STORE_DOMAIN]"
URL_PLACEHOLDER = "[STORE_URL]"
PHONE_PLACEHOLDER = "[PHONE]"
EMAIL_PLACEHOLDER = "[EMAIL]"
HANDLE_PLACEHOLDER = "[HANDLE]"

# Generic Arabic words that prefix the store name in a policy page heading.
_ARABIC_NAME_PREFIXES = ("سياسة شحن", "سياسة")

_URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+", re.IGNORECASE)
_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{8,}\d")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_HANDLE_RE = re.compile(r"(?<![\w@])@[A-Za-z0-9_.]{2,}")


class AnonymizationError(RuntimeError):
    """Raised when the anonymizer cannot guarantee a leak-free output."""


@dataclass(frozen=True)
class AnonymizationRules:
    store_names: tuple[str, ...]
    domains: tuple[str, ...]
    phones: tuple[str, ...]
    allow_domains: tuple[str, ...] = ("wa.me",)

    def to_dict(self) -> dict[str, Any]:
        return {
            "store_names": list(self.store_names),
            "domains": list(self.domains),
            "phones": list(self.phones),
            "allow_domains": list(self.allow_domains),
            "placeholders": {
                "store": STORE_PLACEHOLDER,
                "domain": DOMAIN_PLACEHOLDER,
                "url": URL_PLACEHOLDER,
                "phone": PHONE_PLACEHOLDER,
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AnonymizationRules":
        try:
            names = tuple(str(item).strip() for item in data["store_names"])
            domains = tuple(str(item).strip() for item in data["domains"])
        except KeyError as exc:  # pragma: no cover - defensive
            raise AnonymizationError(f"rules file is missing {exc.args[0]!r}") from exc
        phones = tuple(str(item).strip() for item in data.get("phones", []))
        allowed = tuple(str(item).strip() for item in data.get("allow_domains", ["wa.me"]))
        return cls(
            store_names=tuple(item for item in names if item),
            domains=tuple(item for item in domains if item),
            phones=tuple(item for item in phones if item),
            allow_domains=tuple(item for item in allowed if item),
        )


def _iter_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            result.extend(_iter_strings(item))
        return result
    if isinstance(value, dict):
        result = []
        for item in value.values():
            result.extend(_iter_strings(item))
        return result
    return []


def _phone_digits(value: str) -> str:
    return "".join(character for character in value if character.isdigit())


def derive_rules(source: dict[str, Any]) -> AnonymizationRules:
    """Derive rules from the private source file.

    The file is the only place the real identifiers are read from. The Arabic
    name is taken from the shipping policy heading after its generic prefix.
    """

    store = str(source.get("store") or "").strip()
    website = str(source.get("website") or "").strip()
    host = (urlsplit(website).hostname or "").strip()

    arabic_name = ""
    policies = source.get("policies") or {}
    eyebrow = str((policies.get("shipping_policy") or {}).get("eyebrow") or "").strip()
    for prefix in _ARABIC_NAME_PREFIXES:
        if eyebrow.startswith(prefix):
            arabic_name = eyebrow[len(prefix) :].strip()
            break

    names = tuple(dict.fromkeys(name for name in (store, arabic_name) if name))
    domains = (host,) if host else ()

    phones: list[str] = []
    for text in _iter_strings(source):
        for match in _PHONE_RE.finditer(text):
            candidate = match.group(0).strip()
            digits = _phone_digits(candidate)
            # Dates and short numbers are not phone numbers; real numbers here
            # have at least nine digits.
            if 9 <= len(digits) <= 15 and "T" not in candidate:
                if candidate not in phones:
                    phones.append(candidate)

    if not names or not domains:
        raise AnonymizationError(
            "cannot derive rules: source must contain a store name and website"
        )
    return AnonymizationRules(
        store_names=names,
        domains=domains,
        phones=tuple(phones),
        allow_domains=("wa.me",),
    )


def load_rules(path: Path | str = DEFAULT_RULES_PATH) -> AnonymizationRules:
    rules_path = Path(path)
    if not rules_path.exists():
        raise AnonymizationError(
            f"anonymization rules not found: {rules_path} "
            "(run the anonymize script once to derive them from the source)"
        )
    data = json.loads(rules_path.read_text(encoding="utf-8"))
    return AnonymizationRules.from_dict(data)


def save_rules(
    rules: AnonymizationRules,
    path: Path | str = DEFAULT_RULES_PATH,
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(rules.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _domain_matches(host: str, domain: str) -> bool:
    host = host.lower().rstrip(".")
    domain = domain.lower().rstrip(".")
    return host == domain or host.endswith(f".{domain}")


def _replace_url(url: str, rules: AnonymizationRules) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if any(_domain_matches(host, domain) for domain in rules.domains):
        return URL_PLACEHOLDER
    if any(_domain_matches(host, allowed) for allowed in rules.allow_domains):
        # Keep the generic host; mask any long numeric path (phone number).
        return re.sub(r"\d{5,}", PHONE_PLACEHOLDER, url)
    return url


def anonymize_text(text: str, rules: AnonymizationRules) -> str:
    """Return ``text`` with every known identifier replaced."""

    if not text:
        return text

    result = text
    # Exact phone values first, so a number inside an allowed URL is masked
    # even when it is formatted differently.
    for phone in sorted(rules.phones, key=len, reverse=True):
        result = result.replace(phone, PHONE_PLACEHOLDER)

    result = _URL_RE.sub(lambda match: _replace_url(match.group(0), rules), result)
    result = _EMAIL_RE.sub(EMAIL_PLACEHOLDER, result)
    result = _HANDLE_RE.sub(HANDLE_PLACEHOLDER, result)

    for domain in sorted(rules.domains, key=len, reverse=True):
        pattern = re.compile(
            rf"(?:https?://)?(?:www\.)?{re.escape(domain)}(?:/[^\s\"'<>)\]]*)?",
            re.IGNORECASE,
        )
        result = pattern.sub(DOMAIN_PLACEHOLDER, result)

    for name in sorted(rules.store_names, key=len, reverse=True):
        pattern = re.compile(re.escape(name), re.IGNORECASE)
        result = pattern.sub(STORE_PLACEHOLDER, result)

    result = _PHONE_RE.sub(PHONE_PLACEHOLDER, result)
    return result


def find_leaks(text: str, rules: AnonymizationRules) -> list[str]:
    """Return the identifiers still present in ``text`` (for the review step)."""

    leaks: list[str] = []
    lowered = text.lower()
    for name in rules.store_names:
        if name.lower() in lowered:
            leaks.append("store_name")
    for domain in rules.domains:
        if domain.lower() in lowered:
            leaks.append("domain")
    for phone in rules.phones:
        if phone in text:
            leaks.append("phone")
    if _EMAIL_RE.search(text):
        leaks.append("email")
    if _HANDLE_RE.search(text):
        leaks.append("social_handle")
    return leaks


def anonymize_policies(
    source: dict[str, Any],
    rules: AnonymizationRules,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build the anonymized policy and FAQ records for ``Data/work/anonymized``."""

    mapping = (("shipping_policy", "shipping"), ("return_policy", "return"))
    policies: list[dict[str, Any]] = []
    faqs: list[dict[str, Any]] = []

    for key, policy_type in mapping:
        policy = (source.get("policies") or {}).get(key)
        if not isinstance(policy, dict):
            raise AnonymizationError(f"source is missing policy {key!r}")

        title = anonymize_text(str(policy.get("title") or "").strip(), rules)
        content = anonymize_text(str(policy.get("full_text") or "").strip(), rules)
        if not title or not content:
            raise AnonymizationError(f"policy {key!r} has an empty title or content")

        policies.append(
            {
                "policy_type": policy_type,
                "title": title,
                "content": content,
            }
        )

        for item in policy.get("faq") or []:
            if not isinstance(item, dict):
                continue
            question = anonymize_text(str(item.get("question") or "").strip(), rules)
            answer = anonymize_text(str(item.get("answer") or "").strip(), rules)
            if not question or not answer:
                raise AnonymizationError(
                    f"policy {key!r} contains an FAQ with an empty question or answer"
                )
            faqs.append(
                {
                    "question": question,
                    "answer": answer,
                    "category": policy_type,
                }
            )

    return policies, faqs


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


__all__ = [
    "AnonymizationError",
    "AnonymizationRules",
    "DEFAULT_RULES_PATH",
    "DOMAIN_PLACEHOLDER",
    "EMAIL_PLACEHOLDER",
    "HANDLE_PLACEHOLDER",
    "PHONE_PLACEHOLDER",
    "STORE_PLACEHOLDER",
    "URL_PLACEHOLDER",
    "anonymize_policies",
    "anonymize_text",
    "context_size",
    "derive_rules",
    "find_leaks",
    "load_rules",
    "save_rules",
]
