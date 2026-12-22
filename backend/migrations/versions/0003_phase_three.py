"""Add versioned demo policies, triage results, and reviewer decisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

PRIORITY_VALUES = "('low', 'medium', 'high', 'critical')"


def upgrade() -> None:
    # Add nullable official priority and repair time before introducing separate analysis records.
    op.add_column("reports", sa.Column("priority", sa.String(16)))
    op.add_column("reports", sa.Column("repaired_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "report_priority", "reports", f"priority IN {PRIORITY_VALUES}"
    )
    op.create_check_constraint(
        "report_repair_time", "reports", "repaired_at >= created_at"
    )
    op.drop_constraint("telegram_job_kind", "telegram_jobs", type_="check")
    op.create_check_constraint(
        "telegram_job_kind",
        "telegram_jobs",
        "kind IN ('message', 'transcribe', 'observe_photo', 'triage')",
    )

    policies = op.create_table(
        "policy_rules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("document", sa.String(100), nullable=False),
        sa.Column("section", sa.String(32), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("category", sa.String(32)),
        sa.Column("priority", sa.String(16), nullable=False),
        sa.Column("conditions", postgresql.ARRAY(sa.String(48)), nullable=False),
        sa.Column(
            "active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("code", "version"),
        sa.CheckConstraint(f"priority IN {PRIORITY_VALUES}", name="policy_priority"),
    )
    rules = [
        (
            "DEMO-EMERGENCY",
            "2.1",
            "Only emergency route blocked",
            None,
            "critical",
            ["emergency_route_blocked"],
        ),
        (
            "DEMO-WATER-SCHOOL",
            "3.1",
            "Water leak blocking school access",
            "water",
            "high",
            ["water_leak", "school_access_blocked"],
        ),
        ("DEMO-WATER-LEAK", "3.2", "Water leak", "water", "medium", ["water_leak"]),
        (
            "DEMO-ROADS-SCHOOL",
            "4.1",
            "Road damage blocking school access",
            "roads",
            "high",
            ["road_damage", "school_access_blocked"],
        ),
        (
            "DEMO-ROADS-DAMAGE",
            "4.2",
            "Road-surface damage",
            "roads",
            "low",
            ["road_damage"],
        ),
    ]
    op.bulk_insert(
        policies,
        [
            {
                "code": code,
                "version": "1.0",
                "document": "Demo municipal priority policy",
                "section": section,
                "title": title,
                "category": category,
                "priority": priority,
                "conditions": conditions,
            }
            for code, section, title, category, priority, conditions in rules
        ],
    )
    op.create_table(
        "triage_analyses",
        sa.Column(
            "job_id",
            sa.BigInteger(),
            sa.ForeignKey("telegram_jobs.id"),
            primary_key=True,
        ),
        sa.Column("report_version", sa.Integer(), nullable=False),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id")),
        sa.Column("policy_rule_id", sa.Integer(), sa.ForeignKey("policy_rules.id")),
        sa.Column("observations", postgresql.JSONB(), nullable=False),
        sa.Column("review_reason", sa.String(200)),
    )
    op.create_table(
        "duplicate_candidates",
        sa.Column(
            "analysis_id",
            sa.BigInteger(),
            sa.ForeignKey("triage_analyses.job_id"),
            primary_key=True,
        ),
        sa.Column(
            "matched_report_id",
            sa.BigInteger(),
            sa.ForeignKey("reports.id"),
            primary_key=True,
        ),
        sa.Column("distance_meters", sa.Integer(), nullable=False),
        sa.Column("minutes_apart", sa.Integer(), nullable=False),
        sa.Column("text_similarity", sa.Float(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
    )
    op.create_table(
        "duplicate_decisions",
        sa.Column(
            "first_report_id",
            sa.BigInteger(),
            sa.ForeignKey("reports.id"),
            primary_key=True,
        ),
        sa.Column(
            "second_report_id",
            sa.BigInteger(),
            sa.ForeignKey("reports.id"),
            primary_key=True,
        ),
        sa.Column(
            "analysis_id",
            sa.BigInteger(),
            sa.ForeignKey("triage_analyses.job_id"),
            nullable=False,
        ),
        sa.Column("outcome", sa.String(16), nullable=False),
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
            "first_report_id < second_report_id", name="duplicate_pair_order"
        ),
        sa.CheckConstraint(
            "outcome IN ('linked', 'dismissed')", name="duplicate_outcome"
        ),
    )
    op.create_index(
        "ix_duplicate_decisions_second_report_id",
        "duplicate_decisions",
        ["second_report_id"],
    )
    op.add_column("report_events", sa.Column("previous_priority", sa.String(16)))
    op.add_column("report_events", sa.Column("new_priority", sa.String(16)))
    op.add_column("report_events", sa.Column("analysis_id", sa.BigInteger()))
    op.create_foreign_key(
        "report_events_analysis_id_fkey",
        "report_events",
        "triage_analyses",
        ["analysis_id"],
        ["job_id"],
    )
    op.create_unique_constraint(
        "report_events_analysis_id_key", "report_events", ["analysis_id"]
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM report_events WHERE analysis_id IS NOT NULL AND previous_department_id IS NOT DISTINCT FROM new_department_id"
    )
    op.execute(
        "UPDATE report_events SET action = 'routed' WHERE analysis_id IS NOT NULL"
    )
    op.drop_column("report_events", "analysis_id")
    op.drop_column("report_events", "new_priority")
    op.drop_column("report_events", "previous_priority")
    op.drop_table("duplicate_decisions")
    op.drop_table("duplicate_candidates")
    op.drop_table("triage_analyses")
    op.drop_table("policy_rules")
    op.execute("DELETE FROM telegram_jobs WHERE kind = 'triage'")
    op.drop_constraint("telegram_job_kind", "telegram_jobs", type_="check")
    op.create_check_constraint(
        "telegram_job_kind",
        "telegram_jobs",
        "kind IN ('message', 'transcribe', 'observe_photo')",
    )
    op.drop_column("reports", "repaired_at")
    op.drop_column("reports", "priority")
