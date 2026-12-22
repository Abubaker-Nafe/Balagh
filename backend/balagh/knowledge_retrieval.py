# Hybrid lexical and vector search over uploaded documents, with public and staff authorization applied in the query.
import re
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import and_, func, literal, literal_column, or_, select
from sqlalchemy.orm import Session

from balagh.jenin_embeddings import E5_VERSION
from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.knowledge_ingestion import MODEL_VERSION, embed_texts, search_text
from balagh.knowledge_models import (
    CorpusDocument,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeVersion,
)
from balagh.models import DEMO_MUNICIPALITY, StaffUser
from balagh.permissions import staff_can
from balagh.triage.embeddings import EmbeddingProvider, EmbeddingUnavailable

MAX_QUESTION_LENGTH = 600
SEARCH_LIMIT = 16
STOP_WORDS = frozenset(search_text(
    "the a an in at are is was and or of for to on does do how what when where please can i we "
    "متى اين ما ماذا كيف هل في على من الى عن هذا هذه عند كم يمكن"
).split())
SENTENCE_END = re.compile(r"(?:[.!?؟؛](?=\s)|\n+)")
VectorLookup = Literal["disabled", "no_terms", "unavailable", "used"]


@dataclass(frozen=True)
class KnowledgeSource:
    chunk_id: int
    document_id: int
    title: str
    version: int
    scope: str
    section: str
    page: int | None
    content: str
    source_url: str | None = None

    @property
    def reference(self) -> str:
        return f"{self.title} · v{self.version} · {self.section}"


@dataclass(frozen=True)
class RetrievalResult:
    sources: list[KnowledgeSource]
    vector_lookup: VectorLookup


# Build the active-document candidate query for the caller's municipality, department and visibility.
def source_rows(reviewer: StaffUser | None, *, municipality: str = DEMO_MUNICIPALITY):
    municipal_id = reviewer.municipality_id if reviewer else municipality
    access = KnowledgeVersion.access_scope == "public"
    if reviewer and staff_can(reviewer, "search_knowledge"):
        internal = KnowledgeVersion.access_scope == "internal"
        if reviewer.role != "admin":
            internal = and_(
                internal, or_(
                    KnowledgeVersion.department_id.is_(None),
                    KnowledgeVersion.department_id == reviewer.department_id,
                ),
            )
        access = or_(access, internal)
    return (
        select(
            KnowledgeChunk.id, KnowledgeDocument.id, KnowledgeDocument.title, KnowledgeVersion.number,
            KnowledgeVersion.access_scope, KnowledgeChunk.section, KnowledgeChunk.page, KnowledgeChunk.content,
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
        .where(
            KnowledgeChunk.municipality_id == municipal_id,
            KnowledgeChunk.embedding_model != E5_VERSION,
            KnowledgeVersion.embedding_model != E5_VERSION,
            ~select(CorpusDocument.document_id).where(
                CorpusDocument.document_id == KnowledgeDocument.id,
                CorpusDocument.municipality_id == KnowledgeDocument.municipality_id,
            ).exists(),
            KnowledgeVersion.status == "active",
            KnowledgeDocument.deleted_at.is_(None),
            access,
        )
    )


def get_source(
    session: Session, chunk_id: int, reviewer: StaffUser | None = None, *,
    municipality: str = DEMO_MUNICIPALITY,
) -> KnowledgeSource | None:
    row = session.execute(source_rows(reviewer, municipality=municipality).where(
        KnowledgeChunk.id == chunk_id,
    )).one_or_none()
    return KnowledgeSource(*row) if row else None


# Load only chunks that still satisfy the caller's current scope.
def get_sources(
    session: Session, chunk_ids: list[int], reviewer: StaffUser | None = None, *,
    municipality: str = DEMO_MUNICIPALITY,
) -> list[KnowledgeSource]:
    if not chunk_ids:
        return []
    sources = {
        row[0]: KnowledgeSource(*row)
        for row in session.execute(source_rows(reviewer, municipality=municipality).where(
            KnowledgeChunk.id.in_(chunk_ids),
        ))
    }
    return [sources[chunk_id] for chunk_id in chunk_ids if chunk_id in sources]


# Normalize a question into the search terms used for lexical matching.
def terms_for(text: str) -> list[str]:
    return list(dict.fromkeys(
        term for term in search_text(text).split()
        if term not in STOP_WORDS and (len(term) >= 2 or term.isdecimal())
    ))


def retrieve(
    session: Session, question: str, provider: EmbeddingProvider | None,
    reviewer: StaffUser | None = None, *, municipality: str = DEMO_MUNICIPALITY,
) -> list[KnowledgeSource]:
    return retrieve_with_outcome(session, question, provider, reviewer, municipality=municipality).sources


# Rank lexical and optional pgvector candidates, fuse ranks and recheck eligibility before returning passages.
def retrieve_with_outcome(
    session: Session, question: str, provider: EmbeddingProvider | None,
    reviewer: StaffUser | None = None, *, municipality: str = DEMO_MUNICIPALITY,
) -> RetrievalResult:
    terms = terms_for(question)[:24]
    if not terms:
        return RetrievalResult([], "no_terms")
    session.execute(KNOWLEDGE_SEARCH_PATH)
    scoped = source_rows(reviewer, municipality=municipality)
    tsquery = func.to_tsquery(literal_column("'simple'::regconfig"), " | ".join(terms))
    trigram_query = literal(" ".join(terms))
    exact = KnowledgeChunk.search_vector.bool_op("@@")(tsquery)
    approximate = trigram_query.bool_op("<%")(KnowledgeChunk.search_text)
    lexical_score = func.ts_rank_cd(KnowledgeChunk.search_vector, tsquery) + (
        0.05 * func.word_similarity(trigram_query, KnowledgeChunk.search_text)
    )
    lexical = session.scalars(
        scoped.with_only_columns(KnowledgeChunk.id)
        .where(or_(exact, approximate))
        .order_by(lexical_score.desc(), KnowledgeChunk.id)
        .limit(SEARCH_LIMIT)
    ).all()
    dense = []
    vector_lookup: VectorLookup = "disabled"
    if provider is not None:
        try:
            [vector] = embed_texts(provider, [question])
        except EmbeddingUnavailable:
            # Exact source lookup remains available during a model outage.
            vector_lookup = "unavailable"
        else:
            vector_lookup = "used"
            distance = KnowledgeChunk.embedding.cosine_distance(vector)
            dense = session.scalars(
                scoped.with_only_columns(KnowledgeChunk.id)
                .where(
                    KnowledgeChunk.embedding.is_not(None),
                    KnowledgeChunk.embedding_model == MODEL_VERSION,
                    KnowledgeVersion.embedding_model == MODEL_VERSION,
                    distance <= 0.50,
                )
                .order_by(distance)
                .limit(SEARCH_LIMIT)
            ).all()
    ranks: dict[int, float] = {}
    for ranking in (lexical, dense):
        for rank, chunk_id in enumerate(ranking, 1):
            ranks[chunk_id] = ranks.get(chunk_id, 0.0) + 1 / (60 + rank)
    if not ranks:
        return RetrievalResult([], vector_lookup)
    # Recheck scope and active version after ranking. A concurrent activation
    # may have retired a chunk between the candidate queries and this read.
    sources = {
        row[0]: KnowledgeSource(*row)
        for row in session.execute(scoped.where(KnowledgeChunk.id.in_(ranks)))
    }
    unique = {}
    for chunk_id in sorted(sources, key=lambda item: (-ranks[item], item)):
        source = sources[chunk_id]
        unique.setdefault((source.document_id, source.content), source)
    return RetrievalResult(list(unique.values())[:8], vector_lookup)


def evidence_terms(text: str) -> set[str]:
    return {term.removesuffix("s") if term.isascii() and len(term) > 4 else term for term in terms_for(text)}


# Select a source excerpt only when its text supports the normalized question terms.
def cited_excerpt(question: str, sources: list[KnowledgeSource]) -> tuple[str, KnowledgeSource] | None:
    requested = evidence_terms(question)
    if not requested:
        return None
    for source in sources:
        for line in SENTENCE_END.split(source.content):
            excerpt = line.strip()
            if (
                16 <= len(excerpt) <= 700 and not excerpt.startswith(("#", "س:", "Q:"))
                and requested <= evidence_terms(excerpt)
            ):
                # Provide a quotation instead of generating a new policy claim.
                return excerpt, source
    return None
