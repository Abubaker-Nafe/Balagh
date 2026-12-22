# Manage the citizen's question session and enqueue public Knowledge Base requests independently of the report draft.
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from balagh.jobs import Claim, JobError, claimed_job, queue_message
from balagh.knowledge_models import KnowledgeConversation
from balagh.knowledge_retrieval import (
    MAX_QUESTION_LENGTH,
    VectorLookup,
    cited_excerpt,
    get_source,
    retrieve_with_outcome,
)
from balagh.models import DEMO_MUNICIPALITY, TelegramJob
from balagh.triage.embeddings import EMBEDDING_MODEL_VERSION, EmbeddingProvider

NO_PUBLIC_SOURCE = "لا تتوفر معلومات عامة موثّقة من البلدية تدعم الإجابة عن هذا السؤال."
PUBLIC_ANSWERS_PAUSED = "خدمة اسأل البلدية متوقفة حالياً. يمكنك متابعة بلاغك من القائمة الرئيسية."
MAIN_MENU = [[{"text": "القائمة الرئيسية", "callback_data": "menu:home"}]]
QUESTION_PROMPT = "اكتب سؤالك عن خدمات البلدية. يمكنك العودة إلى القائمة لمتابعة البلاغ."
ANSWER_RESULT = "public_policy_result"


class PublicPolicyResult(BaseModel):
    outcome: Literal["answered", "abstained"]
    provider: Literal["PostgreSQL"] = "PostgreSQL"
    vector_lookup: VectorLookup
    configured_embedding_model: str | None
    source_chunk_id: int | None = Field(ge=1)
    started_at: datetime
    finished_at: datetime


def saved_public_result(payload: dict) -> PublicPolicyResult | None:
    raw = payload.get(ANSWER_RESULT)
    if raw is not None:
        try:
            return PublicPolicyResult.model_validate(raw)
        except ValidationError:
            return None
    return None


def enter_question_mode(session: Session, chat_id: int, now: datetime) -> None:
    mode = session.get(KnowledgeConversation, chat_id)
    expires_at = now + timedelta(minutes=10)
    if mode:
        mode.expires_at = expires_at
    else:
        session.add(KnowledgeConversation(citizen_id=chat_id, expires_at=expires_at))


# Recognize the ask menu or command and queue the question with its configured municipality.
def handle_knowledge_input(
    session: Session, chat_id: int, event_key: str, now: datetime, *,
    callback: str | None, text: str, available: bool = True,
    municipality: str = DEMO_MUNICIPALITY, corpus: str | None = None,
) -> bool:
    if not available:
        mode = session.get(KnowledgeConversation, chat_id)
        if mode is not None:
            session.delete(mode)
        asked = callback == "menu:ask" or text == "/ask" or text.startswith("/ask ")
        if asked or (mode is not None and callback is None and not text.startswith("/")):
            queue_message(session, chat_id, event_key, PUBLIC_ANSWERS_PAUSED, keyboard=MAIN_MENU)
            return True
        return False
    if callback == "menu:ask" or text == "/ask":
        enter_question_mode(session, chat_id, now)
        queue_message(session, chat_id, event_key, QUESTION_PROMPT, keyboard=MAIN_MENU)
        return True
    if text.startswith("/ask "):
        enter_question_mode(session, chat_id, now)
        question = text.removeprefix("/ask ").strip()
    else:
        mode = session.get(KnowledgeConversation, chat_id)
        if not mode:
            return False
        if callback is not None or text.startswith("/"):
            session.delete(mode)
            return False
        if mode.expires_at <= now:
            session.delete(mode)
            queue_message(session, chat_id, event_key, "انتهت مهلة الأسئلة. اختر «اسأل البلدية» للمتابعة.", keyboard=MAIN_MENU)
            return True
        mode.expires_at = now + timedelta(minutes=10)
        question = text
    if not question or len(question) > MAX_QUESTION_LENGTH or "\x00" in question:
        queue_message(session, chat_id, event_key, "اكتب سؤالاً نصياً لا يزيد عن ٦٠٠ حرف.", keyboard=MAIN_MENU)
    else:
        session.add(TelegramJob(
            event_key=event_key, payload={
                "chat_id": chat_id, "knowledge_question": question,
                "knowledge_municipality": municipality, "knowledge_corpus": corpus,
            },
        ))
    return True


# Use the non-Jenin public retrieval path, persist the lookup and recheck the cited source before rendering.
def public_answer_payload(
    session: Session, claim: Claim, provider: EmbeddingProvider | None, *,
    enabled: bool, public_base_url: str,
) -> dict:
    payload = claim.payload
    question = payload["knowledge_question"]
    municipality = payload.get("knowledge_municipality", DEMO_MUNICIPALITY)
    result = saved_public_result(payload) if enabled else None
    if enabled and result is None:
        started_at = datetime.now(UTC)
        retrieval = retrieve_with_outcome(session, question, provider, municipality=municipality)
        selected = cited_excerpt(question, retrieval.sources)
        result = PublicPolicyResult(
            outcome="answered" if selected else "abstained",
            vector_lookup=retrieval.vector_lookup,
            configured_embedding_model=EMBEDDING_MODEL_VERSION if provider else None,
            source_chunk_id=selected[1].chunk_id if selected else None,
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
    job = claimed_job(session, claim)
    if job is None:
        raise JobError("Public answer claim was replaced", retryable=False)
    if result is not None:
        serialized = result.model_dump(mode="json")
        if serialized != payload.get(ANSWER_RESULT):
            job.payload = {**job.payload, ANSWER_RESULT: serialized}

    source = (
        get_source(session, result.source_chunk_id, municipality=municipality)
        if result is not None and result.outcome == "answered" and result.source_chunk_id is not None
        else None
    )
    match = cited_excerpt(question, [source]) if source else None
    message = NO_PUBLIC_SOURCE if enabled else PUBLIC_ANSWERS_PAUSED
    keyboard = list(MAIN_MENU)
    if match:
        excerpt, source = match
        message = (
            f"<b>من وثائق البلدية المنشورة:</b>\n<blockquote>{escape(excerpt)}</blockquote>\n"
            f"<b>المصدر:</b> {escape(source.reference)}"
        )
        if public_base_url:
            keyboard.insert(0, [{
                "text": "عرض المصدر", "url": f"{public_base_url}/knowledge/sources/{source.chunk_id}",
            }])
    return {
        "chat_id": payload["chat_id"], "text": message,
        "reply_markup": {"inline_keyboard": keyboard},
        **({"parse_mode": "HTML"} if match else {}),
    }
