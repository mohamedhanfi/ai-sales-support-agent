"""Tests for the read-only data health check (SID 6.1, 6.2)."""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.scripts import check_data
from database.models import Product, ProductVariant
from database.session import create_db_engine, get_session_factory


def _catalog(session: Session) -> None:
    product = Product(
        external_product_key="demo:one",
        name="Demo Whey",
        brand="DemoLab",
        brand_key="demolab",
        brand_norm="demolab",
        category_key="whey_protein",
        name_norm="demo whey",
        subtypes=["whey"],
        is_active=True,
    )
    product.variants.append(
        ProductVariant(
            external_variant_key="v1",
            currency="EGP",
            size_label="1 kg",
            price=Decimal("1000"),
            product_url="https://example.test/p/1",
            flavors=[],
        )
    )
    session.add(product)
    session.commit()


def test_build_report_on_a_clean_catalog(session: Session, engine: Engine) -> None:
    _catalog(session)

    report = check_data.build_report(session, engine)

    assert report["row_counts"]["products"] == 1
    assert report["row_counts"]["product_variants"] == 1
    assert report["integrity_problems"] == []
    assert report["placeholder_cells"] == []
    assert report["catalog_shape"]["variants_without_url"] == []
    assert report["missing_fields"]["ingredients"] == 1

    rows = check_data._data_gap_rows(session)
    assert len(rows) == 1
    assert rows[0]["external_variant_key"] == "v1"
    assert rows[0]["missing_ingredients"] == 1
    assert rows[0]["missing_price"] == 0


def test_duplicate_keys_are_reported(
    session: Session, monkeypatch
) -> None:
    monkeypatch.setattr(
        check_data, "UNIQUE_KEYS", (("products", ("brand_key",)),)
    )
    for index in range(2):
        session.add(
            Product(
                external_product_key=f"demo:{index}",
                name=f"Demo {index}",
                brand="DemoLab",
                brand_key="demolab",
                category_key="whey_protein",
                name_norm=f"demo {index}",
                subtypes=[],
            )
        )
    session.commit()

    problems = check_data._duplicates(session)

    assert len(problems) == 1
    assert problems[0].kind == "duplicate_key"
    assert problems[0].table == "products"
    assert problems[0].count == 2


def _temp_engine(tmp_path: Path) -> Engine:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'check.db'}")
    from database.models import Base

    Base.metadata.create_all(engine)
    return engine


def test_main_writes_reports_and_exits_zero(tmp_path, monkeypatch) -> None:
    engine = _temp_engine(tmp_path)
    monkeypatch.setattr(check_data, "get_engine", lambda: engine)
    factory = get_session_factory(engine)
    with factory() as session:
        _catalog(session)

    report_dir = tmp_path / "reports"
    gaps_csv = tmp_path / "gaps.csv"
    code = check_data.main(
        ["--report-dir", str(report_dir), "--gaps-csv", str(gaps_csv)]
    )

    assert code == 0
    text_reports = list(report_dir.glob("check_data_*.txt"))
    json_reports = list(report_dir.glob("check_data_*.json"))
    assert len(text_reports) == 1
    assert len(json_reports) == 1
    payload = json.loads(json_reports[0].read_text(encoding="utf-8"))
    assert payload["row_counts"]["products"] == 1
    assert payload["integrity_problems"] == []

    with gaps_csv.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["product_name"] == "Demo Whey"

    engine.dispose()


def test_main_exits_nonzero_only_for_integrity_errors(
    tmp_path, monkeypatch
) -> None:
    engine = _temp_engine(tmp_path)
    monkeypatch.setattr(check_data, "get_engine", lambda: engine)
    monkeypatch.setattr(
        check_data,
        "_duplicates",
        lambda session: [
            check_data.IntegrityProblem(
                kind="duplicate_key",
                table="products",
                detail="external_product_key = demo",
                count=2,
            )
        ],
    )

    code = check_data.main(
        [
            "--report-dir",
            str(tmp_path / "reports"),
            "--gaps-csv",
            str(tmp_path / "gaps.csv"),
        ]
    )

    assert code == 1
    engine.dispose()
