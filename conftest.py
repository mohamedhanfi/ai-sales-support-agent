"""Shared pytest fixtures (Phase 1)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from database.models import Base
from database.session import create_db_engine, get_session_factory


@pytest.fixture()
def engine() -> Iterator[Engine]:
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session(engine: Engine) -> Iterator[Session]:
    factory = get_session_factory(engine)
    with factory() as db_session:
        try:
            yield db_session
        finally:
            db_session.rollback()
