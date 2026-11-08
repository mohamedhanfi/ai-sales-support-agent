"""SQLAlchemy declarative base.

Phase 0 exposes the base only; tables arrive in Phase 1.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models."""


__all__ = ["Base"]
