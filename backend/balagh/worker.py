import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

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
from balagh.jobs import Claim, JobError, claimed_job
from balagh.knowledge_ingestion import ingest_next
from balagh.knowledge_telegram import public_answer_payload
from balagh.media import GroqMediaProvider, MediaProcessor
from balagh.models import (
    CitizenAccount,
    Report,
    ReportPhoto,
    TelegramDeliveryAttempt,
    TelegramJob,
)
from balagh.provider_usage import GroqUsage, provider_municipality
from balagh.report_workflow import expire_next_information_request
from balagh.telegram import TelegramClient
from balagh.triage.checkpoints import TriageCheckpoints
from balagh.triage.embeddings import (
    EMBEDDING_MODEL,
    EMBEDDING_MODEL_VERSION,
    EmbeddingProvider,
    FastEmbedProvider,
)
from balagh.triage.evidence import GroqEvidenceProvider
from balagh.triage.report_embeddings import ReportEmbeddingCache
from balagh.triage.store import prepare_triage, save_triage
from balagh.triage.workflow import TriageResult, TriageWorkflow
from balagh.website_links import WebsiteLinks

MAX_ATTEMPTS = 3
LEASE_DURATION = timedelta(seconds=60)
REPORT_NOTICE_RETRY_SECONDS = 300
logger = logging.getLogger(__name__)


class MessageSender(Protocol):
    def send_message(self, payload: dict[str, Any]) -> int | None: ...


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
        session.get_one(ReportPhoto, (job.report_id, job.payload.get("position", 1))).observation = result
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
) -> str | None:
    job = claimed_job(session, claim)
    if job is None:
        return None
    finish_job(session, job, now, error, result, message_id=message_id)
    return job.state


def process_media(
    sessions: sessionmaker[Session], claim: Claim, media: MediaProcessor
) -> str | None:
    if claim.kind == "transcribe":
        with sessions() as session:
            draft = transcription_draft(session, claim.payload)
            file_id = draft.voice_file_id if draft else None
        return media.transcribe(file_id) if file_id else None

    photo_key = (claim.report_id, claim.payload.get("position", 1))
    with sessions() as session:
        photo = session.get(ReportPhoto, photo_key)
        if photo is None:
            raise JobError("Report photo is missing", retryable=False)
        jpeg = photo.jpeg_bytes
        file_id = photo.telegram_file_id
        pilot, municipality_id = session.execute(
            select(Report.pilot_workflow, Report.municipality_id).where(Report.id == claim.report_id)
        ).one()
    if jpeg is None:
        if not file_id:
            raise JobError("Telegram photo is missing", retryable=False)
        jpeg = media.download_photo(file_id, pilot=bool(pilot))
        # Commit the validated photo before calling vision so reviewers can open
        # it while analysis is pending and retries can reuse the stored bytes.
        with sessions.begin() as session:
            if claimed_job(session, claim) is None:
                return None
            photo = session.get_one(ReportPhoto, photo_key)
            photo.jpeg_bytes = jpeg
            photo.telegram_file_id = None
    with provider_municipality(municipality_id):
        return media.provider.observe(jpeg)


def deliver_next(
    sessions: sessionmaker[Session],
    sender: MessageSender,
    media: MediaProcessor | None = None,
    triage: TriageWorkflow | None = None,
    *,
    website_links: WebsiteLinks | None = None,
    knowledge_enabled: bool = False,
    knowledge_embeddings: EmbeddingProvider | None = None,
    pilot_lookback_days: int = 90,
    pilot_radius_meters: int = 150,
) -> bool:
    kinds = ["message"]
    if media is not None:
        kinds.extend(("transcribe", "observe_photo"))
    if triage is not None:
        kinds.append("triage")
    with sessions.begin() as session:
        now = datetime.now(UTC)
        expired_draft = expire_next_idle_draft(session, now)
        expired_request = expire_next_information_request(session, now)
        claim = claim_next(session, now, tuple(kinds))
    if claim is None:
        return expired_draft or expired_request

    error = None
    result = None
    message_id = None
    try:
        if claim.kind == "message":
            payload = claim.payload
            recipient_id = payload.get("chat_id")
            if isinstance(recipient_id, int):
                with sessions() as session:
                    citizen = session.get(CitizenAccount, recipient_id)
                    if citizen is not None and citizen.blocked:
                        raise JobError("Citizen access is blocked", retryable=False)
                    if "website_nonce" in payload:
                        if website_links is None:
                            raise JobError("Website links are disabled", retryable=False)
                        payload = website_links.delivery_payload(session, payload, datetime.now(UTC))
                    elif "knowledge_question" in payload:
                        payload = public_answer_payload(
                            session, payload, knowledge_embeddings, enabled=knowledge_enabled,
                            public_base_url=website_links.origin if website_links else "",
                        )
            message_id = sender.send_message(payload)
        elif (
            claim.kind == "triage"
            and triage is not None
            and claim.report_id is not None
        ):
            with sessions() as session:
                report_input = prepare_triage(
                    session, claim.report_id, pilot_lookback_days=pilot_lookback_days,
                    pilot_radius_meters=pilot_radius_meters,
                )
            checkpoints = TriageCheckpoints(
                sessions, claim, report_input.report.version,
                can_retry=claim.attempts < MAX_ATTEMPTS, lease_duration=LEASE_DURATION,
            )
            with provider_municipality(report_input.report.municipality_id):
                result = triage.run(report_input, checkpoints)
        elif media is not None:
            result = process_media(sessions, claim, media)
        else:
            raise JobError("Media processing is unavailable", retryable=False)
    except JobError as exc:
        error = exc
    with sessions.begin() as session:
        state = finish_claim(session, claim, datetime.now(UTC), error, result, message_id=message_id)
    logger.info(
        "Telegram job_id=%s kind=%s attempt=%s state=%s",
        claim.job_id, claim.kind, claim.attempts, state or "stale",
    )
    return True


def main() -> None:
    settings = Settings()
    website_links = WebsiteLinks.from_settings(settings)
    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        raise SystemExit(
            "Configure TELEGRAM_BOT_TOKEN before starting the Telegram worker."
        )

    logging.basicConfig(level=logging.WARNING)
    logger.setLevel(logging.INFO)
    embeddings = FastEmbedProvider() if (
        settings.duplicate_embeddings_enabled or settings.knowledge_base_enabled
    ) else None
    engine = open_database(settings.database_url, settings.database_schema)
    sessions = sessionmaker(engine)
    usage = GroqUsage(sessions, settings) if settings.groq_usage_enabled else None
    report_embeddings = (
        ReportEmbeddingCache(sessions, embeddings, EMBEDDING_MODEL_VERSION)
        if settings.report_embedding_cache_enabled and embeddings is not None else None
    )
    try:
        with httpx.Client(timeout=10) as client:
            telegram = TelegramClient(token, client)
            media = MediaProcessor(
                telegram, GroqMediaProvider(settings, client, usage), settings.pilot_image_max_bytes,
            )
            groq = GroqClient(settings.groq_api_key.get_secret_value(), client, usage)
            triage = TriageWorkflow(
                GroqEvidenceProvider(groq, settings.groq_triage_model),
                embeddings if settings.duplicate_embeddings_enabled else None,
                evidence_model=settings.groq_triage_model,
                embedding_model=EMBEDDING_MODEL_VERSION if report_embeddings else EMBEDDING_MODEL,
                report_embeddings=report_embeddings,
            )
            while True:
                try:
                    handled = deliver_next(
                        sessions, telegram, media, triage, website_links=website_links,
                        knowledge_enabled=settings.knowledge_base_enabled, knowledge_embeddings=embeddings,
                        pilot_lookback_days=settings.pilot_duplicate_lookback_days,
                        pilot_radius_meters=settings.pilot_duplicate_radius_meters,
                    )
                    if settings.knowledge_base_enabled and embeddings is not None:
                        handled = ingest_next(sessions, embeddings, report_embeddings=report_embeddings) or handled
                    if not handled:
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
