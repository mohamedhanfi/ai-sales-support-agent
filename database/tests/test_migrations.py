import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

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
