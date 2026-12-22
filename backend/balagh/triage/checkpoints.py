# Persist per-stage AI progress keyed by exact input fingerprints, allowing independent retry and safe reuse.
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from typing import Literal

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from balagh.jobs import Claim, JobError, claimed_job
from balagh.models import TelegramJob

Stage = Literal["evidence", "priority", "lexical_duplicates", "semantic_duplicates"]
PROGRESS_FIELD = "triage_progress"


class StageRecord(BaseModel):
    input_key: str
    state: Literal["running", "succeeded", "retrying", "failed"]
    attempts: int = Field(ge=1)
    provider: str
    model: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    output: JsonValue = None
    error: str | None = None


class TriageProgress(BaseModel):
    report_version: int
    stages: dict[Stage, StageRecord] = Field(default_factory=dict)


@dataclass(frozen=True)
class StageOutcome[T]:
    value: T | None = None
    retry: JobError | None = None


def read_progress(job: TelegramJob) -> TriageProgress | None:
    raw = job.payload.get(PROGRESS_FIELD)
    if raw is None:
        return None
    try:
        return TriageProgress.model_validate(raw)
    except ValidationError:
        return None


# Hash stage input and version metadata to invalidate obsolete saved results.
def fingerprint(*inputs: object) -> str:
    serialized = dumps(inputs, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(serialized.encode()).hexdigest()


# Read, validate and save stage outcomes under the current durable job lease.
class TriageCheckpoints:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        claim: Claim,
        report_version: int,
        *,
        can_retry: bool,
        lease_duration: timedelta,
    ) -> None:
        self._sessions = sessions
        self._claim = claim
        self._report_version = report_version
        self._can_retry = can_retry
        self._lease_duration = lease_duration

    def _claimed_progress(self, session: Session) -> tuple[TelegramJob, TriageProgress]:
        job = claimed_job(session, self._claim)
        if job is None:
            raise JobError("Triage claim was replaced", retryable=False)
        progress = read_progress(job)
        if progress is None or progress.report_version != self._report_version:
            progress = TriageProgress(report_version=self._report_version)
        return job, progress

    def _write(self, job: TelegramJob, progress: TriageProgress) -> None:
        job.payload = {**job.payload, PROGRESS_FIELD: progress.model_dump(mode="json")}
        job.lease_until = datetime.now(UTC) + self._lease_duration

    def execute[T](
        self,
        stage: Stage,
        input_key: str,
        schema: TypeAdapter[T],
        compute: Callable[[], T],
        *,
        provider: str,
        model: str | None = None,
    ) -> StageOutcome[T]:
        input_key = fingerprint(input_key, provider, model)
        with self._sessions.begin() as session:
            job, progress = self._claimed_progress(session)
            previous = progress.stages.get(stage)
            if previous is not None and previous.input_key == input_key:
                if previous.state == "failed":
                    return StageOutcome()
                if previous.state == "succeeded":
                    try:
                        return StageOutcome(schema.validate_python(previous.output))
                    except ValidationError:
                        # An unreadable old output is never used as evidence.
                        pass
            entry = StageRecord(
                input_key=input_key,
                state="running",
                attempts=(previous.attempts + 1 if previous else 1),
                provider=provider,
                model=model,
                started_at=datetime.now(UTC),
            )
            progress.stages[stage] = entry
            self._write(job, progress)

        value = retry = None
        try:
            value = schema.validate_python(compute())
            entry.output = schema.dump_python(value, mode="json")
            entry.state = "succeeded"
        except (JobError, ValidationError) as error:
            if isinstance(error, ValidationError):
                error = JobError("Stage returned invalid structured output")
            entry.error = str(error)[:100]
            retry = error if error.retryable and self._can_retry else None
            entry.state = "retrying" if retry else "failed"
        entry.finished_at = datetime.now(UTC)

        with self._sessions.begin() as session:
            job, progress = self._claimed_progress(session)
            progress.stages[stage] = entry
            self._write(job, progress)
        return StageOutcome(value, retry)
