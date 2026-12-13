"""add message sending status

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c1
Create Date: 2026-12-11 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e6f7a8b9c0d1'
down_revision: str | None = 'd5e6f7a8b9c1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.drop_constraint('ck_messages_message_status', type_='check')
        batch_op.create_check_constraint(
            'ck_messages_message_status',
            "message_status IN ('received', 'queued', 'sending', 'sent', 'failed')"
        )


def downgrade() -> None:
    # A message left in ``sending`` has no meaning in the old schema.
    op.execute("UPDATE messages SET message_status = 'failed' WHERE message_status = 'sending'")
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.drop_constraint('ck_messages_message_status', type_='check')
        batch_op.create_check_constraint(
            'ck_messages_message_status',
            "message_status IN ('received', 'queued', 'sent', 'failed')"
        )
