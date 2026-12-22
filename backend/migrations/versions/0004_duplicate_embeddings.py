"""Store the contributing semantic similarity for duplicate candidates."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Constrain optional cosine similarity to the supported range used by the duplicate ranker.
    op.add_column("duplicate_candidates", sa.Column("semantic_similarity", sa.Float()))
    op.create_check_constraint(
        "duplicate_semantic_similarity_range",
        "duplicate_candidates",
        "semantic_similarity BETWEEN 0 AND 1",
    )


def downgrade() -> None:
    op.drop_constraint(
        "duplicate_semantic_similarity_range", "duplicate_candidates", type_="check"
    )
    op.drop_column("duplicate_candidates", "semantic_similarity")
