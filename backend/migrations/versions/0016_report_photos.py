"""Allow three private photos on pilot drafts and reports."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def draft_states(*, photos: bool) -> None:
    op.drop_constraint("report_drafts_state_check", "report_drafts", type_="check")
    photo_state = ", 'photos'" if photos else ""
    op.create_check_constraint(
        "report_drafts_state_check",
        "report_drafts",
        "state IN ('category', 'description', 'transcribing', 'voice_review', 'voice_failed', "
        f"'location', 'confirm', 'submitted', 'expired'{photo_state})",
    )


def upgrade() -> None:
    # Snapshot pilot mode on drafts and add positions to preserve earlier single-photo records.
    op.add_column(
        "report_drafts",
        sa.Column(
            "pilot_workflow",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "report_drafts",
        sa.Column(
            "extra_photo_file_ids",
            ARRAY(sa.String(512)),
            server_default="{}",
            nullable=False,
        ),
    )
    draft_states(photos=True)
    op.add_column(
        "report_photos",
        sa.Column("position", sa.Integer(), server_default="1", nullable=False),
    )
    op.drop_constraint("report_photos_pkey", "report_photos", type_="primary")
    op.create_primary_key(
        "report_photos_pkey", "report_photos", ["report_id", "position"]
    )
    op.create_check_constraint(
        "report_photo_position", "report_photos", "position BETWEEN 1 AND 3"
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM report_photos WHERE position > 1)
               OR EXISTS (SELECT 1 FROM report_drafts WHERE pilot_workflow) THEN
                RAISE EXCEPTION 'Restore a backup to preserve pilot draft and photo records';
            END IF;
        END $$
    """)
    op.drop_constraint("report_photo_position", "report_photos", type_="check")
    op.drop_constraint("report_photos_pkey", "report_photos", type_="primary")
    op.create_primary_key("report_photos_pkey", "report_photos", ["report_id"])
    op.drop_column("report_photos", "position")
    draft_states(photos=False)
    op.drop_column("report_drafts", "extra_photo_file_ids")
    op.drop_column("report_drafts", "pilot_workflow")
