"""Prevent ordinary database writes from rewriting audit history."""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

AUDIT_TABLES = ("report_events", "municipal_audit", "telegram_delivery_attempts")


def upgrade() -> None:
    # Create a trigger function that rejects mutations to append-only audit rows.
    op.execute("""
        CREATE FUNCTION reject_audit_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Audit records are append-only' USING ERRCODE = '55000';
        END
        $$
    """)
    for table in AUDIT_TABLES:
        op.execute(f"""
            CREATE TRIGGER audit_preserve_rows
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION reject_audit_change()
        """)
        op.execute(f"""
            CREATE TRIGGER audit_prevent_truncate
            BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change()
        """)


def downgrade() -> None:
    for table in AUDIT_TABLES:
        op.execute(f"DROP TRIGGER audit_prevent_truncate ON {table}")
        op.execute(f"DROP TRIGGER audit_preserve_rows ON {table}")
    op.execute("DROP FUNCTION reject_audit_change()")
