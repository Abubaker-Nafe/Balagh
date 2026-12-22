# Exercise pilot state transitions, assignment/deadlines, resolution evidence, scoped AI decisions and citizen replies.
import re
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import select

from balagh import intake, staff_media
from balagh.models import (
    Department,
    Draft,
    DuplicateCandidate,
    MunicipalAudit,
    PolicyRule,
    Report,
    ReportCategory,
    ReportEvent,
    ReportPhoto,
    ReportRelationship,
    ResolutionPhoto,
    StaffUser,
    TelegramDeliveryAttempt,
    TelegramJob,
)
from balagh.report_workflow import (
    expire_next_information_request,
    pending_information,
    pending_reopen_request,
    record_transition,
)
from balagh.staff import password_hasher
from balagh.triage.checkpoints import read_progress
from balagh.triage.embeddings import EmbeddingUnavailable
from balagh.triage.provenance import read_suggestion_provenance
from balagh.triage.store import latest_triage_job, prepare_triage
from balagh.worker import MAX_ATTEMPTS, deliver_next
from conftest import CHAT_ID
from test_multimedia import FixtureMedia, drain
from test_staff import PASSWORD, csrf, seed_staff, sign_in
from test_triage import (
    FixtureEvidence,
    finish_photo,
    latest_result,
    run_worker,
    submit_report,
)
from test_worker import FakeTelegram


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update={
            "pilot_workflow_enabled": True,
            "telegram_test_chat_ids": f"{CHAT_ID},{CHAT_ID + 1}",
        }
    )


def current_report(sessions):
    with sessions() as session:
        return session.scalars(select(Report)).one()


def test_historic_input_method_is_displayed_only_when_supported_by_the_submitted_draft(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(chat, sessions, pilot=True)
    path = f"/staff/reports/{report_id}"
    with sessions.begin() as session:
        report = session.get_one(Report, report_id)
        draft = session.get_one(Draft, report.draft_id)
        report.input_method = draft.input_method = None
    page = client.get(path)
    assert "Unrecorded" in page.text and "Confirmed voice transcript" not in page.text
    with sessions.begin() as session:
        report = session.get_one(Report, report_id)
        session.get_one(Draft, report.draft_id).input_method = "voice"
    page = client.get(path)
    assert "Confirmed voice transcript" in page.text and "From the submitted draft" in page.text
    with sessions.begin() as session:
        report = session.get_one(Report, report_id)
        assert report.input_method is None
        session.get_one(Draft, report.draft_id).description = "Synthetic mismatch"
    page = client.get(path)
    assert "Unrecorded" in page.text and "From the submitted draft" not in page.text


def test_workload_counts_are_date_filtered_and_department_scoped(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads_id = submit_report(
        chat,
        sessions,
        "A pothole in the pavement by the market.",
        category="roads",
        pilot=True,
    )
    water_id = submit_report(chat, sessions, pilot=True)
    now = datetime.now(UTC)
    with sessions.begin() as session:
        roads = session.get_one(Report, roads_id)
        water = session.get_one(Report, water_id)
        worker = StaffUser(
            username="roads-workload",
            password_hash=password_hasher.hash(PASSWORD),
            role="employee",
            municipality_id=roads.municipality_id,
            department_id=roads.provisional_department_id,
        )
        session.add(worker)
        session.flush()
        roads.department_id, roads.assignee_id = worker.department_id, worker.id
        roads.status, roads.resolution_due_at = "accepted", now - timedelta(minutes=5)
        water.status, water.information_due_at = (
            "needs_information",
            now + timedelta(days=2),
        )
        water.review_due_at = now - timedelta(minutes=5)
    page = client.get("/staff/workload")
    assert page.status_code == 200
    assert (
        "<td>Roads</td><td>roads-workload</td><td>1</td><td>0</td><td>1</td>"
        in page.text
    )
    assert (
        "<td>Water</td><td>Unassigned employee</td><td>0</td><td>1</td><td>0</td>"
        in page.text
    )
    assert (
        "No current reports"
        in client.get("/staff/workload?date_from=2000-01-01&date_to=2000-01-02").text
    )
    assert (
        client.get(
            "/staff/workload?date_from=2000-01-02&date_to=2000-01-01"
        ).status_code
        == 422
    )
    with sessions.begin() as session:
        actor = session.scalar(
            select(StaffUser).where(StaffUser.username == "reviewer")
        )
        actor.role, actor.department_id = (
            "head",
            session.get_one(Report, roads_id).department_id,
        )
    page = client.get("/staff/workload")
    assert (
        "Department workload" in page.text
        and "roads-workload" in page.text
        and "<td>Water</td>" not in page.text
    )
    sign_in_as(client, "roads-workload")
    assert client.get("/staff/workload").status_code == 403


@pytest.mark.parametrize("matching_second_photo", [False, True])
def test_priority_considers_second_photo_only_when_it_grounds_the_same_incident(
    client,
    chat,
    sessions,
    matching_second_photo,
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.enter_category("roads")
    assert (
        chat.post(
            chat.message(text="A pothole in the road outside the Cedar School gate.")
        ).status_code
        == 200
    )
    for position in (1, 2):
        photo = [{"file_id": f"photo-{position}", "width": 30, "height": 20}]
        assert chat.post(chat.message(photo=photo)).status_code == 200
    chat.finish_photo_step_if_present()
    assert (
        chat.post(
            chat.message(location={"latitude": 31.5311, "longitude": 35.0950})
        ).status_code
        == 200
    )
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    report = current_report(sessions)
    finish_photo(
        sessions, report.id, "The Olive School gate is blocked by construction fencing.", model="vision-first",
    )
    finish_photo(
        sessions,
        report.id,
        (
            "The Cedar School gate is blocked by a pothole in the road."
            if matching_second_photo
            else "The River School gate is blocked by a pothole in the road."
        ),
        position=2,
        model="vision-second",
    )
    run_worker(
        sessions,
        FixtureEvidence(
            ("road_damage", 1, "present"),
            ("school_access_blocked", 2, "present"),
            ("school_access_blocked", 3, "present"),
        ),
        evidence_model="triage-fixture",
    )
    with sessions() as session:
        analysis = latest_result(session, report.id)
        assert {
            observation["photo_position"] for observation in analysis.observations
        } == {None, 1, 2}
        rule = (
            session.get(PolicyRule, analysis.policy_rule_id)
            if analysis.policy_rule_id
            else None
        )
        assert (rule.priority if rule else None) == (
            "high" if matching_second_photo else None
        )
        assert session.get_one(Report, report.id).priority is None
        provenance = read_suggestion_provenance(session.get_one(TelegramJob, analysis.job_id))
        assert provenance.extraction.model == "triage-fixture"
        assert [
            analysis.observations[index]["photo_position"] for index in provenance.priority_observations
        ] == ([None, 2] if matching_second_photo else [])
    page = client.get(f"/staff/reports/{report.id}").text
    assert "Photo 2" in page
    assert ("Priority evidence" in page) == matching_second_photo
    if matching_second_photo:
        priority = page.split("<summary>Priority evidence</summary>", 1)[1].split("</details>", 1)[0]
        assert "Photo 2" in priority and "vision-second" in priority and "triage-fixture" in priority
        assert "vision-first" not in priority and "Olive School" not in priority


@pytest.mark.parametrize(("description", "findings"), [
    (
        "The only route for emergency vehicles is blocked.",
        [("emergency_route_blocked", 1, "present")],
    ),
    (
        "TEST ONLY: The only route for emergency vehicles is blocked by a pothole in the road at Cedar School.",
        [("emergency_route_blocked", 1, "present"), ("road_damage", 1, "present")],
    ),
    (
        "TEST ONLY: The only route for emergency vehicles is blocked by a pothole in the road at Cedar School.",
        [
            ("emergency_route_blocked", 1, "present"),
            ("road_damage", 1, "present"),
            ("school_access_blocked", 1, "uncertain"),
        ],
    ),
])
def test_critical_suggestion_escalates_and_only_head_or_admin_can_review(
    client, chat, sessions, description, findings,
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(
        chat,
        sessions,
        description,
        category="roads",
        pilot=True,
    )
    with sessions.begin() as session:
        report = session.get_one(Report, report_id)
        employee = StaffUser(
            username="critical-employee",
            password_hash=password_hasher.hash(PASSWORD),
            role="employee",
            municipality_id=report.municipality_id,
            department_id=report.provisional_department_id,
        )
        session.add(employee)
        session.flush()
        report.status = "accepted"
        report.department_id = employee.department_id
        report.assignee_id = employee.id
    run_worker(sessions, FixtureEvidence(*findings))
    assert "Critical review needed" in client.get("/staff").text
    with sessions() as session:
        analysis_id = latest_result(session, report_id).job_id
    path = f"/staff/reports/{report_id}"
    decision_url = f"{path}/triage/{analysis_id}/suggestions/priority"
    detail = client.get(path)
    assert "Critical escalation" in detail.text and "Awaiting review" in detail.text
    assert "Apply priority" in detail.text and "Dismiss priority" in detail.text
    assert current_report(sessions).priority is None
    sign_in_as(client, "critical-employee")
    page = client.get(path)
    assert "A Head or Administrator must review Critical priority" in page.text
    assert "Apply priority" not in page.text and "Dismiss priority" not in page.text
    for decision in ("apply", "dismiss"):
        response = client.post(
            decision_url,
            data={"csrf_token": csrf(page), "version": 1, "decision": decision},
        )
        assert response.status_code == 403
    assert "Critical review needed" not in client.get("/staff").text
    sign_in_as(client, "reviewer")
    response = client.post(
        decision_url,
        data={
            "csrf_token": csrf(client.get(path)),
            "version": 1,
            "decision": "apply",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert current_report(sessions).priority == "critical"
    assert "Critical escalation" in client.get("/staff").text


def test_scoped_head_applies_department_and_dismisses_priority_independently(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(chat, sessions, "The only route for emergency vehicles is blocked.", category="roads", pilot=True)
    with sessions.begin() as session:
        report = session.get_one(Report, report_id)
        session.add(StaffUser(
            username="roads-review-head", password_hash=password_hasher.hash(PASSWORD), role="head",
            municipality_id=report.municipality_id, department_id=report.provisional_department_id,
        ))
    run_worker(sessions, FixtureEvidence(("emergency_route_blocked", 1, "present")))
    with sessions() as session:
        analysis_id = latest_result(session, report_id).job_id
    sign_in_as(client, "roads-review-head")
    path = f"/staff/reports/{report_id}"
    choices = f"{path}/triage/{analysis_id}/suggestions"
    detail = client.get(path)
    data = {"csrf_token": csrf(detail), "version": 1, "decision": "apply"}
    assert "Apply department" in detail.text and "Apply priority" in detail.text
    assert client.post(f"{choices}/department", data=data, follow_redirects=False).status_code == 303
    report = current_report(sessions)
    assert report.department_id == report.provisional_department_id and report.priority is None
    assert "Critical review needed" in client.get("/staff").text
    assert client.post(f"{choices}/priority", data=data).status_code == 409
    data = {**data, "version": report.version, "decision": "dismiss"}
    assert client.post(f"{choices}/priority", data=data, follow_redirects=False).status_code == 303
    assert client.post(f"{choices}/priority", data=data).status_code == 409
    assert "Critical review needed" not in client.get("/staff").text
    detail = client.get(path)
    assert "Department suggestion applied" in detail.text and "Priority suggestion dismissed" in detail.text
    assert "by roads-review-head" in detail.text and "Apply priority" not in detail.text
    with sessions() as session:
        events = session.scalars(select(MunicipalAudit).order_by(MunicipalAudit.id)).all()
        assert [(event.after["suggestion"], event.action) for event in events] == [
            ("department", "suggestion_applied"), ("priority", "suggestion_dismissed"),
        ]
        assert all(event.subject_id == report_id and event.after["analysis_id"] == analysis_id for event in events)
        actor = session.get_one(StaffUser, events[0].actor_id)
        assert actor.username == "roads-review-head" and events[1].actor_id == actor.id
        assert session.get_one(Report, report_id).priority is None
    audit = client.get(f"/api/v1/staff/audit?report_id={report_id}")
    assert audit.status_code == 200
    assert {event["action"] for event in audit.json()["events"]} >= {
        "department_suggestion_applied", "priority_suggestion_dismissed",
    }
    csv = client.get(f"/staff/audit.csv?source=reports&report_id={report_id}")
    assert csv.status_code == 200 and "priority_suggestion_dismissed" in csv.text


def test_assigned_employee_can_request_reanalysis_and_cannot_decide_suggestions(client, chat, sessions):
    report = start_roads_work(client, chat, sessions)
    water_id = submit_report(chat, sessions, pilot=True)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        job = latest_triage_job(session, report.id)
        water_job = latest_triage_job(session, water_id)
    sign_in_as(client, "roads-worker")
    path = f"/staff/reports/{report.id}"
    page = client.get(path)
    assert "Request re-analysis" in page.text
    assert "Apply department" not in page.text and "Dismiss department" not in page.text
    data = {"csrf_token": csrf(page), "version": report.version}
    assert client.post(f"{path}/triage/{job.id}/suggestions/department", data={**data, "decision": "dismiss"}).status_code == 403
    denied = client.post(f"/staff/reports/{water_id}/triage/{water_job.id}/reanalyze", data=data)
    assert denied.status_code == 403 and "outside your staff scope" in denied.json()["detail"]
    assert client.post(f"{path}/triage/{job.id}/reanalyze", data=data, follow_redirects=False).status_code == 303
    with sessions() as session:
        next_job = latest_triage_job(session, report.id)
        assert next_job.payload["previous_job_id"] == job.id and next_job.payload["analysis_version"] == 2
        actor = session.get_one(StaffUser, next_job.payload["requested_by"])
        assert actor.username == "roads-worker"


@pytest.mark.parametrize(("decision", "official", "expected"), [
    ("apply", None, 303), ("dismiss", None, 303), ("apply", "medium", 403), ("dismiss", "high", 403),
])
def test_assigned_employee_review_is_limited_to_routine_priority(client, chat, sessions, decision, official, expected):
    report = start_roads_work(client, chat, sessions)
    with sessions.begin() as session:
        current = session.get_one(Report, report.id)
        current.description = "There is a pothole in the road beside Cedar Market."
        current.priority = official
    run_worker(sessions, FixtureEvidence(("road_damage", 1, "present")))
    with sessions() as session:
        result = latest_result(session, report.id)
        assert result.policy_rule_id is not None, result.review_reason
        assert session.get_one(PolicyRule, result.policy_rule_id).priority == "low"
        job_id = result.job_id
    sign_in_as(client, "roads-worker")
    path = f"/staff/reports/{report.id}"
    page = client.get(path)
    assert ("Apply priority" in page.text and "Dismiss priority" in page.text) == (expected == 303)
    assert "Apply department" not in page.text and "Dismiss department" not in page.text
    data = {"csrf_token": csrf(page), "version": report.version, "decision": decision}
    url = f"{path}/triage/{job_id}/suggestions"
    assert client.post(f"{url}/department", data=data).status_code == 403
    assert client.post(f"{url}/priority", data=data, follow_redirects=False).status_code == expected
    with sessions() as session:
        assert session.get_one(Report, report.id).priority == ("low" if expected == 303 and decision == "apply" else official)
        entry = session.scalar(select(MunicipalAudit))
        if expected == 303:
            assert entry.action == ("suggestion_applied" if decision == "apply" else "suggestion_dismissed")
            assert entry.actor_id == report.assignee_id and entry.after["suggestion"] == "priority"
        else:
            assert entry is None


@pytest.mark.parametrize(("description", "fact", "category", "label", "active"), [
    ("Water is leaking from a pipe beside the pavement.", "water_leak", "water", "Water", True),
    ("حاوية النفايات ممتلئة عند المدخل", "waste_issue", "waste", "Waste", True),
    ("The street light at the crossing is broken.", "streetlight_outage", "street_lighting", "Street lighting", True),
    ("The street light at the crossing is broken.", "streetlight_outage", "street_lighting", "Street lighting", False),
])
def test_category_cross_check_is_advisory_for_a_grounded_active_mismatch(
    client, chat, sessions, description, fact, category, label, active,
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    with sessions.begin() as session:
        entry = session.scalars(select(ReportCategory).where(ReportCategory.code == category)).one()
        entry.active = active
    report_id = submit_report(
        chat,
        sessions,
        description,
        category="roads",
        pilot=True,
    )
    run_worker(sessions, FixtureEvidence((fact, 1, "present")))
    page = client.get(f"/staff/reports/{report_id}")
    assert ("Review the submitted category and routing" in page.text) == active
    assert (f"The confirmed description points to <strong>{label}</strong>" in page.text) == active
    assert ("Category evidence" in page.text) == active
    report = current_report(sessions)
    assert (
        report.category == "roads"
        and report.department_id is None
        and report.priority is None
    )


def test_admin_category_correction_preserves_citizen_category_and_invalidates_old_mapping(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(chat, sessions, "Water is leaking from a pipe beside the pavement.", category="roads", pilot=True)
    original = current_report(sessions)
    with sessions.begin() as session:
        session.add(StaffUser(
            username="roads-category-head", password_hash=password_hasher.hash(PASSWORD), role="head",
            municipality_id=original.municipality_id, department_id=original.provisional_department_id,
        ))
        water = session.scalar(select(ReportCategory).where(ReportCategory.code == "water"))
        water_department, resolution_hours = water.department_id, water.resolution_hours
    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    with sessions() as session:
        analysis_id = latest_result(session, report_id).job_id
    path = f"/staff/reports/{report_id}"
    choices = f"{path}/triage/{analysis_id}/suggestions"
    sign_in_as(client, "roads-category-head")
    detail = client.get(path)
    assert "Apply category" not in detail.text and "Dismiss category" in detail.text
    data = {"csrf_token": csrf(detail), "version": original.version, "decision": "apply"}
    assert client.post(f"{choices}/category", data=data).status_code == 403
    sign_in_as(client, "reviewer")
    detail = client.get(path)
    assert "Apply category" in detail.text
    data["csrf_token"] = csrf(detail)
    assert client.post(f"{choices}/category", data=data, follow_redirects=False).status_code == 303
    report = current_report(sessions)
    assert report.category == "water" and report.provisional_department_id == water_department
    assert report.department_id is None and report.priority is None
    assert report.resolution_target_hours == resolution_hours and report.review_due_at == original.review_due_at
    assert client.post(f"{choices}/department", data={**data, "version": report.version}).status_code == 409
    detail = client.get(path)
    assert "Citizen-selected category</dt><dd>Roads" in detail.text
    assert "Category suggestion applied" in detail.text and "Request re-analysis" in detail.text
    with sessions() as session:
        assert session.get_one(Draft, report.draft_id).category == "roads"
        event = session.scalars(select(MunicipalAudit)).one()
        assert (event.before["value"], event.after["value"]) == ("roads", "water")
    sign_in_as(client, "roads-category-head")
    assert client.get(path).status_code == 404


def test_pilot_embedding_outage_retries_only_semantics_and_displays_eligible_closed_match(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    earlier_id = submit_report(chat, sessions, pilot=True)
    run_worker(sessions, FixtureEvidence())
    with sessions.begin() as session:
        earlier = session.get_one(Report, earlier_id)
        earlier.created_at -= timedelta(days=1)
        earlier.closed_at = earlier.created_at + timedelta(minutes=10)
        earlier.status, earlier.closure_type = "closed", "administrative"
    later_id = submit_report(chat, sessions, pilot=True)

    class Unavailable:
        calls = 0

        def embed(self, texts):
            self.calls += 1
            raise EmbeddingUnavailable("Fixture outage")

    provider = Unavailable()
    evidence = FixtureEvidence(("water_leak", 1, "present"))
    for attempt in range(MAX_ATTEMPTS):
        run_worker(sessions, evidence, embeddings=provider)
        with sessions.begin() as session:
            job = latest_triage_job(session, later_id)
            stages = read_progress(job).stages
            assert (
                stages["lexical_duplicates"].attempts
                == stages["evidence"].attempts
                == 1
            )
            assert stages["semantic_duplicates"].attempts == attempt + 1
            if attempt < MAX_ATTEMPTS - 1:
                assert (
                    stages["semantic_duplicates"].state == "retrying"
                    and job.state == "pending"
                )
                job.run_at = datetime.now(UTC) - timedelta(seconds=1)
    with sessions() as session:
        job = latest_triage_job(session, later_id)
        assert (
            read_progress(job).stages["semantic_duplicates"].state == "failed"
            and job.state == "sent"
        )
        assert (
            session.get_one(
                DuplicateCandidate, (job.id, earlier_id)
            ).semantic_similarity
            is None
        )
        provenance = read_suggestion_provenance(job)
        assert provenance.duplicates[earlier_id].embedding is None
        assert provenance.duplicates[earlier_id].report_version == session.get_one(Report, earlier_id).version
    assert provider.calls == MAX_ATTEMPTS and len(evidence.received) == 1
    page = client.get(f"/staff/reports/{later_id}")
    assert "Duplicate embeddings unavailable" in page.text
    assert (
        f"/staff/reports/{earlier_id}" in page.text and "100% shared terms" in page.text
    )


def test_duplicate_provenance_identifies_the_contributing_embedding(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    earlier_id = submit_report(chat, sessions, "Water leak near the school.", pilot=True)
    later_id = submit_report(chat, sessions, "Broken pipe flooding the street.", pilot=True)

    class SimilarEmbeddings:
        def embed(self, texts):
            return [[1.0] + [0.0] * 383 for _ in texts]

    run_worker(sessions, FixtureEvidence(), embeddings=SimilarEmbeddings(), embedding_model="fixture-embedding")
    with sessions() as session:
        job = latest_triage_job(session, later_id)
        candidate = session.get_one(DuplicateCandidate, (job.id, earlier_id))
        assert candidate.semantic_similarity == 1.0
        provenance = read_suggestion_provenance(job)
        assert provenance.duplicates[earlier_id].embedding.model == "fixture-embedding"
    page = client.get(f"/staff/reports/{later_id}")
    assert "Multilingual embeddings · fixture-embedding" in page.text
    assert "Confirm whether both reports describe the same incident." in page.text


def test_created_active_category_reaches_pilot_intake_and_its_department_queue(
    client,
    chat,
    sessions,
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    route = "/staff/categories"
    page = client.get(route)
    creation_form = page.text.split('id="add-category"', 1)[1].split("</section>", 1)[0]
    assert 'name="active" value="true" checked' in creation_form
    with sessions() as session:
        roads_id = session.scalar(
            select(Department.id).where(Department.code == "roads")
        )
    response = client.post(
        route,
        data={
            "csrf_token": csrf(page),
            "code": "qa_roads",
            "name": "Roads QA",
            "arabic_name": "اختبار الطرق",
            "department_id": roads_id,
            "review_hours": 24,
            "resolution_hours": 120,
            "active": "true",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "Roads QA" in client.get("/staff?category=qa_roads").text

    report_id = submit_report(
        chat,
        sessions,
        "Pothole at the north gate of Cedar School",
        category="qa_roads",
        pilot=True,
    )
    report = current_report(sessions)
    assert report.id == report_id and report.status == "submitted"
    assert (
        report.category == "qa_roads" and report.provisional_department_id == roads_id
    )
    assert report.review_due_at - report.created_at == timedelta(hours=24)

    with sessions.begin() as session:
        reviewer = session.scalars(select(StaffUser)).one()
        reviewer.role, reviewer.department_id = "head", roads_id
    queue = client.get("/staff")
    assert report.reference in queue.text and 'id="roads-heading"' in queue.text
    assert 'id="qa_roads-heading"' not in queue.text
    assert workflow(client, report, "review").status_code == 303
    detail = client.get(f"/staff/reports/{report_id}")
    assert '<option value="accept">Accept report</option>' in detail.text
    assert (
        '<option value="request_information">Request information</option>'
        in detail.text
    )


def test_pilot_duplicate_closure_preserves_primary_and_queues_private_notice(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    earlier_id = submit_report(chat, sessions, pilot=True)
    later_id = submit_report(chat, sessions, pilot=True)
    with sessions.begin() as session:
        earlier, later = (
            session.get_one(Report, earlier_id),
            session.get_one(Report, later_id),
        )
        earlier.created_at = later.created_at - timedelta(days=30)
        assert (
            prepare_triage(session, later_id, pilot_lookback_days=10).older_reports
            == []
        )
    run_worker(sessions, FixtureEvidence())
    path = f"/staff/reports/{later_id}"
    with sessions() as session:
        report = session.get_one(Report, later_id)
        job_id = latest_result(session, later_id).job_id
        candidate = session.get_one(DuplicateCandidate, (job_id, earlier_id))
        assert (
            candidate.distance_meters == 0 and candidate.minutes_apart == 30 * 24 * 60
        )
    page = client.get(path)
    payload = {"csrf_token": csrf(page), "version": report.version, "outcome": "linked"}
    decision_path = f"{path}/triage/{job_id}/duplicates/{earlier_id}"
    assert "Link and close duplicate" not in page.text
    assert client.post(decision_path, data=payload).status_code == 409
    assert workflow(client, report, "review").status_code == 303
    assert "Link and close duplicate" in client.get(path).text
    with sessions.begin() as session:
        session.add(
            StaffUser(
                username="legacy-reviewer",
                password_hash=password_hasher.hash(PASSWORD),
                role="reviewer",
                municipality_id=report.municipality_id,
            )
        )
    sign_in_as(client, "legacy-reviewer")
    page = client.get(path)
    assert "Link and close duplicate" not in page.text
    assert (
        client.post(
            decision_path, data={**payload, "csrf_token": csrf(page)}
        ).status_code
        == 403
    )
    sign_in_as(client, "reviewer")
    payload["csrf_token"] = csrf(client.get(path))
    assert (
        client.post(
            decision_path, data={**payload, "version": report.version + 1}
        ).status_code
        == 409
    )
    assert (
        client.post(decision_path, data=payload, follow_redirects=False).status_code
        == 303
    )
    assert client.post(decision_path, data=payload).status_code == 409
    with sessions() as session:
        relationship = session.get_one(ReportRelationship, later_id)
        report = session.get_one(Report, later_id)
        primary = session.get_one(Report, earlier_id)
        assert relationship.primary_report_id == earlier_id and relationship.actor_id
        assert report.status == "closed" and report.closure_type == "duplicate_linked"
        assert (
            primary.status == "submitted"
            and primary.version == 1
            and primary.closed_at is None
        )
        event = session.scalars(
            select(ReportEvent).where(
                ReportEvent.report_id == later_id,
                ReportEvent.action == "duplicate_confirmed",
            )
        ).one()
        notice = session.scalars(
            select(TelegramJob).where(TelegramJob.event_key == f"status:{event.id}")
        ).one()
        assert event.actor_id == relationship.actor_id and notice.state == "pending"
        assert (
            report.reference in notice.payload["text"]
            and primary.reference not in notice.payload["text"]
        )
    assert workflow(client, report, "reopen_closed", reason="Cannot bypass confirmed linkage").status_code == 409
    with sessions() as session:
        assert session.get_one(ReportRelationship, later_id).primary_report_id == earlier_id


def test_pilot_duplicate_matching_uses_written_location_and_mapped_department(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    earlier_id = submit_report(chat, sessions, pilot=True, category="roads")
    later_id = submit_report(chat, sessions, pilot=True)
    with sessions.begin() as session:
        for report_id in (earlier_id, later_id):
            report = session.get_one(Report, report_id)
            report.location_kind = "written"
            report.written_location = "Cedar Street near Cedar School"
            report.latitude = report.longitude = None
        categories = {
            category.code: category
            for category in session.scalars(select(ReportCategory))
        }
        categories["water"].department_id = categories["roads"].department_id
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        result = latest_result(session, later_id)
        candidate = session.get_one(DuplicateCandidate, (result.job_id, earlier_id))
        assert (
            candidate.distance_meters is None and candidate.location_similarity == 1.0
        )
    assert (
        "Written location match (100% shared terms)"
        in client.get(f"/staff/reports/{later_id}").text
    )


def workflow(client, report, action, *, version=None, files=None, **fields):
    path = f"/staff/reports/{report.id}"
    return client.post(
        f"{path}/workflow",
        data={
            "csrf_token": csrf(client.get(path)),
            "action": action,
            "version": report.version if version is None else version,
            "status_version": report.status_version,
            **fields,
        },
        files=files,
        follow_redirects=False,
    )


def test_browser_workflow_conflict_returns_to_report_and_accepts_once(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("roads")
    assert workflow(client, current_report(sessions), "review").status_code == 303
    report = current_report(sessions)
    path = f"/staff/reports/{report.id}"
    with sessions() as session:
        department_id = session.scalar(select(Department.id).where(Department.code == "roads"))
    data = {
        "csrf_token": csrf(client.get(path)), "action": "accept", "department_id": department_id,
        "version": report.version, "status_version": report.status_version,
    }
    browser = {"Accept": "text/html,application/xhtml+xml"}
    stale = client.post(f"{path}/workflow", data={**data, "version": report.version + 1},
                        headers=browser, follow_redirects=False)
    assert stale.status_code == 303 and stale.headers["location"] == path
    assert current_report(sessions).status == "under_review"
    assert "The report has changed" in client.get(path).text
    assert "The report has changed" not in client.get(path).text

    accepted = client.post(f"{path}/workflow", data=data, headers=browser, follow_redirects=False)
    assert accepted.status_code == 303 and accepted.headers["location"] == path
    repeated = client.post(f"{path}/workflow", data=data, headers=browser, follow_redirects=False)
    assert repeated.status_code == 303 and repeated.headers["location"] == path
    assert "The report has changed" in client.get(path).text
    assert current_report(sessions).status == "accepted"
    assert client.post(f"{path}/workflow", data=data).status_code == 409
    restored = client.get(f"{path}/workflow", follow_redirects=False)
    assert restored.status_code == 303 and restored.headers["location"] == path
    with sessions() as session:
        events = session.scalars(select(ReportEvent).where(
            ReportEvent.report_id == report.id, ReportEvent.new_status == "accepted",
        )).all()
        assert len(events) == 1


def test_head_queue_entry_starts_only_current_eligible_reports_once(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    roads = submit_report(chat, sessions, pilot=True, category="roads")
    water = submit_report(chat, sessions, pilot=True)
    unclear = submit_report(chat, sessions, pilot=True, category="roads")
    with sessions.begin() as session:
        report = session.get_one(Report, roads)
        session.add(StaffUser(
            username="queue-head", password_hash=password_hasher.hash(PASSWORD), role="head",
            municipality_id=report.municipality_id, department_id=report.provisional_department_id,
        ))
        invalid = session.get_one(Report, unclear)
        invalid.location_kind, invalid.written_location = "written", "here"
        invalid.latitude = invalid.longitude = None

    path = "/staff/queue/enter"
    assert client.post(path, data={"csrf_token": csrf(client.get("/staff")), "entries": [f"{roads}:1"]}).status_code == 403
    sign_in_as(client, "queue-head")
    queue = client.get("/staff")
    assert f'value="{roads}:1"' in queue.text and f'value="{unclear}:1"' not in queue.text
    assert 'id="head-queue-entry"' not in client.get("/staff?verification=true").text
    with sessions.begin() as session:
        report = session.get_one(Report, roads)
        assert report.status == "submitted"
        report.status_version += 1
    entries = [f"{roads}:1", f"{water}:1", f"{unclear}:1"]
    assert client.post(path, data={"csrf_token": "invalid", "entries": entries}).status_code == 403
    data = {"csrf_token": csrf(queue), "entries": entries}
    assert client.post(path, data=data, follow_redirects=False).status_code == 303
    with sessions() as session:
        assert [session.get_one(Report, key).status for key in (roads, water, unclear)] == ["submitted"] * 3
    data["entries"] = [f"{roads}:2", *entries[1:]]
    for _ in range(2):
        assert client.post(path, data=data, follow_redirects=False).status_code == 303
    with sessions() as session:
        assert [session.get_one(Report, key).status for key in (roads, water, unclear)] == [
            "under_review", "submitted", "submitted",
        ]
        reviewed = session.scalars(select(ReportEvent).where(ReportEvent.new_status == "under_review")).one()
        assert reviewed.report_id == roads and reviewed.actor_id is None and reviewed.previous_status == "submitted"
        assert session.scalars(select(TelegramJob).where(TelegramJob.event_key == f"status:{reviewed.id}")).one()


def test_review_requires_usable_location_and_rejects_a_central_status_jump(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("roads")
    report = current_report(sessions)
    path = f"/staff/reports/{report.id}"
    with sessions.begin() as session:
        row = session.get_one(Report, report.id)
        row.latitude = row.longitude = None
        row.location_kind, row.written_location = "unclear", "Unknown"
    assert "Start review" not in client.get(path).text
    assert workflow(client, report, "review").status_code == 409
    with sessions.begin() as session:
        row = session.get_one(Report, report.id)
        with pytest.raises(HTTPException) as denied:
            record_transition(session, row, "closed", datetime.now(UTC), closure_type="verified")
        assert denied.value.status_code == 409 and row.status == "submitted"
        assert len(session.scalars(select(ReportEvent)).all()) == 1
        row.location_kind, row.written_location = "written", "Market Street, Cedar School"
    assert workflow(client, current_report(sessions), "review").status_code == 303
    assert current_report(sessions).status == "under_review"


def test_review_rejection_and_admin_reopening(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("roads")
    report = current_report(sessions)
    department_id = report.provisional_department_id
    assert report.status == "submitted" and report.input_method == "text"
    assert report.citizen_id == CHAT_ID and report.department_id is None
    assert report.review_due_at == report.created_at + timedelta(hours=48)
    assert (
        workflow(client, report, "accept", department_id=department_id).status_code
        == 409
    )
    assert workflow(client, report, "review").status_code == 303
    assert current_report(sessions).version == report.version
    assert (
        workflow(client, report, "reject", reason="Duplicate entry").status_code == 409
    )
    report = current_report(sessions)
    assert workflow(client, report, "reject", reason="   ").status_code == 422
    reason = "The supplied location is outside the municipal service area."
    assert workflow(client, report, "reject", reason=reason).status_code == 303
    report = current_report(sessions)
    assert report.status == "rejected" and report.review_due_at is None
    assert report.reference in client.get("/staff/history").text
    assert report.reference not in client.get("/staff").text
    with sessions.begin() as session:
        rejection = session.scalars(
            select(ReportEvent).where(ReportEvent.new_status == "rejected")
        ).one()
        assert rejection.actor_id and rejection.reason == reason
        notice = session.scalars(
            select(TelegramJob).where(TelegramJob.event_key == f"status:{rejection.id}")
        ).one()
        assert notice.payload["chat_id"] == CHAT_ID and reason in notice.payload["text"]
        staff = session.scalars(select(StaffUser)).one()
        staff.role, staff.department_id = "head", department_id
    assert (
        workflow(
            client, report, "reopen_rejected", reason="Boundaries corrected"
        ).status_code
        == 403
    )
    with sessions.begin() as session:
        staff = session.scalars(select(StaffUser)).one()
        staff.role, staff.department_id = "admin", None
    assert (
        workflow(
            client, report, "reopen_rejected", reason="Boundaries corrected"
        ).status_code
        == 303
    )
    report = current_report(sessions)
    assert report.status == "under_review" and report.review_due_at is None


def test_information_reply_is_scoped_to_citizen_and_request_and_resumes_clock(
    client,
    chat,
    sessions,
    monkeypatch,
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit()
    initial = current_report(sessions)
    detail_path = f"/staff/reports/{initial.id}"
    page = client.get(detail_path)
    assert 'type="hidden" name="action" value="review"' in page.text
    assert '>Start review</button>' in page.text
    assert '<option value="review">' not in page.text
    assert (
        workflow(
            client, initial, "request_information", reason="Which gate is affected?"
        ).status_code
        == 303
    )
    report = current_report(sessions)
    assert report.status == "needs_information" and report.operational_due_at is None
    assert report.reference not in client.get("/staff").text
    assert report.reference in client.get("/staff?waiting=true").text
    assert "Telegram delivery:" in client.get(detail_path).text
    deliveries_url = f"/staff/notifications?report_id={report.id}"
    assert "Request for information" in client.get(deliveries_url).text
    with sessions() as session:
        requested = pending_information(session, report.id)
        assert (
            requested.actor_id
            and report.information_due_at - requested.created_at == timedelta(days=7)
        )
        notice = session.scalars(
            select(TelegramJob).where(TelegramJob.event_key == f"status:{requested.id}")
        ).one()
        assert f"/reply {report.reference} {requested.id}" in notice.payload["text"]

    reply_time = requested.created_at + timedelta(hours=3)

    class ReplyClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return reply_time

    monkeypatch.setattr(intake, "datetime", ReplyClock)
    info = "The east gate of Cedar School."
    text = f"/reply {report.reference} {requested.id} {info}"
    foreign = chat.message(text=text)
    foreign["message"]["chat"]["id"] = CHAT_ID + 1
    foreign["message"]["from"]["id"] = CHAT_ID + 1
    assert chat.post(foreign).status_code == 200
    assert (
        chat.post(
            chat.message(text=f"/reply {report.reference} {requested.id + 1} {info}")
        ).status_code
        == 200
    )
    assert current_report(sessions).status == "needs_information"

    correct = chat.message(text=text)
    assert (
        chat.post(correct).status_code == 200 and chat.post(correct).status_code == 200
    )
    report = current_report(sessions)
    assert report.status == "submitted" and report.information_due_at is None
    assert report.review_due_at == initial.review_due_at + timedelta(hours=3)
    assert info in client.get(detail_path).text
    assert "Citizen reply acknowledgement" in client.get(deliveries_url).text
    with sessions() as session:
        response = session.scalars(
            select(ReportEvent).where(ReportEvent.action == "info_provided")
        ).one()
        assert response.actor_citizen_id == CHAT_ID and response.reason == info


def test_information_timeout_runs_once_and_notification_uses_worker(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    client.app.state.information_wait = timedelta(hours=36)
    chat.submit()
    report = current_report(sessions)
    assert (
        workflow(
            client,
            report,
            "request_information",
            reason="Confirm the side of the road.",
        ).status_code
        == 303
    )
    waiting = current_report(sessions)
    assert waiting.information_due_at == waiting.status_changed_at + timedelta(hours=36)
    with sessions.begin() as session:
        assert not expire_next_information_request(
            session, waiting.information_due_at - timedelta(microseconds=1)
        )
        assert expire_next_information_request(session, waiting.information_due_at)
        assert not expire_next_information_request(session, waiting.information_due_at)
    report = current_report(sessions)
    assert report.status == "closed" and report.closure_type == "no_response"
    sender = FakeTelegram()
    while deliver_next(sessions, sender):
        pass
    with sessions() as session:
        event = session.scalars(
            select(ReportEvent).where(ReportEvent.action == "auto_closed")
        ).one()
        assert event.actor_id is None and event.closure_type == "no_response"
        notice = session.scalars(
            select(TelegramJob).where(TelegramJob.event_key == f"status:{event.id}")
        ).one()
        assert notice.state == "sent" and notice.attempts == 1


def test_accept_then_assign_reassign_and_start_preserves_or_resets_target(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    with sessions.begin() as session:
        roads = session.scalars(
            select(ReportCategory).where(ReportCategory.code == "roads")
        ).one()
        roads.review_hours, roads.resolution_hours = 24, 72
        department_id = roads.department_id
        water_id = session.scalar(
            select(Department.id).where(Department.code == "water")
        )
        staff = [
            StaffUser(
                municipality_id="demo",
                username=name,
                role="employee",
                department_id=department,
                password_hash=password_hasher.hash(PASSWORD),
            )
            for name, department in (
                ("first", department_id),
                ("second", department_id),
                ("out", water_id),
            )
        ]
        session.add_all(staff)
        session.flush()
        first_id, second_id, outside_id = (employee.id for employee in staff)
    chat.submit("roads")
    report = current_report(sessions)
    assert report.review_due_at == report.created_at + timedelta(hours=24)
    path = f"/staff/reports/{report.id}"

    def assign(report, employee, reset=False):
        return client.post(
            f"{path}/assign",
            data={
                "csrf_token": csrf(client.get(path)),
                "version": report.version,
                "assignee_id": employee,
                "reason": "Shift coverage",
                "reset_target": str(reset),
            },
            follow_redirects=False,
        )

    assert assign(report, first_id).status_code == 409
    assert workflow(client, report, "review").status_code == 303
    assert (
        workflow(
            client, current_report(sessions), "accept", department_id=department_id
        ).status_code
        == 303
    )
    accepted = current_report(sessions)
    assert accepted.status == "accepted" and accepted.assignee_id is None
    assert accepted.resolution_due_at == accepted.status_changed_at + timedelta(
        hours=72
    )
    assert workflow(client, accepted, "start_work").status_code == 409
    assert assign(accepted, outside_id).status_code == 422
    assert assign(accepted, first_id).status_code == 303
    assert assign(current_report(sessions), second_id).status_code == 303
    report = current_report(sessions)
    assert report.resolution_due_at == accepted.resolution_due_at
    assert assign(report, first_id, reset=True).status_code == 303
    report = current_report(sessions)
    assert report.resolution_due_at > accepted.resolution_due_at
    with sessions() as session:
        audit = session.scalars(
            select(ReportEvent).where(ReportEvent.action == "resolution_target_reset")
        ).one()
        assert audit.actor_id and "Shift coverage" in audit.reason
    assert (
        client.post(
            "/staff/logout", data={"csrf_token": csrf(client.get(path))}
        ).status_code
        == 200
    )

    token = csrf(client.get("/staff/login"))
    assert (
        client.post(
            "/staff/login",
            data={
                "username": "second",
                "password": PASSWORD,
                "csrf_token": token,
            },
        ).status_code
        == 200
    )
    assert client.get(path).status_code == 404
    assert (
        client.post(
            "/staff/logout", data={"csrf_token": csrf(client.get("/staff"))}
        ).status_code
        == 200
    )
    token = csrf(client.get("/staff/login"))
    assert (
        client.post(
            "/staff/login",
            data={
                "username": "first",
                "password": PASSWORD,
                "csrf_token": token,
            },
        ).status_code
        == 200
    )
    assert (
        workflow(
            client, report, "request_information", reason="Any other details?"
        ).status_code
        == 403
    )
    assert workflow(client, report, "start_work").status_code == 303
    assert current_report(sessions).status == "in_progress"


def test_pilot_photo_step_limits_attachments_and_protects_each_image(
    client, chat, sessions, monkeypatch
):
    seed_staff(sessions, role="admin")
    chat.enter_description("roads")
    assert chat.button("finish_photos").startswith("finish_photos:")

    def photo(number):
        return chat.post(
            chat.message(
                photo=[
                    {
                        "file_id": f"photo-{number}",
                        "width": 30,
                        "height": 20,
                    }
                ]
            )
        )

    for number in range(1, 5):
        assert photo(number).status_code == 200
    assert chat.post(chat.callback(chat.button("remove_photo_2"))).status_code == 200
    assert photo(4).status_code == 200
    chat.finish_photo_step_if_present()
    assert (
        chat.post(
            chat.message(location={"latitude": 31.5311, "longitude": 35.095})
        ).status_code
        == 200
    )
    with sessions() as session:
        assert session.scalar(select(ReportPhoto)) is None
    confirm = chat.button("confirm")
    assert chat.post(chat.callback(confirm)).status_code == 200
    assert chat.post(chat.callback(confirm)).status_code == 200
    report = current_report(sessions)

    images = {}
    for number, color in [(1, "blue"), (3, "red"), (4, "teal")]:
        jpeg = BytesIO()
        Image.new("RGB", (30, 20), color).save(jpeg, format="JPEG")
        images[f"photo-{number}"] = jpeg.getvalue()

    class MultiplePhotos(FixtureMedia):
        def observe(self, jpeg):
            return next(
                f"Observation for {file_id}"
                for file_id, data in images.items()
                if data == jpeg
            )

    media = MultiplePhotos(b"")
    media.files = images
    drain(sessions, media)
    assert media.downloads == ["photo-1", "photo-3", "photo-4"]
    endpoint = f"/staff/reports/{report.id}/photo"
    assert client.get(f"{endpoint}/2").status_code == 401
    sign_in(client)
    assert client.get(endpoint).status_code == 403
    page = client.get(f"/staff/reports/{report.id}")
    links = re.findall(r'src="([^"]+/photo(?:/[23])?\?signature=[^"]+)"', page.text)
    assert [client.get(link).content for link in links] == [
        images["photo-1"],
        images["photo-3"],
        images["photo-4"],
    ]
    assert client.get(links[0].replace("/photo?", "/photo/2?")).status_code == 403
    with monkeypatch.context() as patch:
        patch.setattr(staff_media, "MEDIA_LINK_LIFETIME", -1)
        assert client.get(links[0]).status_code == 403
    assert client.get(f"{endpoint}/4").status_code == 404
    assert (
        "Observation for photo-1" in page.text
        and "Observation for photo-4" in page.text
    )
    assert "Observation for photo-2" not in page.text
    with sessions.begin() as session:
        staff = session.scalars(select(StaffUser)).one()
        staff.role = "head"
        staff.department_id = session.scalar(
            select(Department.id).where(Department.code == "water")
        )
    assert client.get(links[2]).status_code == 404


def test_pilot_documents_validate_actual_image_contents(chat, sessions):
    chat.enter_description("roads")
    for file_id, mime in (
        ("clean", "image/png"),
        ("spoofed", "image/webp"),
        ("ignored", "text/plain"),
    ):
        assert (
            chat.post(
                chat.message(document={"file_id": file_id, "mime_type": mime})
            ).status_code
            == 200
        )
    chat.finish_photo_step_if_present()
    assert (
        chat.post(
            chat.message(location={"latitude": 31.5311, "longitude": 35.095})
        ).status_code
        == 200
    )
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    with sessions() as session:
        assert session.scalars(
            select(ReportPhoto.telegram_file_id).order_by(ReportPhoto.position)
        ).all() == [
            "clean",
            "spoofed",
        ]

    class ImageFiles(FixtureMedia):
        def observe(self, data):
            assert data.startswith(b"\xff\xd8")
            return "Synthetic observation"

    media = ImageFiles(b"")
    png = BytesIO()
    Image.new("RGBA", (30, 30), "red").save(png, "PNG")
    media.files = {"clean": png.getvalue(), "spoofed": b"not an image"}
    drain(sessions, media)
    with sessions() as session:
        photos = session.scalars(
            select(ReportPhoto).order_by(ReportPhoto.position)
        ).all()
        assert photos[0].observation == "Synthetic observation"
        assert photos[0].jpeg_bytes.startswith(b"\xff\xd8")
        assert photos[1].jpeg_bytes is None
        jobs = session.scalars(
            select(TelegramJob)
            .where(TelegramJob.kind == "observe_photo")
            .order_by(TelegramJob.id)
        ).all()
        assert [job.state for job in jobs] == ["sent", "failed"]


def test_written_location_uses_one_clarification_and_never_invents_coords(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.enter_description("roads")
    chat.finish_photo_step_if_present()
    assert chat.post(chat.message(text="Cedar Street")).status_code == 200
    with sessions() as session:
        draft = session.scalars(select(Draft)).one()
        assert draft.state == "loc_clarify"
    assert chat.post(chat.message(text="near Cedar School")).status_code == 200
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    report = current_report(sessions)
    assert report.status == "submitted" and report.location_kind == "written"
    assert report.written_location == "Cedar Street, near Cedar School"
    assert report.latitude is None and report.longitude is None
    detail = client.get(f"/staff/reports/{report.id}")
    assert "Written location" in detail.text
    assert "Cedar Street, near Cedar School" in detail.text


def test_unclear_location_stays_outside_active_queue_until_usable_reply(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.enter_description()
    chat.finish_photo_step_if_present()
    assert chat.post(chat.message(text="Cedar Street")).status_code == 200
    assert chat.post(chat.message(text="not sure")).status_code == 200
    confirm = chat.button("confirm")
    assert chat.post(chat.callback(confirm)).status_code == 200
    report = current_report(sessions)
    assert report.status == "needs_information" and report.location_kind == "unclear"
    assert report.written_location == "Cedar Street" and report.latitude is None
    assert report.reference not in client.get("/staff").text
    assert report.reference in client.get("/staff?waiting=true").text
    with sessions() as session:
        request = pending_information(session, report.id)
        assert request.action == "location_requested"
        assert (
            session.scalar(select(TelegramJob).where(TelegramJob.kind == "triage"))
            is None
        )
        receipt = session.scalars(
            select(TelegramJob).where(
                TelegramJob.event_key == f"receipt:{report.id}",
            )
        ).one()
        assert f"/reply {report.reference} {request.id}" in receipt.payload["text"]
    prefix = f"/reply {report.reference} {request.id}"
    assert chat.post(chat.message(text=f"{prefix} not sure")).status_code == 200
    assert current_report(sessions).status == "needs_information"
    assert (
        chat.post(
            chat.message(text=f"{prefix} Cedar Street, near Cedar School")
        ).status_code
        == 200
    )
    report = current_report(sessions)
    assert (report.status, report.location_kind) == ("submitted", "written")
    assert report.written_location == "Cedar Street, near Cedar School"
    with sessions() as session:
        assert (
            session.scalars(select(TelegramJob).where(TelegramJob.kind == "triage"))
            .one()
            .state
            == "pending"
        )


def test_unclear_incident_details_stop_after_two_rounds(chat, sessions):
    chat.enter_category("roads")
    for text in ("حفرة", "لا أعرف", "لا اعرف"):
        assert chat.post(chat.message(text=text)).status_code == 200
    with sessions() as session:
        draft = session.scalars(select(Draft)).one()
        assert draft.state == "photos" and draft.detail_rounds == 2
        assert draft.details_missing and draft.description == "حفرة"
    chat.finish_photo_step_if_present()
    assert (
        chat.post(chat.message(text="Cedar Street, next to Cedar School")).status_code
        == 200
    )
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    assert current_report(sessions).details_missing


def sign_in_as(client, username):
    queue = client.get("/staff")
    assert (
        client.post("/staff/logout", data={"csrf_token": csrf(queue)}).status_code
        == 200
    )
    token = csrf(client.get("/staff/login"))
    assert (
        client.post(
            "/staff/login",
            data={
                "username": username,
                "password": PASSWORD,
                "csrf_token": token,
            },
        ).status_code
        == 200
    )


def start_roads_work(client, chat, sessions, *, start=True):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("roads")
    report = current_report(sessions)
    with sessions.begin() as session:
        for name, role in (("roads-worker", "employee"), ("roads-head", "head")):
            session.add(
                StaffUser(
                    municipality_id=report.municipality_id,
                    username=name,
                    role=role,
                    department_id=report.provisional_department_id,
                    password_hash=password_hasher.hash(PASSWORD),
                )
            )
        session.flush()
        worker_id = session.scalar(
            select(StaffUser.id).where(StaffUser.username == "roads-worker")
        )
    assert workflow(client, report, "review").status_code == 303
    assert (
        workflow(
            client,
            current_report(sessions),
            "accept",
            department_id=report.provisional_department_id,
        ).status_code
        == 303
    )
    report = current_report(sessions)
    path = f"/staff/reports/{report.id}"
    assigned = client.post(
        f"{path}/assign",
        data={
            "csrf_token": csrf(client.get(path)),
            "version": report.version,
            "assignee_id": worker_id,
            "reason": "Synthetic Roads work",
        },
        follow_redirects=False,
    )
    assert assigned.status_code == 303
    if start:
        assert workflow(client, current_report(sessions), "start_work").status_code == 303
    return current_report(sessions)


@pytest.mark.parametrize("start", [False, True])
def test_assigned_employee_can_ask_work_question_without_workflow_transition(client, chat, sessions, start):
    current = start_roads_work(client, chat, sessions, start=start)
    path = f"/staff/reports/{current.id}"
    sign_in_as(client, "roads-worker")
    page = client.get(path)
    assert "Ask citizen for work details" in page.text
    assert workflow(client, current, "request_information", reason="Do not start formal wait").status_code == 403
    data = {"csrf_token": csrf(page), "version": current.version, "question": "Which side of the synthetic curb?"}
    assert client.post(f"{path}/work-question", data=data, follow_redirects=False).status_code == 303
    assert client.post(f"{path}/work-question", data=data).status_code == 409
    assert client.post(f"{path}/work-question", data={**data, "version": current.version + 1}).status_code == 409
    assert "Waiting for a Telegram reply" in client.get(path).text
    with sessions() as session:
        asked = session.scalars(select(ReportEvent).where(ReportEvent.action == "work_question_asked")).one()
        assert asked.actor_id == current.assignee_id
        job = session.scalars(select(TelegramJob).where(TelegramJob.event_key == f"status:{asked.id}")).one()
        assert job.payload["chat_id"] == CHAT_ID and data["question"] in job.payload["text"]
        instruction = f"/reply {current.reference} {asked.id}"
        assert instruction in job.payload["text"]
    sender = FakeTelegram()
    while deliver_next(sessions, sender):
        pass
    foreign = chat.message(text=f"{instruction} Foreign reply")
    foreign["message"]["chat"]["id"] = foreign["message"]["from"]["id"] = CHAT_ID + 1
    assert chat.post(foreign).status_code == 200
    for _ in range(2):
        assert chat.post(chat.message(text=f"{instruction} The east side.")).status_code == 200
    page = client.get(path)
    assert "The east side." in page.text and "Foreign reply" not in page.text
    assert "Ask citizen for work details" in page.text
    with sessions() as session:
        answer = session.scalars(select(ReportEvent).where(ReportEvent.action == "work_question_answered")).one()
        assert answer.actor_citizen_id == CHAT_ID and answer.reason == "The east side."
        assert session.scalars(select(TelegramJob).where(TelegramJob.event_key == f"status:{answer.id}")).one()
        final = session.get_one(Report, current.id)
        assert (final.status, final.status_version, final.resolution_due_at) == (
            current.status, current.status_version, current.resolution_due_at,
        )


def test_resolution_evidence_verification_and_corrective_reopen(client, chat, sessions):
    report = start_roads_work(client, chat, sessions)
    path = f"/staff/reports/{report.id}"
    with sessions.begin() as session:
        category = session.scalars(
            select(ReportCategory).where(ReportCategory.code == "roads")
        ).one()
        category.resolution_evidence_required = True
    sign_in_as(client, "roads-worker")
    page = client.get(path)
    assert '<input id="resolution-before"' in page.text
    note = client.post(
        f"{path}/notes",
        data={
            "csrf_token": csrf(page),
            "note": "Internal fixture detail",
        },
        follow_redirects=False,
    )
    assert note.status_code == 303
    assert "Internal fixture detail" in client.get(path).text
    report = current_report(sessions)
    assert (
        workflow(client, report, "resolve", reason=" repaired curb ").status_code == 422
    )
    png = BytesIO()
    Image.new("RGB", (24, 24), "gray").save(png, "PNG")
    images = {
        "before_photo": ("before.png", png.getvalue(), "image/png"),
        "after_photo": ("after.png", png.getvalue(), "image/png"),
    }
    forged = {**images, "after_photo": ("after.png", b"invalid bytes", "image/png")}
    assert (
        workflow(
            client, report, "resolve", reason="Filled curb", files=forged
        ).status_code
        == 422
    )
    assert current_report(sessions).status == "in_progress"
    assert (
        workflow(
            client, report, "resolve", reason="Filled curb", files=images
        ).status_code
        == 303
    )
    assert (
        workflow(client, report, "resolve", reason="Replay", files=images).status_code
        == 409
    )
    report = current_report(sessions)
    assert report.status == "resolved"
    assert (
        workflow(client, report, "verify_resolution", reason="Checked").status_code
        == 403
    )
    assert client.get("/staff?verification=true").status_code == 403

    sign_in_as(client, "roads-head")
    assert report.reference in client.get("/staff?verification=true").text
    page = client.get(path)
    links = re.findall(r'src="([^"]+/resolution-photos/[^"]+)"', page.text)
    assert len(links) == 2
    assert client.get(links[0].split("?")[0]).status_code == 403
    assert all(client.get(link).content.startswith(b"\xff\xd8") for link in links)
    assert (
        workflow(
            client, report, "return_to_work", reason="More patching required."
        ).status_code
        == 303
    )
    report = current_report(sessions)
    assert report.status == "in_progress"
    assert (
        workflow(
            client, report, "resolve", reason="Finished patching", files=images
        ).status_code
        == 303
    )
    report = current_report(sessions)
    assert (
        workflow(client, report, "verify_resolution", reason="Confirmed").status_code
        == 303
    )
    report = current_report(sessions)
    assert report.status == "closed" and report.closure_type == "verified"
    assert (
        report.repaired_at is not None
        and report.reference in client.get("/staff/history").text
    )
    with sessions() as session:
        evidence = session.scalars(select(ResolutionPhoto)).all()
        assert len(evidence) == 4
        notices = session.scalars(
            select(TelegramJob).where(
                TelegramJob.report_id == report.id, TelegramJob.kind == "message"
            )
        ).all()
        assert any("Finished patching" in notice.payload["text"] for notice in notices)
        assert not any(
            "Internal fixture detail" in notice.payload["text"] for notice in notices
        )
        closure = session.scalars(select(ReportEvent).where(
            ReportEvent.report_id == report.id, ReportEvent.closure_type == "verified",
        )).one()
        notice = next(job for job in notices if job.event_key == f"status:{closure.id}")
    sender = FakeTelegram()
    while deliver_next(sessions, sender):
        pass
    assert notice.payload["chat_id"] == CHAT_ID
    assert sender.deliveries.count(notice.payload) == 1
    with sessions() as session:
        assert session.get_one(TelegramDeliveryAttempt, (notice.id, 1)).outcome == "sent"
    assert (
        workflow(
            client, report, "reopen_closed", reason="Correction requested"
        ).status_code
        == 303
    )
    reopened = current_report(sessions)
    assert (
        reopened.status == "in_progress"
        and reopened.repaired_at is None
        and reopened.closed_at is None
    )


def test_administrative_closure_correction_preserves_the_assignment_and_due_date(client, chat, sessions):
    report = start_roads_work(client, chat, sessions)
    due, assigned = report.resolution_due_at, report.assignee_id
    assert workflow(client, report, "resolve", reason="Inspected the synthetic curb").status_code == 303
    assert chat.post(chat.message(text=f"/reopen {report.reference} Check the curb")).status_code == 200
    report = current_report(sessions)
    path = f"/staff/reports/{report.id}"
    assert "Close administratively" in client.get(path).text
    assert workflow(client, report, "administrative_close", reason="Fixture correction").status_code == 303
    closed = current_report(sessions)
    assert closed.status == "closed" and closed.closure_type == "administrative"

    sign_in_as(client, "roads-worker")
    assert workflow(client, closed, "reopen_closed", reason="Review correction").status_code == 403
    sign_in_as(client, "roads-head")
    with sessions.begin() as session:
        session.get_one(StaffUser, assigned).active = False
    assert "Correct closure and return to work" not in client.get(path).text
    assert workflow(client, closed, "reopen_closed", reason="Inactive assignment").status_code == 409
    with sessions.begin() as session:
        session.get_one(StaffUser, assigned).active = True
    assert workflow(client, closed, "reopen_closed").status_code == 422
    assert workflow(client, closed, "reopen_closed", reason="Resume assigned work").status_code == 303
    reopened = current_report(sessions)
    assert reopened.status == "in_progress" and reopened.closure_type is None and reopened.closed_at is None
    assert (reopened.resolution_due_at, reopened.assignee_id) == (due, assigned)
    assert workflow(client, reopened, "resolve", reason="Finished correcting the curb").status_code == 303
    with sessions() as session:
        assert pending_reopen_request(session, session.get_one(Report, reopened.id)) is None
        event = session.scalar(select(ReportEvent).where(
            ReportEvent.report_id == reopened.id, ReportEvent.previous_status == "closed",
        ))
        assert (event.new_status, event.reason) == ("in_progress", "Resume assigned work")
        assert session.get_one(StaffUser, event.actor_id).username == "roads-head"
        notice = session.scalar(select(TelegramJob).where(TelegramJob.event_key == f"status:{event.id}"))
        assert notice.payload["chat_id"] == CHAT_ID and "Resume assigned work" not in notice.payload["text"]


def test_closure_before_assignment_cannot_manufacture_a_work_state(client, chat, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("roads")
    report = current_report(sessions)
    assert workflow(client, report, "administrative_close", reason="Synthetic intake mistake").status_code == 303
    closed = current_report(sessions)
    assert "Correct closure and return to work" not in client.get(f"/staff/reports/{report.id}").text
    assert workflow(client, closed, "reopen_closed", reason="No approved work target").status_code == 409
    saved = current_report(sessions)
    assert saved.status == "closed" and saved.assignee_id is None and saved.resolution_due_at is None


def test_citizen_reopen_requests_need_owner_and_head_or_admin_decision(
    client, chat, sessions
):
    report = start_roads_work(client, chat, sessions)
    assert (
        workflow(client, report, "resolve", reason="Restored the curb").status_code
        == 303
    )
    report = current_report(sessions)
    command = f"/reopen {report.reference} Section still cracked"
    foreign = chat.message(text=command)
    foreign["message"]["chat"]["id"] = CHAT_ID + 1
    foreign["message"]["from"]["id"] = CHAT_ID + 1
    assert chat.post(foreign).status_code == 200
    assert current_report(sessions).version == report.version
    assert chat.post(chat.message(text=command)).status_code == 200
    assert chat.post(chat.message(text=command)).status_code == 200
    report = current_report(sessions)
    assert report.status == "resolved"
    assert (
        workflow(client, report, "verify_resolution", reason="Close").status_code == 409
    )
    assert (
        workflow(
            client, report, "decline_reopen", reason="Please specify the section."
        ).status_code
        == 303
    )
    assert current_report(sessions).status == "resolved"
    assert chat.post(chat.message(text=command)).status_code == 200
    report = current_report(sessions)
    sign_in_as(client, "roads-worker")
    assert (
        workflow(client, report, "approve_reopen", reason="Review").status_code == 403
    )
    sign_in_as(client, "roads-head")
    assert (
        workflow(client, report, "approve_reopen", reason="Return to crew").status_code
        == 303
    )
    assert current_report(sessions).status == "in_progress"
    with sessions() as session:
        requests = session.scalars(
            select(ReportEvent).where(
                ReportEvent.action == "reopen_requested",
            )
        ).all()
        assert len(requests) == 2 and all(
            event.actor_citizen_id == CHAT_ID for event in requests
        )
