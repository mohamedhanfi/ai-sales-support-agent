"""Live end-to-end scenarios (real provider; skipped by default).

Run explicitly with ``E2E_LIVE=1`` and keep an eye on the daily call cap:
the harness enforces its own estimated-call limit.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("E2E_LIVE") != "1",
    reason="live E2E disabled (set E2E_LIVE=1 to run; uses LLM quota)",
)


def test_live_e2e_smoke() -> None:
    # The full live run is driven by backend.scripts.e2e_chat --live, which
    # enforces the estimated-call limit and writes transcripts. This test is a
    # placeholder so the live suite is discoverable and skipped by default.
    pytest.skip("use python -m backend.scripts.e2e_chat --live for the full live run")
