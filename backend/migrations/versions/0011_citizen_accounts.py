"""Backfill numeric Telegram identities for existing conversations."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create citizen identities from existing positive Telegram chat IDs to retain earlier report ownership data.
    op.create_table(
        "citizen_accounts",
        sa.Column(
            "telegram_user_id",
            sa.BigInteger(),
            sa.ForeignKey("telegram_chats.id"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("locale", sa.String(16), nullable=False, server_default="ar"),
        sa.Column("blocked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        "INSERT INTO citizen_accounts (telegram_user_id) SELECT id FROM telegram_chats WHERE id > 0"
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM citizen_accounts WHERE blocked OR locale <> 'ar') THEN
                RAISE EXCEPTION 'Restore a backup to preserve citizen access and locale';
            END IF;
        END $$
    """)
    op.drop_table("citizen_accounts")
