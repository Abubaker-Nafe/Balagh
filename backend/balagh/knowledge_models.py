# Database tables for immutable knowledge versions, vector chunks, ingestion leases, source reviews and Q&A state.
from datetime import date, datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from balagh.models import Base
from balagh.triage.embeddings import EMBEDDING_DIMENSIONS

KNOWLEDGE_VECTOR_DIMENSIONS = EMBEDDING_DIMENSIONS


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("id", "municipality_id"),
        Index("knowledge_documents_municipality", "municipality_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"))
    title: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Stores the document version's department, access scope, content hash, model and activation state.
class KnowledgeVersion(Base):
    __tablename__ = "knowledge_versions"
    __table_args__ = (
        UniqueConstraint("id", "municipality_id"),
        UniqueConstraint("document_id", "number"),
        ForeignKeyConstraint(
            ("document_id", "municipality_id"), ("knowledge_documents.id", "knowledge_documents.municipality_id"),
            name="knowledge_version_municipal_document",
        ),
        ForeignKeyConstraint(
            ("municipality_id", "department_id"), ("departments.municipality_id", "departments.id"),
            name="knowledge_version_municipal_department",
        ),
        CheckConstraint("access_scope IN ('public', 'internal')", name="knowledge_version_access"),
        CheckConstraint(
            "status IN ('draft', 'ready', 'active', 'retired', 'quarantined', 'failed', 'deleted')",
            name="knowledge_version_status",
        ),
        CheckConstraint("file_type IN ('pdf', 'txt', 'md')", name="knowledge_version_type"),
        CheckConstraint("(status = 'deleted') = (file_bytes IS NULL)", name="knowledge_version_content"),
        Index(
            "knowledge_versions_one_active", "document_id", unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("knowledge_versions_scope", "municipality_id", "access_scope", "department_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    municipality_id: Mapped[str] = mapped_column(String(32))
    document_id: Mapped[int] = mapped_column(BigInteger)
    department_id: Mapped[int | None]
    access_scope: Mapped[str] = mapped_column(String(8))
    number: Mapped[int]
    status: Mapped[str] = mapped_column(String(12), server_default="draft")
    file_name: Mapped[str] = mapped_column(String(180))
    file_type: Mapped[str] = mapped_column(String(3))
    file_sha256: Mapped[str] = mapped_column(String(64))
    file_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    embedding_model: Mapped[str] = mapped_column(String(160))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("staff_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KnowledgeIngestionJob(Base):
    __tablename__ = "knowledge_ingestion_jobs"
    __table_args__ = (
        CheckConstraint("stage IN ('parse', 'chunk', 'embed', 'index')", name="knowledge_job_stage"),
        CheckConstraint(
            "state IN ('pending', 'running', 'complete', 'failed', 'cancelled')",
            name="knowledge_job_state",
        ),
        CheckConstraint(
            "(state = 'running') = (lease_token IS NOT NULL AND lease_until IS NOT NULL)",
            name="knowledge_job_lease",
        ),
        Index("knowledge_jobs_schedule", "state", "run_at", "lease_until"),
    )

    version_id: Mapped[UUID] = mapped_column(ForeignKey("knowledge_versions.id"), primary_key=True)
    stage: Mapped[str] = mapped_column(String(5), server_default="parse")
    state: Mapped[str] = mapped_column(String(9), server_default="pending")
    attempts: Mapped[int] = mapped_column(server_default="0")
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(200))
    extracted: Mapped[list | None] = mapped_column(JSONB, deferred=True)


# Stores searchable text and a model-specific vector with its document-version and section identity.
class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("version_id", "position"),
        ForeignKeyConstraint(
            ("version_id", "municipality_id"), ("knowledge_versions.id", "knowledge_versions.municipality_id"),
            name="knowledge_chunk_municipal_version",
        ),
        Index("knowledge_chunks_scope", "municipality_id", "embedding_model", "version_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[UUID]
    municipality_id: Mapped[str] = mapped_column(String(32))
    position: Mapped[int]
    section: Mapped[str] = mapped_column(String(180))
    page: Mapped[int | None]
    content: Mapped[str] = mapped_column(Text)
    search_text: Mapped[str] = mapped_column(Text)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple'::regconfig, search_text)", persisted=True),
        nullable=True, deferred=True,
    )
    embedding_model: Mapped[str] = mapped_column(String(160))
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(KNOWLEDGE_VECTOR_DIMENSIONS), deferred=True)


class KnowledgeConversation(Base):
    __tablename__ = "knowledge_conversations"

    citizen_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("citizen_accounts.telegram_user_id"), primary_key=True, autoincrement=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CorpusDocument(Base):
    __tablename__ = "knowledge_corpus_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ("document_id", "municipality_id"),
            ("knowledge_documents.id", "knowledge_documents.municipality_id"),
            name="corpus_document_scope",
        ),
        UniqueConstraint("document_id"),
    )

    municipality_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    corpus: Mapped[str] = mapped_column(String(32), primary_key=True)
    path: Mapped[str] = mapped_column(String(180), primary_key=True)
    document_id: Mapped[int] = mapped_column(BigInteger)
    indexed_sha256: Mapped[str] = mapped_column(String(64))


class CorpusSource(Base):
    __tablename__ = "knowledge_corpus_sources"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE', 'UNAVAILABLE')", name="corpus_source_status"),
        CheckConstraint(
            "source_type IN ('OFFICIAL', 'OFFICIAL_BUT_RECHECK', 'UNKNOWN')",
            name="corpus_source_type",
        ),
    )

    municipality_id: Mapped[str] = mapped_column(ForeignKey("municipalities.id"), primary_key=True)
    corpus: Mapped[str] = mapped_column(String(32), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(180))
    url: Mapped[str | None] = mapped_column(String(2048))
    source_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(12))


# Connects reviewed E5 passages to their municipal source and audience metadata.
class CorpusChunk(Base):
    __tablename__ = "knowledge_corpus_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ("municipality_id", "corpus", "source_id"),
            ("knowledge_corpus_sources.municipality_id", "knowledge_corpus_sources.corpus",
             "knowledge_corpus_sources.source_id"),
            name="corpus_chunk_source",
        ),
        CheckConstraint("audience IN ('citizen', 'staff')", name="corpus_chunk_audience"),
        CheckConstraint(
            "verification IN ('unmapped', 'unverified', 'verified')", name="corpus_chunk_verification",
        ),
        CheckConstraint(
            "verification <> 'verified' OR (source_id IS NOT NULL AND checked_on IS NOT NULL)",
            name="corpus_chunk_verified_source",
        ),
        CheckConstraint(
            "valid_from IS NULL OR valid_until IS NULL OR valid_from <= valid_until",
            name="corpus_chunk_dates",
        ),
        Index("corpus_chunk_content", "municipality_id", "corpus", "content_sha256"),
    )

    chunk_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_chunks.id", ondelete="CASCADE"), primary_key=True, autoincrement=False,
    )
    municipality_id: Mapped[str] = mapped_column(String(32))
    corpus: Mapped[str] = mapped_column(String(32))
    stable_id: Mapped[str] = mapped_column(String(64))
    content_sha256: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[str | None] = mapped_column(String(64))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    topic: Mapped[str] = mapped_column(String(80))
    breadcrumb: Mapped[list[str]] = mapped_column(ARRAY(String(180)))
    audience: Mapped[str] = mapped_column(String(8))
    verification: Mapped[str] = mapped_column(String(12))
    checked_on: Mapped[date | None]
    valid_from: Mapped[date | None]
    valid_until: Mapped[date | None]


Index("knowledge_chunks_fts", KnowledgeChunk.search_vector, postgresql_using="gin")
Index(
    "knowledge_chunks_trigram", KnowledgeChunk.search_text, postgresql_using="gin",
    postgresql_ops={"search_text": "gin_trgm_ops"},
)
Index(
    "knowledge_chunks_cosine", KnowledgeChunk.embedding, postgresql_using="hnsw",
    postgresql_ops={"embedding": "vector_cosine_ops"},
    postgresql_where=KnowledgeChunk.embedding.is_not(None),
)
