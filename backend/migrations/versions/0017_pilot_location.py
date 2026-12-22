"""Persist written locations and bounded pilot clarification."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def draft_states(*, clarification: bool) -> None:
    op.drop_constraint("report_drafts_state_check", "report_drafts", type_="check")
    more = ", 'loc_clarify', 'detail_clarify'" if clarification else ""
    op.create_check_constraint(
        "report_drafts_state_check",
        "report_drafts",
        "state IN ('category', 'description', 'transcribing', 'voice_review', 'voice_failed', "
        f"'location', 'photos', 'confirm', 'submitted', 'expired'{more})",
    )


def upgrade() -> None:
    # Track written location usability and clarification progress separately from coordinates.
    op.add_column("report_drafts", sa.Column("written_location", sa.String(500)))
    op.add_column(
        "report_drafts",
        sa.Column(
            "written_location_usable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "report_drafts",
        sa.Column("detail_rounds", sa.Integer(), nullable=False, server_default="0"),
    )
    for table in ("report_drafts", "reports"):
        op.add_column(
            table,
            sa.Column(
                "details_missing",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )
    draft_states(clarification=True)
    op.add_column("reports", sa.Column("written_location", sa.String(500)))
    op.add_column(
        "reports",
        sa.Column("location_kind", sa.String(16), nullable=False, server_default="pin"),
    )
    op.alter_column("reports", "latitude", nullable=True)
    op.alter_column("reports", "longitude", nullable=True)
    op.create_check_constraint(
        "report_location_kind",
        "reports",
        "(location_kind = 'pin' AND latitude IS NOT NULL AND longitude IS NOT NULL "
        "AND written_location IS NULL) OR "
        "(pilot_workflow AND location_kind IN ('written', 'unclear') AND latitude IS NULL "
        "AND longitude IS NULL AND written_location IS NOT NULL)",
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM reports WHERE location_kind <> 'pin' OR details_missing)
               OR EXISTS (SELECT 1 FROM report_drafts WHERE written_location IS NOT NULL
                          OR details_missing OR detail_rounds > 0) THEN
                RAISE EXCEPTION 'Restore a backup to preserve written locations and clarification';
            END IF;
        END $$
    """)
    op.drop_constraint("report_location_kind", "reports", type_="check")
    op.alter_column("reports", "latitude", nullable=False)
    op.alter_column("reports", "longitude", nullable=False)
    op.drop_column("reports", "location_kind")
    op.drop_column("reports", "written_location")
    draft_states(clarification=False)
    for table in ("report_drafts", "reports"):
        op.drop_column(table, "details_missing")
    for field in ("detail_rounds", "written_location_usable", "written_location"):
        op.drop_column("report_drafts", field)
