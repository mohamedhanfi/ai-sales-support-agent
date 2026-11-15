"""catalog products/variants rebuild and funnel state

Revision ID: b7c9d1e2f3a4
Revises: 3a1b2c4d5e6f
Create Date: 2026-11-14 15:30:00.000000

The catalog moves to a two-level shape (product + one variant per source row)
and the funnel adds ``conversations.funnel_state`` plus ``ai_runs.stage`` and
``ai_runs.llm_called``.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "b7c9d1e2f3a4"
down_revision: str | None = "3a1b2c4d5e6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("product_variants")
    op.drop_table("products")

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("external_product_key", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("brand", sa.String(length=255), nullable=False),
        sa.Column("brand_en", sa.String(length=255), nullable=True),
        sa.Column("brand_key", sa.String(length=120), nullable=False),
        sa.Column("category_key", sa.String(length=80), nullable=False),
        sa.Column("category_ar", sa.String(length=255), nullable=True),
        sa.Column("subtypes", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("name_norm", sa.Text(), nullable=False),
        sa.Column("brand_norm", sa.Text(), nullable=True),
        sa.Column("category_norm", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "external_product_key", name="uq_products_external_key"
        ),
    )
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.create_index("ix_products_is_active", ["is_active"], unique=False)
        batch_op.create_index("ix_products_name_norm", ["name_norm"], unique=False)
        batch_op.create_index("ix_products_brand_key", ["brand_key"], unique=False)
        batch_op.create_index(
            "ix_products_category_key", ["category_key"], unique=False
        )

    op.create_table(
        "product_variants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column(
            "external_variant_key", sa.String(length=120), nullable=False
        ),
        sa.Column("size_label", sa.String(length=255), nullable=True),
        sa.Column("servings", sa.Integer(), nullable=True),
        sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("flavors", sa.JSON(), nullable=False),
        sa.Column("flavors_norm", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("ingredients", sa.Text(), nullable=True),
        sa.Column("specifications", sa.Text(), nullable=True),
        sa.Column("suitable_for", sa.Text(), nullable=True),
        sa.Column("warnings", sa.Text(), nullable=True),
        sa.Column("product_url", sa.String(length=2048), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "price IS NULL OR price >= 0",
            name="ck_product_variants_price_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "external_variant_key", name="uq_product_variants_external_key"
        ),
    )
    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.create_index(
            "ix_product_variants_product_id", ["product_id"], unique=False
        )

    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("funnel_state", sa.JSON(), nullable=True))

    with op.batch_alter_table("ai_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("stage", sa.String(length=20), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "llm_called",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("ai_runs", schema=None) as batch_op:
        batch_op.drop_column("llm_called")
        batch_op.drop_column("stage")

    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.drop_column("funnel_state")

    op.drop_table("product_variants")
    op.drop_table("products")

    # Restore the Phase 1 / 3a product shape so a full downgrade still works.
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("external_product_key", sa.String(length=120), nullable=True),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("brand", sa.String(length=255), nullable=True),
        sa.Column("category", sa.String(length=255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("ingredients", sa.Text(), nullable=True),
        sa.Column("specifications", sa.Text(), nullable=True),
        sa.Column("available_sizes", sa.Text(), nullable=True),
        sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("raw_price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("price_min", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("price_max", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("flavor", sa.Text(), nullable=True),
        sa.Column("suitable_for", sa.Text(), nullable=True),
        sa.Column("warnings", sa.Text(), nullable=True),
        sa.Column("product_url", sa.String(length=2048), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("name_norm", sa.Text(), nullable=False),
        sa.Column("brand_norm", sa.Text(), nullable=True),
        sa.Column("category_norm", sa.Text(), nullable=True),
        sa.Column("description_norm", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "price IS NULL OR price >= 0",
            name="ck_products_price_non_negative",
        ),
        sa.CheckConstraint(
            "raw_price IS NULL OR raw_price >= 0",
            name="ck_products_raw_price_non_negative",
        ),
        sa.CheckConstraint(
            "price_min IS NULL OR price_min >= 0",
            name="ck_products_price_min_non_negative",
        ),
        sa.CheckConstraint(
            "price_max IS NULL OR price_max >= 0",
            name="ck_products_price_max_non_negative",
        ),
        sa.CheckConstraint(
            "price_min IS NULL OR price_max IS NULL OR price_min <= price_max",
            name="ck_products_price_range_order",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "external_product_key", name="uq_products_external_key"
        ),
    )
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.create_index("ix_products_is_active", ["is_active"], unique=False)
        batch_op.create_index("ix_products_name_norm", ["name_norm"], unique=False)

    op.create_table(
        "product_variants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("option_name", sa.String(length=120), nullable=True),
        sa.Column("option_value", sa.String(length=255), nullable=True),
        sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("sku", sa.String(length=120), nullable=True),
        sa.Column("flavor", sa.Text(), nullable=True),
        sa.Column("product_url", sa.String(length=2048), nullable=True),
        sa.CheckConstraint(
            "price IS NULL OR price >= 0",
            name="ck_product_variants_price_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.create_index(
            "ix_product_variants_product_id", ["product_id"], unique=False
        )
        batch_op.create_index("ix_product_variants_sku", ["sku"], unique=False)
