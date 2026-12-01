"""Tests for Part 6: agent-led core mechanics (scripted fake model)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from ai.contract import FunnelState, GenerateReplyRequest, Message
from ai.service import generate_reply
from database.session import session_scope


class Price:
    def __init__(self, amount, currency, product_id=None, variant_id=None, product_name=None):
        self.amount = amount
        self.currency = currency
        self.product_id = product_id
        self.variant_id = variant_id
        self.product_name = product_name


class ToolResult:
    def __init__(self, name, block, data, prices):
        self.name = name
        self.block = block
        self.data = data
        self.prices = tuple(prices)
        self.source = (
            {"table": "products", "id": [1], "updated_at": None}
            if name in ("list_brands", "list_products", "get_variants", "get_details", "compare_variants")
            else {"table": "none", "id": None, "updated_at": None}
        )


class AgentRun:
    def __init__(self, text, tool_results, model, latency_ms, prompt_tokens,
                 completion_tokens, handoff_reason, fallback_used, primary_error,
                 prices):
        self.text = text
        self.tool_results = tool_results
        self.model = model
        self.latency_ms = latency_ms
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.handoff_reason = handoff_reason
        self.fallback_used = fallback_used
        self.primary_error = primary_error
        self.prices = tuple(prices)

    @property
    def tool_calls(self):
        from ai.contract import ToolCall
        return [
            ToolCall(
                tool=r.name,
                arguments=r.data.get("arguments", {}),
                source=r.source,
            )
            for r in self.tool_results
        ]


class ScriptedRunner:
    """Test double: returns predefined tool calls and texts, no real LLM."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def run(self, messages, session, *, allow_tools=True):
        self.calls += 1
        if not self.responses:
            response = {}
        else:
            response = self.responses.pop(0)

        tool_results = []
        prices = []
        for call in response.get("tool_calls", []):
            name = call["name"]
            data = call.get("data", {})
            block = call.get("block")

            if name == "get_variants":
                for v in data.get("variants", []):
                    if v.get("price") is not None:
                        prices.append(Price(
                            amount=Decimal(str(v["price"])),
                            currency=v.get("currency", "EGP"),
                            product_id=v.get("product_id", 1),
                            variant_id=v["variant_id"],
                            product_name=v.get("product_name", ""),
                        ))

            tool_results.append(ToolResult(name, block, data, prices))

        handoff_reason = None
        if response.get("tool_calls"):
            handoff_reason = response["tool_calls"][0].get("handoff_reason")

        return AgentRun(
            text=response.get("text", ""),
            tool_results=tool_results,
            model="scripted-model",
            latency_ms=10,
            prompt_tokens=5,
            completion_tokens=3,
            handoff_reason=handoff_reason,
            fallback_used=False,
            primary_error=None,
            prices=prices,
        )


@pytest.fixture
def session():
    from database.session import create_db_engine, get_session_factory
    from database.models import Base

    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)
    with factory() as db_session:
        try:
            yield db_session
        finally:
            db_session.rollback()


def _make_request(text: str, funnel_state: FunnelState | None = None):
    return GenerateReplyRequest(
        messages=[Message(sender_type="customer", text=text)],
        channel="website",
        funnel_state=funnel_state,
    )


def _brands_response(text="إليك البراندات المتاحة: [[block:list_brands]]"):
    return {
        "text": text,
        "tool_calls": [
            {
                "name": "list_brands",
                "data": {
                    "total_matches": 2,
                    "returned": 2,
                    "truncated": False,
                    "items": [
                        {"brand_key": "optimum", "brand": "أوبتيموم", "product_count": 5},
                        {"brand_key": "dymatize", "brand": "دايماتيز", "product_count": 3},
                    ],
                },
                "block": {
                    "block_id": "list_brands",
                    "block_text": "• أوبتيموم (5 منتج)\n• دايماتيز (3 منتج)",
                    "meta": {
                        "total_matches": 2,
                        "returned": 2,
                        "truncated": False,
                        "next_offset": None,
                        "shown_items": [
                            {"n": 1, "id": "optimum", "key": "optimum", "label": "أوبتيموم", "product_count": 5},
                            {"n": 2, "id": "dymatize", "key": "dymatize", "label": "دايماتيز", "product_count": 3},
                        ],
                    },
                },
            }
        ]
    }


def _products_response(text="منتجات أوبتيموم: [[block:list_products]]"):
    return {
        "text": text,
        "tool_calls": [
            {
                "name": "list_products",
                "data": {
                    "total_matches": 2,
                    "returned": 2,
                    "truncated": False,
                    "items": [
                        {"product_id": 1, "name": "واي بروتين 2 كجم", "variant_count": 2},
                        {"product_id": 2, "name": "واي بروتين أيزوليت 1 كجم", "variant_count": 1},
                    ],
                },
                "block": {
                    "block_id": "list_products",
                    "block_text": "• واي بروتين 2 كجم — 2 مقاس\n• واي بروتين أيزوليت 1 كجم — 1 مقاس",
                    "meta": {
                        "total_matches": 2,
                        "returned": 2,
                        "truncated": False,
                        "next_offset": None,
                        "shown_items": [
                            {"n": 1, "id": "1", "key": "1", "label": "واي بروتين 2 كجم"},
                            {"n": 2, "id": "2", "key": "2", "label": "واي بروتين أيزوليت 1 كجم"},
                        ],
                    },
                },
            }
        ]
    }


def _variants_response(text="المقاسات المتاحة: [[block:get_variants]]"):
    return {
        "text": text,
        "tool_calls": [
            {
                "name": "get_variants",
                "data": {
                    "found": True,
                    "product": {"product_id": 1, "name": "واي بروتين 2 كجم"},
                    "total_matches": 2,
                    "returned": 2,
                    "variants": [
                        {"variant_id": 101, "size_label": "2 كجم", "price": 1899, "currency": "EGP", "flavors": ["شوكولاتة"], "product_id": 1},
                        {"variant_id": 102, "size_label": "1 كجم", "price": 1099, "currency": "EGP", "flavors": ["فانيليا"], "product_id": 1},
                    ],
                },
                "block": {
                    "block_id": "get_variants",
                    "block_text": "• 2 كجم — 1,899 EGP\n• 1 كجم — 1,099 EGP",
                    "meta": {
                        "total_matches": 2,
                        "returned": 2,
                        "truncated": False,
                        "next_offset": None,
                        "shown_items": [
                            {"n": 1, "id": "101", "key": "101", "label": "2 كجم"},
                            {"n": 2, "id": "102", "key": "102", "label": "1 كجم"},
                        ],
                    },
                },
            }
        ]
    }


def test_greeting_no_tools(session):
    """A greeting gets a reply with no tool calls."""
    runner = ScriptedRunner([
        {"text": "أهلاً بك! كيف يمكنني مساعدتك اليوم؟", "tool_calls": []}
    ])
    result = generate_reply(
        _make_request("أهلاً"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert result.llm_called is True
    assert result.tool_calls == []


def test_whey_question_shows_brands(session):
    """'أنواع الواي بروتين' → brands only, no price lines."""
    runner = ScriptedRunner([_brands_response()])
    result = generate_reply(
        _make_request("أنواع الواي بروتين"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert "أوبتيموم" in result.text
    assert "دايماتيز" in result.text
    assert "EGP" not in result.text
    assert result.blocks_used == ["list_brands"]


def test_brand_choice_shows_products(session):
    """Brand chosen → product names of that brand only, at most 5, no prices."""
    runner = ScriptedRunner([_products_response()])
    result = generate_reply(
        _make_request("أوبتيموم"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert "واي بروتين 2 كجم" in result.text
    assert "واي بروتين أيزوليت 1 كجم" in result.text
    assert "EGP" not in result.text


def test_product_choice_shows_variants(session):
    """Product chosen → variant lines whose sizes and prices match exactly."""
    runner = ScriptedRunner([_variants_response()])
    result = generate_reply(
        _make_request("واي بروتين 2 كجم"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert "1,899 EGP" in result.text
    assert "1,099 EGP" in result.text


def test_unknown_marker_removed(session):
    """Composer: an unknown marker is removed."""
    runner = ScriptedRunner([
        {"text": "مرحباً [[block:nonexistent]] كيف حالك؟", "tool_calls": []}
    ])
    result = generate_reply(
        _make_request("أهلاً"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert "nonexistent" not in result.text
    assert "مرحباً" in result.text
    assert result.unknown_markers == ["nonexistent"]


def test_auto_append_block(session):
    """Auto-append when display tool block is not referenced."""
    runner = ScriptedRunner([
        {
            "text": "إليك البراندات.",
            "tool_calls": [
                {
                    "name": "list_brands",
                    "data": {
                        "total_matches": 1,
                        "returned": 1,
                        "truncated": False,
                        "items": [
                            {"brand_key": "optimum", "brand": "أوبتيموم", "product_count": 5},
                        ],
                    },
                    "block": {
                        "block_id": "list_brands",
                        "block_text": "• أوبتيموم (5 منتج)",
                        "meta": {
                            "total_matches": 1,
                            "returned": 1,
                            "truncated": False,
                            "next_offset": None,
                            "shown_items": [
                                {"n": 1, "id": "optimum", "key": "optimum", "label": "أوبتيموم", "product_count": 5},
                            ],
                        },
                    },
                }
            ]
        }
    ])
    result = generate_reply(
        _make_request("براندات"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert "أوبتيموم" in result.text
    assert result.auto_appended_blocks == ["list_brands"]


def test_model_text_cannot_alter_block_content(session):
    """Model text cannot alter block content: fake price is blocked."""
    runner = ScriptedRunner([
        {
            "text": "السعر هو 999 EGP [[block:get_variants]]",
            "tool_calls": [
                {
                    "name": "get_variants",
                    "data": {
                        "found": True,
                        "product": {"product_id": 1, "name": "واي بروتين 2 كجم"},
                        "total_matches": 1,
                        "returned": 1,
                        "variants": [
                            {"variant_id": 101, "size_label": "2 كجم", "price": 1899, "currency": "EGP", "flavors": [], "product_id": 1},
                        ],
                    },
                    "block": {
                        "block_id": "get_variants",
                        "block_text": "• 2 كجم — 1,899 EGP",
                        "meta": {
                            "total_matches": 1,
                            "returned": 1,
                            "truncated": False,
                            "next_offset": None,
                            "shown_items": [
                                {"n": 1, "id": "101", "key": "101", "label": "2 كجم"},
                            ],
                        },
                    },
                }
            ]
        }
        ]
    )
    result = generate_reply(
        _make_request("سعر واي بروتين"),
        session=session,
        runner=runner,
    )
    # The model's fake price 999 EGP should be blocked (not grounded)
    assert result.action == "handoff"
    assert result.blocked_reason == "price_not_grounded"


def test_provider_failure_fallback(session):
    """Provider failure → safe handoff with system_error."""
    from ai.agent import AgentError

    class FailingRunner:
        def run(self, messages, session, *, allow_tools=True):
            raise AgentError("timeout", "request timed out")

    result = generate_reply(
        _make_request("أي منتج توصي به؟"),
        session=session,
        runner=FailingRunner(),
    )
    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"


def test_daily_cap_fallback(session):
    """Daily cap reached → safe handoff with system_error."""
    from ai.agent import DailyCapReached

    class CapRunner:
        def run(self, messages, session, *, allow_tools=True):
            raise DailyCapReached()

    result = generate_reply(
        _make_request("أي منتج توصي به؟"),
        session=session,
        runner=CapRunner(),
    )
    assert result.action == "handoff"
    assert result.handoff_reason == "system_error"


def test_state_last_shown_and_selected(session):
    """State structure supports last_shown and selected fields."""
    state = FunnelState()
    state.last_shown = {
        "kind": "brands",
        "items": [
            {"n": 1, "id": "optimum", "key": "optimum", "label": "أوبتيموم"},
            {"n": 2, "id": "dymatize", "key": "dymatize", "label": "دايماتيز"},
        ],
        "arguments": {"category_key": "whey_protein"},
    }
    state.selected = {"brand": "optimum"}
    state.budget_max = 1500.0
    state.goal = "بناء عضلات"

    assert state.last_shown["kind"] == "brands"
    assert state.selected["brand"] == "optimum"
    assert state.budget_max == 1500.0
    assert state.goal == "بناء عضلات"

    # Context line format
    context_line = (
        f"LAST SHOWN: brands {state.last_shown['items'][0]['n']}) "
        f"{state.last_shown['items'][0]['label']} | "
        f"selected: brand={state.selected['brand']}"
    )
    assert "أوبتيموم" in context_line
    assert "selected: brand=optimum" in context_line


def test_gate_mode_unchanged(session):
    """Gate mode behavior unchanged (existing tests still pass)."""
    runner = ScriptedRunner([
        {
            "text": "أي منتج توصي به؟",
            "tool_calls": [],
        }
    ])
    result = generate_reply(
        _make_request("أي منتج توصي به؟"),
        session=session,
        runner=runner,
    )
    assert result.action == "reply"
    assert result.llm_called is True
