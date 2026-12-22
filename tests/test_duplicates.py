# Verify duplicate eligibility, lexical/semantic matches, staff decisions and recurrence after a verified repair.
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from balagh.models import DuplicateCandidate, DuplicateDecision, Report
from balagh.triage.duplicates import rank_candidates
from balagh.triage.embeddings import EmbeddingUnavailable
from evals.cases import fixture_reports, load_corpus
from test_staff import csrf, seed_staff, sign_in
from test_triage import FixtureEvidence, latest_result, run_worker, submit_report


def nearby_reports(chat, sessions):
    earlier_id = submit_report(chat, sessions, "تَسَرُّب مياه من الأنبوب في الشارع.")
    later_id = submit_report(
        chat,
        sessions,
        "تسرب مياه من الانبوب في الشارع!",
        pin={"latitude": 31.53117, "longitude": 35.0950},
    )
    return earlier_id, later_id


def report_fields(session):
    return session.execute(
        select(
            Report.id,
            Report.department_id,
            Report.priority,
            Report.version,
            Report.repaired_at,
        ).order_by(Report.id)
    ).all()


def test_linked_reports_keep_their_fields_and_show_the_decision_on_both_pages(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    earlier_id, later_id = nearby_reports(chat, sessions)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        job_id = latest_result(session, later_id).job_id
        candidate = session.get_one(DuplicateCandidate, (job_id, earlier_id))
        assert candidate.text_similarity == 1 and 0 < candidate.distance_meters < 20
        before = report_fields(session)

    later = f"/staff/reports/{later_id}"
    page = client.get(later)
    assert f"BLG-{earlier_id:06d}" in page.text and "100% shared terms" in page.text
    data = {"csrf_token": csrf(page), "version": 1, "outcome": "linked"}
    assert (
        client.post(
            f"{later}/triage/{job_id}/duplicates/{earlier_id}",
            data=data,
            follow_redirects=False,
        ).status_code
        == 303
    )
    for report_id in (earlier_id, later_id):
        refreshed = client.get(f"/staff/reports/{report_id}")
        assert (
            refreshed.status_code == 200
            and "Linked as same incident by reviewer" in refreshed.text
        )
    with sessions() as session:
        assert report_fields(session) == before
        decision = session.get_one(DuplicateDecision, (earlier_id, later_id))
        assert decision.outcome == "linked" and decision.actor_id > 0


def test_recurrence_after_completed_repair_stays_separate(chat, client, sessions):
    seed_staff(sessions)
    sign_in(client)
    earlier_id, later_id = nearby_reports(chat, sessions)
    with sessions.begin() as session:
        earlier = session.get_one(Report, earlier_id)
        later = session.get_one(Report, later_id)
        earlier.created_at = later.created_at - timedelta(hours=2)
        earlier.repaired_at = later.created_at - timedelta(hours=1)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        analysis_id = latest_result(session, later_id).job_id
        assert session.get(DuplicateCandidate, (analysis_id, earlier_id)) is None
        assert session.scalar(select(DuplicateDecision)) is None
    assert "Repair completed" in client.get(f"/staff/reports/{earlier_id}").text
    assert (
        "No possible duplicates found." in client.get(f"/staff/reports/{later_id}").text
    )


def test_matching_report_submitted_after_closure_stays_separate(chat, client, sessions):
    seed_staff(sessions)
    sign_in(client)
    earlier_id = submit_report(chat, sessions)
    path = f"/staff/reports/{earlier_id}"
    response = client.post(
        f"{path}/status",
        data={
            "csrf_token": csrf(client.get(path)),
            "status_version": 1,
            "status": "closed",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    later_id = submit_report(chat, sessions)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        analysis_id = latest_result(session, later_id).job_id
        assert session.get(DuplicateCandidate, (analysis_id, earlier_id)) is None


def test_dismissal_is_saved_and_duplicate_action_cannot_be_replayed(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    earlier_id, later_id = nearby_reports(chat, sessions)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        job_id = latest_result(session, later_id).job_id
    path = f"/staff/reports/{later_id}"
    token = csrf(client.get(path))
    body = {"csrf_token": token, "version": 1, "outcome": "dismissed"}
    target = f"{path}/triage/{job_id}/duplicates/{earlier_id}"
    assert client.post(target, data=body, follow_redirects=False).status_code == 303
    assert (
        client.post(
            f"{path}/triage/run",
            data={"csrf_token": token, "version": 1},
            follow_redirects=False,
        ).status_code
        == 409
    )
    with sessions() as session:
        assert latest_result(session, later_id).job_id == job_id
        assert (
            session.get_one(DuplicateDecision, (earlier_id, later_id)).outcome
            == "dismissed"
        )
    refreshed = client.get(path)
    assert (
        "Candidate dismissed by reviewer" in refreshed.text
        and "Link as same incident" not in refreshed.text
    )
    assert client.post(target, data={**body, "outcome": "linked"}).status_code == 409


def test_old_and_distant_reports_are_not_candidates(chat, sessions):
    old = submit_report(chat, sessions)
    submit_report(chat, sessions, pin={"latitude": 32.1, "longitude": 35.0950})
    latest = submit_report(chat, sessions)
    with sessions.begin() as session:
        session.get_one(Report, old).created_at = datetime.now(UTC) - timedelta(days=4)
    run_worker(sessions, FixtureEvidence())
    with sessions() as session:
        job_id = latest_result(session, latest).job_id
        assert (
            session.scalar(
                select(DuplicateCandidate).where(
                    DuplicateCandidate.analysis_id == job_id
                )
            )
            is None
        )


class MatchingEmbeddings:
    def embed(self, texts):
        return [(1.0, 0.0)] * len(texts)


class UnavailableEmbeddings:
    def embed(self, texts):
        raise EmbeddingUnavailable("fixture outage")


def test_paraphrase_candidate_stores_lexical_and_semantic_evidence(
    chat, client, sessions
):
    seed_staff(sessions)
    sign_in(client)
    earlier_id = submit_report(chat, sessions, "تسرب مياه من أنبوب السوق.")
    later_id = submit_report(chat, sessions, "المي نازلة عند الدكان.")

    run_worker(sessions, FixtureEvidence(), embeddings=MatchingEmbeddings())

    with sessions() as session:
        analysis_id = latest_result(session, later_id).job_id
        candidate = session.get_one(DuplicateCandidate, (analysis_id, earlier_id))
        assert candidate.text_similarity == 0.0
        assert candidate.semantic_similarity == 1.0
        assert session.scalar(select(DuplicateDecision)) is None
    page = client.get(f"/staff/reports/{later_id}")
    assert f"BLG-{earlier_id:06d}" in page.text
    assert "Semantic similarity 1.00" in page.text


def test_embedding_failure_keeps_the_normal_lexical_worker_path(chat, sessions):
    earlier_id, later_id = nearby_reports(chat, sessions)

    run_worker(sessions, FixtureEvidence(), embeddings=UnavailableEmbeddings())

    with sessions() as session:
        analysis_id = latest_result(session, later_id).job_id
        candidate = session.get_one(DuplicateCandidate, (analysis_id, earlier_id))
        assert candidate.text_similarity == 1.0
        assert candidate.semantic_similarity is None


def test_embeddings_respect_category_distance_age_municipality_and_repair():
    by_id = {case.id: case for case in load_corpus().final}
    for fixture_id in ("F14", "F22", "F23"):
        report, history = fixture_reports(by_id[fixture_id])
        assert rank_candidates(report, history) == []
        assert rank_candidates(report, history, MatchingEmbeddings()) == []
