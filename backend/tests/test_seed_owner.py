from backend.core.config import settings
from backend.core.security import verify_password
from backend.scripts.seed_owner import main
from database.models import User
from database.session import get_session_factory


def _configure(monkeypatch, email="owner@example.com", password="secret123"):
    monkeypatch.setattr(settings, "seed_owner_email", email)
    monkeypatch.setattr(settings, "seed_owner_password", password)
    monkeypatch.setattr(settings, "seed_owner_name", "Test Owner")


def test_seed_owner_creates_hashed_owner(engine, monkeypatch) -> None:
    _configure(monkeypatch)
    factory = get_session_factory(engine)

    assert main([], session_factory=factory) == 0

    with factory() as session:
        user = session.query(User).one()
        assert user.name == "Test Owner"
        assert user.email == "owner@example.com"
        assert user.role == "owner"
        assert user.password_hash != "secret123"
        assert verify_password("secret123", user.password_hash)


def test_seed_owner_is_idempotent(engine, monkeypatch) -> None:
    _configure(monkeypatch)
    factory = get_session_factory(engine)

    assert main([], session_factory=factory) == 0
    with factory() as session:
        original_hash = session.query(User).one().password_hash

    assert main([], session_factory=factory) == 0
    with factory() as session:
        assert session.query(User).count() == 1
        assert session.query(User).one().password_hash == original_hash


def test_seed_owner_can_reset_password(engine, monkeypatch) -> None:
    _configure(monkeypatch)
    factory = get_session_factory(engine)
    main([], session_factory=factory)

    _configure(monkeypatch, password="new-secret")
    assert main(["--update-password"], session_factory=factory) == 0

    with factory() as session:
        user = session.query(User).one()
        assert verify_password("new-secret", user.password_hash)
        assert not verify_password("secret123", user.password_hash)


def test_seed_owner_requires_configuration(engine, monkeypatch) -> None:
    monkeypatch.setattr(settings, "seed_owner_email", None)
    monkeypatch.setattr(settings, "seed_owner_password", None)
    factory = get_session_factory(engine)

    assert main([], session_factory=factory) == 2
    with factory() as session:
        assert session.query(User).count() == 0


def test_seed_owner_rejects_invalid_email(engine, monkeypatch) -> None:
    _configure(monkeypatch, email="not-an-email")
    factory = get_session_factory(engine)

    assert main([], session_factory=factory) == 2
    with factory() as session:
        assert session.query(User).count() == 0
