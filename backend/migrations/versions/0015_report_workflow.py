"""Add opt-in pilot workflow fields and preserve existing report states."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add optional citizen/input fields and workflow timing while retaining historical report statuses.
    op.add_column("report_drafts", sa.Column("input_method", sa.String(16)))
    op.add_column(
        "reports",
        sa.Column(
            "citizen_id",
            sa.BigInteger(),
            sa.ForeignKey("citizen_accounts.telegram_user_id"),
        ),
    )
    op.create_index("ix_reports_citizen_id", "reports", ["citizen_id"])
    op.add_column("reports", sa.Column("input_method", sa.String(16)))
    op.add_column(
        "reports",
        sa.Column(
            "pilot_workflow", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "reports",
        sa.Column(
            "status_changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    for field in ("review_due_at", "resolution_due_at", "information_due_at"):
        op.add_column("reports", sa.Column(field, sa.DateTime(timezone=True)))
    op.add_column("reports", sa.Column("resolution_target_hours", sa.Integer()))
    op.add_column("reports", sa.Column("closure_type", sa.String(20)))
    op.execute("""
        UPDATE reports r SET citizen_id = c.telegram_user_id
        FROM report_drafts d JOIN citizen_accounts c ON c.telegram_user_id = d.chat_id
        WHERE d.id = r.draft_id
    """)
    op.execute("""
        UPDATE reports r SET status_changed_at = COALESCE(
            r.closed_at,
            (SELECT max(e.created_at) FROM report_events e
             WHERE e.report_id = r.id AND e.action = 'status_changed'),
            r.created_at)
    """)
    op.drop_constraint("report_status", "reports", type_="check")
    op.alter_column("reports", "status", type_=sa.String(20))
    op.create_check_constraint(
        "report_status",
        "reports",
        "(NOT pilot_workflow AND status IN ('open', 'in_progress', 'closed')) OR "
        "(pilot_workflow AND status IN ('submitted', 'under_review', "
        "'needs_information', 'accepted', 'in_progress', 'resolved', 'rejected', 'closed'))",
    )
    op.create_check_constraint(
        "report_closure_type",
        "reports",
        "(pilot_workflow AND status = 'closed') = (closure_type IS NOT NULL) AND "
        "(closure_type IS NULL OR closure_type IN "
        "('no_response', 'administrative', 'verified', 'duplicate_linked'))",
    )
    op.create_check_constraint(
        "report_pilot_target",
        "reports",
        "NOT pilot_workflow OR (citizen_id IS NOT NULL AND resolution_target_hours IS NOT NULL "
        "AND resolution_target_hours BETWEEN 1 AND 8760)",
    )
    op.create_check_constraint(
        "report_information_deadline",
        "reports",
        "(status = 'needs_information') = (information_due_at IS NOT NULL)",
    )
    op.create_index(
        "report_information_schedule",
        "reports",
        ["information_due_at"],
        postgresql_where=sa.text("status = 'needs_information'"),
    )
    op.add_column(
        "report_events",
        sa.Column(
            "actor_citizen_id",
            sa.BigInteger(),
            sa.ForeignKey("citizen_accounts.telegram_user_id"),
        ),
    )
    op.add_column("report_events", sa.Column("closure_type", sa.String(20)))
    op.alter_column("report_events", "reason", type_=sa.String(1000))
    for field in ("previous_status", "new_status"):
        op.alter_column("report_events", field, type_=sa.String(20))


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM reports WHERE pilot_workflow OR input_method IS NOT NULL)
               OR EXISTS (SELECT 1 FROM report_drafts WHERE input_method IS NOT NULL) THEN
                RAISE EXCEPTION 'Restore a backup to preserve workflow and input provenance';
            END IF;
        END $$
    """)
    for field in ("previous_status", "new_status"):
        op.alter_column("report_events", field, type_=sa.String(16))
    op.alter_column("report_events", "reason", type_=sa.String(250))
    op.drop_column("report_events", "closure_type")
    op.drop_column("report_events", "actor_citizen_id")
    op.drop_index("report_information_schedule", table_name="reports")
    op.drop_constraint("report_information_deadline", "reports", type_="check")
    op.drop_constraint("report_pilot_target", "reports", type_="check")
    op.drop_constraint("report_closure_type", "reports", type_="check")
    op.drop_constraint("report_status", "reports", type_="check")
    op.alter_column("reports", "status", type_=sa.String(16))
    op.create_check_constraint(
        "report_status", "reports", "status IN ('open', 'in_progress', 'closed')"
    )
    for field in (
        "closure_type",
        "resolution_target_hours",
        "information_due_at",
        "resolution_due_at",
        "review_due_at",
        "status_changed_at",
        "pilot_workflow",
        "input_method",
    ):
        op.drop_column("reports", field)
    op.drop_index("ix_reports_citizen_id", table_name="reports")
    op.drop_column("reports", "citizen_id")
    op.drop_column("report_drafts", "input_method")
