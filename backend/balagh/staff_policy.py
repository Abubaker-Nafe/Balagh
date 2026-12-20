import re
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import case
from sqlalchemy.orm import Session

from balagh.jenin_retrieval import eligible_sources, rank_sources
from balagh.knowledge_ingestion import search_text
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
QUESTION_FILLER = frozenset({"please", "tell", "me", "اخبرني", "رجاء", "فضلا"})
LOCATION_FILLER = frozenset({"find", "locate", "see", "view", "read", "information", "about", "اجد", "اعثر", "اطلع", "معلومات"})
TIME_QUESTION = re.compile(r"\b(?:opening hours|office hours|working hours|when|متي|ساعات العمل|ساعات الدوام|اوقات الدوام|مواعيد)\b")
LOCATION_QUESTION = re.compile(r"\b(?:where|اين|وين)\b")
TIME_EVIDENCE = re.compile(
    r"\b(?:\d{1,2}:\d{2}|\d{1,2}\s*(?:am|pm)|noon|midnight|morning|evening|"
    r"seven|eight|nine|ten|eleven|twelve|ساعة|الساعه|الساعة|صباحا|مساء)\b"
)
LOCATION_EVIDENCE = re.compile(
    r"\b(?:website|site|portal|section|office|desk|available|published|موقع|الموقع|صفحة|"
    r"قسم|اقسام|مكتب|بوابة|يعرض|متاح|منشور)\b"
)
PARAGRAPH_BOUNDARY = re.compile(r"\n[ \t]*\n|^#{1,6}[ \t]+[^\n]*(?:\n|$)", re.MULTILINE)


def policy_terms(text: str) -> set[str]:
    terms = set()
    for term in evidence_terms(text):
        # Handle common Arabic conjunction/definite-article variants without
        # dropping substantive query terms or numeric qualifiers.
        if len(term) > 5 and term.startswith("وال"):
            term = term[3:]
        elif len(term) > 4 and term.startswith("ال"):
            term = term[2:]
        elif len(term) > 5 and term.startswith("وا"):
            term = term[1:]
        terms.add(term)
    return terms - QUESTION_FILLER


def staff_policy_excerpt(question: str, sources: list[KnowledgeSource]) -> tuple[str, KnowledgeSource] | None:
    requested = policy_terms(question)
    if not requested:
        return None
    for source in sources:
        for prompt, answer in FAQ_PAIR.findall(source.content):
            excerpt = answer.strip()
            if requested == policy_terms(prompt) and 16 <= len(excerpt) <= 700:
                return excerpt, source
    if answer := cited_excerpt(question, sources):
        return answer
    for source in sources:
        for paragraph in PARAGRAPH_BOUNDARY.split(source.content):
            excerpt = paragraph.strip()
            if (
                16 <= len(excerpt) <= 700 and not excerpt.startswith(("#", "س:", "Q:"))
                and requested <= policy_terms(excerpt)
            ):
                return excerpt, source
    # A section heading can supply context omitted from its body (for example,
    # "Opening hours" beside the actual hours). Limit contextual matching to
    # questions whose requested kind of information is present in the passage.
    normalized_question = search_text(question)
    time_question = bool(TIME_QUESTION.search(normalized_question))
    location_question = bool(LOCATION_QUESTION.search(normalized_question))
    if location_question:
        requested -= LOCATION_FILLER
    if not requested or not (time_question or location_question):
        return None
    contextual_matches = []
    for source in sources:
        for paragraph in PARAGRAPH_BOUNDARY.split(source.content):
            excerpt = paragraph.strip()
            if not 16 <= len(excerpt) <= 700 or excerpt.startswith(("#", "س:", "Q:")):
                continue
            context = policy_terms(f"{source.title} {source.section} {excerpt}")
            # Keep punctuation in time evidence; search_text removes colons.
            normalized_excerpt = search_text(excerpt)
            evidence = (
                TIME_EVIDENCE.search(excerpt.casefold()) or TIME_EVIDENCE.search(normalized_excerpt)
                if time_question else LOCATION_EVIDENCE.search(normalized_excerpt)
            )
            if evidence and requested <= context:
                passage_terms = requested & policy_terms(excerpt)
                section_terms = passage_terms & policy_terms(source.section)
                # Prefer the dedicated section when its heading and passage
                # both cover the requested subject, ahead of general mentions.
                contextual_matches.append(((len(section_terms), len(passage_terms)), excerpt, source))
    if contextual_matches:
        _, excerpt, source = max(contextual_matches, key=lambda match: match[0])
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
