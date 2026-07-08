"""add cache_slug to digest_cache

Revision ID: e769a9dfb444
Revises: e79d6042c169
Create Date: 2026-07-09 01:50:00.521177

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e769a9dfb444'
down_revision: Union[str, Sequence[str], None] = 'e79d6042c169'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("digest_cache", sa.Column("cache_slug", sa.String(), nullable=True))
    op.create_index("idx_digest_cache_slug", "digest_cache", ["cache_slug"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("idx_digest_cache_slug", table_name="digest_cache")
    op.drop_column("digest_cache", "cache_slug")
