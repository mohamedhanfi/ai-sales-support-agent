"""Engine and session helpers with the SQLite pragmas required by SID 6.2.

``BUSY_TIMEOUT_MS`` is an implementation constant, not a configurable product
value. 5000 ms is long enough for the small single-writer demo database and
short enough that a stuck writer fails visibly instead of hanging forever.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DATABASE_URL = "sqlite:///database/storage/app.db"
BUSY_TIMEOUT_MS = 5000

_engine: Engine | None = None


def _ensure_sqlite_directory(url: str) -> None:
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite" or not parsed.database:
        return
    if parsed.database == ":memory:":
        return
    Path(parsed.database).expanduser().resolve().parent.mkdir(
        parents=True, exist_ok=True
    )


def _apply_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    finally:
        cursor.close()


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create an engine and attach the SQLite pragma listener."""

    url = database_url or os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    _ensure_sqlite_directory(url)
    engine = create_engine(url, future=True)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _apply_sqlite_pragmas)
    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine or get_engine(),
        autoflush=False,
        expire_on_commit=False,
    )


@contextmanager
def session_scope(
    session_factory: sessionmaker[Session] | None = None,
) -> Iterator[Session]:
    """Yield a session and commit/rollback around the block."""

    factory = session_factory or get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


__all__ = [
    "BUSY_TIMEOUT_MS",
    "DEFAULT_DATABASE_URL",
    "create_db_engine",
    "get_engine",
    "get_session_factory",
    "session_scope",
]
