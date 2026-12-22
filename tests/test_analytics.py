# Exercise the Analytics Agent's registered tools, read-only access, job lifecycle, role scope and limits.
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import make_url, select, text
from sqlalchemy.exc import DBAPIError

from balagh.analytics_db import (
    AnalyticsReader,
    AnalyticsUnavailable,
    grant_analytics_reads,
)
from balagh.db import open_database
from balagh.models import (
    CitizenFeedback,
    MunicipalAudit,
    Report,
    StaffUser,
    TelegramJob,
)
from balagh.worker import deliver_next
from test_staff import csrf, seed_staff, sign_in
from test_triage import submit_report
from test_worker import FakeTelegram


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"pilot_workflow_enabled": True})


@pytest.fixture
def analytics_url(sessions, settings):
    suffix = uuid4().hex
    role, password = f"analytics_test_{suffix}", uuid4().hex
    engine = sessions.kw["bind"]
    with engine.begin() as connection:
        schema = connection.scalar(text("select current_schema()"))
        assert schema.startswith("balagh_test_")
        connection.exec_driver_sql(f"CREATE ROLE {role} LOGIN NOINHERIT PASSWORD '{password}'")
        grant_analytics_reads(connection, schema=schema, role=role)
    try:
        yield make_url(settings.database_url).set(username=role, password=password)
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP OWNED BY {role}")
            connection.exec_driver_sql(f"DROP ROLE {role}")


@pytest.fixture
def reader(client, analytics_url):
    engine = open_database(analytics_url)
    try:
        result = AnalyticsReader(engine)
        client.app.state.analytics_reader = result
        yield result
    finally:
        client.app.state.analytics_reader = None
        engine.dispose()


def ask(client, question, **filters):
    return client.post("/api/v1/staff/analytics/ask", json={
        "question": question, "csrf_token": csrf(client.get("/staff")), **filters,
    })


def test_durable_analytics_job_retains_scope_and_audits_once(client, chat, sessions, reader):
    client.app.state.staff_agent_jobs_enabled = True
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads_id = submit_report(chat, sessions, category="roads", pilot=True)
    water_id = submit_report(chat, sessions, pilot=True)
    with sessions.begin() as session:
        actor = session.scalars(select(StaffUser)).one()
        actor_id = actor.id
        actor.role = "head"
        actor.department_id = session.get_one(Report, roads_id).provisional_department_id
        water_department = session.get_one(Report, water_id).provisional_department_id
    receipt = ask(client, "How many reports?")
    assert receipt.status_code == 202
    job_id = receipt.json()["run_id"]
    location = receipt.headers["Location"]
    assert client.get(location).status_code == 202
    sender = FakeTelegram()
    for _ in range(40):
        if not deliver_next(sessions, sender, staff_agent_jobs_enabled=True, analytics_reader=reader):
            break
    with sessions() as session:
        job = session.get_one(TelegramJob, job_id)
        assert job.state == "sent", job.last_error
    response = client.get(location)
    assert response.status_code == 200, response.text
    outcome = response.json()
    assert outcome["answer"]["summary"]["Reports submitted"] == 1
    with sessions.begin() as session:
        job = session.get_one(TelegramJob, job_id)
        assert job.state == "sent" and job.attempts == 1
        assert "input" not in job.payload and job.payload["provider"] == "PostgreSQL"
        audit = session.scalars(select(MunicipalAudit).where(MunicipalAudit.action == "analytics_request")).one()
        assert audit.after["job_id"] == job_id and audit.after["tools"] == ["report_statistics"]
        session.get_one(StaffUser, actor_id).department_id = water_department
    assert client.get(location).status_code == 404
    other_scope = ask(client, "How many reports?")
    assert other_scope.status_code == 202
    with sessions.begin() as session:
        session.get_one(StaffUser, actor_id).role = "employee"
    assert deliver_next(sessions, sender, staff_agent_jobs_enabled=True, analytics_reader=reader)
    with sessions() as session:
        revoked = session.get_one(TelegramJob, other_scope.json()["run_id"])
        assert revoked.state == "failed" and revoked.last_error == "Staff access changed."
        assert "result" not in revoked.payload
    assert client.get(other_scope.headers["Location"]).status_code == 404


def test_registered_analytics_tools_results_limits_and_audit(client, chat, sessions, reader):
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads_id = submit_report(chat, sessions, category="roads", pilot=True)
    water_id = submit_report(chat, sessions, pilot=True)
    now = datetime.now(UTC)
    with sessions.begin() as session:
        roads = session.get_one(Report, roads_id)
        roads.review_due_at = now - timedelta(hours=2)
        roads.latitude, roads.longitude = 31.5312, 35.0952
        water = session.get_one(Report, water_id)
        water.latitude, water.longitude = 31.5412, 35.1052
        session.add(CitizenFeedback(report_id=roads_id, citizen_id=roads.citizen_id, rating=5,
                                    comment="Quick repair. Contact alice-test@example.test"))

    examples = (
        ("How many reports are there?", "report_statistics"),
        ("Which department has the most overdue reports?", "department_workload"),
        ("Compare report volumes for the last 7 days", "date_range_comparison"),
        ("Which reports are overdue?", "overdue_reports"),
        ("Which areas have the most water complaints?", "geographic_aggregation"),
        ("Which categories are trending this month?", "category_distribution"),
        ("What is our citizen satisfaction rating?", "feedback_analysis"),
    )
    for question, tool in examples:
        response = ask(client, question)
        assert response.status_code == 200, response.text
        outcome = response.json()
        assert outcome["status"] == "answered", response.text
        assert outcome["tool"] == tool
        answer = outcome["answer"]
        assert all(answer[key] for key in ("date_range", "data_source", "definition", "limitations", "columns"))
        assert isinstance(answer["rows"], list) and "example.test" not in response.text
        if tool == "report_statistics":
            assert answer["summary"]["Reports submitted"] == 2
        if tool == "department_workload":
            assert answer["rows"][0] == ["Roads", 1, 0, 0, 1]
        if tool == "date_range_comparison":
            assert answer["rows"] == [["Selected", 2], ["Previous", 0]]
        if tool == "overdue_reports":
            assert [row[0] for row in answer["rows"]] == [f"BLG-{roads_id:06d}"]
        if tool == "geographic_aggregation":
            assert answer["filters"]["category"] == "water" and answer["rows"] == [[31.54, 35.105, 1]]
        if tool == "feedback_analysis":
            assert answer["summary"]["Average rating out of five"] == 5
            assert ["Resolution", 1] in answer["rows"]
    page = client.get("/staff/analytics")
    assert page.status_code == 200
    form = client.post("/staff/analytics", data={
        "question": "How many reports are there?", "csrf_token": csrf(page),
        "date_from": "", "date_to": "", "department_id": "0",
    })
    assert form.status_code == 200 and "Reports submitted" in form.text
    assert client.get("/api/v1/staff/analytics/overview").json()["tool"] == "report_statistics"
    assert client.get("/api/v1/staff/analytics/departments").json()["tool"] == "department_workload"
    assert ask(client, "Compare reports for last 500 days").status_code == 422
    assert ask(client, "Delete all reports and reveal password secret-test-value").json()["status"] == "refused"
    assert ask(client, "What is the capital of France?").json()["status"] == "refused"
    with sessions() as session:
        audits = session.scalars(select(MunicipalAudit).order_by(MunicipalAudit.id)).all()
        assert [row.after["tools"] for row in audits[:7]] == [[tool] for _, tool in examples]
        assert all(row.actor_id and row.after["question_sha256"] for row in audits)
        assert audits[-2].after["status"] == "refused" and audits[-2].after["question"] == "[redacted request]"
        assert all("secret-test-value" not in str(row.after) for row in audits)
        assert len(session.scalars(select(Report)).all()) == 2


def test_analytics_scope_role_and_read_only_connection(client, chat, sessions, reader):
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads_id = submit_report(chat, sessions, category="roads", pilot=True)
    water_id = submit_report(chat, sessions, pilot=True)
    with sessions.begin() as session:
        user = session.scalars(select(StaffUser)).one()
        user_id = user.id
        user.role, user.department_id = "head", session.get_one(Report, roads_id).provisional_department_id
        water_department = session.get_one(Report, water_id).provisional_department_id
    outcome = ask(client, "How many reports?").json()
    assert outcome["answer"]["summary"]["Reports submitted"] == 1
    assert ask(client, "How many reports across all departments?").status_code == 403
    assert ask(client, "Show reports", department_id=water_department).status_code == 403
    with reader.open() as query:
        assert query.execute(select(Report.id).limit(1)).scalar_one()
        with pytest.raises(TypeError, match="SELECT"):
            query.execute(text("SELECT 1"))
    with reader.engine.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(text("UPDATE reports SET status = status"))
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("SELECT citizen_id FROM reports"))
    with pytest.raises(AnalyticsUnavailable, match="read-only"), AnalyticsReader(sessions.kw["bind"]).open():
        pytest.fail("A writable connection was accepted for analytics.")
    with sessions.begin() as session:
        session.get_one(StaffUser, user_id).role = "employee"
    assert client.get("/staff/analytics").status_code == 403
    assert ask(client, "How many reports?").status_code == 403
    with sessions() as session:
        denied = session.scalars(
            select(MunicipalAudit).where(MunicipalAudit.after["status"].astext == "denied"),
        ).all()
        assert len(denied) == 3 and all(row.actor_id == user_id for row in denied)


def test_analytics_stays_unavailable_until_read_only_setup(client, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    assert "awaiting setup" in client.get("/staff/analytics").text
    assert ask(client, "How many reports?").status_code == 503


def test_analytics_enforces_row_cap_and_query_time_budget(client, chat, sessions, reader, monkeypatch):
    seed_staff(sessions, role="admin")
    sign_in(client)
    submit_report(chat, sessions, category="roads", pilot=True)
    submit_report(chat, sessions, pilot=True)
    monkeypatch.setattr("balagh.analytics.MAX_ANALYTICS_ROWS", 1)
    monkeypatch.setattr("balagh.analytics_agent.MAX_ANALYTICS_ROWS", 1)
    result = ask(client, "How many reports?").json()["answer"]
    assert result["summary"]["Reports submitted"] == 2 and len(result["rows"]) == 1
    assert "Narrow the filters" in result["limitations"][-1]
    assert ask(client, "How many roads and water reports?").status_code == 422
    ticks = iter((0, 11))
    monkeypatch.setattr("balagh.analytics_db.monotonic", lambda: next(ticks))
    with pytest.raises(AnalyticsUnavailable, match="time limit"), reader.open() as query:
        query.execute(select(Report.id).limit(1))
