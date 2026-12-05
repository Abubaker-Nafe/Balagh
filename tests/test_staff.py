import re

import pytest
from sqlalchemy import select

from balagh.models import (
    DEMO_MUNICIPALITY,
    Department,
    Municipality,
    Report,
    ReportEvent,
    StaffUser,
)
from balagh.staff import password_hasher

PASSWORD = "phase-one-fixture-password"


def seed_staff(sessions, role="reviewer", municipality=DEMO_MUNICIPALITY):
    with sessions.begin() as session:
        if municipality != DEMO_MUNICIPALITY:
            session.add(Municipality(id=municipality, name="Other municipality"))
            session.flush()
        session.add(
            StaffUser(
                username="reviewer",
                password_hash=password_hasher.hash(PASSWORD),
                role=role,
                municipality_id=municipality,
            )
        )


def csrf(response):
    match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', response.text)
    assert match, response.text
    return match.group(1)


def sign_in(client):
    token = csrf(client.get("/staff/login"))
    credentials = {"username": "reviewer", "password": PASSWORD, "csrf_token": token}
    assert (
        client.post(
            "/staff/login", data=credentials, follow_redirects=False
        ).status_code
        == 303
    )


def routing_target(sessions):
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        department = session.scalars(
            select(Department).where(Department.code == "roads")
        ).one()
        return report.id, report.department_id, department.id


def test_reviewer_corrects_department_and_can_read_the_saved_audit(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    chat.submit()
    report_id, initial_department_id, department_id = routing_target(sessions)
    detail_url = f"/staff/reports/{report_id}"
    queue = client.get("/staff")
    assert queue.status_code == 200 and "BLG-" in queue.text and "Water" in queue.text
    report = client.get(detail_url)
    assert report.status_code == 200
    assert "31.531100, 35.095000" in report.text
    assert "Pending" in report.text
    assert "Assigned to Water by category" in report.text
    route = {"csrf_token": csrf(report), "version": 1, "department_id": department_id}
    assert (
        client.post(
            f"{detail_url}/route", data=route, follow_redirects=False
        ).status_code
        == 303
    )
    refreshed = client.get(detail_url)
    assert refreshed.status_code == 200
    assert "Water → Roads" in refreshed.text
    assert "by reviewer" in refreshed.text
    assert refreshed.headers["cache-control"] == "no-store"
    with sessions() as session:
        saved = session.get(Report, report_id)
        event = session.scalars(
            select(ReportEvent).where(ReportEvent.action == "routed")
        ).one()
        assert saved.department_id == department_id
        assert event.previous_department_id == initial_department_id
        assert event.new_department_id == department_id
        assert event.created_at is not None
        assert session.get(StaffUser, event.actor_id).username == "reviewer"


def test_staff_queue_filters_roads_and_water_reports(chat, client, sessions):
    seed_staff(sessions)
    sign_in(client)
    chat.submit("roads")
    chat.submit("water")
    with sessions() as session:
        reports = session.execute(
            select(Report, Department.code).join(
                Department, Report.department_id == Department.id
            )
        ).all()
        assert {report.category: code for report, code in reports} == {
            "roads": "roads",
            "water": "water",
        }
        references = {report.category: report.reference for report, _ in reports}
    all_reports = client.get("/staff")
    roads = client.get("/staff", params={"category": "roads"})
    water = client.get("/staff", params={"category": "water"})
    assert all_reports.status_code == roads.status_code == water.status_code == 200
    assert all(reference in all_reports.text for reference in references.values())
    assert references["roads"] in roads.text and references["water"] not in roads.text
    assert references["water"] in water.text and references["roads"] not in water.text
    assert 'href="/staff?category=water" aria-current="page"' in water.text
    assert client.get("/staff", params={"category": "unknown"}).status_code == 422


@pytest.mark.parametrize(
    ("role", "municipality", "status"),
    [(None, "demo", 401), ("viewer", "demo", 403), ("reviewer", "other", 403)],
)
def test_anonymous_and_out_of_scope_staff_cannot_read_or_route(
    chat, client, sessions, role, municipality, status
):
    chat.submit()
    report_id, initial_department_id, department_id = routing_target(sessions)
    if role:
        seed_staff(sessions, role=role, municipality=municipality)
        sign_in(client)
    assert client.get("/staff").status_code == status
    assert client.get("/staff", params={"category": "water"}).status_code == status
    assert client.get(f"/staff/reports/{report_id}").status_code == status
    assert (
        client.post(
            f"/staff/reports/{report_id}/route",
            data={
                "csrf_token": "invalid",
                "version": 1,
                "department_id": department_id,
            },
        ).status_code
        == status
    )
    with sessions() as session:
        assert session.get(Report, report_id).department_id == initial_department_id
        assert (
            session.scalar(select(ReportEvent).where(ReportEvent.action == "routed"))
            is None
        )


def test_routing_rejects_another_municipality_a_stale_form_and_missing_csrf(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    chat.submit()
    report_id, _, department_id = routing_target(sessions)
    with sessions.begin() as session:
        session.add(Municipality(id="other", name="Other municipality"))
        session.flush()
        other = Department(municipality_id="other", code="roads", name="Other roads")
        session.add(other)
        session.flush()
        foreign_department = other.id

    path = f"/staff/reports/{report_id}"
    token = csrf(client.get(path))
    data = {"department_id": department_id, "version": 1, "csrf_token": token}
    assert (
        client.post(f"{path}/route", data={**data, "csrf_token": "invalid"}).status_code
        == 403
    )
    assert (
        client.post(
            f"{path}/route", data={**data, "department_id": foreign_department}
        ).status_code
        == 422
    )
    assert (
        client.post(f"{path}/route", data=data, follow_redirects=False).status_code
        == 303
    )
    assert client.post(f"{path}/route", data=data).status_code == 409
    with sessions() as session:
        assert session.scalars(
            select(ReportEvent).where(ReportEvent.action == "routed")
        ).one()
