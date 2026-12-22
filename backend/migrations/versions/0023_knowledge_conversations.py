"""Track citizen Q&A separately from report drafts."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Persist the citizen question-mode expiry separately from any unfinished reporting draft.
    op.create_table(
        "knowledge_conversations",
        sa.Column("citizen_id", sa.BigInteger(), sa.ForeignKey("citizen_accounts.telegram_user_id"),
                  primary_key=True, autoincrement=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("knowledge_conversations")
