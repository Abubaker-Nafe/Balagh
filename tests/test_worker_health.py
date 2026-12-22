# Verify stale check-ins and overdue jobs while the disposable Worker is stopped and its recovery on restart.
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from time import monotonic, sleep
from uuid import uuid4

from sqlalchemy import func, select, text

from balagh.jobs import queue_message
from balagh.models import (
    Municipality,
    Report,
    TelegramDeliveryAttempt,
    TelegramJob,
    WorkerCheckIn,
)
from balagh.worker_health import WORKER_NAME
from test_staff import seed_staff, sign_in
from test_triage import submit_report

WORKER_FIXTURE = """
import sys
from pathlib import Path

from balagh import worker
from balagh.config import Settings

worker.Settings = lambda: Settings(
    _env_file=None, database_url=sys.stdin.readline().strip(),
    telegram_bot_token="synthetic-worker", worker_health_enabled=True,
)

class Sender:
    def __init__(self, *_args):
        pass

    def send_message(self, payload):
        with Path(sys.argv[1]).open("a", encoding="utf-8") as audit:
            audit.write(payload["text"] + "\\n")
        return 123

worker.TelegramClient = Sender
worker.main()
"""


@contextmanager
def fixture_worker(sessions, deliveries):
    environment = {
        key: value for key, value in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "TMP", "TEMP", "TMPDIR", "PYTHONPATH"}
    }
    with subprocess.Popen(
        [sys.executable, "-B", "-c", WORKER_FIXTURE, str(deliveries)],
        env=environment, stdin=subprocess.PIPE, text=True,
    ) as process:
        try:
            process.stdin.write(sessions.kw["bind"].url.render_as_string(hide_password=False) + "\n")
            process.stdin.close()
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def wait_for_worker(process, sessions, predicate):
    deadline = monotonic() + 12
    while monotonic() < deadline:
        assert process.poll() is None, "The disposable worker exited unexpectedly."
        with sessions() as session:
            if predicate(session):
                return
        sleep(0.05)
    raise AssertionError("Timed out waiting for the disposable worker.")


def test_stopped_worker_flags_scoped_overdue_job_and_restart_delivers_once(
    client, chat, sessions, tmp_path,
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(chat, sessions)
    foreign_report_id = submit_report(chat, sessions)
    with sessions.begin() as session:
        session.add(Municipality(id="other", name="Other city"))
        session.flush()
        session.get_one(Report, foreign_report_id).municipality_id = "other"
        for job in session.scalars(select(TelegramJob)):
            job.state = "sent"
        queue_message(session, 123, "health:recovery", "Synthetic recovery", report_id=report_id)
        session.flush()
        job = session.scalar(select(TelegramJob).where(TelegramJob.event_key == "health:recovery"))
        job_id = job.id
        job.run_at = func.clock_timestamp() + text("interval '1 day'")

    path = "/staff/notifications?view=recovery"
    assert "Last worker check-in" not in client.get(path).text
    client.app.state.worker_health_enabled = True
    client.app.state.knowledge_base_enabled = True
    assert "No check-in recorded" in client.get(path).text
    deliveries = tmp_path / "synthetic-deliveries.txt"

    with fixture_worker(sessions, deliveries) as process:
        wait_for_worker(process, sessions, lambda session: session.get(WorkerCheckIn, WORKER_NAME))
        before_stop = client.get(path)
        assert "Worker responding" in before_stop.text
        assert "No overdue jobs" in before_stop.text
    assert process.poll() is not None

    with sessions.begin() as session:
        check_in = session.get_one(WorkerCheckIn, WORKER_NAME)
        check_in.checked_in_at = func.clock_timestamp() - text("interval '3 minutes'")
        job = session.get_one(TelegramJob, job_id)
        assert job.state == "pending" and job.attempts == 0
        job.run_at = func.clock_timestamp() - text("interval '2 minutes'")
        # Neither a foreign municipality's older expired lease nor future work should affect the age.
        session.add_all([
            TelegramJob(
                event_key="health:foreign", report_id=foreign_report_id, state="sending",
                run_at=func.clock_timestamp() - text("interval '1 day'"),
                lease_until=func.clock_timestamp() - text("interval '1 day'"),
                lease_token=uuid4(), payload={},
            ),
            TelegramJob(
                event_key="health:future", report_id=report_id,
                run_at=func.clock_timestamp() + text("interval '1 day'"), payload={},
            ),
        ])

    stopped = client.get(path)
    assert stopped.status_code == 200 and "Worker check-in overdue" in stopped.text
    assert re.search(r"Oldest overdue municipal job\s*</dt>\s*<dd>2m \d+s</dd>", stopped.text)
    assert not deliveries.exists()

    with sessions.begin() as session:
        foreign = session.scalar(select(TelegramJob).where(TelegramJob.event_key == "health:foreign"))
        foreign.state, foreign.lease_token, foreign.lease_until = "sent", None, None

    def sent(session):
        return session.get_one(TelegramJob, job_id).state == "sent"

    with fixture_worker(sessions, deliveries) as restarted:
        wait_for_worker(restarted, sessions, sent)
        after_restart = client.get(path)
        assert "Worker responding" in after_restart.text and "No overdue jobs" in after_restart.text
        assert deliveries.read_text(encoding="utf-8").splitlines() == ["Synthetic recovery"]
        with sessions() as session:
            job = session.get_one(TelegramJob, job_id)
            attempt = session.get_one(TelegramDeliveryAttempt, (job_id, 1))
            assert job.attempts == 1 and attempt.outcome == "sent"
