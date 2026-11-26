import sqlite3
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from database.models import Base

REPO_ROOT = Path(__file__).resolve().parents[2]


def _tables(database: Path) -> set[str]:
    connection = sqlite3.connect(database)
    try:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        connection.close()


def _columns(database: Path, table: str) -> set[str]:
    connection = sqlite3.connect(database)
    try:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
    finally:
        connection.close()


def _ddl(database: Path, table: str) -> str:
    connection = sqlite3.connect(database)
    try:
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
        return row[0] if row else ""
    finally:
        connection.close()


def test_migration_upgrade_downgrade_upgrade(tmp_path, monkeypatch) -> None:
    database = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")

    config = Config(str(REPO_ROOT / "database" / "alembic.ini"))
    config.set_main_option(
        "script_location", str(REPO_ROOT / "database" / "migrations")
    )

    command.upgrade(config, "head")
    first = _tables(database)
    assert {"users", "products", "product_variants", "store_policies", "faqs"} <= first

    command.downgrade(config, "base")
    assert "products" not in _tables(database)

    command.upgrade(config, "head")
    assert _tables(database) == first


def test_migrations_match_models(tmp_path, monkeypatch) -> None:
    """Fail when a model change was not written into a migration."""

    database = tmp_path / "drift.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")

    config = Config(str(REPO_ROOT / "database" / "alembic.ini"))
    config.set_main_option(
        "script_location", str(REPO_ROOT / "database" / "migrations")
    )
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{database}")
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection)
            differences = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert differences == []


def test_migration_adds_the_api_and_freshness_columns(
    tmp_path, monkeypatch
) -> None:
    """Pin the pieces ``compare_metadata`` cannot see (CHECK constraints)."""

    database = tmp_path / "pieces.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")

    config = Config(str(REPO_ROOT / "database" / "alembic.ini"))
    config.set_main_option(
        "script_location", str(REPO_ROOT / "database" / "migrations")
    )
    command.upgrade(config, "head")

    assert "blocked_reason" in _columns(database, "ai_runs")
    assert "updated_at" in _columns(database, "products")
    assert "updated_at" in _columns(database, "product_variants")
    conversations_ddl = _ddl(database, "conversations")
    assert "ck_conversations_channel" in conversations_ddl
    assert "ck_conversations_priority" in conversations_ddl
    assert "ck_conversations_status" in conversations_ddl
    assert "ck_handoff_events_priority" in _ddl(database, "handoff_events")
