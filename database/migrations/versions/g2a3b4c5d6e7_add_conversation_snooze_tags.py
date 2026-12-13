"""add conversations snooze and tags

Revision ID: g2a3b4c5d6e7
Revises: f1a2b3c4d5e6
Create Date: 2026-12-13 23:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'g2a3b4c5d6e7'
down_revision: str | None = 'f1a2b3c4d5e6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('conversations', sa.Column('snoozed_until', sa.DateTime(), nullable=True))
    op.add_column(
        'conversations',
        sa.Column('tags', sa.JSON(), server_default=sa.text("'[]'"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('conversations', 'tags')
    op.drop_column('conversations', 'snoozed_until')
