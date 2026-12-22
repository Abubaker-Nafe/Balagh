"""Keep inactive drafts out of the active conversation."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

ACTIVE = sa.text("state NOT IN ('submitted', 'expired')")
STATES = (
    "'category', 'description', 'transcribing', 'voice_review', "
    "'voice_failed', 'location', 'confirm', 'submitted'"
)


def upgrade() -> None:
    # Give older drafts an expiry value and extend the state constraint to admit expiration.
    op.add_column(
        "report_drafts",
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now() + interval '30 minutes'"),
            nullable=False,
        ),
    )
    op.add_column(
        "report_drafts",
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_constraint("report_drafts_state_check", "report_drafts", type_="check")
    op.create_check_constraint(
        "report_drafts_state_check", "report_drafts", f"state IN ({STATES}, 'expired')"
    )
    op.drop_index("one_open_draft_per_chat", table_name="report_drafts")
    op.create_index(
        "one_open_draft_per_chat", "report_drafts", ["chat_id"], unique=True,
        postgresql_where=ACTIVE,
    )
    op.create_index(
        "idle_draft_schedule", "report_drafts", ["expires_at"],
        postgresql_where=ACTIVE,
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM report_drafts WHERE state = 'expired') THEN
                RAISE EXCEPTION 'Restore the pre-upgrade backup to preserve expired drafts';
            END IF;
        END $$
        """
    )
    op.drop_index("idle_draft_schedule", table_name="report_drafts")
    op.drop_index("one_open_draft_per_chat", table_name="report_drafts")
    op.create_index(
        "one_open_draft_per_chat", "report_drafts", ["chat_id"], unique=True,
        postgresql_where=sa.text("state <> 'submitted'"),
    )
    op.drop_constraint("report_drafts_state_check", "report_drafts", type_="check")
    op.create_check_constraint(
        "report_drafts_state_check", "report_drafts", f"state IN ({STATES})"
    )
    op.drop_column("report_drafts", "cancel_requested")
    op.drop_column("report_drafts", "expires_at")
