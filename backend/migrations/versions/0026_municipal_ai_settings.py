"""Add municipal AI feature settings with behavior-preserving defaults."""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use database defaults for the new municipal feature flags so existing deployments retain behavior.
    op.create_table(
        "municipal_ai_settings",
        sa.Column("municipality_id", sa.String(32), sa.ForeignKey("municipalities.id"), primary_key=True),
        sa.Column("transcription", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("photo_observation", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("evidence_and_priority", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("semantic_duplicates", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("public_policy_answers", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("staff_policy_search", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_table("municipal_ai_settings")
