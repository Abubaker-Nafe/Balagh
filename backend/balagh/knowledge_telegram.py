from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from balagh.jobs import queue_message
from balagh.knowledge_models import KnowledgeConversation
from balagh.knowledge_retrieval import MAX_QUESTION_LENGTH, cited_excerpt, retrieve
from balagh.models import TelegramJob
from balagh.triage.embeddings import EmbeddingProvider

NO_PUBLIC_SOURCE = "لا تتوفر معلومات عامة موثّقة من البلدية تدعم الإجابة عن هذا السؤال."
MAIN_MENU = [[{"text": "القائمة الرئيسية", "callback_data": "menu:home"}]]
QUESTION_PROMPT = "اكتب سؤالك عن خدمات البلدية. يمكنك العودة إلى القائمة لمتابعة البلاغ."


def enter_question_mode(session: Session, chat_id: int, now: datetime) -> None:
    mode = session.get(KnowledgeConversation, chat_id)
    expires_at = now + timedelta(minutes=10)
    if mode:
        mode.expires_at = expires_at
    else:
        session.add(KnowledgeConversation(citizen_id=chat_id, expires_at=expires_at))


def handle_knowledge_input(
    session: Session, chat_id: int, event_key: str, now: datetime, *,
    callback: str | None, text: str,
) -> bool:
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
            event_key=event_key, payload={"chat_id": chat_id, "knowledge_question": question},
        ))
    return True


def public_answer_payload(
    session: Session, payload: dict, provider: EmbeddingProvider | None, *,
    enabled: bool, public_base_url: str,
) -> dict:
    question = payload["knowledge_question"]
    match = cited_excerpt(question, retrieve(session, question, provider)) if enabled else None
    message = NO_PUBLIC_SOURCE
    keyboard = list(MAIN_MENU)
    if match:
        excerpt, source = match
        message = f"من وثائق البلدية المنشورة:\n«{excerpt}»\n\nالمصدر: {source.reference}"
        if public_base_url:
            keyboard.insert(0, [{
                "text": "عرض المصدر", "url": f"{public_base_url}/knowledge/sources/{source.chunk_id}",
            }])
    return {
        "chat_id": payload["chat_id"], "text": message,
        "reply_markup": {"inline_keyboard": keyboard},
    }
