"""Add a fresh retry budget while preserving lifetime attempt numbers."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Store the retry cycle offset separately from total attempts so recovery preserves history.
    op.add_column(
        "telegram_jobs",
        sa.Column(
            "retry_from_attempt", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.create_table(
        "telegram_delivery_retries",
        sa.Column(
            "job_id",
            sa.BigInteger(),
            sa.ForeignKey("telegram_jobs.id"),
            primary_key=True,
        ),
        sa.Column("attempts_before", sa.Integer(), primary_key=True),
        sa.Column(
            "actor_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM telegram_delivery_retries) THEN
                RAISE EXCEPTION 'Restore a backup to preserve notification recovery history';
            END IF;
        END $$
    """)
    op.drop_table("telegram_delivery_retries")
    op.drop_column("telegram_jobs", "retry_from_attempt")
