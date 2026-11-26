"""Product catalog models (SID 6.1, Phase 3 data rebuild).

One product is one (``brand_key``, normalized name) pair. One source row is one
variant. Missing source values stay ``NULL``; nothing is guessed.

``subtypes`` and ``flavors`` are JSON lists. The ``*_norm`` columns are derived
search columns filled by the importer.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base, utcnow


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("external_product_key", name="uq_products_external_key"),
        Index("ix_products_is_active", "is_active"),
        Index("ix_products_name_norm", "name_norm"),
        Index("ix_products_brand_key", "brand_key"),
        Index("ix_products_category_key", "category_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # brand_key + normalized name, stable across imports.
    external_product_key: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(500))
    brand: Mapped[str] = mapped_column(String(255))
    brand_en: Mapped[str | None] = mapped_column(String(255), nullable=True)
    brand_key: Mapped[str] = mapped_column(String(120))
    category_key: Mapped[str] = mapped_column(String(80))
    category_ar: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subtypes: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Refreshed by the importer on every upsert (price freshness).
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    # Derived search columns (filled by the importer).
    name_norm: Mapped[str] = mapped_column(Text, default="")
    brand_norm: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_norm: Mapped[str | None] = mapped_column(Text, nullable=True)

    variants: Mapped[list["ProductVariant"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariant.id",
    )


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        CheckConstraint(
            "price IS NULL OR price >= 0",
            name="ck_product_variants_price_non_negative",
        ),
        UniqueConstraint(
            "external_variant_key", name="uq_product_variants_external_key"
        ),
        Index("ix_product_variants_product_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE")
    )
    # The source `Product ID`; unique across the workbook.
    external_variant_key: Mapped[str] = mapped_column(String(120))
    size_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    servings: Mapped[int | None] = mapped_column(nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8))
    flavors: Mapped[list[str]] = mapped_column(JSON, default=list)
    flavors_norm: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    ingredients: Mapped[str | None] = mapped_column(Text, nullable=True)
    specifications: Mapped[str | None] = mapped_column(Text, nullable=True)
    suitable_for: Mapped[str | None] = mapped_column(Text, nullable=True)
    warnings: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Refreshed by the importer on every upsert (price freshness).
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )

    product: Mapped[Product] = relationship(back_populates="variants")


__all__ = ["Product", "ProductVariant"]
