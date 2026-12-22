# Cache report vectors by report, municipality, model revision and exact normalized input.
import logging
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.models import Report, ReportEmbedding
from balagh.triage.embeddings import EmbeddingProvider, fixed_dimension_embeddings

logger = logging.getLogger(__name__)


class ReportEmbeddingCache:
    def __init__(
        self, sessions: sessionmaker[Session], provider: EmbeddingProvider, model_version: str,
    ) -> None:
        self._sessions = sessions
        self._provider = provider
        self.model_version = model_version

    def _cached(self, municipality_id: str, digests: list[str]):
        try:
            with self._sessions.begin() as session:
                session.execute(KNOWLEDGE_SEARCH_PATH)
                return session.execute(select(
                    ReportEmbedding.report_id, ReportEmbedding.input_sha256, ReportEmbedding.embedding,
                ).join(Report, Report.id == ReportEmbedding.report_id).where(
                    Report.municipality_id == municipality_id,
                    ReportEmbedding.model_version == self.model_version,
                    ReportEmbedding.input_sha256.in_(set(digests)),
                )).all()
        except DBAPIError:
            logger.warning("Report embedding cache read unavailable.")
            return None

    def _vectors(self, texts: list[str], digests: list[str], cached) -> dict[str, list[float]]:
        vectors = {row.input_sha256: list(map(float, row.embedding)) for row in cached or ()}
        missing = {digest: text for digest, text in zip(digests, texts, strict=True) if digest not in vectors}
        if missing:
            generated = fixed_dimension_embeddings(self._provider, list(missing.values()))
            vectors.update(zip(missing, generated, strict=True))
        return vectors

    def embed_reports(self, report: Report, matches: list[Report], texts: list[str]) -> list[list[float]]:
        digests = [sha256(text.encode()).hexdigest() for text in texts]
        cached = self._cached(report.municipality_id, digests)
        vectors = self._vectors(texts, digests, cached)
        if cached is not None:
            existing = {(row.report_id, row.input_sha256) for row in cached}
            missing = [
                {"report_id": source.id, "model_version": self.model_version,
                 "input_sha256": digest, "embedding": vectors[digest]}
                for source, digest in zip([report, *matches], digests, strict=True)
                if (source.id, digest) not in existing
            ]
            if missing:
                try:
                    with self._sessions.begin() as session:
                        session.execute(KNOWLEDGE_SEARCH_PATH)
                        session.execute(insert(ReportEmbedding).on_conflict_do_nothing(), missing)
                except DBAPIError:
                    logger.warning("Report embedding cache write unavailable.")
        return [vectors[digest] for digest in digests]

    def embed_document_chunks(self, municipality_id: str, texts: list[str]) -> list[list[float]]:
        """Reuse embeddings of exact inputs already stored for reports in the municipality."""
        if not texts:
            return []
        digests = [sha256(text.encode()).hexdigest() for text in texts]
        vectors = self._vectors(texts, digests, self._cached(municipality_id, digests))
        return [vectors[digest] for digest in digests]
