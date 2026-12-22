"""Add staff-controlled report statuses and closure history."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Default existing reports to open, then backfill closed status from recorded repair time.
    op.add_column(
        "reports",
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
    )
    op.add_column(
        "reports",
        sa.Column("status_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("reports", sa.Column("closed_at", sa.DateTime(timezone=True)))
    op.execute(
        "UPDATE reports SET status = 'closed', closed_at = repaired_at "
        "WHERE repaired_at IS NOT NULL"
    )
    op.create_check_constraint(
        "report_status", "reports", "status IN ('open', 'in_progress', 'closed')"
    )
    op.create_check_constraint(
        "report_close_time",
        "reports",
        "(status = 'closed') = (closed_at IS NOT NULL) "
        "AND (closed_at IS NULL OR closed_at >= created_at)",
    )
    op.create_index(
        "report_history_scope",
        "reports",
        ["municipality_id", "closed_at", "id"],
        postgresql_where=sa.text("status = 'closed'"),
    )
    op.add_column("report_events", sa.Column("previous_status", sa.String(16)))
    op.add_column("report_events", sa.Column("new_status", sa.String(16)))


def downgrade() -> None:
    op.execute("DELETE FROM report_events WHERE action = 'status_changed'")
    op.drop_column("report_events", "new_status")
    op.drop_column("report_events", "previous_status")
    op.drop_index("report_history_scope", table_name="reports")
    op.drop_constraint("report_close_time", "reports", type_="check")
    op.drop_constraint("report_status", "reports", type_="check")
    op.drop_column("reports", "closed_at")
    op.drop_column("reports", "status_version")
    op.drop_column("reports", "status")
