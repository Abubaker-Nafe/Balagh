import json
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil, hypot, isfinite
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from balagh.jobs import JobError
from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.knowledge_models import (
    KNOWLEDGE_VECTOR_DIMENSIONS,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    KnowledgeVersion,
)
from balagh.knowledge_parser import DocumentRejected, SourceSection
from balagh.triage.embeddings import (
    EMBEDDING_MODEL,
    EmbeddingProvider,
    EmbeddingUnavailable,
)

MODEL_VERSION = f"{EMBEDDING_MODEL}:onnx-384-v1"
STAGE_ATTEMPTS = 3
INGESTION_LEASE = timedelta(seconds=120)
EMBEDDING_BATCH = 12
TOKEN = re.compile(r"\w{1,32}|[^\w\s]", re.UNICODE)
WORD = re.compile(r"[^\W_]+", re.UNICODE)
ARABIC_VARIANTS = str.maketrans("أإآٱى", "ااااي", "ـ")


def search_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.casefold()).translate(ARABIC_VARIANTS)
    return " ".join(WORD.findall("".join(char for char in normalized if not unicodedata.combining(char))))


def parse_document(data: bytes, file_type: str) -> list[SourceSection]:
    # The parser does not inherit provider secrets or database credentials.
    environment = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "balagh.knowledge_parser", file_type],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment,
            timeout=18, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        payload = json.loads(result.stdout)
        if "error" in payload:
            raise DocumentRejected(payload["error"])
        return [SourceSection.model_validate(item) for item in payload["sections"]]
    except DocumentRejected:
        raise
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError):
        raise DocumentRejected("The file could not be parsed within the document limits.") from None


def chunk_sections(sections: list[SourceSection]) -> list[SourceSection]:
    chunks = []
    for section in sections:
        tokens = list(TOKEN.finditer(section.content))
        if not tokens:
            continue
        count = ceil(len(tokens) / 650)
        width = ceil(len(tokens) / (count - 0.12 * (count - 1)))
        overlap = round(width * 0.12)
        for start in range(0, len(tokens), width - overlap):
            end = min(start + width, len(tokens))
            content = section.content[tokens[start].start():tokens[end - 1].end()]
            chunks.append(SourceSection(section=section.section, page=section.page, content=content))
            if end == len(tokens):
                break
    if not chunks:
        raise DocumentRejected("No searchable text was found.")
    return chunks


def embed_texts(provider: EmbeddingProvider, texts: list[str]) -> list[list[float]]:
    try:
        vectors = [list(map(float, vector)) for vector in provider.embed(texts)]
        if len(vectors) == len(texts) and all(
            len(vector) == KNOWLEDGE_VECTOR_DIMENSIONS and 0 < hypot(*vector) < float("inf")
            and all(isfinite(value) and abs(value) < 1e20 for value in vector)
            for vector in vectors
        ):
            return vectors
    except (TypeError, ValueError, OverflowError):
        pass
    raise EmbeddingUnavailable("The knowledge embedding provider returned invalid vectors.")


@dataclass(frozen=True)
class IngestionClaim:
    version_id: UUID
    token: UUID
    stage: str
    embedding_model: str
    file_type: str
    source: bytes | None
    sections: list[dict] | None
    batch: list[tuple[int, str]]


def release(job: KnowledgeIngestionJob, state: str) -> None:
    job.state = state
    job.lease_token = None
    job.lease_until = None


def claim_ingestion(session: Session, now: datetime) -> IngestionClaim | None:
    while (job := session.scalar(
        select(KnowledgeIngestionJob)
        .where(or_(
            and_(KnowledgeIngestionJob.state == "pending", KnowledgeIngestionJob.run_at <= now),
            and_(KnowledgeIngestionJob.state == "running", KnowledgeIngestionJob.lease_until <= now),
        ))
        .order_by(KnowledgeIngestionJob.run_at, KnowledgeIngestionJob.version_id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )) is not None:
        version = session.get_one(KnowledgeVersion, job.version_id, with_for_update=True)
        if version.status == "deleted":
            release(job, "cancelled")
        elif job.attempts >= STAGE_ATTEMPTS:
            release(job, "failed")
            job.last_error = "The worker lease expired before this stage completed."
            version.status = "failed"
        else:
            job.state = "running"
            job.lease_token = uuid4()
            job.lease_until = now + INGESTION_LEASE
            job.attempts += 1
            batch = []
            if job.stage == "embed":
                batch = session.execute(
                    select(KnowledgeChunk.id, KnowledgeChunk.content)
                    .where(KnowledgeChunk.version_id == version.id, KnowledgeChunk.embedding.is_(None))
                    .order_by(KnowledgeChunk.position)
                    .limit(EMBEDDING_BATCH)
                ).tuples().all()
            return IngestionClaim(
                version.id, job.lease_token, job.stage, version.embedding_model, version.file_type,
                version.file_bytes if job.stage == "parse" else None,
                job.extracted if job.stage == "chunk" else None, list(batch),
            )
        session.flush()
    return None


def finish_ingestion(
    session: Session, claim: IngestionClaim, now: datetime, *,
    sections: list[SourceSection] | None = None, vectors: list[list[float]] | None = None,
    error: DocumentRejected | JobError | None = None,
) -> None:
    job = session.get(KnowledgeIngestionJob, claim.version_id, with_for_update=True)
    if job is None or job.lease_token != claim.token or job.lease_until <= now:
        return
    version = session.get_one(KnowledgeVersion, claim.version_id, with_for_update=True)
    if version.status == "deleted":
        release(job, "cancelled")
        job.extracted = None
        return
    if error:
        job.last_error = str(error)
        if isinstance(error, JobError) and error.retryable and job.attempts < STAGE_ATTEMPTS:
            release(job, "pending")
            job.run_at = now + timedelta(seconds=5 * 2 ** (job.attempts - 1))
        else:
            release(job, "failed")
            version.status = "quarantined" if isinstance(error, DocumentRejected) else "failed"
            job.extracted = None
        return
    if claim.stage == "parse":
        job.extracted = [section.model_dump() for section in sections]
        job.stage = "chunk"
    elif claim.stage == "chunk":
        session.execute(KNOWLEDGE_SEARCH_PATH)
        title = session.get_one(KnowledgeDocument, version.document_id).title
        session.add_all(
            KnowledgeChunk(
                version_id=version.id, municipality_id=version.municipality_id, position=position,
                section=section.section, page=section.page, content=section.content,
                search_text=search_text(f"{title} {section.section} {section.content}"),
                embedding_model=version.embedding_model,
            )
            for position, section in enumerate(sections, 1)
        )
        job.extracted = None
        job.stage = "embed"
    elif claim.stage == "embed":
        session.execute(KNOWLEDGE_SEARCH_PATH)
        for (chunk_id, _), vector in zip(claim.batch, vectors, strict=True):
            session.get_one(KnowledgeChunk, chunk_id).embedding = vector
        if len(claim.batch) < EMBEDDING_BATCH:
            job.stage = "index"
    else:
        # PostgreSQL indexes are maintained on writes. Only expose the version
        # once every chunk has a vector and the administrator activates it.
        match = select(KnowledgeChunk.id).where(KnowledgeChunk.version_id == version.id)
        if not session.scalar(match.limit(1)) or session.scalar(
            match.where(KnowledgeChunk.embedding.is_(None)).limit(1)
        ):
            release(job, "failed")
            job.last_error = "The index is incomplete. Re-index the document."
            version.status = "failed"
            return
        version.status = "ready"
        release(job, "complete")
        return
    release(job, "pending")
    job.attempts = 0
    job.last_error = None
    job.run_at = now


def ingest_next(sessions: sessionmaker[Session], provider: EmbeddingProvider) -> bool:
    with sessions.begin() as session:
        claim = claim_ingestion(session, datetime.now(UTC))
    if claim is None:
        return False

    sections = None
    vectors = None
    error = None
    try:
        if claim.stage == "parse":
            sections = parse_document(claim.source, claim.file_type)
        elif claim.stage == "chunk":
            sections = chunk_sections([SourceSection.model_validate(item) for item in claim.sections])
        elif claim.stage == "embed":
            if claim.embedding_model != MODEL_VERSION:
                raise JobError("The embedding model has changed. Re-index the document.", retryable=False)
            vectors = embed_texts(provider, [text for _, text in claim.batch]) if claim.batch else []
    except DocumentRejected as exc:
        error = exc
    except EmbeddingUnavailable:
        error = JobError("The configured knowledge embedding provider is unavailable.")
    except JobError as exc:
        error = exc
    with sessions.begin() as session:
        finish_ingestion(session, claim, datetime.now(UTC), sections=sections, vectors=vectors, error=error)
    return True
