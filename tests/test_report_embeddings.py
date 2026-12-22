# Check durable report vector reuse, exact model/input checks, and isolated semantic retry behavior.
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from balagh.jobs import queue_triage
from balagh.knowledge_ingestion import MODEL_VERSION, ingest_next
from balagh.knowledge_models import KnowledgeChunk, KnowledgeVersion
from balagh.models import DuplicateCandidate, Report, ReportEmbedding
from balagh.triage.checkpoints import read_progress
from balagh.triage.report_embeddings import ReportEmbeddingCache
from balagh.triage.store import latest_triage_job
from balagh.triage.workflow import TriageWorkflow
from balagh.worker import deliver_next
from test_knowledge import FixtureKnowledgeEmbeddings, change, upload
from test_staff import seed_staff, sign_in
from test_triage import FixtureEvidence, submit_report
from test_worker import FakeTelegram

DESCRIPTION = "synthetic pothole on cedar school road"
NEW_DESCRIPTION = "synthetic pothole near cedar school road"


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"pilot_workflow_enabled": True, "knowledge_base_enabled": True})


def run_triage(sessions, embeddings, *, model=MODEL_VERSION):
    cache = ReportEmbeddingCache(sessions, embeddings, model)
    workflow = TriageWorkflow(
        FixtureEvidence(), embeddings, embedding_model=model,
        report_embeddings=cache,
    )
    sender = FakeTelegram()
    for _ in range(40):
        if not deliver_next(sessions, sender, triage=workflow):
            return cache
    pytest.fail("The report jobs did not settle.")


def test_report_embeddings_persist_across_worker_restart_and_feed_knowledge_ingestion(client, chat, sessions):
    earlier = submit_report(chat, sessions, DESCRIPTION, pilot=True, category="roads")
    later = submit_report(chat, sessions, NEW_DESCRIPTION, pilot=True, category="roads")
    provider = FixtureKnowledgeEmbeddings()
    run_triage(sessions, provider)
    assert provider.calls == [[NEW_DESCRIPTION, DESCRIPTION]]

    with sessions.begin() as session:
        saved = session.scalars(select(ReportEmbedding)).all()
        assert {entry.report_id for entry in saved} == {earlier, later}
        assert {entry.model_version for entry in saved} == {MODEL_VERSION}
        job = latest_triage_job(session, later)
        assert session.get(DuplicateCandidate, (job.id, earlier)) is not None
        queue_triage(session, later)

    unavailable = FixtureKnowledgeEmbeddings(fail=True)
    cache = run_triage(sessions, unavailable)
    assert unavailable.calls == []
    with sessions() as session:
        job = latest_triage_job(session, later)
        assert job.state == "sent"
        assert session.get(DuplicateCandidate, (job.id, earlier)) is not None

    seed_staff(sessions, role="admin")
    sign_in(client)
    href = upload(client, file=("synthetic.txt", DESCRIPTION.encode(), "text/plain"))
    for _ in range(5):
        if not ingest_next(sessions, unavailable, report_embeddings=cache):
            break
    assert unavailable.calls == []
    assert change(client, href, "activate", confirmed=True).status_code == 303
    with sessions() as session:
        vector = session.scalars(select(KnowledgeChunk)).one().embedding
        cached = session.scalars(select(ReportEmbedding).where(ReportEmbedding.report_id == earlier)).one()
        assert list(vector) == list(cached.embedding)
        assert session.scalars(select(KnowledgeVersion)).one().status == "active"


def test_report_embedding_reuse_checks_model_municipality_and_exact_input(chat, sessions):
    earlier = submit_report(chat, sessions, DESCRIPTION, pilot=True, category="roads")
    later = submit_report(chat, sessions, NEW_DESCRIPTION, pilot=True, category="roads")
    provider = FixtureKnowledgeEmbeddings()
    cache = run_triage(sessions, provider)
    assert len(provider.calls) == 1

    cache.embed_document_chunks("other", [DESCRIPTION])
    cache.embed_document_chunks("demo", [DESCRIPTION + "."])
    assert provider.calls[-2:] == [[DESCRIPTION], [DESCRIPTION + "."]]
    with sessions.begin() as session:
        queue_triage(session, later)
    changed_model = FixtureKnowledgeEmbeddings()
    next_model = MODEL_VERSION + "-next"
    run_triage(sessions, changed_model, model=next_model)
    assert changed_model.calls == [[NEW_DESCRIPTION, DESCRIPTION]]
    with sessions() as session:
        entries = session.scalars(select(ReportEmbedding)).all()
        assert {(row.report_id, row.model_version) for row in entries} == {
            (earlier, MODEL_VERSION), (later, MODEL_VERSION), (earlier, next_model), (later, next_model),
        }
        assert session.get_one(Report, later).priority is None


def test_uncached_report_embedding_failure_retries_only_semantic_matching(chat, sessions):
    earlier = submit_report(chat, sessions, DESCRIPTION, pilot=True, category="roads")
    later = submit_report(chat, sessions, NEW_DESCRIPTION, pilot=True, category="roads")
    unavailable = FixtureKnowledgeEmbeddings(fail=True)
    run_triage(sessions, unavailable)
    with sessions.begin() as session:
        job = latest_triage_job(session, later)
        stages = read_progress(job).stages
        assert stages["semantic_duplicates"].state == "retrying"
        assert stages["lexical_duplicates"].state == "succeeded"
        assert stages["lexical_duplicates"].output[0]["matched_report_id"] == earlier
        assert session.scalar(select(ReportEmbedding)) is None
        job.run_at = datetime.now(UTC) - timedelta(seconds=1)

    available = FixtureKnowledgeEmbeddings()
    run_triage(sessions, available)
    assert available.calls == [[NEW_DESCRIPTION, DESCRIPTION]]
    with sessions() as session:
        job = latest_triage_job(session, later)
        stages = read_progress(job).stages
        assert stages["lexical_duplicates"].attempts == 1
        assert stages["semantic_duplicates"].attempts == 2
        assert session.get(DuplicateCandidate, (job.id, earlier)) is not None
