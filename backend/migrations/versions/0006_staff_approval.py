"""Keep provisional routes and the policy shown to staff separate from decisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep the category-derived provisional department and captured policy separate from official staff decisions.
    op.add_column("reports", sa.Column("provisional_department_id", sa.Integer()))
    op.create_foreign_key(
        "reports_provisional_department_id_fkey",
        "reports",
        "departments",
        ["provisional_department_id"],
        ["id"],
    )
    op.add_column("triage_analyses", sa.Column("policy_snapshot", postgresql.JSONB()))


def downgrade() -> None:
    op.drop_column("triage_analyses", "policy_snapshot")
    op.drop_column("reports", "provisional_department_id")
