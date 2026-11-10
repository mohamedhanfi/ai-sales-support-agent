"""SQLAlchemy models for Phase 1.

Importing this package registers every table on ``Base.metadata`` so Alembic
autogenerate and the test fixtures see the full schema.
"""

from database.models.base import Base, utcnow
from database.models.knowledge import Faq, StorePolicy
from database.models.product import Product, ProductVariant
from database.models.user import User

__all__ = [
    "Base",
    "Faq",
    "Product",
    "ProductVariant",
    "StorePolicy",
    "User",
    "utcnow",
]
