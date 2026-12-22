# Measure representative analytics job timings against the release performance target in an isolated environment.
import os
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from time import perf_counter, sleep

import pytest
from sqlalchemy import event

from balagh import staff_analytics, worker
from test_analytics import analytics_url, reader  # noqa: F401
from test_pilot_capacity import seeded_reports  # noqa: F401
from test_staff import csrf, seed_staff, sign_in

pytestmark = pytest.mark.skipif(
    os.environ.get("BALAGH_PROFILE_ANALYTICS") != "1",
    reason="Enable the isolated asynchronous Analytics profiling run explicitly.",
)

QUESTIONS = (
    ("How many reports were submitted in the last 30 days?", {"category": "roads"}, "report_statistics"),
    ("Which department has the most overdue reports?", {}, "department_workload"),
    ("Which areas have the most water complaints?", {}, "geographic_aggregation"),
    ("Compare reports for the last 7 days", {}, "date_range_comparison"),
)


def p90(values):
    return sorted(values)[ceil(0.90 * len(values)) - 1]


@pytest.mark.usefixtures("reader", "seeded_reports")
def test_profile_durable_analytics(client, sessions, monkeypatch):
    delay = float(os.environ.get("BALAGH_PROFILE_DB_RTT", "0"))
    assert 0 <= delay <= 1
    client.app.state.staff_agent_jobs_enabled = True
    analytics_reader = client.app.state.analytics_reader
    seed_staff(sessions, role="admin")
    sign_in(client)
    token = csrf(client.get("/staff/analytics"))
    marks, statements = {}, []

    def before(_conn, _cursor, _statement, _parameters, context, _many):
        context.profile_began = perf_counter()
        if delay:
            sleep(delay)

    def after(conn, _cursor, statement, _parameters, context, _many):
        statements.append((conn.engine is analytics_reader.engine, statement.split(None, 1)[0],
                           perf_counter() - context.profile_began))

    for engine in (client.app.state.sessions.kw["bind"], sessions.kw["bind"], analytics_reader.engine):
        event.listen(engine, "before_cursor_execute", before)
        event.listen(engine, "after_cursor_execute", after)

    queue = staff_analytics.queue_analytics_run
    execute = worker.run_staff_agent

    def trace_queue(*args, **kwargs):
        job_id = queue(*args, **kwargs)
        marks["queued"] = perf_counter()
        return job_id

    def trace_execution(*args, **kwargs):
        marks["claimed"] = perf_counter()
        return execute(*args, **kwargs)

    monkeypatch.setattr(staff_analytics, "queue_analytics_run", trace_queue)
    monkeypatch.setattr(worker, "run_staff_agent", trace_execution)

    class NoMessages:
        def send_message(self, payload):
            pytest.fail("The Analytics-only fixture attempted to send a Telegram message.")

    def process():
        sleep(0.5)  # The configured Worker polls again after an empty pass.
        assert worker.deliver_next(sessions, NoMessages(), staff_agent_jobs_enabled=True, analytics_reader=analytics_reader)
        marks["completed"] = perf_counter()

    samples = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        for question, filters, tool in QUESTIONS * 3:
            statements.clear()
            marks.clear()
            started = perf_counter()
            queued = client.post("/api/v1/staff/analytics/ask", json={
                "csrf_token": token, "question": question, **filters,
            })
            accepted = perf_counter()
            assert queued.status_code == 202
            running = executor.submit(process)
            poll_seconds, polls = 0.0, 0
            while True:
                poll_started = perf_counter()
                response = client.get(queued.headers["location"])
                observed = perf_counter()
                poll_seconds += observed - poll_started
                polls += 1
                if response.status_code == 200:
                    break
                assert response.status_code == 202 and polls < 35
                sleep(0.75)
            running.result(timeout=5)
            assert response.json()["tool"] == tool and response.json()["status"] == "answered"
            reader_calls = [(verb, elapsed) for analytic, verb, elapsed in statements if analytic]
            samples.append({
                "submit": accepted - started,
                "queue to claim": marks["claimed"] - marks["queued"],
                "reader SQL": sum(elapsed for _, elapsed in reader_calls),
                "other worker work": marks["completed"] - marks["claimed"] - sum(elapsed for _, elapsed in reader_calls),
                "model calls": 0,
                "result polling HTTP": poll_seconds,
                "result pickup lag": max(0.0, observed - marks["completed"]),
                "end to end": observed - started,
                "reader statements": len(reader_calls),
            })

    print(f"Analytics profile on 10,000 synthetic reports, {len(samples)} requests, {delay:.3f}s injected per SQL statement")
    for key in samples[0]:
        values = [sample[key] for sample in samples]
        print(f"{key}: p90={p90(values):.3f}; total={sum(values):.3f}")
