"""Store pilot duplicate relationships and written-location match evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Support written-location similarity alongside geographic distance and store confirmed report relationships.
    op.alter_column("duplicate_candidates", "distance_meters", nullable=True)
    op.add_column("duplicate_candidates", sa.Column("location_similarity", sa.Float()))
    op.create_check_constraint(
        "duplicate_location_similarity_range",
        "duplicate_candidates",
        "location_similarity BETWEEN 0 AND 1",
    )
    op.create_table(
        "report_relationships",
        sa.Column(
            "secondary_report_id",
            sa.BigInteger(),
            sa.ForeignKey("reports.id"),
            primary_key=True,
        ),
        sa.Column(
            "primary_report_id",
            sa.BigInteger(),
            sa.ForeignKey("reports.id"),
            nullable=False,
        ),
        sa.Column(
            "analysis_id",
            sa.BigInteger(),
            sa.ForeignKey("triage_analyses.job_id"),
            nullable=False,
        ),
        sa.Column(
            "actor_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "primary_report_id <> secondary_report_id",
            name="duplicate_distinct_reports",
        ),
    )
    op.create_index(
        "ix_report_relationships_primary_report_id",
        "report_relationships",
        ["primary_report_id"],
    )
    op.execute("""
        CREATE TRIGGER audit_preserve_rows BEFORE UPDATE OR DELETE ON report_relationships
        FOR EACH ROW EXECUTE FUNCTION reject_audit_change()
    """)
    op.execute("""
        CREATE TRIGGER audit_prevent_truncate BEFORE TRUNCATE ON report_relationships
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM report_relationships)
               OR EXISTS (SELECT 1 FROM duplicate_candidates WHERE distance_meters IS NULL) THEN
                RAISE EXCEPTION 'Restore a backup to preserve pilot duplicate records';
            END IF;
        END $$
    """)
    op.drop_table("report_relationships")
    op.drop_constraint(
        "duplicate_location_similarity_range", "duplicate_candidates", type_="check"
    )
    op.drop_column("duplicate_candidates", "location_similarity")
    op.alter_column("duplicate_candidates", "distance_meters", nullable=False)
