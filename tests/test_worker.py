# Simulate Telegram delivery and test durable queue leases, backoff, retry exhaustion and notification evidence.
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from balagh.models import Report, TelegramDeliveryAttempt, TelegramJob
from balagh.telegram import TelegramClient, TelegramError
from balagh.worker import (
    LEASE_DURATION,
    MAX_ATTEMPTS,
    claim_next,
    deliver_next,
    finish_claim,
)


# Capture the messages sent by the real Worker without contacting Telegram.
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
        attempts = session.scalars(
            select(TelegramDeliveryAttempt)
            .where(TelegramDeliveryAttempt.job_id == job.id)
            .order_by(TelegramDeliveryAttempt.attempt)
        ).all()
        assert [(row.attempt, row.outcome) for row in attempts] == [
            (1, "lease_expired"), (2, "sent")
        ]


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
            record = session.get_one(TelegramDeliveryAttempt, (job.id, attempt))
            assert record.recorded_at == now
            if attempt < MAX_ATTEMPTS:
                assert job.state == "pending"
                assert record.outcome == "retry"
                assert job.run_at == now + timedelta(seconds=30)
                assert claim_next(session, now + timedelta(seconds=29)) is None
            else:
                assert job.state == "failed"
                assert record.outcome == "failed"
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
        attempt = session.get_one(TelegramDeliveryAttempt, (job.id, 1))
        assert attempt.outcome == "failed" and attempt.telegram_message_id is None


def test_successful_telegram_delivery_records_provider_message_id(sessions, caplog):
    with sessions.begin() as session:
        job = TelegramJob(
            event_key="fixture:message-id",
            payload={"chat_id": 1, "text": "Synthetic receipt"},
        )
        session.add(job)
        session.flush()
        job_id = job.id
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"ok": True, "result": {"message_id": 42}}
        )
    )
    with caplog.at_level("INFO", logger="balagh.worker"), httpx.Client(transport=transport) as client:
        assert deliver_next(sessions, TelegramClient("fixture-token", client))
    assert f"job_id={job_id} kind=message attempt=1 state=sent" in caplog.text
    assert "Synthetic receipt" not in caplog.text
    assert "fixture-token" not in caplog.text
    with sessions() as session:
        log = session.get_one(TelegramDeliveryAttempt, (job_id, 1))
        assert (log.outcome, log.telegram_message_id) == ("sent", 42)


def test_report_receipt_retries_over_fifteen_minutes(chat, sessions):
    assert chat.post(chat.callback(chat.confirmation())).status_code == 200
    with sessions.begin() as session:
        receipt = session.scalars(
            select(TelegramJob).where(TelegramJob.event_key.startswith("receipt:"))
        ).one()
        receipt_id = receipt.id
        now = receipt.run_at
        session.execute(
            update(TelegramJob)
            .where(TelegramJob.id != receipt_id)
            .values(run_at=now + timedelta(days=1))
        )
    for minutes in (5, 10):
        with sessions.begin() as session:
            claim = claim_next(session, now)
            assert claim.job_id == receipt_id
            finish_claim(session, claim, now, TelegramError("Temporary failure"))
            now += timedelta(minutes=minutes)
            assert session.get_one(TelegramJob, receipt_id).run_at == now
            assert claim_next(session, now - timedelta(seconds=1)) is None


def test_final_expired_delivery_lease_is_recorded_once(sessions):
    now = datetime.now(UTC)
    with sessions.begin() as session:
        job = TelegramJob(
            event_key="fixture:exhausted-lease",
            payload={"chat_id": 1, "text": "Synthetic receipt"},
            state="sending",
            attempts=MAX_ATTEMPTS,
            lease_until=now - timedelta(seconds=1),
        )
        session.add(job)
        session.flush()
        job_id = job.id
        assert claim_next(session, now) is None
        assert claim_next(session, now) is None
        attempt = session.get_one(TelegramDeliveryAttempt, (job_id, MAX_ATTEMPTS))
        assert job.state == "failed" and attempt.outcome == "lease_expired"
