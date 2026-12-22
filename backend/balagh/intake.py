# Telegram update schemas and the persisted citizen draft state machine, from the main menu through report confirmation.
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.db import find_category, municipal_categories
from balagh.jobs import queue_message, queue_triage
from balagh.knowledge_telegram import handle_knowledge_input
from balagh.location import (
    LOCATION_QUESTION,
    MAX_WRITTEN_LOCATION_LENGTH,
    usable_written_location,
)
from balagh.media import (
    MAX_DESCRIPTION_LENGTH,
    MAX_PHOTO_BYTES,
    MAX_PHOTO_PIXELS,
    MAX_VOICE_BYTES,
    MAX_VOICE_SECONDS,
    PILOT_IMAGE_MIME_TYPES,
)
from balagh.models import (
    DEMO_MUNICIPALITY,
    FINISHED_DRAFT_STATES,
    CitizenAccount,
    Draft,
    Report,
    ReportCategory,
    ReportEvent,
    ReportPhoto,
    TelegramChat,
    TelegramJob,
    TelegramUpdate,
)
from balagh.municipal_ai import municipal_ai_features
from balagh.report_provenance import InputMethod, known_input_method
from balagh.report_workflow import (
    PUBLIC_STATUS,
    reopen_from_telegram,
    reply_instructions,
    reply_to_information,
)
from balagh.website_links import WebsiteLinks

DESCRIPTION_STATES = {"description", "transcribing", "voice_review", "voice_failed"}
VAGUE_DETAILS = {
    "مشكلة", "حفرة", "تسرب", "ضرر", "لا أعرف", "لا اعرف",
    "issue", "problem", "hole", "leak", "damage", "unknown", "not sure",
}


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


class Document(TelegramFile):
    mime_type: str | None = None


class Message(BaseModel):
    chat: Chat
    sender: Sender | None = Field(default=None, alias="from")
    text: str | None = None
    location: Location | None = None
    voice: Voice | None = None
    photo: list[PhotoSize] = Field(default_factory=list)
    document: Document | None = None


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


# Interpret menu callbacks and route to new intake, personal report tracking, citizen links or Q&A.
def handle_menu(
    session: Session, chat_id: int, event_key: str, action: str,
    draft: Draft | None, deadline: datetime, *, pilot: bool, website_links: WebsiteLinks | None,
) -> None:
    if action == "home":
        send_menu(session, chat_id, event_key, draft)
        return
    if action == "new":
        if draft is not None:
            send_menu(session, chat_id, event_key, draft)
            return
        draft = Draft(chat_id=chat_id, state="category", expires_at=deadline, pilot_workflow=pilot)
        session.add(draft)
        session.flush()
        send_prompt(session, event_key, draft)
        return
    if action == "cancel" and draft is not None:
        prompt_for_cancellation(session, draft, event_key)
        return
    if action == "website" and website_links:
        website_links.enqueue(session, chat_id, event_key, datetime.now(UTC))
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


# Present the prompt and valid next controls for the current persisted draft state.
def send_prompt(
    session: Session, event_key: str, draft: Draft, notice: str = ""
) -> None:
    keyboard = None
    if draft.state == "category":
        categories = municipal_categories(session, DEMO_MUNICIPALITY, active_only=True)
        text = "اختر نوع البلاغ." if categories else "لا توجد أنواع بلاغات متاحة حالياً."
        keyboard = [
            [button(draft, category.arabic_name, category.code) for category in categories]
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
        if draft.pilot_workflow:
            text = f"أرسل دبوس الموقع أو اكتب موقع المشكلة. {LOCATION_QUESTION}"
        if draft.photo_file_id and not draft.pilot_workflow:
            text += "\nأُرفقت صورة واحدة."
            keyboard = [[button(draft, "إزالة الصورة", "remove_photo")]]
        elif not draft.pilot_workflow:
            text += "\nيمكنك إرسال صورة واحدة قبل تأكيد البلاغ (اختياري)."
    elif draft.state == "photos":
        count = len(draft.photo_file_ids)
        text = f"أرسل حتى ٣ صور للمشكلة (اختياري). الصور المرفقة: {count}/3."
        keyboard = [[button(draft, "تم" if count else "تخطي", "finish_photos")]]
        if count:
            keyboard.append([
                button(draft, f"إزالة {position}", f"remove_photo_{position}")
                for position in range(1, count + 1)
            ])
    elif draft.state == "confirm":
        category = find_category(session, DEMO_MUNICIPALITY, draft.category)
        label = category.arabic_name if category else draft.category
        location = draft.written_location
        if draft.latitude is not None:
            location = f"\u2066{draft.latitude:.6f}, {draft.longitude:.6f}\u2069"
        elif not draft.written_location_usable:
            location = f"{location} (سنطلب معلومات الموقع بعد الإرسال)"
        text = (
            f"راجع البلاغ قبل الإرسال\n\n"
            f"النوع: {label}\n"
            f"الوصف: {draft.description}\n"
            f"الموقع: {location}\n"
        )
        if draft.details_missing:
            text += "بعض تفاصيل المشكلة غير مكتملة.\n"
        keyboard = [
            [button(draft, "تأكيد الإرسال", "confirm")],
            [
                button(draft, "تعديل الوصف", "edit_text"),
                button(draft, "تعديل الموقع", "edit_pin"),
            ],
        ]
        if draft.pilot_workflow:
            text += f"الصور المرفقة: {len(draft.photo_file_ids)}/3."
            keyboard.append([button(draft, "تعديل الصور", "edit_photos")])
        elif draft.photo_file_id:
            text += "أُرفقت صورة واحدة. سيُتحقق منها بعد إرسال البلاغ."
            keyboard.append([button(draft, "إزالة الصورة", "remove_photo")])
        else:
            text += "يمكنك إرسال صورة واحدة الآن أو تأكيد البلاغ دون صورة."
    elif draft.state == "detail_clarify":
        text = "ما الذي تراه في موقع المشكلة؟" if draft.detail_rounds == 1 else "ما الجزء المتأثر بالمشكلة؟"
        keyboard = [[button(draft, "المتابعة دون تفاصيل إضافية", "skip_details")]]
    elif draft.state == "loc_clarify":
        text = f"الموقع غير واضح. {LOCATION_QUESTION}"
    else:
        return
    if notice:
        text = f"{notice}\n\n{text}"
    queue_message(session, draft.chat_id, event_key, text, keyboard=keyboard)


# Advance the conversation state and version so older callback buttons cannot change the current draft.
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


# Close an inactive draft and notify its citizen when its configured deadline passes.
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


def vague_details(description: str) -> bool:
    return len(description.strip()) < 3 or description.strip(" .!?؟،").casefold() in VAGUE_DETAILS


# Validate the description and decide whether the citizen should clarify it or continue.
def advance_description(draft: Draft) -> None:
    if draft.has_location:
        move_draft(draft, "confirm")
    else:
        move_draft(draft, "photos" if draft.pilot_workflow else "location")


def save_description(draft: Draft, description: str, *, input_method: InputMethod = "text") -> None:
    draft.description = description
    draft.input_method = input_method
    draft.voice_file_id = None
    draft.transcript = None
    draft.details_missing = draft.pilot_workflow and vague_details(description)
    if draft.details_missing and draft.detail_rounds < 2:
        draft.detail_rounds += 1
        move_draft(draft, "detail_clarify")
        return
    advance_description(draft)


# Persist a voice-processing job tied to the current draft version.
def queue_transcription(session: Session, event_key: str, draft: Draft) -> None:
    draft.transcript = None
    draft.input_method = None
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


# Apply a completed transcript only if the draft still matches the original voice request.
def finish_transcription(
    session: Session, job: TelegramJob, transcript: str | None, now: datetime,
) -> bool:
    lock_chat(session, job.payload["chat_id"])
    draft = transcription_draft(session, job.payload)
    if draft is None or expire_if_idle(session, draft, now):
        return False
    draft.transcript = transcript
    move_draft(draft, "voice_review" if transcript else "voice_failed")
    send_prompt(session, f"voice-result:{job.id}", draft)
    return True


# Validate photo intake and record it on the active draft for later report processing.
def attach_photo(draft: Draft, message: Message, *, max_bytes: int) -> str:
    attached = draft.photo_file_ids
    limit = 3 if draft.pilot_workflow else 1
    if len(attached) >= limit:
        if draft.pilot_workflow:
            return "يمكن إرفاق ٣ صور فقط. أزل صورة لإضافة أخرى."
        return "أُرفقت صورة بالفعل. أزلها أولاً إذا أردت إرسال صورة أخرى."
    if draft.pilot_workflow and message.document:
        photo = message.document
        if photo.mime_type not in PILOT_IMAGE_MIME_TYPES:
            return "أرسل صورة بتنسيق JPEG أو PNG أو WebP."
    else:
        photo = max(
            (
                size for size in message.photo
                if size.pixels <= MAX_PHOTO_PIXELS and (size.file_size or 0) <= max_bytes
            ),
            key=lambda size: size.pixels,
            default=None,
        )
    if photo is None or (photo.file_size or 0) > max_bytes:
        return "الصورة كبيرة جداً. أرسل صورة أصغر أو تابع دون صورة."
    if photo.file_id in attached:
        return "هذه الصورة مرفقة بالفعل."
    draft.set_photo_file_ids([*attached, photo.file_id])
    draft.version += 1
    return ""


# Dispatch incoming text, voice, photo and location according to the current conversation state.
def handle_message(
    session: Session,
    chat_id: int,
    event_key: str,
    message: Message,
    draft: Draft | None,
    deadline: datetime,
    pilot_image_max_bytes: int,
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
    elif draft.state == "detail_clarify" and description and "\x00" not in description:
        combined = f"{draft.description}\n{description}"
        if not vague_details(description) and len(combined) <= MAX_DESCRIPTION_LENGTH:
            draft.description = combined
            draft.details_missing = False
            advance_description(draft)
        elif draft.detail_rounds < 2:
            draft.detail_rounds += 1
            draft.version += 1
        else:
            advance_description(draft)
    elif draft.state in DESCRIPTION_STATES:
        if 0 < len(description) <= MAX_DESCRIPTION_LENGTH and "\x00" not in description:
            voice_derived = draft.state == "voice_review" or draft.input_method == "voice"
            save_description(draft, description, input_method="voice" if voice_derived else "text")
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
    elif ((draft.state == "photos" and (message.photo or message.document))
          or (message.photo and not draft.pilot_workflow and draft.state in ("location", "confirm"))):
        limit = pilot_image_max_bytes if draft.pilot_workflow else MAX_PHOTO_BYTES
        notice = attach_photo(draft, message, max_bytes=limit)
    elif (
        draft.state in ("location", "loc_clarify")
        and message.location is not None
        and message.location.valid()
    ):
        draft.latitude = message.location.latitude
        draft.longitude = message.location.longitude
        draft.written_location = None
        draft.written_location_usable = False
        move_draft(draft, "confirm")
    elif draft.pilot_workflow and draft.state in ("location", "loc_clarify") and description:
        written = description
        if draft.state == "loc_clarify" and not usable_written_location(written):
            written = f"{draft.written_location}, {description}"
        if len(description) > MAX_WRITTEN_LOCATION_LENGTH or "\x00" in description:
            notice = "أرسل موقعاً أقصر."
        elif len(written) <= MAX_WRITTEN_LOCATION_LENGTH and usable_written_location(written):
            draft.written_location = written
            draft.written_location_usable = True
            move_draft(draft, "confirm")
        elif draft.state == "location":
            draft.written_location = description
            move_draft(draft, "loc_clarify")
        else:
            move_draft(draft, "confirm")
    send_prompt(session, event_key, draft, notice)


# Atomically save the report, copied evidence, audit event and follow-up jobs after confirmation.
def submit_report(
    session: Session, draft: Draft, category: ReportCategory, now: datetime,
    information_wait: timedelta,
) -> Report:
    pilot = draft.pilot_workflow
    unclear = bool(draft.written_location and not draft.written_location_usable)
    report = Report(
        municipality_id=DEMO_MUNICIPALITY,
        draft_id=draft.id,
        category=draft.category,
        citizen_id=draft.chat_id,
        input_method=draft.input_method,
        description=draft.description,
        latitude=draft.latitude,
        longitude=draft.longitude,
        written_location=draft.written_location,
        location_kind="unclear" if unclear else "written" if draft.written_location else "pin",
        details_missing=draft.details_missing,
        provisional_department_id=category.department_id,
        status="needs_information" if unclear else "submitted" if pilot else "open",
        pilot_workflow=pilot,
        created_at=now,
        status_changed_at=now,
        review_due_at=now + timedelta(hours=category.review_hours) if pilot else None,
        resolution_target_hours=category.resolution_hours if pilot else None,
        information_due_at=now + information_wait if unclear else None,
    )
    draft.state = "submitted"
    session.add(report)
    session.flush()
    session.add(ReportEvent(
        report_id=report.id, action="submitted", actor_citizen_id=draft.chat_id,
        new_status=report.status, created_at=now,
    ))
    receipt = f"تم استلام بلاغك. رقم المرجع: {report.reference}\nلإرسال بلاغ جديد أرسل /start."
    if unclear:
        request = ReportEvent(
            report_id=report.id, action="location_requested", reason=LOCATION_QUESTION, created_at=now,
        )
        session.add(request)
        session.flush()
        receipt += f"\n{reply_instructions(report, request)}"
    queue_message(session, draft.chat_id, f"receipt:{report.id}", receipt, report_id=report.id)
    for position, file_id in enumerate(draft.photo_file_ids, start=1):
        session.add(
            ReportPhoto(report_id=report.id, position=position, telegram_file_id=file_id)
        )
        session.add(
            TelegramJob(
                event_key=f"photo:{report.id}" if position == 1 else f"photo:{report.id}:{position}",
                kind="observe_photo",
                report_id=report.id,
                payload={"position": position},
            )
        )
    draft.set_photo_file_ids([])
    if not unclear:
        queue_triage(session, report.id)
    return report


# Validate the callback's draft nonce and version before acting on a citizen button.
def handle_callback(
    session: Session, chat_id: int, event_key: str, data: str, deadline: datetime,
    now: datetime, information_wait: timedelta,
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
    if draft.state == "category":
        category = find_category(session, DEMO_MUNICIPALITY, action)
        if category is None or not category.active:
            send_prompt(session, event_key, draft, "هذا النوع غير متاح حالياً.")
            return None
        draft.category = action
        move_draft(draft, "description")
    elif (
        action == "remove_photo"
        and draft.state in ("location", "confirm")
        and draft.photo_file_id
    ):
        draft.set_photo_file_ids([])
        draft.version += 1
    elif draft.state == "photos" and action == "finish_photos":
        move_draft(draft, "confirm" if draft.has_location else "location")
    elif draft.state == "detail_clarify" and action == "skip_details":
        advance_description(draft)
    elif draft.state == "photos" and action in ("remove_photo_1", "remove_photo_2", "remove_photo_3"):
        file_ids = draft.photo_file_ids
        position = int(action[-1])
        if position > len(file_ids):
            return expired
        file_ids.pop(position - 1)
        draft.set_photo_file_ids(file_ids)
        draft.version += 1
    elif action == "use_text" and draft.state in ("transcribing", "voice_review"):
        if draft.state == "voice_review":
            draft.input_method = "voice"
        draft.voice_file_id = None
        draft.transcript = None
        move_draft(draft, "description")
    elif (
        action == "accept_voice" and draft.state == "voice_review" and draft.transcript
    ):
        save_description(draft, draft.transcript, input_method="voice")
    elif (
        action == "retry_voice"
        and draft.state in ("voice_review", "voice_failed")
        and draft.voice_file_id
    ):
        queue_transcription(session, event_key, draft)
        return None
    elif draft.state == "confirm":
        if action == "confirm":
            category = find_category(session, DEMO_MUNICIPALITY, draft.category, lock=True)
            if category is None or not category.active:
                draft.category = None
                move_draft(draft, "category")
                send_prompt(session, event_key, draft, "هذا النوع غير متاح حالياً.")
                return None
            if not known_input_method(draft.input_method):
                move_draft(draft, "description")
                send_prompt(session, event_key, draft, "أعد إرسال الوصف نصاً أو بتسجيل صوتي لتأكيد طريقة الإرسال.")
                return None
            submit_report(session, draft, category, now, information_wait)
            return None
        if action == "edit_photos" and draft.pilot_workflow:
            move_draft(draft, "photos")
            send_prompt(session, event_key, draft)
            return None
        if action not in ("edit_text", "edit_pin"):
            return expired
        if action == "edit_pin":
            draft.latitude = draft.longitude = draft.written_location = None
            draft.written_location_usable = False
        move_draft(draft, "description" if action == "edit_text" else "location")
    else:
        return expired
    send_prompt(session, event_key, draft)
    return None


# Serialize handling for the private chat and route a validated Telegram update through the appropriate workflow.
def process_update(
    session: Session, update: Update, chat_id: int, draft_idle_timeout: timedelta,
    *, pilot: bool, information_wait: timedelta, pilot_image_max_bytes: int,
    website_links: WebsiteLinks | None = None,
    knowledge_enabled: bool = False,
    municipal_ai_settings_enabled: bool = False,
    knowledge_municipality: str = DEMO_MUNICIPALITY,
    knowledge_corpus: str | None = None,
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
    event_key = f"update:{update.update_id}"
    message_text = (update.message.text or "").strip() if update.message else ""
    if message_text == "/reply" or message_text.startswith("/reply "):
        reply_to_information(session, chat_id, event_key, message_text, now, information_wait)
        return {"ok": True}
    if message_text == "/reopen" or message_text.startswith("/reopen "):
        reopen_from_telegram(session, chat_id, event_key, message_text, now)
        return {"ok": True}
    callback = update.callback_query
    if knowledge_enabled and handle_knowledge_input(
        session, chat_id, event_key, now,
        callback=(callback.data or "") if callback else None, text=message_text,
        municipality=knowledge_municipality, corpus=knowledge_corpus,
        available=municipal_ai_features(
            session, knowledge_municipality, municipal_ai_settings_enabled,
        ).public_policy_answers,
    ):
        if callback:
            return {"method": "answerCallbackQuery", "callback_query_id": callback.id}
        return {"ok": True}
    draft = active_draft(session, chat_id)
    expired = expire_if_idle(session, draft, now)
    if expired:
        draft = None
    if callback:
        data = callback.data or ""
        status = None
        if data.startswith("menu:"):
            handle_menu(
                session, chat_id, event_key, data.removeprefix("menu:"), draft, deadline,
                pilot=pilot, website_links=website_links,
            )
        else:
            status = handle_callback(
                session, chat_id, event_key, data, deadline, now, information_wait
            )
        response = {"method": "answerCallbackQuery", "callback_query_id": callback.id}
        if status:
            response["text"] = status
        return response
    if update.message and (not expired or (update.message.text or "").strip() == "/start"):
        handle_message(session, chat_id, event_key, update.message, draft, deadline, pilot_image_max_bytes)
    return {"ok": True}
