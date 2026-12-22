# Synchronize approved reviewed-corpus sections into versioned, provenance-linked E5 indexes.
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from math import hypot, isclose
from pathlib import Path

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from balagh.jenin_corpus import (
    CORPUS,
    CorpusFile,
    CorpusScan,
    Section,
    SectionReview,
    SourceEntry,
    applicable_review,
    content_sha256,
    passage_chunks,
    scan_corpus,
)
from balagh.jenin_embeddings import E5_VERSION, JeninEmbeddings
from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.knowledge_ingestion import search_text
from balagh.knowledge_models import (
    CorpusChunk,
    CorpusDocument,
    CorpusSource,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    KnowledgeVersion,
)
from balagh.models import MunicipalAudit, StaffUser
from balagh.triage.checkpoints import fingerprint
from balagh.triage.embeddings import EmbeddingUnavailable

CHUNKING_REVISION = 1


@dataclass(frozen=True)
class Passage:
    section: Section
    body: str
    digest: str
    stable_id: str
    review: SectionReview | None
    source: SourceEntry | None


@dataclass
class SyncResult:
    documents: int = 0
    indexed: int = 0
    unchanged: int = 0
    chunks: int = 0
    embeddings_computed: int = 0
    embeddings_reused: int = 0
    retired: int = 0


# Hash the relevant document and review provenance so unchanged content can be reused.
def document_fingerprint(scan: CorpusScan, document: CorpusFile) -> str:
    reviewed = scan.reviews.get(document.name, {})
    sources = {
        value.source_id: scan.sources[value.source_id].model_dump(mode="json")
        for value in reviewed.values() if value.source_id in scan.sources
    }
    return fingerprint(
        CHUNKING_REVISION, E5_VERSION, sha256(document.body).hexdigest(),
        {key: value.model_dump(mode="json") for key, value in reviewed.items()}, sources,
    )


# Construct reviewed passage candidates from parsed sections and their metadata.
def passages_for(scan: CorpusScan, document: CorpusFile, provider: JeninEmbeddings) -> list[Passage]:
    result = []
    for section in document.sections:
        review, source = applicable_review(scan, document, section)
        for ordinal, body in enumerate(passage_chunks(section, provider), 1):
            digest = content_sha256(body)
            stable_id = fingerprint(document.name, section.key, ordinal, digest)
            result.append(Passage(section, body, digest, stable_id, review, source))
    if not result:
        raise ValueError(f"No indexable text in {document.name}.")
    return result


def sync_sources(session: Session, municipality: str, scan: CorpusScan) -> None:
    registry = {
        row.source_id: row for row in session.scalars(select(CorpusSource).where(
            CorpusSource.municipality_id == municipality, CorpusSource.corpus == CORPUS,
        ))
    }
    for source_id, record in scan.sources.items():
        entry = registry.pop(source_id, None)
        if entry is None:
            session.add(CorpusSource(municipality_id=municipality, corpus=CORPUS, **record.model_dump()))
        else:
            entry.title, entry.url = record.title, record.url
            entry.source_type, entry.status = record.source_type, record.status
    for removed in registry.values():
        removed.status = "UNAVAILABLE"


# Reuse compatible embeddings and calculate missing vectors before indexing.
def fill_vectors(
    session: Session, municipality: str, passages: list[Passage], vectors: dict[str, list[float]],
    provider: JeninEmbeddings, result: SyncResult,
) -> None:
    missing = {passage.digest: passage.body for passage in passages if passage.digest not in vectors}
    persisted = session.execute(
        select(CorpusChunk.content_sha256, KnowledgeChunk.content, KnowledgeChunk.embedding)
        .join(KnowledgeChunk, KnowledgeChunk.id == CorpusChunk.chunk_id)
        .where(
            CorpusChunk.municipality_id == municipality, CorpusChunk.corpus == CORPUS,
            KnowledgeChunk.municipality_id == municipality, KnowledgeChunk.embedding_model == E5_VERSION,
            KnowledgeChunk.embedding.is_not(None), CorpusChunk.content_sha256.in_(list(missing)),
        )
    )
    for digest, body, vector in persisted:
        if missing.get(digest) == body:
            vectors[digest] = list(vector)
            missing.pop(digest)
    computed = provider.encode("passage", list(missing.values())) if missing else []
    if len(computed) != len(missing) or any(
        len(vector) != 384 or not isclose(hypot(*vector), 1.0, abs_tol=1e-5) for vector in computed
    ):
        raise EmbeddingUnavailable("Invalid normalized E5 passage embeddings.")
    vectors.update(zip(missing, computed, strict=True))
    result.embeddings_computed += len(computed)
    result.embeddings_reused += len(passages) - len(computed)


def retire_versions(session: Session, document_id: int) -> None:
    session.execute(update(KnowledgeVersion).where(
        KnowledgeVersion.document_id == document_id,
        KnowledgeVersion.status.in_(("ready", "active")),
    ).values(status="retired"))


# Store the version's chunks together with their reviewed source provenance.
def index_version(
    session: Session, document: CorpusFile, entry: KnowledgeDocument, actor: StaffUser,
    passages: list[Passage], vectors: dict[str, list[float]],
) -> None:
    prior = session.scalar(select(KnowledgeVersion.number).where(
        KnowledgeVersion.document_id == entry.id,
    ).order_by(KnowledgeVersion.number.desc()).limit(1)) or 0
    retire_versions(session, entry.id)
    entry.title, entry.deleted_at = document.title, None
    public_candidate = any(item.review and item.review.audience == "citizen" for item in passages)
    version = KnowledgeVersion(
        document_id=entry.id, municipality_id=actor.municipality_id,
        number=prior + 1, access_scope="public" if public_candidate else "internal",
        status="ready", file_name=document.name, file_type="md",
        file_sha256=sha256(document.body).hexdigest(), file_bytes=document.body,
        uploaded_by=actor.id, embedding_model=E5_VERSION,
    )
    session.add(version)
    session.flush()
    chunks = [
        KnowledgeChunk(
            version_id=version.id, municipality_id=actor.municipality_id, position=index,
            section=passage.section.breadcrumb[-1][:180], content=passage.body,
            search_text=search_text(f"{passage.section.key} {passage.body}"),
            embedding_model=E5_VERSION, embedding=vectors[passage.digest],
        )
        for index, passage in enumerate(passages, 1)
    ]
    session.add_all(chunks)
    session.flush()
    for chunk, passage in zip(chunks, passages, strict=True):
        review = passage.review
        session.add(CorpusChunk(
            chunk_id=chunk.id, municipality_id=actor.municipality_id, corpus=CORPUS,
            stable_id=passage.stable_id, content_sha256=passage.digest,
            source_id=passage.source.source_id if passage.source else None,
            source_url=passage.source.url if passage.source else None,
            topic=document.name[3:-3][:80], breadcrumb=[part[:180] for part in passage.section.breadcrumb],
            audience=review.audience if review else "staff",
            verification="verified" if review else "unverified" if passage.source else "unmapped",
            checked_on=review.checked_on if review else None,
            valid_from=review.valid_from if review else None,
            valid_until=review.valid_until if review else None,
        ))
    session.add(KnowledgeIngestionJob(version_id=version.id, stage="index", state="complete"))


# Scan the configured corpus and reconcile its indexed document versions inside controlled database work.
def synchronize_corpus(
    session: Session, root: Path, provider: JeninEmbeddings, actor: StaffUser, *, allow_empty: bool = False,
) -> SyncResult:
    if not actor.active or actor.role != "admin":
        raise PermissionError("An active municipal Administrator is required.")
    session.execute(KNOWLEDGE_SEARCH_PATH)
    municipality = actor.municipality_id
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:scope), hashtext(:corpus))"),
                    {"scope": municipality, "corpus": CORPUS})
    session.refresh(actor)
    if not actor.active or actor.role != "admin" or actor.municipality_id != municipality:
        raise PermissionError("The Administrator scope changed.")
    scan = scan_corpus(root, allow_empty=allow_empty)
    existing = {
        entry.path: entry for entry in session.scalars(select(CorpusDocument).where(
            CorpusDocument.municipality_id == municipality, CorpusDocument.corpus == CORPUS,
        ))
    }
    sync_sources(session, municipality, scan)
    result = SyncResult(documents=len(scan.documents))
    vectors: dict[str, list[float]] = {}
    for document in scan.documents:
        record = existing.pop(document.name, None)
        digest = document_fingerprint(scan, document)
        entry = session.get_one(KnowledgeDocument, record.document_id, with_for_update=True) if record else None
        if entry is not None and entry.deleted_at is None and record.indexed_sha256 == digest:
            result.unchanged += 1
            continue
        passages = passages_for(scan, document, provider)
        fill_vectors(session, municipality, passages, vectors, provider, result)
        if entry is None:
            entry = KnowledgeDocument(municipality_id=municipality, title=document.title)
            session.add(entry)
            session.flush()
            record = CorpusDocument(
                municipality_id=municipality, corpus=CORPUS, path=document.name, document_id=entry.id,
                indexed_sha256=digest,
            )
            session.add(record)
        index_version(session, document, entry, actor, passages, vectors)
        record.indexed_sha256 = digest
        result.indexed += 1
        result.chunks += len(passages)
    for record in existing.values():
        entry = session.get_one(KnowledgeDocument, record.document_id, with_for_update=True)
        if entry.deleted_at is None:
            retire_versions(session, entry.id)
            entry.deleted_at = datetime.now(UTC)
            result.retired += 1
    if result.indexed or result.retired:
        session.add(MunicipalAudit(
            municipality_id=municipality, actor_id=actor.id, action="jenin_corpus_synchronized",
            subject_id=0, before={}, after={
                "documents": result.documents, "indexed": result.indexed, "retired": result.retired,
            },
        ))
    return result
