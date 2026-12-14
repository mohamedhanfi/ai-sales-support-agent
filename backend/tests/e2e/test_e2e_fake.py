"""Deterministic fake-model end-to-end scenarios (no LLM quota).

These run in the normal pytest suite. Live scenarios live in
``test_e2e_live.py`` and are skipped unless ``E2E_LIVE=1``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from backend.scripts.e2e_chat import run_fake_scenario
from backend.scripts.e2e_helpers import DirectStaffClient, create_all_factory
from database.models import User


@pytest.fixture()
def factory_and_staff():
    engine, factory = create_all_factory()
    with factory() as session:
        user = User(name="Owner", email="owner@example.com", password_hash="x", role="owner")
        session.add(user)
        session.commit()
        user_id = user.id
    yield factory, DirectStaffClient(factory, user_id)
    engine.dispose()


@pytest.mark.parametrize("sid", ["17", "18", "19", "20", "22", "23", "24"])
def test_fake_e2e_scenario(factory_and_staff, sid: str) -> None:
    factory, staff = factory_and_staff
    payload = run_fake_scenario(factory, sid, staff)
    assert payload["verdict"] == "pass", payload
