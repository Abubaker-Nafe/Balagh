# Scoped hybrid retrieval for the reviewed E5 corpus, using eligibility filters and fused lexical/vector ranking.
from dataclasses import dataclass
from datetime import date
from math import hypot, isclose
from typing import Literal

from sqlalchemy import and_, false, func, literal_column, or_, select, text
from sqlalchemy.orm import Session

from balagh.jenin_corpus import CORPUS
from balagh.jenin_embeddings import E5_VERSION, JeninEmbeddings
from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.knowledge_ingestion import search_text
from balagh.knowledge_models import (
    CorpusChunk,
    CorpusDocument,
    CorpusSource,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeVersion,
)
from balagh.knowledge_retrieval import terms_for
from balagh.models import StaffUser
from balagh.permissions import staff_can
from balagh.triage.embeddings import EmbeddingUnavailable

SEARCH_TOP = 20
CONTEXT_TOP = 8
RRF_K = 60


@dataclass(frozen=True)
class JeninSource:
    chunk_id: int
    document: str
    version: int
    breadcrumb: list[str]
    text: str
    source: str
    url: str | None
    checked_on: date | None
    valid_until: date | None
    source_kind: Literal["reviewed_corpus", "admin_upload"] = "reviewed_corpus"


# Restrict candidate chunks to the active municipality, allowed audience, review status and dates before ranking.
def eligible_sources(municipality: str, today: date, *, reviewer: StaffUser | None = None):
    access = and_(KnowledgeVersion.access_scope == "public", CorpusChunk.audience == "citizen")
    if reviewer is not None:
        if not reviewer.active or reviewer.municipality_id != municipality or not staff_can(reviewer, "search_knowledge"):
            access = false()
        else:
            internal = or_(KnowledgeVersion.access_scope == "internal", CorpusChunk.audience == "staff")
            if reviewer.role != "admin":
                internal = and_(internal, or_(
                    KnowledgeVersion.department_id.is_(None),
                    KnowledgeVersion.department_id == reviewer.department_id,
                ))
            access = or_(access, internal)
    return (
        select(
            KnowledgeChunk.id, KnowledgeDocument.title, KnowledgeVersion.number,
            CorpusChunk.breadcrumb, KnowledgeChunk.content, CorpusSource.title, CorpusSource.url,
            CorpusChunk.checked_on, CorpusChunk.valid_until,
        )
        .select_from(KnowledgeChunk)
        .join(KnowledgeVersion, and_(
            KnowledgeVersion.id == KnowledgeChunk.version_id,
            KnowledgeVersion.municipality_id == KnowledgeChunk.municipality_id,
        ))
        .join(KnowledgeDocument, and_(
            KnowledgeDocument.id == KnowledgeVersion.document_id,
            KnowledgeDocument.municipality_id == KnowledgeVersion.municipality_id,
        ))
        .join(CorpusDocument, and_(
            CorpusDocument.document_id == KnowledgeDocument.id,
            CorpusDocument.municipality_id == KnowledgeDocument.municipality_id,
            CorpusDocument.corpus == CORPUS,
        ))
        .join(CorpusChunk, and_(
            CorpusChunk.chunk_id == KnowledgeChunk.id,
            CorpusChunk.municipality_id == KnowledgeChunk.municipality_id,
            CorpusChunk.corpus == CorpusDocument.corpus,
        ))
        .join(CorpusSource, and_(
            CorpusSource.source_id == CorpusChunk.source_id,
            CorpusSource.municipality_id == CorpusChunk.municipality_id,
            CorpusSource.corpus == CorpusChunk.corpus,
            CorpusSource.url == CorpusChunk.source_url,
        ))
        .where(
            KnowledgeChunk.municipality_id == municipality,
            KnowledgeChunk.embedding_model == E5_VERSION,
            KnowledgeVersion.embedding_model == E5_VERSION,
            KnowledgeVersion.status == "active",
            access,
            KnowledgeDocument.deleted_at.is_(None),
            CorpusChunk.verification == "verified",
            CorpusChunk.checked_on <= today,
            or_(CorpusChunk.valid_from.is_(None), CorpusChunk.valid_from <= today),
            or_(CorpusChunk.valid_until.is_(None), CorpusChunk.valid_until >= today),
            CorpusSource.status == "ACTIVE",
            CorpusSource.source_id != "community_guide",
            or_(
                CorpusSource.source_type == "OFFICIAL",
                and_(
                    CorpusSource.source_type == "OFFICIAL_BUT_RECHECK",
                    CorpusChunk.valid_until.is_not(None),
                ),
            ),
        )
    )


# Resolve requested chunk IDs into source text and citation metadata using current access rules.
def load_sources(session: Session, municipality: str, today: date, ids: list[int]) -> list[JeninSource]:
    if not ids:
        return []
    rows = {
        row[0]: JeninSource(*row)
        for row in session.execute(eligible_sources(municipality, today).where(KnowledgeChunk.id.in_(ids)))
    }
    return [rows[chunk_id] for chunk_id in ids if chunk_id in rows]


# Encode the question with the local E5 query convention and validate the resulting vector.
def query_vector(provider: JeninEmbeddings, question: str) -> list[float]:
    vectors = provider.encode("query", [question])
    if len(vectors) != 1 or len(vectors[0]) != 384 or not isclose(hypot(*vectors[0]), 1.0, abs_tol=1e-5):
        raise EmbeddingUnavailable("Invalid normalized E5 query embedding.")
    return vectors[0]


# Combine lexical and optional semantic rankings while applying source eligibility.
def rank_sources(
    session: Session, municipality: str, today: date, question: str, vector: list[float] | None,
    *, reviewer: StaffUser | None = None,
) -> list[int]:
    words = terms_for(question)[:24]
    if not words:
        return []
    session.execute(KNOWLEDGE_SEARCH_PATH)
    base = eligible_sources(municipality, today, reviewer=reviewer).with_only_columns(KnowledgeChunk.id)
    arabic = literal_column("'pg_catalog.arabic'::regconfig")
    simple = literal_column("'pg_catalog.simple'::regconfig")
    query_text = " | ".join(words)
    arabic_query = func.to_tsquery(arabic, query_text)
    arabic_vector = func.to_tsvector(arabic, KnowledgeChunk.search_text)
    simple_query = func.to_tsquery(simple, query_text)
    exact = KnowledgeChunk.search_vector.bool_op("@@")(simple_query)
    stemmed = arabic_vector.bool_op("@@")(arabic_query)
    lexical = session.scalars(
        base.where(or_(exact, stemmed))
        .order_by(
            (func.ts_rank_cd(arabic_vector, arabic_query) +
             func.ts_rank_cd(KnowledgeChunk.search_vector, simple_query)).desc(),
            KnowledgeChunk.id,
        )
        .limit(SEARCH_TOP)
    ).all()
    # Require a lexical anchor before sending passages to the generator.
    if not lexical:
        return []
    semantic = []
    if vector is not None:
        session.execute(text("SET LOCAL hnsw.iterative_scan = 'strict_order'"))
        semantic = session.scalars(
            base.where(KnowledgeChunk.embedding.is_not(None))
            .order_by(KnowledgeChunk.embedding.cosine_distance(vector)).limit(SEARCH_TOP)
        ).all()
    ranks: dict[int, float] = {}
    for ranked in (lexical, semantic):
        for position, chunk_id in enumerate(ranked, 1):
            ranks[chunk_id] = ranks.get(chunk_id, 0.0) + 1 / (RRF_K + position)
    return sorted(ranks, key=lambda chunk_id: (-ranks[chunk_id], chunk_id))[:CONTEXT_TOP]


# Recognize personal report-status requests and direct them to the authenticated tracking flow.
def is_tracking_question(question: str) -> bool:
    value = search_text(question).replace("ة", "ه")
    return any(marker in value for marker in (
        "حاله بلاغي", "وين بلاغي", "متابعه بلاغي", "اتابع بلاغي", "رقم بلاغي",
        "حاله شكواي", "متابعه شكواي", "my report status", "track my report", "my complaint status",
    ))
