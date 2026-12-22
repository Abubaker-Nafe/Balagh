# Test staff sign-in/revocation, report queue layout/scope and routing controls.
import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from balagh.models import (
    DEMO_MUNICIPALITY,
    Department,
    Municipality,
    Report,
    ReportEvent,
    StaffSession,
    StaffUser,
)
from balagh.staff import password_hasher

PASSWORD = "phase-one-fixture-password"


# Create a synthetic staff identity with the selected municipal role for authorization tests.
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


# Use the normal login form and its CSRF token to establish an authenticated fixture session.
def sign_in(client):
    token = csrf(client.get("/staff/login"))
    credentials = {"username": "reviewer", "password": PASSWORD, "csrf_token": token}
    response = client.post("/staff/login", data=credentials, follow_redirects=False)
    assert response.status_code == 303
    return response


def test_logout_revokes_a_previously_issued_staff_cookie(client, sessions):
    seed_staff(sessions)
    sign_in(client)
    issued_cookie = client.cookies.get("balagh_staff")
    logout = client.post(
        "/staff/logout",
        data={"csrf_token": csrf(client.get("/staff"))},
        follow_redirects=False,
    )
    assert logout.status_code == 303
    client.cookies.set("balagh_staff", issued_cookie)
    queue = client.get("/staff", follow_redirects=False)
    assert queue.status_code == 303 and queue.headers["location"] == "/staff/login"
    with sessions() as session:
        audit = session.scalars(select(StaffSession)).one()
        assert len(audit.token_hash) == 64 and audit.revoked_at is not None


def test_server_side_session_expiry_requires_staff_to_sign_in_again(client, sessions):
    seed_staff(sessions)
    sign_in(client)
    with sessions.begin() as session:
        issued = session.scalars(select(StaffSession)).one()
        issued.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    response = client.get("/staff", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/staff/login"


def test_deactivated_staff_cannot_sign_in_or_reuse_their_session(client, sessions):
    seed_staff(sessions)
    sign_in(client)
    with sessions.begin() as session:
        session.scalars(select(StaffUser)).one().active = False
    assert client.get("/staff", follow_redirects=False).status_code == 403
    form = {"username": "reviewer", "password": PASSWORD, "csrf_token": csrf(client.get("/staff/login"))}
    assert client.post("/staff/login", data=form).status_code == 401
    with sessions() as session:
        assert session.scalars(select(StaffSession)).one().revoked_at is not None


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
    assert "Provisional department" in queue.text
    assert "Provisional routing to Water by category" in report.text
    assert initial_department_id is None
    route = {"csrf_token": csrf(report), "version": 1, "department_id": department_id}
    assert (
        client.post(
            f"{detail_url}/route", data=route, follow_redirects=False
        ).status_code
        == 303
    )
    refreshed = client.get(detail_url)
    assert refreshed.status_code == 200
    assert "Unassigned → Roads" in refreshed.text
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
    with sessions.begin() as session:
        reports = session.execute(
            select(Report, Department.code).join(
                Department, Report.provisional_department_id == Department.id
            )
        ).all()
        assert {report.category: code for report, code in reports} == {
            "roads": "roads",
            "water": "water",
        }
        references = {report.category: report.reference for report, _ in reports}
        by_category = {report.category: report for report, _ in reports}
        water_report = by_category["water"]
        water_report.department_id = by_category["roads"].provisional_department_id
        water_report.status = "in_progress"
    all_reports = client.get("/staff")
    roads = client.get("/staff", params={"category": "roads"})
    water = client.get("/staff", params={"category": "water"})
    assert all_reports.status_code == roads.status_code == water.status_code == 200
    assert all(reference in all_reports.text for reference in references.values())
    for category, count in [("roads", 1), ("water", 0)]:
        card = all_reports.text.split(f'id="{category}"', 1)[1].split("</section>", 1)[
            0
        ]
        assert references[category] in card
        assert f'class="open-count">{count} open' in card
        assert f'class="progress-count">{int(category == "water")} in progress' in card
    assert references["roads"] in roads.text and references["water"] not in roads.text
    assert references["water"] in water.text and references["roads"] not in water.text
    assert 'href="/staff?category=water" aria-current="page"' in water.text
    assert client.get("/staff", params={"category": "unknown"}).status_code == 422


def test_queue_pages_preserve_card_counts_and_category_scope(chat, client, sessions, monkeypatch):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("roads")
    chat.submit("roads")
    chat.submit("water")
    monkeypatch.setattr("balagh.staff.QUEUE_PAGE_SIZE", 1)
    index = client.get("/staff")
    assert index.status_code == 200
    assert "2 open" in index.text and "<dd>3</dd>" in index.text
    assert "View all Roads reports" in index.text
    assert "BLG-000001" not in index.text and "BLG-000002" in index.text and "BLG-000003" in index.text
    first = client.get("/staff?category=roads")
    second = client.get("/staff?category=roads&page=2")
    assert "Page 1 of 2" in first.text and "Page 2 of 2" in second.text
    assert "BLG-000002" in first.text and "BLG-000001" in second.text
    assert all("2 open" in response.text and "BLG-000003" not in response.text for response in (first, second))
    with sessions.begin() as session:
        reviewer = session.scalars(select(StaffUser)).one()
        reviewer.role = "head"
        reviewer.department_id = session.scalar(select(Department.id).where(Department.code == "roads"))
    head = client.get("/staff?page=2")
    assert "Page 2 of 2" in head.text and "2 open" in head.text
    assert "BLG-000001" in head.text and "BLG-000003" not in head.text
    assert 'id="water-heading"' not in head.text


@pytest.mark.parametrize("page", ["queue", "report"])
def test_guest_sign_in_returns_to_the_requested_staff_page(
    chat, client, sessions, page
):
    seed_staff(sessions)
    chat.submit()
    report_id, _, _ = routing_target(sessions)
    path = "/staff?category=water" if page == "queue" else f"/staff/reports/{report_id}"

    login = client.get(path)
    assert login.history[0].status_code == 303
    assert login.url.path == "/staff/login" and login.status_code == 200
    assert sign_in(client).headers["location"] == path

    resumed = client.get(path)
    assert resumed.status_code == 200 and f"BLG-{report_id:06d}" in resumed.text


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
    pages = [
        "/staff",
        "/staff?category=water",
        "/staff/history",
        f"/staff/reports/{report_id}",
    ]
    for page in pages:
        response = client.get(page, follow_redirects=False)
        assert response.status_code == (303 if role is None else status)
        if role is None:
            assert response.headers["location"] == "/staff/login"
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
    assert (
        client.post(
            f"/staff/reports/{report_id}/status",
            data={"csrf_token": "invalid", "status_version": 1, "status": "closed"},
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
