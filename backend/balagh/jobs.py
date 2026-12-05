from uuid import uuid4

from sqlalchemy.orm import Session

from balagh.models import TelegramJob


class JobError(Exception):
    def __init__(
        self, reason: str, *, retryable: bool = True, retry_after: int = 0
    ) -> None:
        super().__init__(reason)
        self.retryable = retryable
        self.retry_after = retry_after


def queue_triage(session: Session, report_id: int) -> None:
    session.add(
        TelegramJob(
            event_key=f"triage:{report_id}:{uuid4().hex}",
            report_id=report_id,
            kind="triage",
            payload={},
        )
    )
