"""Track one mail intent per scheduled slot. No historical sends are backfilled."""

import sqlalchemy as sa
from alembic import op

revision = "98ad37d270c1"
down_revision = "e769a9dfb444"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scheduled_mail",
        sa.Column(
            "digest_id",
            sa.Uuid(),
            sa.ForeignKey("digests.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "subscription",
            sa.Uuid(),
            sa.ForeignKey("digests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slot", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.UniqueConstraint("subscription", "slot", name="uq_mail_slot"),
    )
    op.create_index("ix_scheduled_mail_state", "scheduled_mail", ["state", "slot"])


def downgrade():
    # Refuse to discard delivery history during a rollback.
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT FROM scheduled_mail)")):
        raise RuntimeError("Archive and reconcile scheduled mail before downgrading")
    op.drop_table("scheduled_mail")
