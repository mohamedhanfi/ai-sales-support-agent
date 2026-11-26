"""ai_runs.blocked_reason, catalog updated_at and the channel check

Revision ID: c4d5e6f7a8b9
Revises: b7c9d1e2f3a4
Create Date: 2026-11-26 10:00:00.000000

Adds the three pieces the models already rely on:

* ``ai_runs.blocked_reason`` — the output-guard reason the conversation detail
  endpoint reads (SID 5.9, 9). Without the column that endpoint raises
  ``AttributeError`` as soon as a conversation has one AI run.
* ``products.updated_at`` / ``product_variants.updated_at`` — refreshed by the
  importer on every upsert so price freshness is measurable.
* ``ck_conversations_channel`` — the SID channel enum was enforced only in
  Python before this migration.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "c4d5e6f7a8b9"
down_revision: str | None = "b7c9d1e2f3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("ai_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("blocked_reason", sa.String(length=80), nullable=True)
        )

    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
        )

    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
        )

    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "ck_conversations_channel",
            "channel IN ('website', 'whatsapp')",
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.drop_constraint("ck_conversations_channel", type_="check")

    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.drop_column("updated_at")

    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_column("updated_at")

    with op.batch_alter_table("ai_runs", schema=None) as batch_op:
        batch_op.drop_column("blocked_reason")
