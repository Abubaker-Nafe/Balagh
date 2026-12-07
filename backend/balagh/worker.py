import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
from sqlalchemy import and_, or_, select, true
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased, sessionmaker

from balagh.config import Settings
from balagh.db import open_database
from balagh.groq import GroqClient
from balagh.intake import (
    expire_next_idle_draft,
    finish_transcription,
    transcription_draft,
)
from balagh.jobs import JobError
from balagh.media import GroqMediaProvider, MediaProcessor
from balagh.models import (
    CitizenAccount,
    ReportPhoto,
    TelegramDeliveryAttempt,
    TelegramJob,
)
from balagh.telegram import TelegramClient
from balagh.triage.embeddings import EmbeddingUnavailable, FastEmbedProvider
from balagh.triage.evidence import GroqEvidenceProvider
from balagh.triage.store import prepare_triage, save_triage
from balagh.triage.workflow import TriageResult, TriageWorkflow

MAX_ATTEMPTS = 3
LEASE_DURATION = timedelta(seconds=60)
REPORT_NOTICE_RETRY_SECONDS = 300
logger = logging.getLogger(__name__)


class MessageSender(Protocol):
    def send_message(self, payload: dict[str, Any]) -> int | None: ...


@dataclass(frozen=True)
class Claim:
    job_id: int
    token: UUID
    attempts: int
    kind: str
    report_id: int | None
    payload: dict[str, Any]


def claim_next(
    session: Session, now: datetime, kinds: tuple[str, ...] | None = None
) -> Claim | None:
    supported = TelegramJob.kind.in_(kinds) if kinds is not None else true()
    expired = and_(TelegramJob.state == "sending", TelegramJob.lease_until <= now)
    cycle_attempts = TelegramJob.attempts - TelegramJob.retry_from_attempt
    exhausted = session.scalars(
        select(TelegramJob)
        .where(supported, expired, cycle_attempts >= MAX_ATTEMPTS)
        .with_for_update(skip_locked=True)
    ).all()
    for job in exhausted:
        finish_job(
            session, job, now, JobError("Job lease expired", retryable=False),
            lease_expired=True,
        )
    ready = and_(TelegramJob.state == "pending", TelegramJob.run_at <= now)
    photo_job = aliased(TelegramJob)
    photo_in_progress = (
        select(photo_job.id)
        .where(
            photo_job.report_id == TelegramJob.report_id,
            photo_job.kind == "observe_photo",
            photo_job.state.in_(("pending", "sending")),
        )
        .correlate(TelegramJob)
        .exists()
    )
    job = session.scalar(
        select(TelegramJob)
        .where(
            supported,
            cycle_attempts < MAX_ATTEMPTS,
            or_(ready, expired),
            or_(TelegramJob.kind != "triage", ~photo_in_progress),
        )
        .order_by(TelegramJob.run_at, TelegramJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    if job.state == "sending":
        record_delivery_attempt(session, job, now, "lease_expired")
    job.state = "sending"
    job.attempts += 1
    job.lease_until = now + LEASE_DURATION
    job.lease_token = uuid4()
    return Claim(
        job.id, job.lease_token, job.attempts, job.kind, job.report_id, job.payload
    )


def claimed_job(session: Session, claim: Claim) -> TelegramJob | None:
    return session.scalar(
        select(TelegramJob)
        .where(TelegramJob.id == claim.job_id, TelegramJob.lease_token == claim.token)
        .with_for_update()
    )


def record_delivery_attempt(
    session: Session,
    job: TelegramJob,
    now: datetime,
    outcome: str,
    message_id: int | None = None,
) -> None:
    if job.kind == "message":
        session.add(
            TelegramDeliveryAttempt(
                job_id=job.id,
                attempt=job.attempts,
                recorded_at=now,
                outcome=outcome,
                telegram_message_id=message_id,
            )
        )


def finish_job(
    session: Session,
    job: TelegramJob,
    now: datetime,
    error: JobError | None,
    result: str | TriageResult | None = None,
    *,
    message_id: int | None = None,
    lease_expired: bool = False,
) -> None:
    job.lease_token = None
    job.lease_until = None
    job.last_error = str(error) if error else None
    cycle_attempts = job.attempts - job.retry_from_attempt
    if error is not None and error.retryable and cycle_attempts < MAX_ATTEMPTS:
        job.state = "pending"
        base_delay = (
            REPORT_NOTICE_RETRY_SECONDS
            if job.kind == "message" and job.report_id is not None
            else 5
        )
        retry_seconds = max(base_delay * 2 ** (cycle_attempts - 1), error.retry_after)
        job.run_at = now + timedelta(seconds=retry_seconds)
        record_delivery_attempt(session, job, now, "retry")
        return
    job.state = "failed" if error else "sent"
    job.sent_at = None if error else now
    record_delivery_attempt(
        session, job, now, "lease_expired" if lease_expired else job.state, message_id
    )
    if job.kind == "transcribe":
        finish_transcription(session, job, result if isinstance(result, str) else None)
    elif job.kind == "observe_photo" and isinstance(result, str):
        session.get_one(ReportPhoto, job.report_id).observation = result
    elif job.kind == "triage" and isinstance(result, TriageResult):
        save_triage(session, job, result)


def finish_claim(
    session: Session,
    claim: Claim,
    now: datetime,
    error: JobError | None,
    result: str | TriageResult | None = None,
    *,
    message_id: int | None = None,
) -> None:
    job = claimed_job(session, claim)
    if job is not None:
        finish_job(session, job, now, error, result, message_id=message_id)


def process_media(
    sessions: sessionmaker[Session], claim: Claim, media: MediaProcessor
) -> str | None:
    if claim.kind == "transcribe":
        with sessions() as session:
            draft = transcription_draft(session, claim.payload)
            file_id = draft.voice_file_id if draft else None
        return media.transcribe(file_id) if file_id else None

    with sessions() as session:
        photo = session.get(ReportPhoto, claim.report_id)
        if photo is None:
            raise JobError("Report photo is missing", retryable=False)
        jpeg = photo.jpeg_bytes
        file_id = photo.telegram_file_id
    if jpeg is None:
        if not file_id:
            raise JobError("Telegram photo is missing", retryable=False)
        jpeg = media.download_photo(file_id)
        # Commit the original photo before calling vision so reviewers can open
        # it while analysis is pending and retries can reuse the stored bytes.
        with sessions.begin() as session:
            if claimed_job(session, claim) is None:
                return None
            photo = session.get_one(ReportPhoto, claim.report_id)
            photo.jpeg_bytes = jpeg
            photo.telegram_file_id = None
    return media.provider.observe(jpeg)


def deliver_next(
    sessions: sessionmaker[Session],
    sender: MessageSender,
    media: MediaProcessor | None = None,
    triage: TriageWorkflow | None = None,
) -> bool:
    kinds = ["message"]
    if media is not None:
        kinds.extend(("transcribe", "observe_photo"))
    if triage is not None:
        kinds.append("triage")
    with sessions.begin() as session:
        now = datetime.now(UTC)
        expired_draft = expire_next_idle_draft(session, now)
        claim = claim_next(session, now, tuple(kinds))
    if claim is None:
        return expired_draft

    error = None
    result = None
    message_id = None
    try:
        if claim.kind == "message":
            recipient_id = claim.payload.get("chat_id")
            if isinstance(recipient_id, int):
                with sessions() as session:
                    citizen = session.get(CitizenAccount, recipient_id)
                    if citizen is not None and citizen.blocked:
                        raise JobError("Citizen access is blocked", retryable=False)
            message_id = sender.send_message(claim.payload)
        elif (
            claim.kind == "triage"
            and triage is not None
            and claim.report_id is not None
        ):
            with sessions() as session:
                report_input = prepare_triage(session, claim.report_id)
            result = triage.run(report_input)
        elif media is not None:
            result = process_media(sessions, claim, media)
        else:
            raise JobError("Media processing is unavailable", retryable=False)
    except JobError as exc:
        error = exc
    with sessions.begin() as session:
        finish_claim(session, claim, datetime.now(UTC), error, result, message_id=message_id)
    return True


def main() -> None:
    settings = Settings()
    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        raise SystemExit(
            "Configure TELEGRAM_BOT_TOKEN before starting the Telegram worker."
        )

    logging.basicConfig(level=logging.WARNING)
    embeddings = None
    if settings.duplicate_embeddings_enabled:
        try:
            embeddings = FastEmbedProvider()
        except EmbeddingUnavailable:
            logger.warning(
                "Cached multilingual model unavailable. Using lexical matching."
            )
    engine = open_database(settings.database_url, settings.database_schema)
    sessions = sessionmaker(engine)
    try:
        with httpx.Client(timeout=10) as client:
            telegram = TelegramClient(token, client)
            media = MediaProcessor(telegram, GroqMediaProvider(settings, client))
            groq = GroqClient(settings.groq_api_key.get_secret_value(), client)
            triage = TriageWorkflow(
                GroqEvidenceProvider(groq, settings.groq_triage_model), embeddings
            )
            while True:
                try:
                    if not deliver_next(sessions, telegram, media, triage):
                        time.sleep(0.5)
                except DBAPIError:
                    logger.warning("Worker database operation failed. Retrying.")
                    time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
