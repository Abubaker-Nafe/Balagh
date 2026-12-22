# Check filtered management counts, timing/compliance measures, maps, CSV/PDF exports and audit scope.
import csv
import json
import re
from datetime import UTC, datetime, timedelta
from io import BytesIO, StringIO

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from balagh.media_progress import finish_media_attempt, start_media_attempt
from balagh.models import (
    CitizenFeedback,
    MunicipalAudit,
    Report,
    ReportEvent,
    StaffUser,
    TelegramJob,
)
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


def test_workload_operating_metrics_maps_and_audit_enforce_report_scope(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads_id = submit_report(chat, sessions, category="roads", pilot=True)
    water_id = submit_report(chat, sessions, pilot=True)
    now = datetime.now(UTC)
    with sessions.begin() as session:
        staff = session.scalars(select(StaffUser)).one()
        actor_id = staff.id
        roads, water = session.get_one(Report, roads_id), session.get_one(Report, water_id)
        roads_department, water_department = roads.provisional_department_id, water.provisional_department_id
        roads.latitude, roads.longitude = 31.5311, 35.0951
        water.latitude, water.longitude = 31.5314, 35.0954
        session.add_all([
            ReportEvent(report_id=roads_id, actor_id=actor_id, action="routed", new_department_id=roads_department),
            ReportEvent(report_id=roads_id, actor_id=actor_id, action="triage_accepted",
                        previous_department_id=water_department, new_department_id=roads_department),
            ReportEvent(report_id=roads_id, action="info_provided", actor_citizen_id=roads.citizen_id,
                        reason="PRIVATE TEST CONTACT", previous_status="needs_information", new_status="submitted"),
            ReportEvent(report_id=water_id, actor_id=actor_id, action="triage_dismissed"),
            MunicipalAudit(municipality_id=staff.municipality_id, actor_id=actor_id, action="category_updated",
                           subject_id=1, before={}, after={"private_setting": "PRIVATE TEST CONFIG"}),
            CitizenFeedback(report_id=roads_id, citizen_id=roads.citizen_id, rating=5, comment="Quick repair. PRIVATE TEST CONTACT"),
            CitizenFeedback(report_id=water_id, citizen_id=water.citizen_id, rating=1, comment="Delay."),
        ])
        job = session.scalar(select(TelegramJob).where(TelegramJob.report_id == roads_id, TelegramJob.kind == "triage"))
        job.state = "sent"
        job.payload = {"triage_progress": {"stages": {
            "evidence": {
                "state": "succeeded", "started_at": now.isoformat(), "finished_at": (now + timedelta(seconds=2)).isoformat(),
            },
            "priority": {
                "state": "failed", "started_at": now.isoformat(), "finished_at": (now + timedelta(seconds=1)).isoformat(),
            },
        }}}
        voice = TelegramJob(
            event_key="management-fixture-asr", kind="transcribe",
            payload={"draft_id": roads.draft_id.hex}, state="sent", attempts=1,
        )
        start_media_attempt(voice, now, "Fixture", "transcription")
        finish_media_attempt(voice, now + timedelta(seconds=3), "succeeded")
        photo = TelegramJob(
            event_key="management-fixture-vision", kind="observe_photo", report_id=water_id,
            payload={"position": 1}, state="sent", attempts=1,
        )
        start_media_attempt(photo, now, "Fixture", "vision")
        finish_media_attempt(photo, now + timedelta(seconds=4), "retrying")
        photo.attempts += 1
        start_media_attempt(photo, now + timedelta(seconds=5), "Fixture", "vision")
        finish_media_attempt(photo, now + timedelta(seconds=11), "succeeded")
        session.add_all([voice, photo])
    page = client.get("/staff/workload")
    assert page.status_code == 200
    for expected in ("50.0% (1/2) changed", "3.00 / 5", "Evidence extraction", "2.00 s", "1 applied", "1 dismissed"):
        assert expected in page.text
    assert "4 report jobs" in page.text
    assert ("<td>Voice transcription</td><td>1</td><td>0</td>"
            "<td>0.0% (0/1)</td><td>3.00 s</td>") in page.text
    assert ("<td>Photo observation</td><td>2</td><td>0</td>"
            "<td>50.0% (1/2)</td><td>5.00 s</td>") in page.text
    assert "PRIVATE TEST" not in page.text
    mapa = client.get("/staff/map")
    assert mapa.status_code == 200
    data = json.loads(re.search(r'id="report-map-data">(.*?)</script>', mapa.text, re.DOTALL)[1])
    assert {pin["id"] for pin in data["pins"]} == {roads_id, water_id}
    assert data["hotspots"] == [{"south": 31.53, "west": 35.095, "reports": 2}]
    assert not data["tiles"]["url"]
    assert client.get("/static/vendor/leaflet/leaflet.js").status_code == 200
    assert client.get("/api/v1/reports/export.csv?category=roads").status_code == 200
    assert client.get(f"/api/v1/reports/{roads_id}/pdf").status_code == 200
    assert client.get("/staff/audit?report_id=").status_code == 200
    admin_events = client.get("/api/v1/admin/audit-logs").json()["events"]
    assert {row["source"] for row in admin_events} == {"report", "configuration"}
    assert all("PRIVATE TEST" not in str(row) for row in admin_events)

    with sessions.begin() as session:
        staff = session.get_one(StaffUser, actor_id)
        staff.role, staff.department_id = "head", roads_department
    map_response = client.get("/staff/map")
    data = json.loads(re.search(r'id="report-map-data">(.*?)</script>', map_response.text, re.DOTALL)[1])
    assert [pin["id"] for pin in data["pins"]] == [roads_id]
    assert data["hotspots"][0]["reports"] == 1
    assert client.get(f"/staff/map?department_id={water_department}").status_code == 403
    page = client.get("/staff/workload")
    assert "5.00 / 5 from 1 responses" in page.text and "0 dismissed" in page.text
    assert "2 report jobs" in page.text and "Voice transcription" in page.text
    assert "<td>Photo observation</td>" not in page.text
    exported = client.get("/staff/audit.csv")
    assert exported.status_code == 200
    assert f"BLG-{roads_id:06d}" in exported.text and f"BLG-{water_id:06d}" not in exported.text
    assert "PRIVATE TEST" not in exported.text
    assert client.get(f"/api/v1/staff/audit?report_id={water_id}").status_code == 404
    assert client.get("/api/v1/admin/audit-logs").status_code == 403
    with sessions.begin() as session:
        staff = session.get_one(StaffUser, actor_id)
        staff.role = "employee"
        roads = session.get_one(Report, roads_id)
        roads.department_id, roads.assignee_id = roads_department, staff.id
    assert f"BLG-{roads_id:06d}" in client.get("/staff/map").text
    assert client.get("/staff/audit").status_code == 403
