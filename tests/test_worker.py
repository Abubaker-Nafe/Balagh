from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from balagh.models import Report, TelegramJob
from balagh.telegram import TelegramClient, TelegramError
from balagh.worker import (
    LEASE_DURATION,
    MAX_ATTEMPTS,
    claim_next,
    deliver_next,
    finish_claim,
)


class FakeTelegram:
    def __init__(self):
        self.deliveries = []

    def send_message(self, payload):
        self.deliveries.append(payload)


def test_worker_recovers_receipt_after_confirmation_and_expired_claim(chat, sessions):
    confirm = chat.confirmation()
    initial_worker = FakeTelegram()
    while deliver_next(sessions, initial_worker):
        pass
    assert chat.post(chat.callback(confirm)).status_code == 200

    with sessions.begin() as session:
        report = session.scalars(select(Report)).one()
        reference = report.reference
        abandoned_claim = claim_next(session, datetime.now(UTC))
        assert abandoned_claim is not None
        assert reference in abandoned_claim.payload["text"]
        assert all(
            reference not in delivery["text"] for delivery in initial_worker.deliveries
        )

    with sessions.begin() as session:
        session.execute(
            update(TelegramJob)
            .where(TelegramJob.id == abandoned_claim.job_id)
            .values(lease_until=datetime.now(UTC) - LEASE_DURATION)
        )
    restarted_worker = FakeTelegram()
    fresh_sessions = sessionmaker(sessions.kw["bind"])
    assert deliver_next(fresh_sessions, restarted_worker)
    assert not deliver_next(fresh_sessions, restarted_worker)
    assert len(restarted_worker.deliveries) == 1
    assert reference in restarted_worker.deliveries[0]["text"]

    with fresh_sessions.begin() as session:
        finish_claim(
            session,
            abandoned_claim,
            datetime.now(UTC),
            TelegramError("old worker failed"),
        )
        job = session.get(TelegramJob, abandoned_claim.job_id)
        assert (job.state, job.attempts) == ("sent", 2)
        assert len(session.scalars(select(Report)).all()) == 1


def test_retries_respect_delay_and_stop_at_the_attempt_limit(sessions):
    now = datetime.now(UTC)
    with sessions.begin() as session:
        session.add(
            TelegramJob(
                event_key="fixture:rate-limit",
                payload={"chat_id": 1, "text": "demo"},
                run_at=now,
            )
        )
    for attempt in range(1, MAX_ATTEMPTS + 1):
        with sessions.begin() as session:
            claim = claim_next(session, now)
            assert claim is not None
            assert claim.attempts == attempt
            assert claim_next(session, now) is None
            finish_claim(
                session,
                claim,
                now,
                TelegramError("Telegram rate limit", retry_after=30),
            )
            job = session.get(TelegramJob, claim.job_id)
            if attempt < MAX_ATTEMPTS:
                assert job.state == "pending"
                assert job.run_at == now + timedelta(seconds=30)
                assert claim_next(session, now + timedelta(seconds=29)) is None
            else:
                assert job.state == "failed"
            now += timedelta(seconds=30)
    with sessions.begin() as session:
        assert claim_next(session, now + timedelta(hours=1)) is None


def test_permanent_telegram_error_keeps_report_and_fails_receipt(chat, sessions):
    confirm = chat.confirmation()
    while deliver_next(sessions, FakeTelegram()):
        pass
    assert chat.post(chat.callback(confirm)).status_code == 200
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            403, json={"ok": False, "error_code": 403, "description": "blocked"}
        )
    )
    with httpx.Client(transport=transport) as client:
        telegram = TelegramClient("fixture-token", client)
        assert deliver_next(sessions, telegram)
        assert not deliver_next(sessions, telegram)
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        job = session.scalars(
            select(TelegramJob).where(
                TelegramJob.report_id == report.id, TelegramJob.kind == "message"
            )
        ).one()
        assert (job.state, job.attempts) == ("failed", 1)
        assert job.last_error == "Telegram rejected the request (403)"
