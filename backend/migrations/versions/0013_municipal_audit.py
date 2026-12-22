"""Store actor and state changes for municipal administration."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Store scoped administration changes in their own audit table, separate from report events.
    op.create_table(
        "municipal_audit",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "municipality_id",
            sa.String(32),
            sa.ForeignKey("municipalities.id"),
            nullable=False,
        ),
        sa.Column(
            "actor_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=False
        ),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("before", postgresql.JSONB(), nullable=False),
        sa.Column("after", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_municipal_audit_municipality_id", "municipal_audit", ["municipality_id"]
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM municipal_audit) THEN
                RAISE EXCEPTION 'Restore a backup to preserve municipal audit history';
            END IF;
        END $$
    """)
    op.drop_table("municipal_audit")
