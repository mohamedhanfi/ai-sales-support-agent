"""add telegram channel

Revision ID: d5e6f7a8b9c1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-10 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd5e6f7a8b9c1'
down_revision: str | None = 'd5e6f7a8b9c0'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('conversations', schema=None) as batch_op:
        batch_op.drop_constraint('ck_conversations_channel', type_='check')
        batch_op.create_check_constraint(
            'ck_conversations_channel',
            "channel IN ('website', 'whatsapp', 'telegram')"
        )


def downgrade() -> None:
    with op.batch_alter_table('conversations', schema=None) as batch_op:
        batch_op.drop_constraint('ck_conversations_channel', type_='check')
        batch_op.create_check_constraint(
            'ck_conversations_channel',
            "channel IN ('website', 'whatsapp')"
        )
