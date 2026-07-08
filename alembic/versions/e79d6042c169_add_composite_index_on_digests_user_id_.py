"""add composite index on digests user_id title created_at

Revision ID: e79d6042c169
Revises: c4ac08272d18
Create Date: 2026-07-06 16:24:46.002120

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e79d6042c169'
down_revision: Union[str, Sequence[str], None] = 'c4ac08272d18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        'idx_digests_user_title_created',
        'digests',
        ['user_id', 'title', sa.text('created_at DESC')],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('idx_digests_user_title_created', table_name='digests')
