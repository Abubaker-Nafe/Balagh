"""Allow staff policy, analytics, and corpus synchronization in the queue."""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Extend the existing queue kind constraint to accept durable staff policy, analytics and synchronization jobs.
    op.drop_constraint("telegram_job_kind", "telegram_jobs", type_="check")
    op.create_check_constraint(
        "telegram_job_kind", "telegram_jobs",
        "kind IN ('message', 'transcribe', 'observe_photo', 'triage', 'staff_policy', 'staff_analytics', 'jenin_sync')",
    )


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM telegram_jobs WHERE kind IN ('staff_policy', 'staff_analytics', 'jenin_sync')
            ) THEN
                RAISE EXCEPTION 'Retain the recorded staff agent jobs before removing their job kinds';
            END IF;
        END $$;
    """)
    op.drop_constraint("telegram_job_kind", "telegram_jobs", type_="check")
    op.create_check_constraint(
        "telegram_job_kind", "telegram_jobs",
        "kind IN ('message', 'transcribe', 'observe_photo', 'triage')",
    )
