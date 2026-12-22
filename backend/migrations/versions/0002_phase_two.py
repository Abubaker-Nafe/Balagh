"""Add draft transcription and private report photos."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # New media fields are nullable so previously submitted text reports and drafts remain valid.
    op.add_column("report_drafts", sa.Column("voice_file_id", sa.String(512)))
    op.add_column("report_drafts", sa.Column("transcript", sa.String(1000)))
    op.add_column("report_drafts", sa.Column("photo_file_id", sa.String(512)))
    op.drop_constraint("report_drafts_state_check", "report_drafts", type_="check")
    op.create_check_constraint(
        "report_drafts_state_check",
        "report_drafts",
        "state IN ('category', 'description', 'transcribing', 'voice_review', "
        "'voice_failed', 'location', 'confirm', 'submitted')",
    )
    op.add_column(
        "telegram_jobs",
        sa.Column("kind", sa.String(16), nullable=False, server_default="message"),
    )
    op.create_check_constraint(
        "telegram_job_kind",
        "telegram_jobs",
        "kind IN ('message', 'transcribe', 'observe_photo')",
    )
    op.create_table(
        "report_photos",
        sa.Column(
            "report_id", sa.BigInteger(), sa.ForeignKey("reports.id"), primary_key=True
        ),
        sa.Column("telegram_file_id", sa.String(512)),
        sa.Column("jpeg_bytes", sa.LargeBinary()),
        sa.Column("observation", sa.String(1000)),
    )


def downgrade() -> None:
    op.drop_table("report_photos")
    op.execute("DELETE FROM telegram_jobs WHERE kind <> 'message'")
    op.drop_constraint("telegram_job_kind", "telegram_jobs", type_="check")
    op.drop_column("telegram_jobs", "kind")
    op.execute(
        "UPDATE report_drafts SET state = 'description', version = version + 1 "
        "WHERE state IN ('transcribing', 'voice_review', 'voice_failed')"
    )
    op.drop_constraint("report_drafts_state_check", "report_drafts", type_="check")
    op.create_check_constraint(
        "report_drafts_state_check",
        "report_drafts",
        "state IN ('category', 'description', 'location', 'confirm', 'submitted')",
    )
    op.drop_column("report_drafts", "photo_file_id")
    op.drop_column("report_drafts", "transcript")
    op.drop_column("report_drafts", "voice_file_id")
