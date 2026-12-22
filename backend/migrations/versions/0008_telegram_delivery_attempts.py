"""Record the outcome of each Telegram delivery attempt."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use job ID and attempt number to preserve each delivery outcome independently.
    op.create_table(
        "telegram_delivery_attempts",
        sa.Column("job_id", sa.BigInteger(), sa.ForeignKey("telegram_jobs.id"), primary_key=True),
        sa.Column("attempt", sa.Integer(), primary_key=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("telegram_message_id", sa.BigInteger()),
        sa.CheckConstraint("attempt > 0", name="telegram_delivery_attempt_number"),
        sa.CheckConstraint(
            "outcome IN ('sent', 'retry', 'failed', 'lease_expired')",
            name="telegram_delivery_attempt_outcome",
        ),
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM telegram_delivery_attempts) THEN
                RAISE EXCEPTION 'Restore the pre-upgrade backup to preserve delivery history';
            END IF;
        END $$
        """
    )
    op.drop_table("telegram_delivery_attempts")
