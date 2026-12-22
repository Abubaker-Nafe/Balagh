# Durable background execution for Telegram messages, ASR, photo observations, triage, knowledge ingestion and staff agent jobs.
import logging
import time
from datetime import UTC, datetime, timedelta
from enum import Enum, auto
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import httpx
from sqlalchemy import and_, or_, select, true
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased, sessionmaker

from balagh.analytics_agent import AnalyticsOutcome
from balagh.analytics_db import AnalyticsReader
from balagh.config import Settings
from balagh.db import open_database
from balagh.groq import GroqClient
from balagh.intake import (
    expire_next_idle_draft,
    finish_transcription,
    transcription_draft,
)
from balagh.jenin_answers import JeninAnswers
from balagh.jenin_embeddings import E5Worker
from balagh.jenin_ingestion import synchronize_corpus
from balagh.jenin_sync_jobs import JENIN_SYNC, queue_jenin_sync, run_jenin_sync
from balagh.jobs import Claim, JobError, claimed_job
from balagh.knowledge_ingestion import ingest_next
from balagh.knowledge_telegram import public_answer_payload
from balagh.media import GroqMediaProvider, MediaModels, MediaProcessor
from balagh.media_progress import MEDIA_KINDS, finish_media_attempt, start_media_attempt
from balagh.models import (
    DEMO_MUNICIPALITY,
    CitizenAccount,
    Report,
    ReportPhoto,
    StaffUser,
    TelegramDeliveryAttempt,
    TelegramJob,
)
from balagh.municipal_ai import municipal_ai_features
from balagh.provider_usage import GroqUsage, provider_municipality
from balagh.report_workflow import expire_next_information_request
from balagh.staff_agent_jobs import (
    STAFF_AGENT_KINDS,
    PolicySearchResult,
    StaffAgentResult,
    finish_staff_agent,
    run_staff_agent,
)
from balagh.telegram import TelegramClient
from balagh.triage.checkpoints import TriageCheckpoints
from balagh.triage.embeddings import (
    EMBEDDING_MODEL,
    EMBEDDING_MODEL_VERSION,
    EmbeddingProvider,
    EmbeddingUnavailable,
    FastEmbedProvider,
)
from balagh.triage.evidence import GroqEvidenceProvider
from balagh.triage.report_embeddings import ReportEmbeddingCache
from balagh.triage.store import prepare_triage, save_triage
from balagh.triage.workflow import TriageResult, TriageWorkflow
from balagh.website_links import WebsiteLinks
from balagh.worker_health import CHECK_IN_INTERVAL_SECONDS, record_check_in

MAX_ATTEMPTS = 3
LEASE_DURATION = timedelta(seconds=60)
REPORT_NOTICE_RETRY_SECONDS = 300
logger = logging.getLogger(__name__)


class MessageSender(Protocol):
    def send_message(self, payload: dict[str, Any]) -> int | None: ...


class MediaResult(Enum):
    DISABLED = auto()


# Select one due or expired-leased job under a row lock, enforce retry limits, and wait for photo processing before triage.
def claim_next(
    session: Session, now: datetime, kinds: tuple[str, ...] | None = None,
    *, media_models: MediaModels | None = None,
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
        if job.kind in MEDIA_KINDS:
            finish_media_attempt(job, now, "lease_expired")
    job.state = "sending"
    job.attempts += 1
    job.lease_until = now + LEASE_DURATION
    job.lease_token = uuid4()
    if job.kind in MEDIA_KINDS:
        model = None
        if media_models is not None:
            model = media_models.transcription if job.kind == "transcribe" else media_models.vision
        start_media_attempt(job, now, media_models.provider if media_models else None, model)
    return Claim(
        job.id, job.lease_token, job.attempts, job.kind, job.report_id, job.payload
    )


# Append the outcome and Telegram message ID for a completed notification attempt.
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


# Release the lease, schedule bounded retry or persist the terminal result and its audit information.
def finish_job(
    session: Session,
    job: TelegramJob,
    now: datetime,
    error: JobError | None,
    result: str | TriageResult | MediaResult | StaffAgentResult | None = None,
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
        if job.kind in MEDIA_KINDS:
            finish_media_attempt(job, now, "retrying")
        return
    job.state = "failed" if error else "sent"
    job.sent_at = None if error else now
    record_delivery_attempt(
        session, job, now, "lease_expired" if lease_expired else job.state, message_id
    )
    if job.kind in MEDIA_KINDS:
        if job.kind == "transcribe":
            saved = finish_transcription(session, job, result if isinstance(result, str) else None, now)
        else:
            saved = isinstance(result, str)
            if saved:
                photo = session.get_one(ReportPhoto, (job.report_id, job.payload.get("position", 1)))
                photo.observation = result
        if lease_expired:
            finish_media_attempt(job, now, "lease_expired")
        elif error:
            finish_media_attempt(job, now, "failed")
        elif result is MediaResult.DISABLED:
            finish_media_attempt(job, now, "disabled")
        else:
            finish_media_attempt(job, now, "succeeded" if saved and isinstance(result, str) else "superseded")
    elif job.kind == "triage" and isinstance(result, TriageResult):
        save_triage(session, job, result)
    elif job.kind in STAFF_AGENT_KINDS:
        finish_staff_agent(session, job, result if isinstance(result, (AnalyticsOutcome, PolicySearchResult)) else None)


# Recheck ownership of the claim before committing the job outcome.
def finish_claim(
    session: Session,
    claim: Claim,
    now: datetime,
    error: JobError | None,
    result: str | TriageResult | MediaResult | StaffAgentResult | None = None,
    *,
    message_id: int | None = None,
) -> str | None:
    job = claimed_job(session, claim)
    if job is None:
        return None
    finish_job(session, job, now, error, result, message_id=message_id)
    return job.state


# Use the appropriate media adapter for the claimed transcription or photo observation job.
def process_media(
    sessions: sessionmaker[Session], claim: Claim, media: MediaProcessor,
    *, municipal_ai_settings_enabled: bool = False,
) -> str | MediaResult | None:
    if claim.kind == "transcribe":
        with sessions() as session:
            draft = transcription_draft(session, claim.payload)
            if draft is None:
                return None
            file_id = draft.voice_file_id
            if not municipal_ai_features(session, DEMO_MUNICIPALITY, municipal_ai_settings_enabled).transcription:
                return MediaResult.DISABLED
        if not file_id:
            raise JobError("Telegram voice file is missing", retryable=False)
        return media.transcribe(file_id)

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
        observe = municipal_ai_features(session, municipality_id, municipal_ai_settings_enabled).photo_observation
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
    if not observe:
        return MediaResult.DISABLED
    with provider_municipality(municipality_id):
        return media.provider.observe(jpeg)


# Claim one unit of work, select the configured processor, then finalize the attempt safely.
def deliver_next(
    sessions: sessionmaker[Session],
    sender: MessageSender,
    media: MediaProcessor | None = None,
    triage: TriageWorkflow | None = None,
    *,
    website_links: WebsiteLinks | None = None,
    knowledge_enabled: bool = False,
    knowledge_embeddings: EmbeddingProvider | None = None,
    jenin_answers: JeninAnswers | None = None,
    jenin_sync_root: Path | None = None,
    staff_agent_jobs_enabled: bool = False,
    analytics_reader: AnalyticsReader | None = None,
    policy_groq: GroqClient | None = None,
    municipal_ai_settings_enabled: bool = False,
    pilot_lookback_days: int = 90,
    pilot_radius_meters: int = 150,
) -> bool:
    kinds = ["message"]
    if media is not None:
        kinds.extend(MEDIA_KINDS)
    if triage is not None:
        kinds.append("triage")
    if staff_agent_jobs_enabled:
        kinds.extend(STAFF_AGENT_KINDS)
        if jenin_answers and jenin_sync_root:
            kinds.append(JENIN_SYNC)
    with sessions.begin() as session:
        now = datetime.now(UTC)
        expired_draft = expire_next_idle_draft(session, now)
        expired_request = expire_next_information_request(session, now)
        claim = claim_next(session, now, tuple(kinds), media_models=media.models if media else None)
    if claim is None:
        return expired_draft or expired_request

    error = None
    result = None
    message_id = None
    try:
        if claim.kind == "message":
            payload = claim.payload
            recipient_id = payload.get("chat_id")
            prepare_jenin = False
            if isinstance(recipient_id, int):
                with sessions.begin() as session:
                    citizen = session.get(CitizenAccount, recipient_id)
                    if citizen is not None and citizen.blocked:
                        raise JobError("Citizen access is blocked", retryable=False)
                    if "website_nonce" in payload:
                        if website_links is None:
                            raise JobError("Website links are disabled", retryable=False)
                        payload = website_links.delivery_payload(session, payload, datetime.now(UTC))
                    elif "knowledge_question" in payload:
                        municipality = payload.get("knowledge_municipality", DEMO_MUNICIPALITY)
                        is_jenin = payload.get("knowledge_corpus") == "jenin"
                        configured = (
                            jenin_answers is not None and municipality == jenin_answers.municipality
                            if is_jenin else knowledge_enabled and municipality == DEMO_MUNICIPALITY
                        )
                        enabled = configured and municipal_ai_features(
                            session, municipality, municipal_ai_settings_enabled,
                        ).public_policy_answers
                        if is_jenin and enabled:
                            prepare_jenin = True
                        else:
                            payload = public_answer_payload(
                                session, claim, knowledge_embeddings, enabled=enabled,
                                public_base_url=website_links.origin if website_links else "",
                            )
            if prepare_jenin:
                payload = jenin_answers.reply(
                    sessions, claim, use_municipal_settings=municipal_ai_settings_enabled,
                    knowledge_embeddings=knowledge_embeddings,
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
                    municipal_ai_settings_enabled=municipal_ai_settings_enabled,
                )
            checkpoints = TriageCheckpoints(
                sessions, claim, report_input.report.version,
                can_retry=claim.attempts < MAX_ATTEMPTS, lease_duration=LEASE_DURATION,
            )
            with provider_municipality(report_input.report.municipality_id):
                result = triage.run(report_input, checkpoints)
        elif claim.kind in STAFF_AGENT_KINDS:
            result = run_staff_agent(
                sessions, claim, analytics_reader,
                municipal_ai_settings_enabled=municipal_ai_settings_enabled,
                jenin_municipality=jenin_answers.municipality if jenin_answers else None,
                jenin_embeddings=jenin_answers.embeddings if jenin_answers else None,
                policy_groq=policy_groq, policy_embeddings=knowledge_embeddings,
            )
        elif claim.kind == JENIN_SYNC and jenin_answers and jenin_sync_root:
            run_jenin_sync(sessions, claim, jenin_sync_root, jenin_answers.municipality, jenin_answers.embeddings)
        elif media is not None:
            result = process_media(
                sessions, claim, media, municipal_ai_settings_enabled=municipal_ai_settings_enabled,
            )
        else:
            raise JobError("Media processing is unavailable", retryable=False)
    except JobError as exc:
        error = exc
    with sessions.begin() as session:
        state = finish_claim(session, claim, datetime.now(UTC), error, result, message_id=message_id)
    logger.info(
        "%s job_id=%s kind=%s attempt=%s state=%s",
        "Staff agent" if claim.kind in (*STAFF_AGENT_KINDS, JENIN_SYNC) else "Telegram",
        claim.job_id, claim.kind, claim.attempts, state or "stale",
    )
    return True


# Create the local E5 answer service and schedule reviewed corpus synchronization when configured.
def configure_jenin(
    settings: Settings, sessions: sessionmaker[Session], groq: GroqClient,
) -> JeninAnswers | None:
    if not settings.jenin_rag_enabled:
        return None
    provider = E5Worker(settings.jenin_model_cache, allow_download=settings.jenin_model_allow_download)
    if settings.jenin_sync_admin_username:
        try:
            result = None
            with sessions.begin() as session:
                actor = session.scalar(select(StaffUser).where(
                    StaffUser.municipality_id == settings.jenin_municipality_id,
                    StaffUser.username == settings.jenin_sync_admin_username,
                    StaffUser.role == "admin", StaffUser.active.is_(True),
                ))
                if actor is None:
                    raise PermissionError("An active Jenin Administrator is required.")
                if settings.staff_agent_jobs_enabled:
                    queue_jenin_sync(session, actor, settings.jenin_corpus_root)
                else:
                    result = synchronize_corpus(session, settings.jenin_corpus_root, provider, actor)
            if result is not None:
                logger.info(
                    "Jenin corpus synchronized documents=%s indexed=%s retired=%s",
                    result.documents, result.indexed, result.retired,
                )
        except (DBAPIError, OSError, PermissionError, ValueError, EmbeddingUnavailable) as error:
            logger.warning("Jenin corpus synchronization failed (%s).", type(error).__name__)
    return JeninAnswers(
        settings.jenin_municipality_id, provider, groq,
        settings.jenin_corpus_root / "config" / "00_system_prompt.md",
    )


# Initialize configured services and repeatedly process due work while recording Worker health.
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
    analytics_url = settings.analytics_database_url.get_secret_value()
    analytics = (
        AnalyticsReader(open_database(analytics_url, settings.database_schema))
        if settings.staff_agent_jobs_enabled and analytics_url else None
    )
    usage = GroqUsage(sessions, settings) if settings.groq_usage_enabled else None
    report_embeddings = (
        ReportEmbeddingCache(sessions, embeddings, EMBEDDING_MODEL_VERSION)
        if settings.report_embedding_cache_enabled and embeddings is not None else None
    )
    try:
        with httpx.Client(timeout=10) as client:
            telegram = TelegramClient(token, client)
            media_provider = GroqMediaProvider(settings, client, usage)
            media = MediaProcessor(telegram, media_provider, settings.pilot_image_max_bytes, media_provider.models)
            groq = GroqClient(settings.groq_api_key.get_secret_value(), client, usage)
            jenin_answers = configure_jenin(settings, sessions, groq)
            triage = TriageWorkflow(
                GroqEvidenceProvider(groq, settings.groq_triage_model),
                embeddings if settings.duplicate_embeddings_enabled else None,
                evidence_model=settings.groq_triage_model,
                embedding_model=EMBEDDING_MODEL_VERSION if report_embeddings else EMBEDDING_MODEL,
                report_embeddings=report_embeddings,
            )
            next_check_in = 0.0
            while True:
                try:
                    if settings.worker_health_enabled and time.monotonic() >= next_check_in:
                        with sessions.begin() as session:
                            record_check_in(session)
                        next_check_in = time.monotonic() + CHECK_IN_INTERVAL_SECONDS
                    handled = deliver_next(
                        sessions, telegram, media, triage, website_links=website_links,
                        knowledge_enabled=settings.knowledge_base_enabled, knowledge_embeddings=embeddings,
                        jenin_answers=jenin_answers,
                        jenin_sync_root=settings.jenin_corpus_root if settings.jenin_sync_admin_username else None,
                        staff_agent_jobs_enabled=settings.staff_agent_jobs_enabled,
                        analytics_reader=analytics,
                        policy_groq=groq if settings.groq_api_key.get_secret_value().strip() else None,
                        municipal_ai_settings_enabled=settings.municipal_ai_settings_enabled,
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
        if analytics is not None:
            analytics.engine.dispose()
        engine.dispose()


if __name__ == "__main__":
    main()
