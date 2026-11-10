from database import __name__ as database_name
from database.models import Base


def test_database_package_imports() -> None:
    assert database_name == "database"


def test_phase_1_tables_are_registered() -> None:
    expected = {
        "users",
        "products",
        "product_variants",
        "store_policies",
        "faqs",
    }
    assert expected <= set(Base.metadata.tables)
