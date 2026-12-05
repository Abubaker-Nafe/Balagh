import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from balagh.config import Settings
from balagh.db import open_database
from balagh.models import TelegramJob
from balagh.telegram import TelegramClient, TelegramError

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
    payload: dict[str, Any]


def claim_next(session: Session, now: datetime) -> Claim | None:
    expired = and_(TelegramJob.state == "sending", TelegramJob.lease_until <= now)
    session.execute(
        update(TelegramJob)
        .where(expired, TelegramJob.attempts >= MAX_ATTEMPTS)
        .values(
            state="failed",
            lease_until=None,
            lease_token=None,
            last_error="Delivery lease expired",
        )
    )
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
    return Claim(job.id, job.lease_token, job.attempts, job.payload)


def finish_claim(
    session: Session, claim: Claim, now: datetime, error: TelegramError | None
) -> None:
    job = session.scalar(
        select(TelegramJob)
        .where(TelegramJob.id == claim.job_id, TelegramJob.lease_token == claim.token)
        .with_for_update()
    )
    if job is None:
        return
    job.lease_token = None
    job.lease_until = None
    job.last_error = str(error) if error else None
    if error is None:
        job.state = "sent"
        job.sent_at = now
    elif error.retryable and claim.attempts < MAX_ATTEMPTS:
        job.state = "pending"
        retry_seconds = max(5 * 2 ** (claim.attempts - 1), error.retry_after)
        job.run_at = now + timedelta(seconds=retry_seconds)
    else:
        job.state = "failed"


def deliver_next(sessions: sessionmaker[Session], sender: MessageSender) -> bool:
    with sessions.begin() as session:
        claim = claim_next(session, datetime.now(UTC))
    if claim is None:
        return False

    error = None
    try:
        sender.send_message(claim.payload)
    except TelegramError as exc:
        error = exc
    with sessions.begin() as session:
        finish_claim(session, claim, datetime.now(UTC), error)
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
            while True:
                try:
                    if not deliver_next(sessions, telegram):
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
