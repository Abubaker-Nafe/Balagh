import re
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import case
from sqlalchemy.orm import Session

from balagh.jenin_retrieval import eligible_sources, rank_sources
from balagh.knowledge_models import (
    CorpusChunk,
    CorpusSource,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeVersion,
)
from balagh.knowledge_retrieval import (
    KnowledgeSource,
    cited_excerpt,
    evidence_terms,
    get_sources,
    retrieve,
)
from balagh.models import StaffUser

FAQ_PAIR = re.compile(
    r"^(?:س|Q):[ \t]*([^\n]+)\n(?:ج|A):[ \t]*(.+?)(?=\n[ \t]*\n|\n(?:س|Q):|\Z)",
    re.MULTILINE | re.DOTALL,
)


def staff_policy_excerpt(question: str, sources: list[KnowledgeSource]) -> tuple[str, KnowledgeSource] | None:
    requested = evidence_terms(question)
    if not requested:
        return None
    for source in sources:
        for prompt, answer in FAQ_PAIR.findall(source.content):
            excerpt = answer.strip()
            if requested == evidence_terms(prompt) and 16 <= len(excerpt) <= 700:
                return excerpt, source
    if answer := cited_excerpt(question, sources):
        return answer
    for source in sources:
        for paragraph in re.split(r"\n\s*\n", source.content):
            excerpt = paragraph.strip()
            if (
                16 <= len(excerpt) <= 700 and not excerpt.startswith(("#", "س:", "Q:"))
                and requested <= evidence_terms(excerpt)
            ):
                return excerpt, source
    return None


def get_staff_sources(
    session: Session, ids: list[int], reviewer: StaffUser, jenin_municipality: str | None,
) -> list[KnowledgeSource]:
    sources = {source.chunk_id: source for source in get_sources(session, ids, reviewer)}
    jenin_ids = [chunk_id for chunk_id in ids if chunk_id not in sources]
    if reviewer.municipality_id == jenin_municipality and jenin_ids:
        today = datetime.now(ZoneInfo("Asia/Hebron")).date()
        scope = case((CorpusChunk.audience == "staff", "internal"), else_=KnowledgeVersion.access_scope)
        query = eligible_sources(reviewer.municipality_id, today, reviewer=reviewer).with_only_columns(
            KnowledgeChunk.id, KnowledgeDocument.id, KnowledgeDocument.title, KnowledgeVersion.number,
            scope, KnowledgeChunk.section, KnowledgeChunk.page, KnowledgeChunk.content, CorpusSource.url,
        ).where(KnowledgeChunk.id.in_(jenin_ids))
        sources.update((row[0], KnowledgeSource(*row)) for row in session.execute(query))
    return [sources[chunk_id] for chunk_id in ids if chunk_id in sources]


def search_staff_sources(
    session: Session, question: str, reviewer: StaffUser, jenin_municipality: str | None,
    *, vector: list[float] | None = None,
) -> list[KnowledgeSource]:
    if reviewer.municipality_id != jenin_municipality:
        return retrieve(session, question, None, reviewer)
    today = datetime.now(ZoneInfo("Asia/Hebron")).date()
    ids = rank_sources(session, reviewer.municipality_id, today, question, vector, reviewer=reviewer)
    sources = get_staff_sources(session, ids, reviewer, jenin_municipality)
    if len(sources) < 8:
        sources.extend(retrieve(session, question, None, reviewer)[:8 - len(sources)])
    return sources
