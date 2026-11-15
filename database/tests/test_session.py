from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Base, Product, ProductVariant
from database.session import (
    BUSY_TIMEOUT_MS,
    create_db_engine,
    get_session_factory,
    session_scope,
)


def _product() -> Product:
    return Product(
        external_product_key="demo:demo",
        name="Demo",
        brand="DemoLab",
        brand_key="demolab",
        category_key="whey_protein",
        name_norm="demo",
        subtypes=["whey"],
    )


def test_pragmas_on_file_database(tmp_path) -> None:
    url = f"sqlite:///{tmp_path / 'app.db'}"
    engine = create_db_engine(url)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert (
                connection.execute(text("PRAGMA busy_timeout")).scalar()
                == BUSY_TIMEOUT_MS
            )
            assert (
                connection.execute(text("PRAGMA journal_mode")).scalar().lower()
                == "wal"
            )
    finally:
        engine.dispose()


def test_engine_creates_missing_directory(tmp_path) -> None:
    target = tmp_path / "nested" / "deeper" / "app.db"
    engine = create_db_engine(f"sqlite:///{target}")
    try:
        assert target.parent.is_dir()
    finally:
        engine.dispose()


def test_session_scope_commits(engine) -> None:
    factory = get_session_factory(engine)
    with session_scope(factory) as session:
        session.add(_product())
    with Session(engine) as session:
        assert session.query(Product).count() == 1


def test_session_scope_rolls_back(engine) -> None:
    factory = get_session_factory(engine)
    with pytest.raises(RuntimeError):
        with session_scope(factory) as session:
            session.add(_product())
            raise RuntimeError("boom")
    with Session(engine) as session:
        assert session.query(Product).count() == 0


def test_foreign_keys_are_enforced(engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            ProductVariant(
                product_id=999999,
                external_variant_key="v1",
                size_label="1 kg",
                price=Decimal("10.00"),
                currency="EGP",
                flavors=[],
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
