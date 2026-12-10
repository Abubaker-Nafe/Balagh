import csv
from datetime import UTC, datetime, timedelta
from io import BytesIO, StringIO

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from balagh.models import Report, ReportEvent, StaffUser
from test_staff import seed_staff, sign_in
from test_triage import submit_report


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"pilot_workflow_enabled": True})


def pdf_text(response):
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "attachment" in response.headers["content-disposition"]
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages)


def test_management_measures_working_time_compliance_and_scoped_export(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads_id = submit_report(chat, sessions, category="roads", pilot=True)
    rejected_id = submit_report(chat, sessions, category="roads", pilot=True)
    water_id = submit_report(chat, sessions, pilot=True)
    received = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    with sessions.begin() as session:
        staff = session.scalars(select(StaffUser)).one()
        actor_id = staff.id
        roads = session.get_one(Report, roads_id)
        roads.department_id = roads.provisional_department_id
        roads_department = roads.department_id
        roads.created_at = received
        roads.description = "=synthetic formula-like report"
        roads.status = "closed"
        roads.closure_type = "verified"
        roads.status_changed_at = roads.closed_at = received + timedelta(hours=26)
        roads.review_due_at = received + timedelta(hours=20)
        roads.resolution_due_at = received + timedelta(hours=24)
        for hour, status, action, closure in (
            (1, "under_review", "status_changed", None),
            (2, "needs_information", "info_requested", None),
            (12, "submitted", "info_provided", None),
            (15, "accepted", "status_changed", None),
            (22, "resolved", "resolution_submitted", None),
            (26, "closed", "status_changed", "verified"),
        ):
            session.add(ReportEvent(
                report_id=roads_id, actor_id=actor_id, new_status=status, action=action,
                created_at=received + timedelta(hours=hour), closure_type=closure,
                reason="Synthetic repair note" if status == "resolved" else None,
            ))
        rejected = session.get_one(Report, rejected_id)
        rejected.created_at = received
        rejected.status = "rejected"
        rejected.review_due_at = None
        session.add(ReportEvent(report_id=rejected.id, actor_id=actor_id, action="status_changed",
                                new_status="rejected", created_at=received + timedelta(hours=9)))
        water = session.get_one(Report, water_id)
        water.description = "Synthetic water queue marker"
        water_department = water.provisional_department_id

    query = f"date_from={received.date()}&date_to={received.date()}&category=roads"
    page = client.get(f"/staff/workload?{query}")
    assert page.status_code == 200
    for expected in ("7.0 h average", "7.0 h median · 2 measured", "11.0 h average", "100.0% (1/1)", "0.0% (0/1)"):
        assert expected in page.text
    assert "This week" in page.text and "This month" in page.text
    downloaded = client.get(f"/staff/workload.csv?{query}&status=closed")
    assert downloaded.status_code == 200 and downloaded.headers["cache-control"] == "no-store"
    [row] = list(csv.DictReader(StringIO(downloaded.content.decode("utf-8-sig"))))
    assert row["Reference"] == f"BLG-{roads_id:06d}"
    assert row["Confirmed description"] == "'=synthetic formula-like report"
    assert all("citizen" not in field.lower() for field in row)
    assert "100.0% (1/1)" in pdf_text(client.get(f"/staff/workload.pdf?{query}"))
    detail_pdf = pdf_text(client.get(f"/staff/reports/{roads_id}/summary.pdf"))
    assert f"BLG-{roads_id:06d}" in detail_pdf and "Synthetic repair note" in detail_pdf

    with sessions.begin() as session:
        staff = session.get_one(StaffUser, actor_id)
        staff.role, staff.department_id = "head", roads_department
    assert client.get(f"/staff/workload.csv?department_id={water_department}").status_code == 403
    assert "Synthetic water queue marker" not in client.get("/staff/workload.csv").text
    assert client.get(f"/staff/reports/{water_id}/summary.pdf").status_code == 404
    with sessions.begin() as session:
        session.get_one(StaffUser, actor_id).role = "employee"
    assert client.get("/staff/workload").status_code == 403
    assert client.get("/staff/workload.pdf").status_code == 403
    assert client.get(f"/staff/reports/{roads_id}/summary.pdf").status_code == 403
