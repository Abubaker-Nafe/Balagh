"""Track the last successful worker check-in."""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Persist a timestamp for each named Worker so Admin health can detect a stale check-in.
    op.create_table(
        "worker_check_ins",
        sa.Column("name", sa.String(32), primary_key=True),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("worker_check_ins")
