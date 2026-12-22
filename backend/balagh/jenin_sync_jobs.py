# Durable synchronization jobs for the configured reviewed Jenin corpus.
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from balagh.jenin_embeddings import E5_VERSION, JeninEmbeddings
from balagh.jenin_ingestion import SyncResult, synchronize_corpus
from balagh.jobs import Claim, JobError, claimed_job
from balagh.models import StaffUser, TelegramJob
from balagh.staff_agent_jobs import StaffAgentScope
from balagh.triage.embeddings import EmbeddingUnavailable

JENIN_SYNC = "jenin_sync"
SYNC_RESULT = TypeAdapter(SyncResult)


# Identify the exact input files for a corpus synchronization run.
def root_fingerprint(root: Path) -> str:
    return sha256(root.resolve().as_posix().encode()).hexdigest()


# Schedule a synchronization request for the authorized municipality.
def queue_jenin_sync(session: Session, actor: StaffUser, root: Path) -> TelegramJob:
    scope = StaffAgentScope.for_staff(actor)
    root_id = root_fingerprint(root)
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:municipality), hashtext('jenin_sync_queue'))"),
        {"municipality": scope.municipality_id},
    )
    existing = session.scalar(select(TelegramJob).where(
        TelegramJob.kind == JENIN_SYNC,
        TelegramJob.state.in_(("pending", "sending")),
        TelegramJob.payload["scope"]["municipality_id"].astext == scope.municipality_id,
        TelegramJob.payload["scope"]["staff_id"].as_integer() == scope.staff_id,
        TelegramJob.payload["root"].astext == root_id,
    ).order_by(TelegramJob.id.desc()).limit(1))
    if existing is not None:
        return existing
    job = TelegramJob(
        kind=JENIN_SYNC, event_key=f"jenin-sync:{uuid4().hex}",
        payload={
            "scope": scope.model_dump(mode="json"), "root": root_id,
            "provider": "Local E5", "model": E5_VERSION,
        },
    )
    session.add(job)
    session.flush()
    return job


# Execute the queued scan under its claim and record the result.
def run_jenin_sync(
    sessions: sessionmaker[Session], claim: Claim, root: Path, municipality: str, provider: JeninEmbeddings,
) -> None:
    with sessions.begin() as session:
        job = claimed_job(session, claim)
        if job is None:
            return
        try:
            scope = StaffAgentScope.model_validate(job.payload.get("scope"))
        except ValidationError:
            raise JobError("The saved Jenin sync scope is invalid.", retryable=False) from None
        actor = session.get(StaffUser, scope.staff_id)
        if (actor is None or not actor.active or actor.role != "admin"
                or scope != StaffAgentScope.for_staff(actor) or actor.municipality_id != municipality):
            raise JobError("The Jenin Administrator scope changed.", retryable=False)
        if job.payload.get("root") != root_fingerprint(root):
            raise JobError("The configured Jenin corpus path changed.", retryable=False)
        if "result" in job.payload:
            # The indexed versions and this checkpoint commit together.
            try:
                SYNC_RESULT.validate_python(job.payload["result"])
            except ValidationError:
                raise JobError("The saved Jenin sync result is invalid.", retryable=False) from None
            return
        try:
            result = SYNC_RESULT.validate_python(synchronize_corpus(session, root, provider, actor))
        except EmbeddingUnavailable:
            raise JobError("Local E5 could not index the Jenin corpus.") from None
        except ValidationError:
            raise JobError("The Jenin synchronizer returned an invalid result.") from None
        except (OSError, PermissionError, ValueError):
            raise JobError("Check the configured Jenin corpus and its review files.", retryable=False) from None
        job.payload = {**job.payload, "result": SYNC_RESULT.dump_python(result, mode="json")}
