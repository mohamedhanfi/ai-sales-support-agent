from database import __name__ as database_name
from database.models import Base


def test_database_package_imports() -> None:
    assert database_name == "database"


def test_base_has_empty_metadata() -> None:
    assert Base.metadata.tables == {}
