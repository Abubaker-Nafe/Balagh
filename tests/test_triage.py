from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import func, select

from balagh.jobs import queue_triage
from balagh.models import (
    Department,
    Municipality,
    PolicyRule,
    Report,
    ReportEvent,
    ReportPhoto,
    StaffUser,
    TelegramJob,
    TriageAnalysis,
)
from balagh.triage.evidence import Finding
from balagh.triage.store import prepare_triage
from balagh.triage.workflow import TriageResult, TriageWorkflow
from balagh.worker import claim_next, deliver_next, finish_claim
from evals.cases import load_corpus
from test_staff import csrf, seed_staff, sign_in
from test_worker import FakeTelegram

LEAK = "تسرب مياه من الأنبوب في الشارع."
SCHOOL_LEAK = "تسرب مياه من الأنبوب عند مدخل المدرسة."
SCHOOL_BLOCKED = "مدخل المدرسة مسدود بسبب تسرب المياه من الأنبوب."
PIN = {"latitude": 31.5311, "longitude": 35.0950}


class FixtureEvidence:
    def __init__(self, *findings: tuple[str, int, str]):
        self.findings = [
            Finding(fact=fact, evidence_id=number, assessment=assessment)
            for fact, number, assessment in findings
        ]
        self.received = []

    def extract(self, excerpts):
        self.received.append(excerpts)
        return self.findings


def submit_report(
    chat, sessions, description=LEAK, *, pin=PIN, photo=False, category="water"
):
    chat.enter_category(category)
    assert chat.post(chat.message(text=description)).status_code == 200
    assert chat.post(chat.message(location=pin)).status_code == 200
    if photo:
        assert (
            chat.post(
                chat.message(
                    photo=[{"file_id": "fixture-photo", "width": 30, "height": 20}]
                )
            ).status_code
            == 200
        )
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    with sessions() as session:
        return session.scalar(select(Report.id).order_by(Report.id.desc()).limit(1))


def finish_photo(sessions, report_id, text):
    jpeg = BytesIO()
    Image.new("RGB", (32, 24), "#dedede").save(jpeg, format="JPEG")
    with sessions.begin() as session:
        attachment = session.get_one(ReportPhoto, report_id)
        attachment.jpeg_bytes = jpeg.getvalue()
        attachment.telegram_file_id = None
        attachment.observation = text
        photo_job = session.scalars(
            select(TelegramJob).where(
                TelegramJob.report_id == report_id, TelegramJob.kind == "observe_photo"
            )
        ).one()
        photo_job.state = "sent"


def run_worker(sessions, evidence, *, embeddings=None):
    workflow = TriageWorkflow(evidence, embeddings)
    telegram = FakeTelegram()
    for _ in range(40):
        if not deliver_next(sessions, telegram, triage=workflow):
            return
    pytest.fail("The worker did not finish the ready triage jobs")


def latest_result(session, report_id):
    return session.scalars(
        select(TriageAnalysis)
        .join(TelegramJob, TelegramJob.id == TriageAnalysis.job_id)
        .where(TelegramJob.report_id == report_id)
        .order_by(TriageAnalysis.job_id.desc())
        .limit(1)
    ).one()


def test_supported_priority_uses_separate_evidence_and_requires_staff_apply(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions, SCHOOL_LEAK, photo=True)
    evidence = FixtureEvidence(
        ("water_leak", 1, "present"), ("school_access_blocked", 2, "present")
    )
    run_worker(sessions, evidence)
    assert evidence.received == []
    with sessions() as session:
        assert session.scalar(select(TriageAnalysis)) is None
        assert session.get_one(Report, report_id).priority is None
    finish_photo(sessions, report_id, SCHOOL_BLOCKED)
    run_worker(sessions, evidence)

    with sessions() as session:
        analysis = latest_result(session, report_id)
        rule = session.get_one(PolicyRule, analysis.policy_rule_id)
        assert (rule.version, rule.section, rule.priority) == ("1.0", "3.1", "high")
        assert session.get_one(Department, analysis.department_id).code == "water"
        assert {
            item["fact"]: (item["source"], item["quote"])
            for item in analysis.observations
        } == {
            "water_leak": ("description", SCHOOL_LEAK),
            "school_access_blocked": ("photo", SCHOOL_BLOCKED),
        }
        report = session.get_one(Report, report_id)
        assert (report.department_id, report.priority, report.version) == (None, None, 1)
        assert report.provisional_department_id == analysis.department_id
        assert not session.scalar(
            select(ReportEvent.id).where(ReportEvent.analysis_id == analysis.job_id)
        )
        analysis_id = analysis.job_id
        department_id = analysis.department_id

    path = f"/staff/reports/{report_id}"
    page = client.get(path)
    assert "Demo municipal priority policy · v1.0 · §3.1" in page.text
    assert SCHOOL_LEAK in page.text and SCHOOL_BLOCKED in page.text
    endpoint = f"{path}/triage/{analysis_id}/decision"
    assert "Pending review" in page.text and "Apply suggestion" in page.text
    assert "Official department" in page.text and "Provisional: Water" in page.text
    assert "Run again" not in page.text
    form = {"decision": "accept", "version": 1, "csrf_token": csrf(page)}
    with ThreadPoolExecutor(max_workers=2) as callers:
        responses = list(
            callers.map(
                lambda _: client.post(endpoint, data=form, follow_redirects=False),
                range(2),
            )
        )
    assert sorted(response.status_code for response in responses) == [303, 409]
    refreshed = client.get(path)
    assert "Applied by staff" in refreshed.text and "Suggestion applied" in refreshed.text
    assert "by reviewer" in refreshed.text and "Priority Awaiting review → High" in refreshed.text
    assert "Apply suggestion" not in refreshed.text
    with sessions() as session:
        saved = session.get_one(Report, report_id)
        assert (saved.priority, saved.department_id, saved.version) == ("high", department_id, 2)
        event = session.scalars(
            select(ReportEvent).where(ReportEvent.analysis_id == analysis_id)
        ).one()
        assert event.action == "triage_accepted" and event.created_at is not None
        assert event.previous_priority is None and event.new_priority == "high"
        assert event.previous_department_id is None and event.new_department_id == department_id
        assert session.get_one(StaffUser, event.actor_id).username == "reviewer"


def test_f17_worker_keeps_unrelated_photo_visible_without_a_priority_to_apply(
    chat, client, sessions
):
    case = next(case for case in load_corpus().final if case.id == "F17")
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions, case.description, photo=True)
    finish_photo(sessions, report_id, case.photo_observation)
    run_worker(sessions, FixtureEvidence(
        ("water_leak", 1, "present"), ("school_access_blocked", 2, "present")
    ))
    with sessions() as session:
        analysis = latest_result(session, report_id)
        assert analysis.policy_rule_id is None
        assert "same incident" in analysis.review_reason
        assert session.get_one(Report, report_id).priority is None
        analysis_id = analysis.job_id
    path = f"/staff/reports/{report_id}"
    page = client.get(path)
    assert "Cedar School" in page.text and "Olive School" in page.text
    assert "Apply suggestion" not in page.text and "Apply suggested department" in page.text
    assert client.post(
        f"{path}/triage/{analysis_id}/decision",
        data={"csrf_token": csrf(page), "version": 1, "decision": "accept", "priority": "high"},
        follow_redirects=False,
    ).status_code == 303
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert report.department_id == report.provisional_department_id and report.priority is None


@pytest.mark.parametrize("change", ["retired", "edited", "mapping", "new_analysis", "legacy"])
def test_changed_policy_mapping_or_analysis_cannot_be_applied(
    chat, client, sessions, change
):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    path = f"/staff/reports/{report_id}"
    token = csrf(client.get(path))
    with sessions.begin() as session:
        analysis = latest_result(session, report_id)
        analysis_id = analysis.job_id
        policy = session.get_one(PolicyRule, analysis.policy_rule_id)
        if change == "retired":
            policy.active = False
        elif change == "edited":
            policy.priority = "high"
        elif change == "mapping":
            session.get_one(Department, analysis.department_id).code = "utility"
        elif change == "new_analysis":
            queue_triage(session, report_id)
        else:
            analysis.policy_snapshot = None

    page = client.get(path).text
    assert "Apply suggestion" not in page
    if change == "edited":
        assert "Suggested priority" in page and ">Medium<" in page
    assert client.post(
        f"{path}/triage/{analysis_id}/decision",
        data={"csrf_token": token, "version": 1, "decision": "accept"},
    ).status_code == 409
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert report.priority is None and report.department_id is None
        assert session.scalar(
            select(ReportEvent.id).where(ReportEvent.analysis_id == analysis_id)
        ) is None


def test_a_pending_decision_expires_when_report_closes_even_if_reopened(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    with sessions() as session:
        analysis_id = latest_result(session, report_id).job_id
    path = f"/staff/reports/{report_id}"
    token = csrf(client.get(path))
    for status_version, status in enumerate(("closed", "open"), start=1):
        assert client.post(
            f"{path}/status",
            data={"csrf_token": token, "status_version": status_version, "status": status},
            follow_redirects=False,
        ).status_code == 303
        assert "Outdated" in client.get(path).text
        assert client.post(
            f"{path}/triage/{analysis_id}/decision",
            data={"csrf_token": token, "version": status_version + 1, "decision": "accept"},
        ).status_code == 409


def test_pending_decision_requires_reviewer_and_report_scope(chat, client, sessions):
    report_id = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    with sessions() as session:
        analysis_id = latest_result(session, report_id).job_id
    path = f"/staff/reports/{report_id}/triage/{analysis_id}/decision"
    form = {"version": 1, "decision": "accept", "csrf_token": "invalid"}
    assert client.post(path, data=form).status_code == 401
    seed_staff(sessions)
    sign_in(client)
    assert client.post(path, data=form).status_code == 403
    token = csrf(client.get(f"/staff/reports/{report_id}"))
    with sessions.begin() as session:
        session.add(Municipality(id="foreign", name="Other municipality"))
        session.flush()
        session.get_one(Report, report_id).municipality_id = "foreign"
    assert client.post(path, data={**form, "csrf_token": token}).status_code == 404


@pytest.mark.parametrize(
    ("description", "photo", "findings", "reason"),
    [
        (
            "تسرب مياه قرب المدرسة.",
            None,
            [("water_leak", 1, "present"), ("school_access_blocked", 1, "present")],
            "mentions a school",
        ),
        (
            "Water leak blocks the school entrance.",
            "The school entrance is open and passable.",
            [("water_leak", 1, "present"), ("school_access_blocked", 1, "present")],
            "evidence conflicts",
        ),
        (
            "Please check the street.",
            None,
            [("water_leak", 99, "present")],
            "does not establish",
        ),
        (
            "There might be a water leak.",
            None,
            [("water_leak", 1, "present")],
            "uncertain",
        ),
        (
            "Water leak in the street.",
            "The only route for emergency vehicles is blocked.",
            [("emergency_route_blocked", 2, "present")],
            "does not establish",
        ),
        (
            "A pothole in the road at the school entrance of cedar school.",
            "The school entrance of olive school is blocked by the pothole.",
            [("road_damage", 1, "present"), ("school_access_blocked", 2, "present")],
            "same incident",
        ),
        (
            "Water leaking from a pipe near Cedar School.",
            "The Cedar School gate is blocked by construction fencing near a water leak.",
            [("water_leak", 1, "present"), ("school_access_blocked", 2, "present")],
            "same incident",
        ),
    ],
)
def test_missing_conflicting_or_uncertain_evidence_is_held_for_review(
    chat, sessions, description, photo, findings, reason
):
    category = "roads" if "pothole" in description else "water"
    report_id = submit_report(chat, sessions, description, photo=bool(photo), category=category)
    if photo:
        finish_photo(sessions, report_id, photo)
    run_worker(sessions, FixtureEvidence(*findings))
    with sessions() as session:
        analysis = latest_result(session, report_id)
        assert analysis.policy_rule_id is None and reason in analysis.review_reason
        assert session.get_one(Report, report_id).priority is None


def test_only_emergency_access_blocked_can_support_critical_priority(chat, sessions):
    report_id = submit_report(
        chat,
        sessions,
        "The only route for emergency vehicles is blocked.",
        category="roads",
    )
    run_worker(sessions, FixtureEvidence(("emergency_route_blocked", 1, "present")))
    with sessions() as session:
        result = latest_result(session, report_id)
        rule = session.get_one(PolicyRule, result.policy_rule_id)
        assert (rule.code, rule.priority) == ("DEMO-EMERGENCY", "critical")


def test_stale_suggestion_cannot_override_manual_routing(chat, client, sessions):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    with sessions.begin() as session:
        claim = claim_next(session, datetime.now(UTC), ("triage",))
        assert claim is not None
        roads = session.scalar(select(Department.id).where(Department.code == "roads"))
        result = TriageWorkflow(FixtureEvidence(("water_leak", 1, "present"))).run(
            prepare_triage(session, report_id)
        )
        assert result.policy_rule_id is not None
    path = f"/staff/reports/{report_id}"
    token = csrf(client.get(path))
    assert (
        client.post(
            f"{path}/route",
            data={"csrf_token": token, "version": 1, "department_id": roads},
            follow_redirects=False,
        ).status_code
        == 303
    )
    with sessions.begin() as session:
        finish_claim(session, claim, datetime.now(UTC), None, result)
    analysis_id = claim.job_id
    assert "Outdated" in client.get(path).text
    response = client.post(
        f"{path}/triage/{analysis_id}/decision",
        data={"csrf_token": token, "version": 2, "decision": "accept"},
    )
    assert response.status_code == 409
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert report.department_id == roads and report.priority is None
        assert (
            session.scalar(
                select(ReportEvent).where(ReportEvent.analysis_id == analysis_id)
            )
            is None
        )


@pytest.mark.parametrize(("decision", "priority"), [("edit", "low"), ("dismiss", None)])
def test_manual_review_is_preserved_and_analysis_cannot_be_rerun(
    chat, client, sessions, decision, priority
):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        analysis = latest_result(session, report_id)
        analysis_id = analysis.job_id
        roads_dept = session.scalar(
            select(Department.id).where(Department.code == "roads")
        )
    path = f"/staff/reports/{report_id}"
    token = csrf(client.get(path))
    review = {
        "csrf_token": token,
        "version": 1,
        "decision": decision,
        "priority": "low",
        "department_id": roads_dept,
    }
    assert (
        client.post(
            f"{path}/triage/{analysis_id}/decision",
            data={**review, "csrf_token": "wrong"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{path}/triage/{analysis_id}/decision", data=review, follow_redirects=False
        ).status_code
        == 303
    )
    version = 2 if decision == "edit" else 1
    for _ in range(2):
        assert (
            client.post(
                f"{path}/triage/run",
                data={"csrf_token": token, "version": version},
                follow_redirects=False,
            ).status_code
            == 409
        )
    assert (
        client.post(
            f"{path}/triage/{analysis_id}/decision", data={**review, "version": version}
        ).status_code
        == 409
    )
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(TriageAnalysis)) == 1
        assert latest_result(session, report_id).job_id == analysis_id
        report = session.get_one(Report, report_id)
        assert report.priority == priority
        assert report.department_id == (
            roads_dept if decision == "edit" else None
        )
        event = session.scalars(
            select(ReportEvent).where(ReportEvent.analysis_id == analysis_id)
        ).one()
        assert event.action == (
            "triage_edited" if decision == "edit" else "triage_dismissed"
        )
        assert event.previous_department_id is None and event.previous_priority is None
        assert (event.new_department_id, event.new_priority) == (report.department_id, priority)
        assert session.get_one(StaffUser, event.actor_id).username == "reviewer"


def test_interrupted_triage_claim_is_recovered_once(chat, sessions):
    report_id = submit_report(chat, sessions)
    with sessions.begin() as session:
        abandoned = claim_next(session, datetime.now(UTC), ("triage",))
        assert abandoned is not None
        session.get_one(TelegramJob, abandoned.job_id).lease_until = datetime.now(
            UTC
        ) - timedelta(seconds=1)
    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    with sessions.begin() as session:
        finish_claim(
            session,
            abandoned,
            datetime.now(UTC),
            None,
            TriageResult(1, None, None, "Late result", [], []),
        )
        result = latest_result(session, report_id)
        job = session.get_one(TelegramJob, abandoned.job_id)
        assert (job.attempts, job.state) == (2, "sent")
        assert result.policy_rule_id is not None and result.review_reason is None
        report = session.get_one(Report, report_id)
        assert (report.priority, report.version) == (None, 1)
        assert (
            session.scalar(
                select(func.count())
                .select_from(ReportEvent)
                .where(ReportEvent.analysis_id == result.job_id)
            )
            == 0
        )
