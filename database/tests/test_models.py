from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Faq, Product, ProductVariant, StorePolicy, User


def _product(**overrides) -> Product:
    values = {
        "name": "Demo",
        "currency": "EGP",
        "name_norm": "demo",
    }
    values.update(overrides)
    return Product(**values)


def test_user_role_is_constrained(session: Session) -> None:
    session.add(
        User(
            name="Bad",
            email="bad@example.com",
            password_hash="x",
            role="admin",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_price_cannot_be_negative(session: Session) -> None:
    session.add(_product(price=Decimal("-1.00")))
    with pytest.raises(IntegrityError):
        session.commit()


def test_price_range_order_is_enforced(session: Session) -> None:
    session.add(
        _product(
            price_min=Decimal("200.00"),
            price_max=Decimal("100.00"),
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_external_product_key_is_unique(session: Session) -> None:
    session.add(_product(external_product_key="abc"))
    session.commit()
    session.add(_product(name="Other", name_norm="other", external_product_key="abc"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_money_round_trips_as_decimal(session: Session) -> None:
    product = _product(
        price=Decimal("1390.00"),
        raw_price=Decimal("0.00"),
        price_min=Decimal("125.00"),
        price_max=Decimal("140.00"),
    )
    session.add(product)
    session.commit()
    session.expire_all()

    stored = session.get(Product, product.id)
    assert stored is not None
    assert stored.price == Decimal("1390.00")
    assert stored.raw_price == Decimal("0.00")
    assert stored.price_min == Decimal("125.00")
    assert stored.price_max == Decimal("140.00")
    assert isinstance(stored.price, Decimal)


def test_deleting_product_cascades_to_variants(session: Session) -> None:
    product = _product()
    product.variants.append(
        ProductVariant(
            option_name="Size",
            option_value="1kg",
            price=Decimal("100.00"),
            currency="EGP",
        )
    )
    session.add(product)
    session.commit()

    session.delete(product)
    session.commit()
    assert session.query(ProductVariant).count() == 0


def test_policy_type_and_title_are_unique(session: Session) -> None:
    session.add(
        StorePolicy(policy_type="shipping", title="Shipping", content="a")
    )
    session.commit()
    session.add(
        StorePolicy(policy_type="shipping", title="Shipping", content="b")
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_policy_type_is_constrained(session: Session) -> None:
    session.add(StorePolicy(policy_type="warranty", title="Warranty", content="x"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_faq_round_trip(session: Session) -> None:
    session.add(Faq(question="Q?", answer="A.", category="shipping"))
    session.commit()
    stored = session.query(Faq).one()
    assert stored.question == "Q?"
    assert stored.is_active is True
