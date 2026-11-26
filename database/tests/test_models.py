from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import (
    Conversation,
    Customer,
    Faq,
    Product,
    ProductVariant,
    StorePolicy,
    User,
)


def _product(**overrides) -> Product:
    values = {
        "external_product_key": "demo:demo",
        "name": "Demo",
        "brand": "DemoLab",
        "brand_key": "demolab",
        "category_key": "whey_protein",
        "name_norm": "demo",
        "subtypes": ["whey"],
    }
    values.update(overrides)
    return Product(**values)


def _variant(product: Product, **overrides) -> ProductVariant:
    values = {
        "external_variant_key": "v1",
        "currency": "EGP",
        "size_label": "1 kg",
        "flavors": [],
    }
    values.update(overrides)
    variant = ProductVariant(**values)
    product.variants.append(variant)
    return variant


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


def test_variant_price_cannot_be_negative(session: Session) -> None:
    product = _product()
    _variant(product, price=Decimal("-1.00"))
    session.add(product)
    with pytest.raises(IntegrityError):
        session.commit()


def test_external_product_key_is_unique(session: Session) -> None:
    session.add(_product())
    session.commit()
    session.add(_product(name="Other", name_norm="other"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_external_variant_key_is_unique(session: Session) -> None:
    first = _product()
    _variant(first, external_variant_key="shared")
    session.add(first)
    session.commit()

    second = _product(
        external_product_key="other:other", name="Other", name_norm="other"
    )
    _variant(second, external_variant_key="shared")
    session.add(second)
    with pytest.raises(IntegrityError):
        session.commit()


def test_money_round_trips_as_decimal(session: Session) -> None:
    product = _product()
    variant = _variant(product, price=Decimal("1390.00"))
    session.add(product)
    session.commit()
    variant_id = variant.id
    session.expire_all()

    stored = session.get(ProductVariant, variant_id)
    assert stored is not None
    assert stored.price == Decimal("1390.00")
    assert isinstance(stored.price, Decimal)


def test_subtypes_and_flavors_round_trip_as_json(session: Session) -> None:
    product = _product(subtypes=["isolate", "whey"])
    _variant(product, flavors=["شوكليت", "فراولة"])
    session.add(product)
    session.commit()
    session.expire_all()

    stored = session.query(Product).one()
    assert stored.subtypes == ["isolate", "whey"]
    assert stored.variants[0].flavors == ["شوكليت", "فراولة"]


def test_deleting_product_cascades_to_variants(session: Session) -> None:
    product = _product()
    _variant(product, price=Decimal("100.00"))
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


def test_conversation_priority_is_constrained(session: Session) -> None:
    customer = Customer(display_name="Demo")
    session.add(customer)
    session.flush()

    session.add(
        Conversation(
            customer_id=customer.id,
            channel="website",
            priority="HIGH",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_conversation_priority_accepts_sid_values_and_null(session: Session) -> None:
    customer = Customer(display_name="Demo")
    session.add(customer)
    session.flush()

    session.add_all(
        [
            Conversation(
                customer_id=customer.id, channel="website", priority="URGENT"
            ),
            Conversation(
                customer_id=customer.id, channel="website", priority="MEDIUM"
            ),
            Conversation(
                customer_id=customer.id, channel="website", priority="NORMAL"
            ),
            Conversation(
                customer_id=customer.id, channel="website", priority=None
            ),
        ]
    )
    session.commit()

    assert session.query(Conversation).count() == 4
