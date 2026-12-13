"""add ai reply feedback table and ai_runs review_status

Revision ID: h3c4d5d6e7f8
Revises: g2a3b4c5d6e7
Create Date: 2026-12-13 23:05:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'h3c4d5d6e7f8'
down_revision: str | None = 'g2a3b4c5d6e7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'ai_reply_feedback',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=False),
        sa.Column('conversation_id', sa.Integer(), nullable=False),
        sa.Column('staff_user_id', sa.Integer(), nullable=False),
        sa.Column('rating', sa.String(length=10), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint("rating IN ('up', 'down')", name='ck_ai_reply_feedback_rating'),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['staff_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('message_id', 'staff_user_id', name='uq_ai_reply_feedback_message_staff'),
    )
    op.create_index(
        'ix_ai_reply_feedback_conversation_id',
        'ai_reply_feedback',
        ['conversation_id'],
        unique=False,
    )
    op.add_column(
        'ai_runs',
        sa.Column('review_status', sa.String(length=20), server_default='pending', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('ai_runs', 'review_status')
    op.drop_index('ix_ai_reply_feedback_conversation_id', table_name='ai_reply_feedback')
    op.drop_table('ai_reply_feedback')
