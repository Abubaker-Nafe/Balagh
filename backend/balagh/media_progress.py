# Record individual ASR and vision attempts, model provenance and outcomes on durable processing jobs.
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from balagh.models import Report, ReportPhoto, TelegramJob

MEDIA_KINDS = ("transcribe", "observe_photo")
MEDIA_ATTEMPTS_FIELD = "media_attempts"
MediaState = Literal["running", "succeeded", "retrying", "failed", "lease_expired", "superseded", "disabled"]


class MediaAttempt(BaseModel):
    attempt: int = Field(ge=1)
    state: MediaState
    provider: str | None = None
    model: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


attempt_list = TypeAdapter(list[MediaAttempt])


def media_attempts(payload: dict) -> list[MediaAttempt]:
    try:
        return attempt_list.validate_python(payload.get(MEDIA_ATTEMPTS_FIELD, []))
    except ValidationError:
        return []


# Attach the provider and model information for the new attempt.
def start_media_attempt(
    job: TelegramJob, now: datetime, provider: str | None, model: str | None,
) -> None:
    attempts = media_attempts(job.payload)
    attempts.append(MediaAttempt(
        attempt=job.attempts, state="running", provider=provider, model=model, started_at=now,
    ))
    job.payload = {**job.payload, MEDIA_ATTEMPTS_FIELD: attempt_list.dump_python(attempts, mode="json")}


# Record the completed, failed or superseded attempt for staff inspection.
def finish_media_attempt(job: TelegramJob, now: datetime, state: MediaState) -> None:
    attempts = media_attempts(job.payload)
    if attempts and attempts[-1].attempt == job.attempts and attempts[-1].state == "running":
        attempts[-1].state = state
        attempts[-1].finished_at = now
        job.payload = {**job.payload, MEDIA_ATTEMPTS_FIELD: attempt_list.dump_python(attempts, mode="json")}


def transcription_jobs(session: Session, report: Report) -> list[TelegramJob]:
    # A draft is the ASR output reference. This also finds attempts made before
    # the citizen switched to text and jobs that predate the provenance field.
    return list(session.scalars(
        select(TelegramJob)
        .where(TelegramJob.kind == "transcribe", TelegramJob.payload["draft_id"].astext == report.draft_id.hex)
        .order_by(TelegramJob.id)
    ))


def photo_observation_job():
    return and_(
        TelegramJob.report_id == ReportPhoto.report_id,
        TelegramJob.kind == "observe_photo",
        func.coalesce(TelegramJob.payload["position"].as_integer(), 1) == ReportPhoto.position,
    )
