"""Persist model-versioned duplicate report embeddings."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Store vector cache identity using the report, model version and exact input hash.
    op.create_table(
        "report_embeddings",
        sa.Column("report_id", sa.BigInteger(), sa.ForeignKey("reports.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("model_version", sa.String(160), primary_key=True),
        sa.Column("input_sha256", sa.String(64), primary_key=True),
        sa.Column("embedding", VECTOR(384), nullable=False),
    )
    op.create_index("report_embeddings_model_input", "report_embeddings", ["model_version", "input_sha256"])


def downgrade() -> None:
    op.drop_table("report_embeddings")
