# Verify delivery attempt history, scoped notification health and authorized recovery.
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from balagh.models import (
    Municipality,
    Report,
    StaffUser,
    TelegramDeliveryAttempt,
    TelegramDeliveryRetry,
    TelegramJob,
)
from balagh.telegram import TelegramError
from balagh.worker import deliver_next
from test_staff import csrf, seed_staff, sign_in
from test_triage import submit_report
from test_worker import FakeTelegram


def test_notification_health_counts_unique_recent_outcomes_in_scope(chat, client, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(chat, sessions)
    other_report_id = submit_report(chat, sessions)
    with sessions.begin() as session:
        session.add(Municipality(id="other", name="Other city"))
        session.flush()
        session.get_one(Report, other_report_id).municipality_id = "other"
        now = datetime.now(UTC)
        for index, (target, state, days_ago, outcomes) in enumerate((
            (report_id, "sent", 2, ("retry", "sent")),
            (report_id, "failed", 1, ("failed",)),
            (report_id, "failed", 8, ("failed",)),
            (other_report_id, "failed", 1, ("failed",)),
        )):
            job = TelegramJob(
                event_key=f"status:synthetic-{index}", report_id=target,
                payload={}, state=state, attempts=len(outcomes),
            )
            session.add(job)
            session.flush()
            session.add_all([
                TelegramDeliveryAttempt(
                    job_id=job.id, attempt=attempt, outcome=outcome,
                    recorded_at=now - timedelta(days=days_ago),
                )
                for attempt, outcome in enumerate(outcomes, start=1)
            ])
    for url in ("/staff/notifications", f"/staff/notifications?view=recovery&report_id={report_id}"):
        response = client.get(url)
        assert response.status_code == 200
        assert "<dt>Pending now</dt><dd>1</dd>" in response.text
        assert "<dt>Failed in the past 7 days</dt><dd>1</dd>" in response.text
        assert "<dd>50.0%</dd>" in response.text
        assert "1 of 2 completed" in response.text


def test_status_notice_and_admin_retry_preserve_history_and_scope(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    foreign_id = submit_report(chat, sessions)
    path = f"/staff/reports/{report_id}"
    token = csrf(client.get(path))
    form = {"status": "in_progress", "status_version": 1, "csrf_token": token}
    assert (
        client.post(f"{path}/status", data=form, follow_redirects=False).status_code
        == 303
    )
    assert client.post(f"{path}/status", data=form).status_code == 409
    with sessions.begin() as session:
        notice = session.scalars(
            select(TelegramJob).where(TelegramJob.event_key.startswith("status:"))
        ).one()
        assert notice.report_id == report_id
        notice_id = notice.id
        session.add(Municipality(id="other", name="Other city"))
        session.flush()
        session.get_one(Report, foreign_id).municipality_id = "other"
        foreign_notice = TelegramJob(
            event_key="status:foreign",
            report_id=foreign_id,
            state="failed",
            attempts=1,
            payload={"chat_id": 123, "text": "Private foreign notification"},
        )
        session.add(foreign_notice)
        session.flush()
        foreign_job_id = foreign_notice.id
        notice.run_at = datetime(2000, 1, 1, tzinfo=UTC)

    class BlockedSender:
        def send_message(self, payload):
            raise TelegramError("Synthetic delivery denied", retryable=False)

    assert deliver_next(sessions, BlockedSender())
    retry = f"/staff/notifications/{notice_id}/retry"
    data = {"csrf_token": token, "attempts": 1}
    assert client.get("/staff/notifications").status_code == 403
    assert client.post(retry, data=data).status_code == 403
    with sessions.begin() as session:
        session.scalars(select(StaffUser)).one().role = "admin"
    response = client.get("/staff/notifications")
    assert response.status_code == 200 and f"BLG-{report_id:06d}" in response.text
    assert f"BLG-{foreign_id:06d}" not in response.text
    assert (
        client.post(
            f"/staff/notifications/{foreign_job_id}/retry", data=data
        ).status_code
        == 404
    )
    assert client.post(retry, data=data, follow_redirects=False).status_code == 303
    assert client.post(retry, data=data).status_code == 409
    sender = FakeTelegram()
    while deliver_next(sessions, sender):
        pass
    deliveries = client.get(f"/staff/notifications?report_id={report_id}")
    assert "Submission receipt" in deliveries.text and "Report update" in deliveries.text
    assert "Retry notification" not in deliveries.text
    recovery = client.get("/staff/notifications?view=recovery")
    assert "Report update" in recovery.text and "Submission receipt" not in recovery.text
    assert client.get(f"/staff/notifications?report_id={foreign_id}").status_code == 404
    with sessions() as session:
        job = session.get_one(TelegramJob, notice_id)
        assert (job.state, job.attempts, job.retry_from_attempt) == ("sent", 2, 1)
        assert (
            session.get_one(TelegramDeliveryAttempt, (notice_id, 1)).outcome == "failed"
        )
        assert (
            session.get_one(TelegramDeliveryAttempt, (notice_id, 2)).outcome == "sent"
        )
        retry_audit = session.get_one(TelegramDeliveryRetry, (notice_id, 1))
        assert retry_audit.actor_id == session.scalars(select(StaffUser)).one().id
        assert session.get_one(Report, report_id).status == "in_progress"
