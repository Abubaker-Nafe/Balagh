# Shared durable-job contracts and enqueue helpers used by intake, workflow routes and the Worker.
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from balagh.models import TelegramJob


@dataclass(frozen=True)
class Claim:
    job_id: int
    token: UUID
    attempts: int
    kind: str
    report_id: int | None
    payload: dict[str, Any]


# Resolve the database row only when its lease still matches the executing worker's claim.
def claimed_job(session: Session, claim: Claim) -> TelegramJob | None:
    return session.scalar(
        select(TelegramJob)
        .where(
            TelegramJob.id == claim.job_id,
            TelegramJob.lease_token == claim.token,
            TelegramJob.state == "sending",
        )
        .with_for_update()
    )


class JobError(Exception):
    def __init__(
        self, reason: str, *, retryable: bool = True, retry_after: int = 0
    ) -> None:
        super().__init__(reason)
        self.retryable = retryable
        self.retry_after = retry_after


# Store a Telegram delivery request with its event key and optional report reference.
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


# Schedule the report's advisory AI analysis through the durable queue.
def queue_triage(session: Session, report_id: int, *, payload: dict | None = None) -> None:
    session.add(
        TelegramJob(
            event_key=f"triage:{report_id}:{uuid4().hex}",
            report_id=report_id,
            kind="triage",
            payload=payload or {},
        )
    )
