"""Add the municipal category catalog and explicit department mappings."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use a composite municipal department key and seed category mappings for existing municipalities.
    op.create_unique_constraint(
        "department_municipality_identity", "departments", ["municipality_id", "id"]
    )
    op.create_table(
        "report_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "municipality_id",
            sa.String(32),
            sa.ForeignKey("municipalities.id"),
            nullable=False,
        ),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("arabic_name", sa.String(60), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("department_id", sa.Integer(), nullable=True),
        sa.Column("review_hours", sa.Integer(), server_default="48", nullable=False),
        sa.Column(
            "resolution_hours", sa.Integer(), server_default="168", nullable=False
        ),
        sa.UniqueConstraint("municipality_id", "code"),
        sa.ForeignKeyConstraint(
            ["municipality_id", "department_id"],
            ["departments.municipality_id", "departments.id"],
            name="category_municipal_department",
        ),
        sa.CheckConstraint("code ~ '^[a-z][a-z0-9_-]{0,19}$'", name="category_code"),
        sa.CheckConstraint(
            "review_hours BETWEEN 1 AND 8760 AND resolution_hours BETWEEN 1 AND 8760",
            name="category_target_hours",
        ),
    )
    op.execute("""
        INSERT INTO departments (municipality_id, code, name)
        SELECT m.id, d.code, d.name FROM municipalities m
        CROSS JOIN (VALUES ('waste', 'Waste'), ('street_lighting', 'Street lighting'))
            AS d(code, name)
        WHERE m.id = 'demo'
        ON CONFLICT (municipality_id, code) DO NOTHING
    """)
    op.execute("""
        INSERT INTO report_categories
            (municipality_id, code, name, arabic_name, active, department_id)
        SELECT m.id, c.code, c.name, c.arabic_name, c.active, d.id
        FROM municipalities m
        CROSS JOIN (VALUES ('roads', 'Roads', 'الطرق', true),
                           ('water', 'Water', 'المياه', true),
                           ('waste', 'Waste', 'النفايات', false),
                           ('street_lighting', 'Street lighting', 'إنارة الشوارع', false))
            AS c(code, name, arabic_name, active)
        LEFT JOIN departments d ON d.municipality_id = m.id AND d.code = c.code
    """)
    op.drop_constraint("reports_category_check", "reports", type_="check")


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM reports WHERE category NOT IN ('roads', 'water'))
               OR EXISTS (SELECT 1 FROM report_drafts WHERE category NOT IN ('roads', 'water'))
               OR EXISTS (SELECT 1 FROM municipal_audit WHERE action LIKE 'category_%') THEN
                RAISE EXCEPTION 'Restore a backup to preserve category records and settings';
            END IF;
        END $$
    """)
    op.create_check_constraint(
        "reports_category_check", "reports", "category IN ('roads', 'water')"
    )
    op.drop_table("report_categories")
    # Seeded departments may have been assigned to staff or reports after upgrade.
    op.drop_constraint(
        "department_municipality_identity", "departments", type_="unique"
    )
