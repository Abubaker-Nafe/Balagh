# Prove department and employee visibility, scoped media/actions, and municipal account management.
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from balagh.__main__ import seed_admin
from balagh.models import (
    Department,
    MunicipalAudit,
    Municipality,
    Report,
    ReportEvent,
    StaffUser,
)
from balagh.staff import password_hasher
from balagh.web import create_app
from test_staff import PASSWORD, csrf, seed_staff, sign_in
from test_triage import finish_photo, submit_report


@pytest.mark.parametrize(
    ("role", "heading"), [("head", "Department queue"), ("employee", "Assigned reports")]
)
def test_roads_staff_queue_has_only_its_department_card(chat, client, sessions, role, heading):
    seed_staff(sessions, role=role)
    water = submit_report(chat, sessions, "Water report outside Roads")
    rerouted = submit_report(chat, sessions, "Report rerouted to Roads")
    with sessions.begin() as session:
        staff = session.scalars(select(StaffUser)).one()
        staff_id = staff.id
        staff.department_id = session.scalar(
            select(Department.id).where(Department.code == "roads")
        )
    sign_in(client)
    queue = client.get("/staff")
    assert queue.status_code == 200 and heading in queue.text
    assert 'id="roads-heading">Roads<' in queue.text
    assert 'id="water-heading"' not in queue.text
    assert 'href="/staff?category=water"' not in queue.text
    assert "No active reports in this view." in queue.text

    with sessions.begin() as session:
        staff = session.get_one(StaffUser, staff_id)
        report = session.get_one(Report, rerouted)
        report.department_id = staff.department_id
        report.assignee_id = staff_id if role == "employee" else None
    queue = client.get("/staff?category=water")
    assert "Report rerouted to Roads" in queue.text
    assert "Water report outside Roads" not in queue.text
    assert 'id="water-heading"' not in queue.text
    assert client.get(f"/staff/reports/{water}").status_code == 404


def test_department_admin_keeps_routing_codes_and_rejects_foreign_updates(
    client, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    token = csrf(client.get("/staff/departments"))
    form = {"csrf_token": token, "code": "parks", "name": "Parks"}
    assert (
        client.post("/staff/departments", data=form, follow_redirects=False).status_code
        == 303
    )
    assert client.post("/staff/departments", data=form).status_code == 409
    with sessions.begin() as session:
        department_id = session.scalar(
            select(Department.id).where(Department.code == "parks")
        )
        session.add(Municipality(id="outside", name="Outside"))
        session.flush()
        foreign = Department(
            municipality_id="outside", code="parks", name="Foreign Parks"
        )
        session.add(foreign)
        session.flush()
        foreign_id = foreign.id
    change = {"csrf_token": token, "name": "Green spaces"}
    assert (
        client.post(f"/staff/departments/{foreign_id}", data=change).status_code == 422
    )
    assert (
        client.post(
            f"/staff/departments/{department_id}", data=change, follow_redirects=False
        ).status_code
        == 303
    )
    assert "Green spaces" in client.get("/staff/departments").text
    assert "Foreign Parks" not in client.get("/staff/departments").text
    with sessions.begin() as session:
        assert session.get_one(Department, department_id).code == "parks"
        assert session.get_one(Department, foreign_id).name == "Foreign Parks"
        session.scalars(select(StaffUser)).one().role = "reviewer"
    assert client.post("/staff/departments", data=form).status_code == 403


def test_admin_creates_and_revokes_staff_and_blocks_citizen(
    chat, client, sessions, settings
):
    seed_admin(
        settings.model_copy(
            update={
                "pilot_admin_username": "reviewer",
                "pilot_admin_password": settings.staff_session_secret,
            }
        )
    )
    token = csrf(client.get("/staff/login"))
    assert (
        client.post(
            "/staff/login",
            data={
                "username": "reviewer",
                "csrf_token": token,
                "password": settings.staff_session_secret.get_secret_value(),
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    chat.submit()
    with sessions() as session:
        department_id = session.scalar(
            select(Department.id).where(Department.code == "water")
        )
    page = client.get("/staff/accounts")
    assert page.status_code == 200
    token = csrf(page)
    membership = {
        "role": "employee",
        "department_id": department_id,
        "csrf_token": token,
    }
    assert (
        client.post(
            "/staff/accounts",
            data={
                **membership,
                "username": "fixture-employee",
                "password": PASSWORD,
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    with sessions() as session:
        target = session.scalar(
            select(StaffUser).where(StaffUser.username == "fixture-employee")
        )
        employee_id = target.id
        assert target.password_hash != PASSWORD
        user_id = chat.message(text="/start")["message"]["from"]["id"]
    with TestClient(create_app(settings)) as employee:
        login_token = csrf(employee.get("/staff/login"))
        assert (
            employee.post(
                "/staff/login",
                data={
                    "username": "fixture-employee",
                    "password": PASSWORD,
                    "csrf_token": login_token,
                },
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert employee.get("/staff").status_code == 200
        assert employee.get("/staff/accounts").status_code == 403
        assert (
            client.post(
                f"/staff/accounts/{employee_id}",
                data={**membership, "active": "false"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert (
            employee.get("/staff", follow_redirects=False).headers["location"]
            == "/staff/login"
        )
    assert (
        client.post(
            f"/staff/citizens/{user_id}/access",
            data={"csrf_token": token, "blocked": "true"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    with sessions() as session:
        entries = session.scalars(
            select(MunicipalAudit).order_by(MunicipalAudit.id)
        ).all()
        assert [event.action for event in entries] == [
            "staff_created",
            "staff_changed",
            "citizen_access_changed",
        ]
        assert entries[1].after["active"] is False
        assert all(PASSWORD not in str(event.after) for event in entries)


def test_staff_queues_attachments_and_actions_are_scoped(chat, client, sessions):
    water = submit_report(chat, sessions, "Private water report", photo=True)
    roads = submit_report(chat, sessions, "Private roads report", category="roads")
    colleague = submit_report(chat, sessions, "Colleague water report")
    foreign = submit_report(chat, sessions, "Other municipality report")
    finish_photo(sessions, water, "Synthetic fixture")
    with sessions.begin() as session:
        water_dept = session.scalar(
            select(Department.id).where(Department.code == "water")
        )
        roads_dept = session.scalar(
            select(Department.id).where(Department.code == "roads")
        )
        session.add(Municipality(id="outside", name="Other municipality"))
        session.flush()
        session.get_one(Report, foreign).municipality_id = "outside"
        staff = StaffUser(
            username="reviewer",
            municipality_id="demo",
            password_hash=password_hasher.hash(PASSWORD),
            role="head",
            department_id=water_dept,
        )
        employee = StaffUser(
            username="worker",
            municipality_id="demo",
            password_hash=staff.password_hash,
            role="employee",
            department_id=water_dept,
        )
        session.add_all([staff, employee])
        session.flush()
        staff_id, employee_id = staff.id, employee.id

    sign_in(client)
    path = f"/staff/reports/{water}"
    queue = client.get("/staff").text
    assert "Private water report" in queue and "Colleague water report" in queue
    assert (
        "Private roads report" not in queue and "Other municipality report" not in queue
    )
    assert client.get(f"/staff/reports/{roads}").status_code == 404
    assert client.get(f"{path}/photo").status_code == 200
    token = csrf(client.get(path))
    route = {"department_id": roads_dept, "version": 1, "csrf_token": token}
    assert client.post(f"{path}/route", data=route).status_code == 403
    assert client.post(
        f"/staff/reports/{roads}/route", data={**route, "department_id": water_dept},
    ).status_code == 403
    assert (
        client.post(
            f"{path}/route",
            data={**route, "department_id": water_dept},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert (
        client.post(
            f"{path}/assign",
            data={
                "assignee_id": employee_id,
                "version": 2,
                "reason": "Inspect leak",
                "csrf_token": token,
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    with sessions.begin() as session:
        event = session.scalar(
            select(ReportEvent).where(ReportEvent.action == "assigned")
        )
        assert (event.actor_id, event.new_assignee_id, event.reason) == (
            staff_id,
            employee_id,
            "Inspect leak",
        )
        staff = session.get_one(StaffUser, staff_id)
        staff.role, staff.department_id, staff.username = "employee", water_dept, "head"
        colleague_report = session.get_one(Report, colleague)
        colleague_report.department_id, colleague_report.assignee_id = water_dept, staff_id
        session.flush()
        session.get_one(StaffUser, employee_id).username = "reviewer"
    sign_in(client)
    assert "Private water report" in client.get("/staff").text
    assert "Colleague water report" not in client.get("/staff").text
    assert "Audit history" not in client.get(path).text
    token = csrf(client.get(path))
    assert (
        client.post(
            f"{path}/assign",
            data={
                "assignee_id": staff_id,
                "version": 3,
                "reason": "Private synthetic assignment reason",
                "csrf_token": token,
            },
        ).status_code
        == 403
    )
    assert client.get("/staff/audit").status_code == 403
    with sessions() as session:
        audit = session.scalars(
            select(MunicipalAudit).where(MunicipalAudit.action == "report_assignment_denied")
        ).one()
        report = session.get_one(Report, water)
        assert audit.municipality_id == "demo"
        assert (audit.actor_id, audit.subject_id) == (employee_id, water)
        assert audit.before == audit.after == {}
        assert (report.assignee_id, report.version) == (employee_id, 3)
    status = {"status": "in_progress", "status_version": 1, "csrf_token": token}
    assert (
        client.post(f"/staff/reports/{colleague}/status", data=status).status_code
        == 403
    )
    assert (
        client.post(f"{path}/status", data={**status, "status": "closed"}).status_code
        == 403
    )
    assert (
        client.post(f"{path}/status", data=status, follow_redirects=False).status_code
        == 303
    )
    with sessions.begin() as session:
        session.get_one(StaffUser, employee_id).role = "admin"
    queue = client.get("/staff").text
    assert "Private roads report" in queue and "Other municipality report" not in queue
    assert 'id="roads-heading"' in queue and 'id="water-heading"' in queue
    assert client.get(f"/staff/reports/{foreign}").status_code == 404
    audit_view = client.get("/staff/audit")
    assert audit_view.status_code == 200
    assert "Report assignment denied" in audit_view.text
    assert f"Assignment request · BLG-{water:06d}" in audit_view.text
    assert "Private synthetic assignment reason" not in audit_view.text
