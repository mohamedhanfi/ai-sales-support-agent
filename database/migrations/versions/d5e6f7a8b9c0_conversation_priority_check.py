"""Constrain conversation priority to the SID 4.3 values

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-11-26 14:10:00.000000

``handoff_events.priority`` already enforces ``URGENT`` / ``MEDIUM`` /
``NORMAL``; ``conversations.priority`` accepted any string. This migration
applies the same SID 4.3 enum to the conversation row. The column stays
nullable: SQLite treats ``NULL`` in ``IN (...)`` as passing.
"""

from collections.abc import Sequence

from alembic import op


revision: str = "d5e6f7a8b9c0"
down_revision: str | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "ck_conversations_priority",
            "priority IN ('URGENT', 'MEDIUM', 'NORMAL')",
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.drop_constraint("ck_conversations_priority", type_="check")
