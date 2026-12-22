# Verify legacy report status changes, history filters and status form validation.
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from balagh.models import Municipality, Report, ReportEvent, StaffUser
from test_staff import csrf, seed_staff, sign_in
from test_triage import FixtureEvidence, run_worker, submit_report


def test_status_changes_move_reports_between_queue_and_history(chat, client, sessions):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(
        chat, sessions, description="Water is leaking from a pipe."
    )
    path = f"/staff/reports/{report_id}"
    reference = f"BLG-{report_id:06d}"
    form = {
        "csrf_token": csrf(client.get(path)),
        "status_version": 1,
        "status": "in_progress",
    }

    assert 'class="status-chip report-status-open">Open' in client.get(path).text
    assert client.post(f"{path}/status", data=form).status_code == 200
    assert (
        client.post(f"{path}/status", data={**form, "status": "closed"}).status_code
        == 409
    )
    queue = client.get("/staff")
    assert reference in queue.text
    assert 'class="progress-count">1 in progress' in queue.text
    assert 'class="open-count">0 open' in queue.text

    closed = {**form, "status_version": 2, "status": "closed"}
    assert (
        client.post(f"{path}/status", data=closed, follow_redirects=False).status_code
        == 303
    )
    assert reference not in client.get("/staff").text
    assert reference in client.get("/staff/history").text
    assert "In progress → Closed" in client.get(path).text
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert report.closed_at >= report.created_at
        assert report.repaired_at is None

    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    page = client.get(path)
    assert "Outdated" in page.text
    assert "Apply suggestion" not in page.text
    assert "Awaiting review" in page.text

    opened = {**form, "status_version": 3, "status": "open"}
    assert (
        client.post(f"{path}/status", data=opened, follow_redirects=False).status_code
        == 303
    )
    assert (
        client.post(
            f"{path}/status",
            data={**opened, "status_version": 4},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert reference in client.get("/staff").text
    assert reference not in client.get("/staff/history").text
    assert "Closed → Open" in client.get(path).text
    with sessions() as session:
        events = session.scalars(
            select(ReportEvent)
            .where(
                ReportEvent.report_id == report_id,
                ReportEvent.action == "status_changed",
            )
            .order_by(ReportEvent.id)
        ).all()
        assert [(event.previous_status, event.new_status) for event in events] == [
            ("open", "in_progress"),
            ("in_progress", "closed"),
            ("closed", "open"),
        ]
        assert all(
            session.get_one(StaffUser, event.actor_id).username == "reviewer"
            for event in events
        )
        report = session.get_one(Report, report_id)
        assert (
            report.status,
            report.closed_at,
            report.status_version,
            report.version,
        ) == ("open", None, 4, 3)


def test_history_filters_closed_dates_category_literal_description_and_scope(
    chat, client, sessions
):
    seed_staff(sessions)
    matching = submit_report(
        chat, sessions, "Road damage by the Cedar tunnel 50%_grate.", category="roads"
    )
    next_day = submit_report(
        chat, sessions, "Water leak by the Cedar tunnel 50XXgrate."
    )
    active = submit_report(
        chat, sessions, "Pothole below the Cedar tunnel 50%_grate.", category="roads"
    )
    other = submit_report(
        chat, sessions, "Road damage by the Cedar tunnel 50%_grate.", category="roads"
    )
    midnight = datetime(2026, 12, 4, tzinfo=UTC)
    with sessions.begin() as session:
        session.add(Municipality(id="other", name="Other municipality"))
        session.flush()
        for report_id, closure in (
            (matching, midnight - timedelta(microseconds=1)),
            (next_day, midnight),
            (other, midnight - timedelta(hours=1)),
        ):
            report = session.get_one(Report, report_id)
            report.created_at = midnight - timedelta(days=2)
            report.status = "closed"
            report.closed_at = closure
        foreign = session.get_one(Report, other)
        foreign.municipality_id = "other"
        foreign.department_id = None

    path = "/staff/history?date_from=2026-12-03&date_to=2026-12-03&category=roads&description=TUNNEL"
    assert (
        client.get(path, follow_redirects=False).headers["location"] == "/staff/login"
    )
    assert sign_in(client).headers["location"] == path

    def references(response):
        assert response.status_code == 200
        return [
            report_id
            for report_id in (matching, next_day, active, other)
            if f"BLG-{report_id:06d}" in response.text
        ]

    assert references(client.get(path)) == [matching]
    assert references(client.get("/staff/history")) == [matching, next_day]
    assert references(
        client.get("/staff/history", params={"date_from": "2026-12-04"})
    ) == [next_day]
    assert references(client.get("/staff/history", params={"category": "water"})) == [
        next_day
    ]
    assert references(
        client.get("/staff/history", params={"description": "50%_grate"})
    ) == [matching]
    blank = {"category": "", "description": "", "date_from": "", "date_to": ""}
    assert references(client.get("/staff/history", params=blank)) == [
        matching,
        next_day,
    ]
    invalid = client.get("/staff/history?date_from=2026-12-06&date_to=2026-12-05")
    assert invalid.status_code == 422 and "end date must be on or after" in invalid.text

    foreign = client.post(
        f"/staff/reports/{other}/status",
        data={
            "status": "open",
            "status_version": 1,
            "csrf_token": csrf(client.get(path)),
        },
    )
    assert foreign.status_code == 404


def test_status_form_validation_keeps_the_report_open(chat, client, sessions):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    path = f"/staff/reports/{report_id}"
    form = {
        "csrf_token": csrf(client.get(path)),
        "status_version": 1,
        "status": "closed",
    }
    assert (
        client.post(
            f"{path}/status", data={**form, "csrf_token": "invalid"}
        ).status_code
        == 403
    )
    assert (
        client.post(f"{path}/status", data={**form, "status": "unknown"}).status_code
        == 422
    )
    with sessions() as session:
        assert session.get_one(Report, report_id).status == "open"
        assert (
            session.scalar(
                select(ReportEvent).where(ReportEvent.action == "status_changed")
            )
            is None
        )
