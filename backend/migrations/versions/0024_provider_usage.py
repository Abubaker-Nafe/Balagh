"""Track provider requests and municipal usage estimates."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Index provider request timestamps for shared budget checks and municipal usage review.
    op.create_table(
        "provider_requests",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("municipality_id", sa.String(32), sa.ForeignKey("municipalities.id"), nullable=False),
        sa.Column("provider", sa.String(24), nullable=False),
        sa.Column("model", sa.String(160), nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False, server_default="reserved"),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("audio_seconds", sa.Numeric(12, 6)),
        sa.Column("estimated_cost_usd", sa.Numeric(20, 10)),
        sa.CheckConstraint("operation IN ('transcription', 'vision', 'triage')", name="provider_request_operation"),
        sa.CheckConstraint("outcome IN ('reserved', 'responded', 'failed')", name="provider_request_outcome"),
        sa.CheckConstraint("input_tokens >= 0 AND output_tokens >= 0", name="provider_request_token_counts"),
        sa.CheckConstraint("audio_seconds >= 0 AND estimated_cost_usd >= 0", name="provider_request_usage_amounts"),
    )
    op.create_index("provider_requests_budget", "provider_requests", ["provider", "requested_at"])
    op.create_index("provider_requests_municipal_review", "provider_requests", ["municipality_id", "requested_at"])


def downgrade() -> None:
    op.drop_table("provider_requests")
