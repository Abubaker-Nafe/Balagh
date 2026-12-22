"""Add department membership and auditable report assignment."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add department membership and report assignee references before extending assignment audit history.
    op.add_column(
        "staff_users",
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id")),
    )
    op.add_column(
        "reports",
        sa.Column("assignee_id", sa.Integer(), sa.ForeignKey("staff_users.id")),
    )
    op.create_index("ix_reports_assignee_id", "reports", ["assignee_id"])
    for name in ("previous_assignee_id", "new_assignee_id"):
        op.add_column(
            "report_events",
            sa.Column(name, sa.Integer(), sa.ForeignKey("staff_users.id")),
        )
    op.add_column("report_events", sa.Column("reason", sa.String(250)))


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM reports WHERE assignee_id IS NOT NULL)
                OR EXISTS (SELECT 1 FROM report_events WHERE previous_assignee_id IS NOT NULL
                            OR new_assignee_id IS NOT NULL)
                OR EXISTS (SELECT 1 FROM staff_users WHERE department_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Restore a backup to preserve staff assignments';
            END IF;
        END $$
    """)
    op.drop_column("report_events", "reason")
    op.drop_column("report_events", "new_assignee_id")
    op.drop_column("report_events", "previous_assignee_id")
    op.drop_index("ix_reports_assignee_id", table_name="reports")
    op.drop_column("reports", "assignee_id")
    op.drop_column("staff_users", "department_id")
