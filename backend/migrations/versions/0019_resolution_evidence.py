"""Store category evidence rules and private photos for resolution attempts."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Store each resolution photo against its resolution event and preserve the evidence history.
    op.add_column("report_categories", sa.Column(
        "resolution_evidence_required", sa.Boolean(), nullable=False, server_default=sa.false(),
    ))
    op.create_table(
        "resolution_photos",
        sa.Column("event_id", sa.BigInteger(), sa.ForeignKey("report_events.id"), primary_key=True),
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("jpeg_bytes", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint("kind IN ('before', 'after')", name="resolution_photo_kind"),
    )
    op.execute("""
        CREATE TRIGGER audit_preserve_rows BEFORE UPDATE OR DELETE ON resolution_photos
        FOR EACH ROW EXECUTE FUNCTION reject_audit_change()
    """)
    op.execute("""
        CREATE TRIGGER audit_prevent_truncate BEFORE TRUNCATE ON resolution_photos
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM resolution_photos)
               OR EXISTS (SELECT 1 FROM report_categories WHERE resolution_evidence_required)
               OR EXISTS (SELECT 1 FROM report_events WHERE action = 'resolution_submitted') THEN
                RAISE EXCEPTION 'Restore a backup to preserve resolution evidence and settings';
            END IF;
        END $$
    """)
    op.drop_table("resolution_photos")
    op.drop_column("report_categories", "resolution_evidence_required")
