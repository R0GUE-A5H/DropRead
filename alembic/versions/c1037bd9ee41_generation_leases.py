"""Persist generation claims before provider work begins."""

import sqlalchemy as sa
from alembic import op

revision = "c1037bd9ee41"
down_revision = "98ad37d270c1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("scheduled_mail", sa.Column("generation_token", sa.Uuid()))
    op.add_column(
        "scheduled_mail", sa.Column("lease_until", sa.DateTime(timezone=True))
    )
    op.add_column(
        "scheduled_mail",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade():
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS(SELECT FROM scheduled_mail WHERE state IN ('queued','generating'))"
        )
    ):
        raise RuntimeError("Drain generation jobs before removing their leases")
    for column in ("attempts", "lease_until", "generation_token"):
        op.drop_column("scheduled_mail", column)
