from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.models import (
    DEMO_MUNICIPALITY,
    Department,
    Draft,
    Report,
    ReportEvent,
    TelegramChat,
    TelegramJob,
    TelegramUpdate,
)

CATEGORIES = {"roads": "الطرق", "water": "المياه"}


class Chat(BaseModel):
    id: int
    type: str


class Sender(BaseModel):
    id: int


class Location(BaseModel):
    latitude: float
    longitude: float

    def valid(self) -> bool:
        return -90 <= self.latitude <= 90 and -180 <= self.longitude <= 180


class Message(BaseModel):
    chat: Chat
    sender: Sender | None = Field(default=None, alias="from")
    text: str | None = None
    location: Location | None = None


class Callback(BaseModel):
    id: str
    sender: Sender = Field(alias="from")
    message: Message | None = None
    data: str | None = None


class Update(BaseModel):
    update_id: int = Field(ge=0)
    message: Message | None = None
    callback_query: Callback | None = None

    def private_chat_id(self) -> int | None:
        callback = self.callback_query
        message = callback.message if callback else self.message
        if message is None or message.chat.type != "private":
            return None
        sender = callback.sender if callback else message.sender
        if sender is None or sender.id != message.chat.id:
            return None
        return message.chat.id


def queue_message(
    session: Session,
    chat_id: int,
    event_key: str,
    text: str,
    *,
    keyboard: list[list[dict[str, str]]] | None = None,
    report_id: int | None = None,
) -> None:
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    session.add(TelegramJob(event_key=event_key, report_id=report_id, payload=payload))


def button(draft: Draft, label: str, action: str) -> dict[str, str]:
    return {"text": label, "callback_data": f"{action}:{draft.id.hex}:{draft.version}"}


def send_prompt(session: Session, event_key: str, draft: Draft) -> None:
    if draft.state == "category":
        queue_message(
            session,
            draft.chat_id,
            event_key,
            "أهلاً بك في بلاغ التجريبي. اختار نوع البلاغ.",
            keyboard=[
                [
                    button(draft, label, category)
                    for category, label in CATEGORIES.items()
                ]
            ],
        )
    elif draft.state == "description":
        queue_message(
            session, draft.chat_id, event_key, "اكتب وصف قصير للمشكلة (حتى ١٠٠٠ حرف)."
        )
    elif draft.state == "location":
        queue_message(
            session,
            draft.chat_id,
            event_key,
            "أرسل دبوس مكان المشكلة من خيار الموقع في تيليجرام.",
        )
    elif draft.state == "confirm":
        summary = (
            f"راجع البلاغ قبل الإرسال\n\n"
            f"النوع: {CATEGORIES[draft.category]}\n"
            f"الوصف: {draft.description}\n"
            f"الموقع: {draft.latitude:.6f}, {draft.longitude:.6f}"
        )
        queue_message(
            session,
            draft.chat_id,
            event_key,
            summary,
            keyboard=[
                [button(draft, "تأكيد الإرسال", "confirm")],
                [
                    button(draft, "تعديل الوصف", "edit_text"),
                    button(draft, "تعديل الموقع", "edit_pin"),
                ],
            ],
        )


def move_draft(draft: Draft, state: str) -> None:
    draft.state = state
    draft.version += 1


def handle_message(
    session: Session, chat_id: int, event_key: str, message: Message
) -> None:
    draft = session.scalar(
        select(Draft).where(Draft.chat_id == chat_id, Draft.state != "submitted")
    )
    description = (message.text or "").strip()
    if description == "/start":
        if draft is None:
            draft = Draft(chat_id=chat_id, state="category")
            session.add(draft)
            session.flush()
    elif draft is None:
        queue_message(session, chat_id, event_key, "أرسل /start لفتح بلاغ جديد.")
        return
    elif draft.state == "description" and 0 < len(description) <= 1000:
        draft.description = description
        move_draft(draft, "confirm" if draft.latitude is not None else "location")
    elif (
        draft.state == "location"
        and message.location is not None
        and message.location.valid()
    ):
        draft.latitude = message.location.latitude
        draft.longitude = message.location.longitude
        move_draft(draft, "confirm")
    send_prompt(session, event_key, draft)


def submit_report(session: Session, draft: Draft) -> Report:
    department_id = session.scalar(
        select(Department.id).where(
            Department.municipality_id == DEMO_MUNICIPALITY,
            Department.code == draft.category,
        )
    )
    report = Report(
        municipality_id=DEMO_MUNICIPALITY,
        draft_id=draft.id,
        category=draft.category,
        description=draft.description,
        latitude=draft.latitude,
        longitude=draft.longitude,
        department_id=department_id,
    )
    draft.state = "submitted"
    session.add(report)
    session.flush()
    session.add(
        ReportEvent(
            report_id=report.id, action="submitted", new_department_id=department_id
        )
    )
    queue_message(
        session,
        draft.chat_id,
        f"receipt:{report.id}",
        f"تم استلام بلاغك. رقم المرجع: {report.reference}\nلإرسال بلاغ جديد أرسل /start.",
        report_id=report.id,
    )
    return report


def handle_callback(
    session: Session, chat_id: int, event_key: str, data: str
) -> str | None:
    expired = "هذا الزر قديم. أرسل /start للمتابعة."
    try:
        action, nonce, version = data.split(":")
        draft_id = UUID(hex=nonce)
        draft_version = int(version)
    except ValueError:
        return expired

    draft = session.get(Draft, draft_id)
    if draft is None or draft.chat_id != chat_id or draft.version != draft_version:
        return expired
    if action == "confirm" and draft.state == "submitted":
        report = session.scalars(
            select(Report).where(Report.draft_id == draft.id)
        ).one()
        return f"رقم المرجع: {report.reference}"
    if action in CATEGORIES and draft.state == "category":
        draft.category = action
        move_draft(draft, "description")
    elif draft.state == "confirm":
        if action == "confirm":
            submit_report(session, draft)
            return None
        if action not in ("edit_text", "edit_pin"):
            return expired
        move_draft(draft, "description" if action == "edit_text" else "location")
    else:
        return expired
    send_prompt(session, event_key, draft)
    return None


def process_update(session: Session, update: Update, chat_id: int) -> dict:
    statement = (
        insert(TelegramUpdate)
        .values(id=update.update_id)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(TelegramUpdate.id)
    )
    if session.scalar(statement) is None:
        return {"ok": True}

    session.execute(
        insert(TelegramChat)
        .values(id=chat_id)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    # Serialize draft transitions even when Telegram sends separate updates at once.
    session.execute(
        select(TelegramChat.id).where(TelegramChat.id == chat_id).with_for_update()
    ).scalar_one()
    event_key = f"update:{update.update_id}"
    callback = update.callback_query
    if callback:
        status = handle_callback(session, chat_id, event_key, callback.data or "")
        response = {"method": "answerCallbackQuery", "callback_query_id": callback.id}
        if status:
            response["text"] = status
        return response
    if update.message:
        handle_message(session, chat_id, event_key, update.message)
    return {"ok": True}
