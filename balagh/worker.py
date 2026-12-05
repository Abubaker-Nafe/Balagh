import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from balagh.config import Settings
from balagh.db import open_database
from balagh.intake import finish_transcription, transcription_draft
from balagh.jobs import JobError
from balagh.media import GroqMediaProvider, MediaProcessor
from balagh.models import ReportPhoto, TelegramJob
from balagh.telegram import TelegramClient

MAX_ATTEMPTS = 3
LEASE_DURATION = timedelta(seconds=60)
logger = logging.getLogger(__name__)


class MessageSender(Protocol):
    def send_message(self, payload: dict[str, Any]) -> None: ...


@dataclass(frozen=True)
class Claim:
    job_id: int
    token: UUID
    attempts: int
    kind: str
    report_id: int | None
    payload: dict[str, Any]


def claim_next(session: Session, now: datetime) -> Claim | None:
    expired = and_(TelegramJob.state == "sending", TelegramJob.lease_until <= now)
    exhausted = session.scalars(
        select(TelegramJob)
        .where(expired, TelegramJob.attempts >= MAX_ATTEMPTS)
        .with_for_update(skip_locked=True)
    ).all()
    for job in exhausted:
        finish_job(session, job, now, JobError("Job lease expired", retryable=False))
    ready = and_(TelegramJob.state == "pending", TelegramJob.run_at <= now)
    job = session.scalar(
        select(TelegramJob)
        .where(TelegramJob.attempts < MAX_ATTEMPTS, or_(ready, expired))
        .order_by(TelegramJob.run_at, TelegramJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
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


def finish_job(
    session: Session,
    job: TelegramJob,
    now: datetime,
    error: JobError | None,
    result: str | None = None,
) -> None:
    job.lease_token = None
    job.lease_until = None
    job.last_error = str(error) if error else None
    if error is not None and error.retryable and job.attempts < MAX_ATTEMPTS:
        job.state = "pending"
        retry_seconds = max(5 * 2 ** (job.attempts - 1), error.retry_after)
        job.run_at = now + timedelta(seconds=retry_seconds)
        return
    job.state = "failed" if error else "sent"
    job.sent_at = None if error else now
    if job.kind == "transcribe":
        finish_transcription(session, job, result)
    elif job.kind == "observe_photo" and result is not None:
        session.get_one(ReportPhoto, job.report_id).observation = result


def finish_claim(
    session: Session,
    claim: Claim,
    now: datetime,
    error: JobError | None,
    result: str | None = None,
) -> None:
    job = claimed_job(session, claim)
    if job is not None:
        finish_job(session, job, now, error, result)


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
) -> bool:
    with sessions.begin() as session:
        claim = claim_next(session, datetime.now(UTC))
    if claim is None:
        return False

    error = None
    result = None
    try:
        if claim.kind == "message":
            sender.send_message(claim.payload)
        elif media is not None:
            result = process_media(sessions, claim, media)
        else:
            raise JobError("Media processing is unavailable", retryable=False)
    except JobError as exc:
        error = exc
    with sessions.begin() as session:
        finish_claim(session, claim, datetime.now(UTC), error, result)
    return True


def main() -> None:
    settings = Settings()
    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        raise SystemExit(
            "Configure TELEGRAM_BOT_TOKEN before starting the Telegram worker."
        )

    logging.basicConfig(level=logging.WARNING)
    engine = open_database(settings.database_url)
    sessions = sessionmaker(engine)
    try:
        with httpx.Client(timeout=10) as client:
            telegram = TelegramClient(token, client)
            media = MediaProcessor(telegram, GroqMediaProvider(settings, client))
            while True:
                try:
                    if not deliver_next(sessions, telegram, media):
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
