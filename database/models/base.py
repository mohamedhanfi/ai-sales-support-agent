"""Declarative base and shared helpers for the data layer."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models."""


def utcnow() -> datetime:
    """Return the current UTC time as a naive ``datetime``.

    SQLite does not preserve timezones, so the project stores naive UTC values
    everywhere and converts them at display time (SID 6.2).
    """

    return datetime.now(timezone.utc).replace(tzinfo=None)


__all__ = ["Base", "utcnow"]
