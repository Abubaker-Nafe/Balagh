"""Store single-use website grants, citizen sessions and owned feedback."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def create_credentials(table: str, *columns: sa.Column) -> None:
    op.create_table(
        table,
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("citizen_id", sa.BigInteger(), sa.ForeignKey("citizen_accounts.telegram_user_id"),
                  nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *columns,
    )
    op.create_index(f"ix_{table}_citizen_id", table, ["citizen_id"])


def upgrade() -> None:
    # Separate short-lived single-use login grants from revocable website sessions and citizen feedback.
    create_credentials("website_login_tokens", sa.Column("used_at", sa.DateTime(timezone=True)))
    create_credentials(
        "citizen_web_sessions",
        sa.Column("csrf_token", sa.String(64), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "citizen_feedback",
        sa.Column("report_id", sa.BigInteger(), sa.ForeignKey("reports.id"), primary_key=True),
        sa.Column("citizen_id", sa.BigInteger(), sa.ForeignKey("citizen_accounts.telegram_user_id"),
                  nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="citizen_feedback_rating"),
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM citizen_feedback)
               OR EXISTS (SELECT 1 FROM citizen_web_sessions)
               OR EXISTS (SELECT 1 FROM website_login_tokens) THEN
                RAISE EXCEPTION 'Restore a backup to preserve citizen records';
            END IF;
        END $$
    """)
    op.drop_table("citizen_feedback")
    op.drop_table("citizen_web_sessions")
    op.drop_table("website_login_tokens")
