"""Deterministic pre-router (SID 5.3).

The pre-router runs before the LLM and only hard-codes cases where a wrong
model decision is unacceptable: an explicit human request, a non-text message,
and a short health-sensitive list. Everything else is passed to the agent.

This module is pure: it returns a decision and never changes state or writes
messages. The backend applies the decision (SID 12.2 rules 3-4).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

from ai.language import Language, detect_language
from database.search.normalize import normalize

RULES_PATH = Path(__file__).with_name("rules.yaml")

PreRouterAction = Literal["pass", "handoff"]


@dataclass(frozen=True)
class PreRouterDecision:
    """What the backend should do before calling the LLM."""

    action: PreRouterAction
    language: Language
    handoff_reason: str | None = None
    text: str = ""


@dataclass(frozen=True)
class PreRouterRules:
    human_request: tuple[str, ...]
    complaint: tuple[str, ...]
    order_payment: tuple[str, ...]
    health_sensitive: tuple[str, ...]
    replies: dict[str, dict[str, str]]


@lru_cache(maxsize=1)
def load_rules(path: Path | str = RULES_PATH) -> PreRouterRules:
    """Read and normalize the rule lists once."""

    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    human = tuple(
        normalized
        for item in raw.get("human_request", [])
        if (normalized := normalize(str(item)))
    )
    complaint = tuple(
        normalized
        for item in raw.get("complaint", [])
        if (normalized := normalize(str(item)))
    )
    order_payment = tuple(
        normalized
        for item in raw.get("order_payment", [])
        if (normalized := normalize(str(item)))
    )
    health = tuple(
        normalized
        for item in raw.get("health_sensitive", [])
        if (normalized := normalize(str(item)))
    )
    replies = raw.get("replies") or {}
    return PreRouterRules(
        human_request=human,
        complaint=complaint,
        order_payment=order_payment,
        health_sensitive=health,
        replies=replies,
    )


def _matches(normalized_text: str, patterns: tuple[str, ...]) -> bool:
    return any(pattern in normalized_text for pattern in patterns)


def route(
    text: str | None,
    *,
    message_type: str = "text",
    rules: PreRouterRules | None = None,
) -> PreRouterDecision:
    """Return the pre-router decision for the newest customer message.

    Precedence (SID 4.3 / Part 5): health > complaint > human_request >
    order/payment. Policy questions are not hard-coded here and fall through
    to the normal agent path.
    """

    active = rules or load_rules()
    language = detect_language(text)
    normalized_text = normalize(text)

    if message_type == "unsupported":
        reply = active.replies.get("unsupported", {}).get(language, "")
        return PreRouterDecision(
            action="handoff",
            language=language,
            handoff_reason="unsupported_message",
            text=reply,
        )

    if _matches(normalized_text, active.health_sensitive):
        reply = active.replies.get("health_referral", {}).get(language, "")
        return PreRouterDecision(
            action="handoff",
            language=language,
            handoff_reason="health_referral",
            text=reply,
        )

    if _matches(normalized_text, active.complaint):
        reply = active.replies.get("complaint", {}).get(language, "")
        return PreRouterDecision(
            action="handoff",
            language=language,
            handoff_reason="complaint",
            text=reply,
        )

    if _matches(normalized_text, active.human_request):
        return PreRouterDecision(
            action="handoff",
            language=language,
            handoff_reason="customer_request",
        )

    if _matches(normalized_text, active.order_payment):
        reply = active.replies.get("order_payment", {}).get(language, "")
        return PreRouterDecision(
            action="handoff",
            language=language,
            handoff_reason="needs_authority",
            text=reply,
        )

    return PreRouterDecision(action="pass", language=language)


__all__ = [
    "PreRouterAction",
    "PreRouterDecision",
    "PreRouterRules",
    "RULES_PATH",
    "load_rules",
    "route",
]
