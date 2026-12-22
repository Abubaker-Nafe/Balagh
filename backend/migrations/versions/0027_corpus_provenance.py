"""Associate scoped corpus provenance with existing Knowledge Base versions."""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Link reviewed corpus passages to existing knowledge versions, with separate source and provenance records.
    op.create_table(
        "knowledge_corpus_documents",
        sa.Column("municipality_id", sa.String(32), primary_key=True),
        sa.Column("corpus", sa.String(32), primary_key=True),
        sa.Column("path", sa.String(180), primary_key=True),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("indexed_sha256", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id", "municipality_id"],
            ["knowledge_documents.id", "knowledge_documents.municipality_id"],
            name="corpus_document_scope",
        ),
        sa.UniqueConstraint("document_id"),
    )
    op.create_table(
        "knowledge_corpus_sources",
        sa.Column("municipality_id", sa.String(32), sa.ForeignKey("municipalities.id"), primary_key=True),
        sa.Column("corpus", sa.String(32), primary_key=True),
        sa.Column("source_id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("url", sa.String(2048)),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.CheckConstraint("status IN ('ACTIVE', 'UNAVAILABLE')", name="corpus_source_status"),
        sa.CheckConstraint(
            "source_type IN ('OFFICIAL', 'OFFICIAL_BUT_RECHECK', 'UNKNOWN')", name="corpus_source_type",
        ),
    )
    op.create_table(
        "knowledge_corpus_chunks",
        sa.Column(
            "chunk_id", sa.BigInteger(), sa.ForeignKey("knowledge_chunks.id", ondelete="CASCADE"),
            primary_key=True, autoincrement=False,
        ),
        sa.Column("municipality_id", sa.String(32), nullable=False),
        sa.Column("corpus", sa.String(32), nullable=False),
        sa.Column("stable_id", sa.String(64), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(64)),
        sa.Column("source_url", sa.String(2048)),
        sa.Column("topic", sa.String(80), nullable=False),
        sa.Column("breadcrumb", sa.ARRAY(sa.String(180)), nullable=False),
        sa.Column("audience", sa.String(8), nullable=False),
        sa.Column("verification", sa.String(12), nullable=False),
        sa.Column("checked_on", sa.Date()),
        sa.Column("valid_from", sa.Date()),
        sa.Column("valid_until", sa.Date()),
        sa.ForeignKeyConstraint(
            ["municipality_id", "corpus", "source_id"],
            ["knowledge_corpus_sources.municipality_id", "knowledge_corpus_sources.corpus",
             "knowledge_corpus_sources.source_id"],
            name="corpus_chunk_source",
        ),
        sa.CheckConstraint("audience IN ('citizen', 'staff')", name="corpus_chunk_audience"),
        sa.CheckConstraint(
            "verification IN ('unmapped', 'unverified', 'verified')", name="corpus_chunk_verification",
        ),
        sa.CheckConstraint(
            "verification <> 'verified' OR (source_id IS NOT NULL AND checked_on IS NOT NULL)",
            name="corpus_chunk_verified_source",
        ),
        sa.CheckConstraint(
            "valid_from IS NULL OR valid_until IS NULL OR valid_from <= valid_until",
            name="corpus_chunk_dates",
        ),
    )
    op.create_index("corpus_chunk_content", "knowledge_corpus_chunks", ["municipality_id", "corpus", "content_sha256"])
    op.create_check_constraint(
        "provider_request_knowledge_operation", "provider_requests",
        "operation IN ('transcription', 'vision', 'triage', 'knowledge')",
    )
    op.drop_constraint("provider_request_operation", "provider_requests", type_="check")
    op.execute("ALTER TABLE provider_requests RENAME CONSTRAINT provider_request_knowledge_operation TO provider_request_operation")


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM knowledge_corpus_documents) THEN
                RAISE EXCEPTION 'Archive the Jenin corpus before removing its provenance tables';
            END IF;
        END $$
    """)
    # Existing usage history is retained. The old constraint refuses downgrade
    # if it would exclude previously recorded knowledge requests.
    op.drop_constraint("provider_request_operation", "provider_requests", type_="check")
    op.create_check_constraint(
        "provider_request_operation", "provider_requests",
        "operation IN ('transcription', 'vision', 'triage')",
    )
    op.drop_table("knowledge_corpus_chunks")
    op.drop_table("knowledge_corpus_sources")
    op.drop_table("knowledge_corpus_documents")
