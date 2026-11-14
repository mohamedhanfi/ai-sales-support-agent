"""Product catalog models (SID 6.1, Phase 1).

Money is stored as ``Numeric(12, 2)`` and read back as ``Decimal``.

``price`` is the single price when every variant agrees; when variants carry
different prices it stays ``NULL`` and ``price_min`` / ``price_max`` hold the
range.  ``raw_price`` keeps the source value even when it is zero, which is
treated as "not a confirmed price" and never shown to customers.

The ``*_norm`` columns are derived search columns filled by the importer.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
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
        CheckConstraint(
            "price IS NULL OR price >= 0",
            name="ck_products_price_non_negative",
        ),
        CheckConstraint(
            "raw_price IS NULL OR raw_price >= 0",
            name="ck_products_raw_price_non_negative",
        ),
        CheckConstraint(
            "price_min IS NULL OR price_min >= 0",
            name="ck_products_price_min_non_negative",
        ),
        CheckConstraint(
            "price_max IS NULL OR price_max >= 0",
            name="ck_products_price_max_non_negative",
        ),
        CheckConstraint(
            "price_min IS NULL OR price_max IS NULL OR price_min <= price_max",
            name="ck_products_price_range_order",
        ),
        UniqueConstraint("external_product_key", name="uq_products_external_key"),
        Index("ix_products_is_active", "is_active"),
        Index("ix_products_name_norm", "name_norm"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    external_product_key: Mapped[str | None] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(500))
    brand: Mapped[str | None] = mapped_column(String(255))
    category: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    ingredients: Mapped[str | None] = mapped_column(Text)
    specifications: Mapped[str | None] = mapped_column(Text)
    available_sizes: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    raw_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    price_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    price_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8))
    flavor: Mapped[str | None] = mapped_column(Text)
    suitable_for: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[str | None] = mapped_column(Text)
    product_url: Mapped[str | None] = mapped_column(String(2048))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    # Derived search columns (proposed SID change; filled by the importer).
    name_norm: Mapped[str] = mapped_column(Text, default="")
    brand_norm: Mapped[str | None] = mapped_column(Text)
    category_norm: Mapped[str | None] = mapped_column(Text)
    description_norm: Mapped[str | None] = mapped_column(Text)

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
        Index("ix_product_variants_product_id", "product_id"),
        Index("ix_product_variants_sku", "sku"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE")
    )
    # SID 6.1 proposed size/flavor; the real data also has colors and custom
    # labels, so the approved Phase 1 shape is a generic option pair.
    option_name: Mapped[str | None] = mapped_column(String(120))
    option_value: Mapped[str | None] = mapped_column(String(255))
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8))
    sku: Mapped[str | None] = mapped_column(String(120))
    # Each source row has its own store page and flavor, so keep both on the
    # variant instead of forcing the model to reuse the product-level URL.
    flavor: Mapped[str | None] = mapped_column(Text)
    product_url: Mapped[str | None] = mapped_column(String(2048))

    product: Mapped[Product] = relationship(back_populates="variants")


__all__ = ["Product", "ProductVariant"]
