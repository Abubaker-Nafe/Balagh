"""Add the scoped municipal knowledge base and its durable ingestion queue."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Install vector and trigram support in the extensions schema before creating scoped knowledge tables.
    op.execute("CREATE SCHEMA IF NOT EXISTS extensions")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions")
    op.execute(KNOWLEDGE_SEARCH_PATH)
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("municipality_id", sa.String(32), sa.ForeignKey("municipalities.id"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("id", "municipality_id"),
    )
    op.create_index("knowledge_documents_municipality", "knowledge_documents", ["municipality_id"])
    op.create_table(
        "knowledge_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("municipality_id", sa.String(32), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("department_id", sa.Integer()),
        sa.Column("access_scope", sa.String(8), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), server_default="draft", nullable=False),
        sa.Column("file_name", sa.String(180), nullable=False),
        sa.Column("file_type", sa.String(3), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("file_bytes", sa.LargeBinary()),
        sa.Column("embedding_model", sa.String(160), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("id", "municipality_id"),
        sa.UniqueConstraint("document_id", "number"),
        sa.ForeignKeyConstraint(
            ("document_id", "municipality_id"), ("knowledge_documents.id", "knowledge_documents.municipality_id"),
            name="knowledge_version_municipal_document",
        ),
        sa.ForeignKeyConstraint(
            ("municipality_id", "department_id"), ("departments.municipality_id", "departments.id"),
            name="knowledge_version_municipal_department",
        ),
        sa.CheckConstraint("access_scope IN ('public', 'internal')", name="knowledge_version_access"),
        sa.CheckConstraint(
            "status IN ('draft', 'ready', 'active', 'retired', 'quarantined', 'failed', 'deleted')",
            name="knowledge_version_status",
        ),
        sa.CheckConstraint("file_type IN ('pdf', 'txt', 'md')", name="knowledge_version_type"),
        sa.CheckConstraint("(status = 'deleted') = (file_bytes IS NULL)", name="knowledge_version_content"),
    )
    op.create_index(
        "knowledge_versions_one_active", "knowledge_versions", ["document_id"], unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index("knowledge_versions_scope", "knowledge_versions", ["municipality_id", "access_scope", "department_id", "status"])
    op.create_table(
        "knowledge_ingestion_jobs",
        sa.Column("version_id", sa.Uuid(), sa.ForeignKey("knowledge_versions.id"), primary_key=True),
        sa.Column("stage", sa.String(5), server_default="parse", nullable=False),
        sa.Column("state", sa.String(9), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(200)),
        sa.Column("extracted", JSONB()),
        sa.CheckConstraint("stage IN ('parse', 'chunk', 'embed', 'index')", name="knowledge_job_stage"),
        sa.CheckConstraint(
            "state IN ('pending', 'running', 'complete', 'failed', 'cancelled')",
            name="knowledge_job_state",
        ),
        sa.CheckConstraint(
            "(state = 'running') = (lease_token IS NOT NULL AND lease_until IS NOT NULL)",
            name="knowledge_job_lease",
        ),
    )
    op.create_index("knowledge_jobs_schedule", "knowledge_ingestion_jobs", ["state", "run_at", "lease_until"])
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("municipality_id", sa.String(32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(180), nullable=False),
        sa.Column("page", sa.Integer()),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False),
        sa.Column("search_vector", TSVECTOR(), sa.Computed("to_tsvector('simple'::regconfig, search_text)", persisted=True)),
        sa.Column("embedding_model", sa.String(160), nullable=False),
        sa.Column("embedding", VECTOR(384)),
        sa.UniqueConstraint("version_id", "position"),
        sa.ForeignKeyConstraint(
            ("version_id", "municipality_id"), ("knowledge_versions.id", "knowledge_versions.municipality_id"),
            name="knowledge_chunk_municipal_version",
        ),
    )
    op.create_index("knowledge_chunks_scope", "knowledge_chunks", ["municipality_id", "embedding_model", "version_id"])
    op.create_index(
        "knowledge_chunks_fts", "knowledge_chunks", ["search_vector"],
        postgresql_using="gin",
    )
    op.create_index(
        "knowledge_chunks_trigram", "knowledge_chunks", ["search_text"],
        postgresql_using="gin", postgresql_ops={"search_text": "gin_trgm_ops"},
    )
    op.create_index(
        "knowledge_chunks_cosine", "knowledge_chunks", ["embedding"], postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"}, postgresql_where=sa.text("embedding IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_table("knowledge_chunks")
    op.drop_table("knowledge_ingestion_jobs")
    op.drop_table("knowledge_versions")
    op.drop_table("knowledge_documents")
