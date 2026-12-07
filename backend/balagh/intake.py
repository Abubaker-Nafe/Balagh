from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.db import department_for_category
from balagh.jobs import queue_triage
from balagh.media import (
    MAX_DESCRIPTION_LENGTH,
    MAX_PHOTO_BYTES,
    MAX_PHOTO_PIXELS,
    MAX_VOICE_BYTES,
    MAX_VOICE_SECONDS,
)
from balagh.models import (
    DEMO_MUNICIPALITY,
    FINISHED_DRAFT_STATES,
    CitizenAccount,
    Draft,
    Report,
    ReportEvent,
    ReportPhoto,
    TelegramChat,
    TelegramJob,
    TelegramUpdate,
)

CATEGORIES = {"roads": "الطرق", "water": "المياه"}
DESCRIPTION_STATES = {"description", "transcribing", "voice_review", "voice_failed"}


class Chat(BaseModel):
    id: int
    type: str


class Sender(BaseModel):
    id: int
    language_code: str | None = None


class Location(BaseModel):
    latitude: float
    longitude: float

    def valid(self) -> bool:
        return -90 <= self.latitude <= 90 and -180 <= self.longitude <= 180


class TelegramFile(BaseModel):
    file_id: str = Field(min_length=1, max_length=512)
    file_size: int | None = Field(default=None, ge=0)


class Voice(TelegramFile):
    duration: int = Field(ge=0)


class PhotoSize(TelegramFile):
    width: int = Field(gt=0)
    height: int = Field(gt=0)

    @property
    def pixels(self) -> int:
        return self.width * self.height


class Message(BaseModel):
    chat: Chat
    sender: Sender | None = Field(default=None, alias="from")
    text: str | None = None
    location: Location | None = None
    voice: Voice | None = None
    photo: list[PhotoSize] = Field(default_factory=list)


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


MENU_ACTIONS = (
    ("new", "إرسال بلاغ جديد"),
    ("ask", "اسأل البلدية"),
    ("reports", "بلاغاتي"),
    ("website", "فتح الموقع"),
    ("help", "مساعدة"),
    ("cancel", "إلغاء العملية الحالية"),
)
PUBLIC_STATUS = {"open": "مفتوح", "in_progress": "قيد العمل", "closed": "مغلق"}


def send_menu(session: Session, chat_id: int, event_key: str, draft: Draft | None) -> None:
    keyboard = [
        [{"text": label, "callback_data": f"menu:{action}"}]
        for action, label in MENU_ACTIONS
    ]
    if draft is not None:
        keyboard.insert(0, [button(draft, "متابعة البلاغ", "resume_draft")])
    queue_message(
        session, chat_id, event_key,
        "لديك مسودة بلاغ. اختر المتابعة أو إجراءً آخر." if draft else "أهلاً بك في بلاغ.",
        keyboard=keyboard,
    )


def handle_menu(
    session: Session, chat_id: int, event_key: str, action: str,
    draft: Draft | None, deadline: datetime,
) -> None:
    if action == "new":
        if draft is not None:
            send_menu(session, chat_id, event_key, draft)
            return
        draft = Draft(chat_id=chat_id, state="category", expires_at=deadline)
        session.add(draft)
        session.flush()
        send_prompt(session, event_key, draft)
        return
    if action == "cancel" and draft is not None:
        prompt_for_cancellation(session, draft, event_key)
        return
    if action == "reports":
        reports = session.execute(
            select(Report.id, Report.status)
            .join(Draft, Draft.id == Report.draft_id)
            .where(Draft.chat_id == chat_id, Report.municipality_id == DEMO_MUNICIPALITY)
            .order_by(Report.id.desc())
            .limit(10)
        ).all()
        summary = "\n".join(
            f"BLG-{report_id:06d} — {PUBLIC_STATUS[status]}" for report_id, status in reports
        )
        queue_message(
            session, chat_id, event_key,
            f"آخر بلاغاتك:\n{summary}" if summary else "ليس لديك بلاغات مسجّلة.",
        )
        return
    responses = {
        "ask": "لا تتوفر إجابة بلدية موثّقة من خلال هذه الخدمة حالياً.",
        "website": "متابعة البلاغات عبر الموقع غير متاحة حالياً. استخدم «بلاغاتي».",
        "help": "أرسل /start للقائمة. اختر نوع البلاغ، وأرسل وصفاً ودبوس الموقع ثم أكّد الإرسال.",
        "cancel": "لا توجد مسودة مفتوحة لإلغائها.",
    }
    if action in responses:
        queue_message(session, chat_id, event_key, responses[action])


def send_prompt(
    session: Session, event_key: str, draft: Draft, notice: str = ""
) -> None:
    keyboard = None
    if draft.state == "category":
        text = "أهلاً بك في بلاغ التجريبي. اختر نوع البلاغ."
        keyboard = [
            [button(draft, label, category) for category, label in CATEGORIES.items()]
        ]
    elif draft.state == "description":
        text = "اكتب وصفاً للمشكلة (حتى ١٠٠٠ حرف) أو سجّل رسالة صوتية (حتى ٣٠ ثانية)."
    elif draft.state == "transcribing":
        text = "جارٍ تحويل تسجيلك إلى نص. يمكنك كتابة الوصف الآن إذا أردت المتابعة فوراً."
        keyboard = [[button(draft, "الكتابة بدلاً من التسجيل", "use_text")]]
    elif draft.state == "voice_review":
        text = (
            "راجع نص التسجيل قبل المتابعة. يمكنك كتابة الوصف المعدّل مباشرة.\n\n"
            f"{draft.transcript}"
        )
        keyboard = [
            [button(draft, "اعتماد النص", "accept_voice")],
            [
                button(draft, "تعديل النص", "use_text"),
                button(draft, "إعادة التفريغ", "retry_voice"),
            ],
        ]
    elif draft.state == "voice_failed":
        text = "تعذّر تحويل التسجيل إلى نص. اكتب وصف المشكلة هنا أو أعد المحاولة."
        keyboard = [[button(draft, "إعادة التفريغ", "retry_voice")]]
    elif draft.state == "location":
        text = "أرسل دبوس مكان المشكلة من خيار الموقع في تيليجرام."
        if draft.photo_file_id:
            text += "\nأُرفقت صورة واحدة."
            keyboard = [[button(draft, "إزالة الصورة", "remove_photo")]]
        else:
            text += "\nيمكنك إرسال صورة واحدة قبل تأكيد البلاغ (اختياري)."
    elif draft.state == "confirm":
        text = (
            f"راجع البلاغ قبل الإرسال\n\n"
            f"النوع: {CATEGORIES[draft.category]}\n"
            f"الوصف: {draft.description}\n"
            f"الموقع: \u2066{draft.latitude:.6f}, {draft.longitude:.6f}\u2069\n"
        )
        keyboard = [
            [button(draft, "تأكيد الإرسال", "confirm")],
            [
                button(draft, "تعديل الوصف", "edit_text"),
                button(draft, "تعديل الموقع", "edit_pin"),
            ],
        ]
        if draft.photo_file_id:
            text += "أُرفقت صورة واحدة. سيُتحقق منها بعد إرسال البلاغ."
            keyboard.append([button(draft, "إزالة الصورة", "remove_photo")])
        else:
            text += "يمكنك إرسال صورة واحدة الآن أو تأكيد البلاغ دون صورة."
    else:
        return
    if notice:
        text = f"{notice}\n\n{text}"
    queue_message(session, draft.chat_id, event_key, text, keyboard=keyboard)


def move_draft(draft: Draft, state: str) -> None:
    draft.state = state
    draft.version += 1
    draft.cancel_requested = False


def active_draft(session: Session, chat_id: int) -> Draft | None:
    return session.scalar(
        select(Draft).where(
            Draft.chat_id == chat_id, Draft.state.not_in(FINISHED_DRAFT_STATES)
        )
    )


def expire_if_idle(session: Session, draft: Draft | None, now: datetime) -> bool:
    if draft is None or draft.expires_at > now:
        return False
    move_draft(draft, "expired")
    queue_message(
        session,
        draft.chat_id,
        f"draft-expired:{draft.id.hex}",
        "انتهت مهلة مسودة البلاغ. أرسل /start لبدء بلاغ جديد.",
    )
    return True


def expire_next_idle_draft(session: Session, now: datetime) -> bool:
    chat_id = session.scalar(
        select(TelegramChat.id)
        .join(Draft, Draft.chat_id == TelegramChat.id)
        .where(
            Draft.state.not_in(FINISHED_DRAFT_STATES),
            Draft.expires_at <= now,
        )
        .order_by(Draft.expires_at, Draft.id)
        .limit(1)
        .with_for_update(of=TelegramChat, skip_locked=True)
    )
    if chat_id is None:
        return False
    return expire_if_idle(session, active_draft(session, chat_id), now)


def prompt_for_cancellation(session: Session, draft: Draft, event_key: str) -> None:
    draft.cancel_requested = True
    queue_message(
        session,
        draft.chat_id,
        event_key,
        "هل تريد إلغاء مسودة البلاغ؟",
        keyboard=[
            [button(draft, "تأكيد الإلغاء", "cancel_draft")],
            [button(draft, "متابعة البلاغ", "resume_draft")],
        ],
    )


def save_description(draft: Draft, description: str) -> None:
    draft.description = description
    draft.voice_file_id = None
    draft.transcript = None
    move_draft(draft, "confirm" if draft.latitude is not None else "location")


def queue_transcription(session: Session, event_key: str, draft: Draft) -> None:
    draft.transcript = None
    move_draft(draft, "transcribing")
    send_prompt(session, event_key, draft)
    session.add(
        TelegramJob(
            event_key=f"transcribe:{draft.id.hex}:{draft.version}",
            kind="transcribe",
            payload={
                "chat_id": draft.chat_id,
                "draft_id": draft.id.hex,
                "version": draft.version,
            },
        )
    )


def transcription_draft(session: Session, payload: dict) -> Draft | None:
    return session.scalar(
        select(Draft).where(
            Draft.id == UUID(hex=payload["draft_id"]),
            Draft.chat_id == payload["chat_id"],
            Draft.version == payload["version"],
            Draft.state == "transcribing",
        )
    )


def lock_chat(session: Session, chat_id: int) -> None:
    session.execute(
        select(TelegramChat.id).where(TelegramChat.id == chat_id).with_for_update()
    ).scalar_one()


def finish_transcription(
    session: Session, job: TelegramJob, transcript: str | None
) -> None:
    lock_chat(session, job.payload["chat_id"])
    draft = transcription_draft(session, job.payload)
    if draft is None or expire_if_idle(session, draft, datetime.now(UTC)):
        return
    draft.transcript = transcript
    move_draft(draft, "voice_review" if transcript else "voice_failed")
    send_prompt(session, f"voice-result:{job.id}", draft)


def attach_photo(draft: Draft, photos: list[PhotoSize]) -> str:
    if draft.photo_file_id:
        return "أُرفقت صورة بالفعل. أزلها أولاً إذا أردت إرسال صورة أخرى."
    photo = max(
        (
            size
            for size in photos
            if size.pixels <= MAX_PHOTO_PIXELS
            and (size.file_size or 0) <= MAX_PHOTO_BYTES
        ),
        key=lambda size: size.pixels,
        default=None,
    )
    if photo is None:
        return "الصورة كبيرة جداً. أرسل صورة أصغر أو تابع دون صورة."
    draft.photo_file_id = photo.file_id
    draft.version += 1
    return ""


def handle_message(
    session: Session,
    chat_id: int,
    event_key: str,
    message: Message,
    draft: Draft | None,
    deadline: datetime,
) -> None:
    description = (message.text or "").strip()
    notice = ""
    if draft is not None:
        draft.expires_at = deadline
        draft.cancel_requested = False
    if description == "/start":
        send_menu(session, chat_id, event_key, draft)
        return
    elif draft is None:
        queue_message(session, chat_id, event_key, "أرسل /start لفتح بلاغ جديد.")
        return
    elif description == "/cancel":
        prompt_for_cancellation(session, draft, event_key)
        return
    elif draft.state in DESCRIPTION_STATES:
        if 0 < len(description) <= MAX_DESCRIPTION_LENGTH and "\x00" not in description:
            save_description(draft, description)
        elif message.voice:
            if (
                message.voice.duration <= MAX_VOICE_SECONDS
                and (message.voice.file_size or 0) <= MAX_VOICE_BYTES
            ):
                draft.voice_file_id = message.voice.file_id
                queue_transcription(session, event_key, draft)
                return
            notice = (
                "التسجيل طويل أو كبير. أرسل تسجيلاً أقصر (حتى ٣٠ ثانية) أو اكتب الوصف."
            )
    elif draft.state in ("location", "confirm") and message.photo:
        notice = attach_photo(draft, message.photo)
    elif (
        draft.state == "location"
        and message.location is not None
        and message.location.valid()
    ):
        draft.latitude = message.location.latitude
        draft.longitude = message.location.longitude
        move_draft(draft, "confirm")
    send_prompt(session, event_key, draft, notice)


def submit_report(session: Session, draft: Draft) -> Report:
    report = Report(
        municipality_id=DEMO_MUNICIPALITY,
        draft_id=draft.id,
        category=draft.category,
        description=draft.description,
        latitude=draft.latitude,
        longitude=draft.longitude,
        provisional_department_id=department_for_category(
            session, DEMO_MUNICIPALITY, draft.category
        ),
    )
    draft.state = "submitted"
    session.add(report)
    session.flush()
    session.add(ReportEvent(report_id=report.id, action="submitted"))
    queue_message(
        session,
        draft.chat_id,
        f"receipt:{report.id}",
        f"تم استلام بلاغك. رقم المرجع: {report.reference}\nلإرسال بلاغ جديد أرسل /start.",
        report_id=report.id,
    )
    if draft.photo_file_id:
        session.add(
            ReportPhoto(report_id=report.id, telegram_file_id=draft.photo_file_id)
        )
        session.add(
            TelegramJob(
                event_key=f"photo:{report.id}",
                kind="observe_photo",
                report_id=report.id,
                payload={},
            )
        )
        draft.photo_file_id = None
    queue_triage(session, report.id)
    return report


def handle_callback(
    session: Session, chat_id: int, event_key: str, data: str, deadline: datetime
) -> str | None:
    expired = "هذا الزر قديم. أرسل /start للمتابعة."
    try:
        action, nonce, version = data.split(":")
        draft_id = UUID(hex=nonce)
        draft_version = int(version)
    except ValueError:
        return expired

    draft = session.get(Draft, draft_id)
    if (
        draft is None
        or draft.chat_id != chat_id
        or draft.version != draft_version
        or draft.state == "expired"
    ):
        return expired
    if draft.state == "submitted":
        if action != "confirm":
            return expired
        report = session.scalars(
            select(Report).where(Report.draft_id == draft.id)
        ).one()
        return f"رقم المرجع: {report.reference}"
    draft.expires_at = deadline
    if action == "ask_cancel":
        prompt_for_cancellation(session, draft, event_key)
        return None
    if action == "cancel_draft":
        if not draft.cancel_requested:
            return expired
        session.delete(draft)
        queue_message(
            session, chat_id, event_key, "أُلغي البلاغ. أرسل /start لبدء بلاغ جديد."
        )
        return None
    if action == "resume_draft":
        draft.cancel_requested = False
        send_prompt(session, event_key, draft)
        return None
    if action in CATEGORIES and draft.state == "category":
        draft.category = action
        move_draft(draft, "description")
    elif (
        action == "remove_photo"
        and draft.state in ("location", "confirm")
        and draft.photo_file_id
    ):
        draft.photo_file_id = None
        draft.version += 1
    elif action == "use_text" and draft.state in ("transcribing", "voice_review"):
        draft.voice_file_id = None
        draft.transcript = None
        move_draft(draft, "description")
    elif (
        action == "accept_voice" and draft.state == "voice_review" and draft.transcript
    ):
        save_description(draft, draft.transcript)
    elif (
        action == "retry_voice"
        and draft.state in ("voice_review", "voice_failed")
        and draft.voice_file_id
    ):
        queue_transcription(session, event_key, draft)
        return None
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


def process_update(
    session: Session, update: Update, chat_id: int, draft_idle_timeout: timedelta
) -> dict:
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
    lock_chat(session, chat_id)
    citizen = session.get(CitizenAccount, chat_id)
    if citizen is not None and citizen.blocked:
        return {"ok": True}
    sender = update.callback_query.sender if update.callback_query else update.message.sender
    locale = (sender.language_code or "")[:16] if sender else ""
    if citizen is None:
        session.add(CitizenAccount(telegram_user_id=chat_id, locale=locale or "ar"))
    elif locale:
        citizen.locale = locale
    now = datetime.now(UTC)
    deadline = now + draft_idle_timeout
    draft = active_draft(session, chat_id)
    expired = expire_if_idle(session, draft, now)
    if expired:
        draft = None
    event_key = f"update:{update.update_id}"
    callback = update.callback_query
    if callback:
        data = callback.data or ""
        status = None
        if data.startswith("menu:"):
            handle_menu(session, chat_id, event_key, data.removeprefix("menu:"), draft, deadline)
        else:
            status = handle_callback(session, chat_id, event_key, data, deadline)
        response = {"method": "answerCallbackQuery", "callback_query_id": callback.id}
        if status:
            response["text"] = status
        return response
    if update.message and (not expired or (update.message.text or "").strip() == "/start"):
        handle_message(session, chat_id, event_key, update.message, draft, deadline)
    return {"ok": True}
