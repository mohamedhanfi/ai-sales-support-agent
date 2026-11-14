"""variant flavor and source url

Revision ID: 3a1b2c4d5e6f
Revises: 2f5aea35c96a
Create Date: 2026-11-14 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3a1b2c4d5e6f'
down_revision: str | None = '2f5aea35c96a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('product_variants', schema=None) as batch_op:
        batch_op.add_column(sa.Column('flavor', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('product_url', sa.String(length=2048), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('product_variants', schema=None) as batch_op:
        batch_op.drop_column('product_url')
        batch_op.drop_column('flavor')
