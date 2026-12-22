# Exercise the advisory graph, evidence validation, checkpoint retries, re-analysis and staff approval.
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import func, select

from balagh.jobs import JobError, queue_triage
from balagh.media_progress import finish_media_attempt, start_media_attempt
from balagh.models import (
    Department,
    DuplicateCandidate,
    MunicipalAISettings,
    Municipality,
    PolicyRule,
    Report,
    ReportCategory,
    ReportEvent,
    ReportPhoto,
    StaffUser,
    TelegramJob,
    TriageAnalysis,
)
from balagh.triage.checkpoints import TriageCheckpoints, read_progress
from balagh.triage.evidence import Finding, GroqEvidenceProvider
from balagh.triage.provenance import read_suggestion_provenance
from balagh.triage.store import latest_triage_job, prepare_triage
from balagh.triage.workflow import OBSERVATIONS, TriageResult, TriageWorkflow
from balagh.worker import (
    LEASE_DURATION,
    MAX_ATTEMPTS,
    claim_next,
    deliver_next,
    finish_claim,
)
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
    chat,
    sessions,
    description=LEAK,
    *,
    pin=PIN,
    photo=False,
    category="water",
    pilot=False,
):
    chat.enter_category(category)
    assert chat.post(chat.message(text=description)).status_code == 200
    if not pilot:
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
    chat.finish_photo_step_if_present()
    if pilot:
        assert chat.post(chat.message(location=pin)).status_code == 200
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    with sessions() as session:
        return session.scalar(select(Report.id).order_by(Report.id.desc()).limit(1))


def finish_photo(sessions, report_id, text, *, position=1, model=None):
    jpeg = BytesIO()
    Image.new("RGB", (32, 24), "#dedede").save(jpeg, format="JPEG")
    with sessions.begin() as session:
        attachment = session.get_one(ReportPhoto, (report_id, position))
        attachment.jpeg_bytes = jpeg.getvalue()
        attachment.telegram_file_id = None
        attachment.observation = text
        photo_job = session.scalars(
            select(TelegramJob).where(
                TelegramJob.report_id == report_id,
                TelegramJob.kind == "observe_photo",
                func.coalesce(TelegramJob.payload["position"].as_integer(), 1)
                == position,
            )
        ).one()
        photo_job.state = "sent"
        if model:
            now = datetime.now(UTC)
            photo_job.attempts = 1
            start_media_attempt(photo_job, now, "Fixture vision", model)
            finish_media_attempt(photo_job, now, "succeeded")


def run_worker(sessions, evidence, *, embeddings=None, evidence_model=None, embedding_model=None):
    workflow = TriageWorkflow(
        evidence, embeddings, evidence_model=evidence_model, embedding_model=embedding_model,
    )
    telegram = FakeTelegram()
    for _ in range(40):
        if not deliver_next(sessions, telegram, triage=workflow):
            return
    pytest.fail("The worker did not finish the ready triage jobs")


def test_paused_evidence_and_embeddings_leave_lexical_matching_and_staff_authority(chat, sessions):
    earlier_id = submit_report(chat, sessions)
    report_id = submit_report(chat, sessions)
    with sessions.begin() as session:
        session.add(MunicipalAISettings(
            municipality_id="demo", evidence_and_priority=False, semantic_duplicates=False,
        ))

    class UnexpectedEmbeddings:
        def embed(self, texts):
            pytest.fail("Paused semantic matching must not call the provider")

    evidence = FixtureEvidence(("water_leak", 1, "present"))
    workflow = TriageWorkflow(evidence, UnexpectedEmbeddings())
    sender = FakeTelegram()
    while deliver_next(sessions, sender, triage=workflow, municipal_ai_settings_enabled=True):
        pass
    assert not evidence.received
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert report.priority is None and report.department_id is None
        job = latest_triage_job(session, report_id)
        assert set(read_progress(job).stages) == {"lexical_duplicates"}
        analysis = session.get_one(TriageAnalysis, job.id)
        assert "paused" in analysis.review_reason and analysis.policy_rule_id is None
        assert session.scalar(select(DuplicateCandidate.matched_report_id).where(
            DuplicateCandidate.analysis_id == job.id,
        )) == earlier_id


class TriageResponses:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = 0

    def complete(self, payload):
        self.calls += 1
        return next(self.responses)


def test_invalid_evidence_retries_and_reuses_finished_stage_after_lease_expiry(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions)
    responses = TriageResponses(
        '{"findings":[{"fact":"water_leak","evidence_id":99,"assessment":"present"}]}',
        '{"findings":[{"fact":"water_leak","evidence_id":1,"assessment":"present"}]}',
    )
    run_worker(
        sessions,
        GroqEvidenceProvider(responses, "test-model"),
        evidence_model="test-model",
    )
    with sessions.begin() as session:
        job = latest_triage_job(session, report_id)
        assert job.state == "pending" and job.attempts == 1
        stages = read_progress(job).stages
        assert stages["evidence"].state == "retrying"
        assert stages["lexical_duplicates"].state == "succeeded"
        assert stages["lexical_duplicates"].attempts == 1
        now = datetime.now(UTC)
        job.run_at = now - timedelta(seconds=1)
        session.flush()
        abandoned = claim_next(session, now, ("triage",))
        assert abandoned is not None
        job.lease_until = now - timedelta(seconds=1)

    run_worker(
        sessions,
        GroqEvidenceProvider(responses, "test-model"),
        evidence_model="test-model",
    )
    with sessions() as session:
        job = latest_triage_job(session, report_id)
        stages = read_progress(job).stages
        assert job.state == "sent" and job.attempts == 3
        assert responses.calls == stages["evidence"].attempts == 2
        assert (
            stages["evidence"].model == "test-model"
            and stages["evidence"].state == "succeeded"
        )
        assert (
            stages["lexical_duplicates"].attempts == 1
            and stages["priority"].attempts == 1
        )
        assert latest_result(session, report_id).policy_rule_id is not None
        assert session.get_one(Report, report_id).priority is None
    assert "test-model" in client.get(f"/staff/reports/{report_id}").text


def test_invalid_evidence_uses_bounded_budget_and_still_saves_duplicates(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    earlier = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence())
    later = submit_report(chat, sessions)
    responses = TriageResponses(*("invalid JSON",) * MAX_ATTEMPTS)
    for attempt in range(MAX_ATTEMPTS):
        run_worker(sessions, GroqEvidenceProvider(responses, "test-model"))
        with sessions.begin() as session:
            job = latest_triage_job(session, later)
            assert job.attempts == attempt + 1
            if attempt < MAX_ATTEMPTS - 1:
                assert job.state == "pending"
                job.run_at = datetime.now(UTC) - timedelta(seconds=1)
    with sessions() as session:
        job = latest_triage_job(session, later)
        assert job.state == "sent" and responses.calls == MAX_ATTEMPTS
        stages = read_progress(job).stages
        assert (stages["evidence"].state, stages["evidence"].attempts) == (
            "failed",
            MAX_ATTEMPTS,
        )
        assert stages["lexical_duplicates"].attempts == 1
        assert latest_result(session, later).policy_rule_id is None
        assert (
            session.get_one(DuplicateCandidate, (job.id, earlier)).text_similarity
            == 1.0
        )
        assert session.get_one(Report, later).priority is None
    page = client.get(f"/staff/reports/{later}")
    assert (
        "Evidence extraction unavailable" in page.text
        and "Groq returned invalid triage evidence" in page.text
    )


def test_replaced_lease_cannot_commit_stage_output(chat, sessions):
    report_id = submit_report(chat, sessions)
    now = datetime.now(UTC)
    with sessions.begin() as session:
        claim = claim_next(session, now, ("triage",))
        assert claim is not None
    checkpoints = TriageCheckpoints(
        sessions, claim, 1, can_retry=True, lease_duration=LEASE_DURATION
    )

    def lose_lease():
        with sessions.begin() as session:
            job = latest_triage_job(session, report_id)
            job.lease_until = now - timedelta(seconds=1)
            session.flush()
            next_claim = claim_next(session, now, ("triage",))
            assert next_claim is not None and next_claim.token != claim.token
        return []

    with pytest.raises(JobError, match="claim was replaced"):
        checkpoints.execute(
            "evidence", "test-input", OBSERVATIONS, lose_lease, provider="Fixture"
        )
    with sessions() as session:
        job = latest_triage_job(session, report_id)
        stage = read_progress(job).stages["evidence"]
        assert stage.state == "running" and stage.output is None
        assert session.get(TriageAnalysis, job.id) is None


def test_admin_reanalysis_creates_a_new_version_and_preserves_prior_review(
    chat, client, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    report_id = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence(("water_leak", 1, "present")))
    with sessions() as session:
        old_analysis_id = latest_result(session, report_id).job_id
    path = f"/staff/reports/{report_id}"
    old_decision = f"{path}/triage/{old_analysis_id}/decision"
    assert (
        client.post(
            old_decision,
            data={
                "version": 1,
                "csrf_token": csrf(client.get(path)),
                "decision": "accept",
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    with sessions.begin() as session:
        report = session.get_one(Report, report_id)
        official = report.status, report.priority, report.department_id, report.version
        staff = session.scalar(select(StaffUser))
        staff.role = "reviewer"
    request_path = f"{path}/triage/{old_analysis_id}/reanalyze"
    data = {"version": official[-1], "csrf_token": csrf(client.get(path))}
    assert client.post(request_path, data=data).status_code == 403
    with sessions.begin() as session:
        session.scalar(select(StaffUser)).role = "admin"
    assert "Request re-analysis" in client.get(path).text
    assert (
        client.post(request_path, data=data, follow_redirects=False).status_code == 303
    )
    assert client.post(request_path, data=data).status_code == 409
    assert (
        client.post(old_decision, data={**data, "decision": "dismiss"}).status_code
        == 409
    )
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert (
            report.status,
            report.priority,
            report.department_id,
            report.version,
        ) == official
        new_job = latest_triage_job(session, report_id)
        assert (
            new_job.id != old_analysis_id and new_job.payload["analysis_version"] == 2
        )
        assert new_job.payload["previous_job_id"] == old_analysis_id
        assert session.get_one(TriageAnalysis, new_job.id).policy_rule_id is None
        assert (
            session.get_one(TriageAnalysis, old_analysis_id).policy_rule_id is not None
        )
        prior = session.scalar(
            select(ReportEvent).where(ReportEvent.analysis_id == old_analysis_id)
        )
        requested = session.scalar(
            select(ReportEvent).where(
                ReportEvent.action == "triage_reanalysis_requested"
            )
        )
        assert (
            prior.action == "triage_accepted" and requested.actor_id == prior.actor_id
        )
    page = client.get(path)
    assert (
        "Earlier analyses" in page.text
        and "Analysis version 2" in page.text
        and "Suggestion applied" in page.text
    )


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
        provenance = read_suggestion_provenance(session.get_one(TelegramJob, analysis.job_id))
        assert provenance.submitted_category == "water"
        assert session.get_one(ReportCategory, provenance.category_id).code == "water"
        assert {
            item["fact"]: (item["source"], item["quote"])
            for item in analysis.observations
        } == {
            "water_leak": ("description", SCHOOL_LEAK),
            "school_access_blocked": ("photo", SCHOOL_BLOCKED),
        }
        report = session.get_one(Report, report_id)
        assert (report.department_id, report.priority, report.version) == (
            None,
            None,
            1,
        )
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
    assert "Municipal category mapping" in page.text and "Priority evidence" in page.text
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
    assert (
        "Applied by staff" in refreshed.text and "Suggestion applied" in refreshed.text
    )
    assert (
        "by reviewer" in refreshed.text
        and "Priority Awaiting review → High" in refreshed.text
    )
    assert "Apply suggestion" not in refreshed.text
    with sessions() as session:
        saved = session.get_one(Report, report_id)
        assert (saved.priority, saved.department_id, saved.version) == (
            "high",
            department_id,
            2,
        )
        event = session.scalars(
            select(ReportEvent).where(ReportEvent.analysis_id == analysis_id)
        ).one()
        assert event.action == "triage_accepted" and event.created_at is not None
        assert event.previous_priority is None and event.new_priority == "high"
        assert (
            event.previous_department_id is None
            and event.new_department_id == department_id
        )
        assert session.get_one(StaffUser, event.actor_id).username == "reviewer"


def test_f17_worker_keeps_unrelated_photo_visible_without_a_priority_to_apply(
    chat, client, sessions
):
    case = next(case for case in load_corpus().final if case.id == "F17")
    seed_staff(sessions)
    sign_in(client)
    report_id = submit_report(chat, sessions, case.description, photo=True)
    finish_photo(sessions, report_id, case.photo_observation)
    run_worker(
        sessions,
        FixtureEvidence(
            ("water_leak", 1, "present"), ("school_access_blocked", 2, "present")
        ),
    )
    with sessions() as session:
        analysis = latest_result(session, report_id)
        assert analysis.policy_rule_id is None
        assert "same incident" in analysis.review_reason
        assert session.get_one(Report, report_id).priority is None
        analysis_id = analysis.job_id
    path = f"/staff/reports/{report_id}"
    page = client.get(path)
    assert "Cedar School" in page.text and "Olive School" in page.text
    assert "Priority evidence" not in page.text
    assert (
        "Apply suggestion" not in page.text
        and "Apply suggested department" in page.text
    )
    assert (
        client.post(
            f"{path}/triage/{analysis_id}/decision",
            data={
                "csrf_token": csrf(page),
                "version": 1,
                "decision": "accept",
                "priority": "high",
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert (
            report.department_id == report.provisional_department_id
            and report.priority is None
        )


@pytest.mark.parametrize(
    "change", ["retired", "edited", "mapping", "new_analysis", "legacy"]
)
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
            category = session.scalars(
                select(ReportCategory).where(ReportCategory.code == "water")
            ).one()
            category.department_id = None
        elif change == "new_analysis":
            queue_triage(session, report_id)
        else:
            analysis.policy_snapshot = None

    page = client.get(path).text
    assert "Apply suggestion" not in page
    if change == "edited":
        assert "Suggested priority" in page and ">Medium<" in page
    assert (
        client.post(
            f"{path}/triage/{analysis_id}/decision",
            data={"csrf_token": token, "version": 1, "decision": "accept"},
        ).status_code
        == 409
    )
    with sessions() as session:
        report = session.get_one(Report, report_id)
        assert report.priority is None and report.department_id is None
        assert (
            session.scalar(
                select(ReportEvent.id).where(ReportEvent.analysis_id == analysis_id)
            )
            is None
        )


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
        assert (
            client.post(
                f"{path}/status",
                data={
                    "csrf_token": token,
                    "status_version": status_version,
                    "status": status,
                },
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert "Outdated" in client.get(path).text
        assert (
            client.post(
                f"{path}/triage/{analysis_id}/decision",
                data={
                    "csrf_token": token,
                    "version": status_version + 1,
                    "decision": "accept",
                },
            ).status_code
            == 409
        )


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
            "The only route for emergency vehicles may be blocked by a pothole in the road at Cedar School.",
            None,
            [("emergency_route_blocked", 1, "present"), ("road_damage", 1, "present")],
            "mentions a school",
        ),
        (
            (
                "The only route for emergency vehicles is blocked by a pothole in the road at Cedar School. "
                "The only route for emergency vehicles is open."
            ),
            None,
            [("emergency_route_blocked", 1, "present"), ("road_damage", 1, "present")],
            "evidence conflicts",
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
    report_id = submit_report(
        chat, sessions, description, photo=bool(photo), category=category
    )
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
        assert report.department_id == (roads_dept if decision == "edit" else None)
        event = session.scalars(
            select(ReportEvent).where(ReportEvent.analysis_id == analysis_id)
        ).one()
        assert event.action == (
            "triage_edited" if decision == "edit" else "triage_dismissed"
        )
        assert event.previous_department_id is None and event.previous_priority is None
        assert (event.new_department_id, event.new_priority) == (
            report.department_id,
            priority,
        )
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
