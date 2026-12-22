# Measure opt-in workload, retrieval, intake and Worker performance on synthetic high-volume fixtures.
import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import count
from math import ceil
from secrets import token_urlsafe
from time import perf_counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from balagh.citizen import COOKIE
from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.knowledge_ingestion import MODEL_VERSION, embed_texts
from balagh.knowledge_models import KnowledgeDocument, KnowledgeVersion
from balagh.knowledge_retrieval import retrieve
from balagh.models import CitizenWebSession
from balagh.triage.workflow import TriageWorkflow
from balagh.web import create_app
from balagh.website_links import token_hash
from balagh.worker import deliver_next
from conftest import DemoChat
from test_analytics import analytics_url, reader  # noqa: F401
from test_knowledge import FixtureKnowledgeEmbeddings
from test_staff import seed_staff, sign_in
from test_triage import FixtureEvidence
from test_worker import FakeTelegram

pytestmark = pytest.mark.skipif(
    os.environ.get("BALAGH_RUN_CAPACITY") != "1",
    reason="Set BALAGH_RUN_CAPACITY=1 for the disposable 10,000-report capacity check.",
)
REPORTS = 10_000
CITIZENS = 5_000
SAMPLES = 12
TRIAGE_JOBS = 60


@pytest.fixture
def seeded_reports(sessions):
    with sessions.begin() as session:
        assert session.scalar(text("select current_schema()")).startswith("balagh_test_")
        session.execute(text("""
            INSERT INTO telegram_chats (id)
            SELECT 6100000000 + series FROM generate_series(1, :citizens) AS series
        """), {"citizens": CITIZENS})
        session.execute(text("""
            INSERT INTO citizen_accounts (telegram_user_id)
            SELECT id FROM telegram_chats
        """))
        session.execute(text("""
            INSERT INTO report_drafts (id, chat_id, state, version, pilot_workflow, category)
            SELECT md5('capacity-' || n)::uuid, 6100000000 + 1 + (n - 1) % :citizens,
                   'submitted', 1, true, CASE WHEN n % 2 = 1 THEN 'roads' ELSE 'water' END
            FROM generate_series(1, :reports) AS n
        """), {"citizens": CITIZENS, "reports": REPORTS})
        session.execute(text("""
            INSERT INTO reports (
                municipality_id, draft_id, category, description, citizen_id, latitude, longitude,
                provisional_department_id, status, pilot_workflow, resolution_target_hours,
                version, created_at, review_due_at
            )
            SELECT 'demo', draft.id, draft.category, 'Synthetic capacity report near the town hall',
                   draft.chat_id, 31.531, 35.095, department.id, 'submitted', true,
                   168, 1, now() - interval '72 hours', now() - interval '24 hours'
            FROM report_drafts AS draft
            JOIN departments AS department ON department.code = draft.category AND department.municipality_id = 'demo'
        """))
        session.execute(text("""
            INSERT INTO report_events (report_id, action, new_status, created_at)
            SELECT id, 'submitted', 'submitted', created_at FROM reports
        """))
        session.execute(text("ANALYZE reports"))
        session.execute(text("ANALYZE report_events"))


def latency(client, url, percentile):
    assert client.get(url).status_code == 200  # Warm the connection and query path.
    times = []
    response = None
    for _ in range(SAMPLES):
        started = perf_counter()
        response = client.get(url)
        times.append(perf_counter() - started)
        assert response.status_code == 200
    return sorted(times)[ceil(len(times) * percentile) - 1], response


def test_staff_queue_at_10k_reports(client, sessions, seeded_reports):
    seed_staff(sessions, role="admin")
    sign_in(client)
    elapsed, last = latency(client, "/staff", 0.95)
    print(f"NFR-3 local synthetic report queue: p95={elapsed:.3f}s, {SAMPLES} reads, {len(last.content)} bytes.")
    assert last.text.count('class="queue-report"') == 50
    assert last.text.count("5000 open") == 2
    assert elapsed <= 2


def test_webhook_confirmation_local_latency(chat, sessions):
    times = []
    for _ in range(SAMPLES):
        update = chat.callback(chat.confirmation("roads"))
        started = perf_counter()
        assert chat.post(update).status_code == 200
        times.append(perf_counter() - started)
    elapsed = sorted(times)[ceil(len(times) * 0.95) - 1]
    print(f"NFR-1 local synthetic webhook confirmations: p95={elapsed:.3f}s, {SAMPLES} requests.")
    with sessions() as session:
        assert session.scalar(text("select count(*) from reports")) == SAMPLES
    assert elapsed <= 2


def test_citizen_dashboard_at_10k_reports(settings, sessions, seeded_reports):
    origin = "https://capacity.example.test"
    credential = token_urlsafe(32)
    with sessions.begin() as session:
        session.add(CitizenWebSession(
            token_hash=token_hash(credential), citizen_id=6100000001, csrf_token=token_urlsafe(32),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        ))
    with TestClient(create_app(settings.model_copy(update={"app_base_url": origin})), base_url=origin) as client:
        client.cookies.set(COOKIE, credential, domain="capacity.example.test")
        elapsed, response = latency(client, "/citizen/reports", 0.95)
    assert response.text.count('href="/citizen/reports/') == 2
    print(f"NFR-2 local synthetic citizen dashboard: p95={elapsed:.3f}s, {SAMPLES} reads.")
    assert elapsed <= 1.5


def test_knowledge_retrieval_at_10k_chunks(sessions):
    seed_staff(sessions, role="admin")
    provider = FixtureKnowledgeEmbeddings()
    question = "When does the Cedar office open?"
    vectors = embed_texts(provider, ["The Cedar office opens at nine.", "Reservoir pipe maintenance schedule."])
    with sessions.begin() as session:
        session.execute(KNOWLEDGE_SEARCH_PATH)
        doc = KnowledgeDocument(title="Synthetic policy capacity document", municipality_id="demo")
        session.add(doc)
        session.flush()
        version = KnowledgeVersion(
            document_id=doc.id, municipality_id="demo", access_scope="public", number=1, status="active",
            file_name="capacity.txt", file_type="txt", file_bytes=b"Synthetic data", embedding_model=MODEL_VERSION,
            file_sha256=sha256(b"Synthetic data").hexdigest(), uploaded_by=session.scalar(text("select id from staff_users")),
        )
        session.add(version)
        session.flush()
        session.execute(text("""
            INSERT INTO knowledge_chunks (
                version_id, municipality_id, position, section, content, search_text, embedding_model, embedding
            )
            SELECT :version, 'demo', n, 'Synthetic section',
                   CASE WHEN n = 10000 THEN 'The Cedar office opens at nine.'
                        ELSE 'Reservoir pipe maintenance schedule.' END,
                   CASE WHEN n = 10000 THEN 'the cedar office opens at nine'
                        ELSE 'reservoir pipe maintenance schedule' END,
                   :model,
                   CASE WHEN n = 10000 THEN CAST(:match AS vector(384))
                        ELSE CAST(:other AS vector(384)) END
            FROM generate_series(1, 10000) AS n
        """), {
            "version": version.id, "model": MODEL_VERSION,
            "match": str(vectors[0]), "other": str(vectors[1]),
        })
        session.execute(text("ANALYZE knowledge_chunks"))
    times = []
    with sessions() as session:
        assert "Cedar" in retrieve(session, question, provider)[0].content
    for _ in range(SAMPLES):
        with sessions() as session:
            started = perf_counter()
            assert "Cedar" in retrieve(session, question, provider)[0].content
            times.append(perf_counter() - started)
    elapsed = sorted(times)[ceil(len(times) * 0.95) - 1]
    print(f"NFR-5 local synthetic retrieval: p95={elapsed:.3f}s, {SAMPLES} searches of 10,000 chunks.")
    assert elapsed <= 2


@pytest.mark.usefixtures("reader")
def test_read_only_analytics_at_10k_reports(client, sessions, seeded_reports):
    seed_staff(sessions, role="admin")
    sign_in(client)
    elapsed, last = latency(client, "/api/v1/staff/analytics/overview", 0.90)
    print(f"NFR-6 local synthetic analytics: p90={elapsed:.3f}s, {SAMPLES} reads.")
    assert last.json()["answer"]["summary"]["Reports submitted"] == REPORTS
    assert elapsed <= 15


def test_post_commit_triage_latency_and_worker_throughput(settings, sessions, seeded_reports):
    pilot = settings.model_copy(update={"pilot_workflow_enabled": True})
    with TestClient(create_app(pilot)) as client:
        chat = DemoChat(client, sessions, count(1))
        for _ in range(TRIAGE_JOBS):
            assert chat.post(chat.callback(chat.confirmation("roads"))).status_code == 200

    with sessions() as session:
        queued = session.scalar(text("SELECT count(*) FROM telegram_jobs WHERE state = 'pending'"))
    evidence = FixtureEvidence()
    triage = TriageWorkflow(evidence)
    sender = FakeTelegram()
    started = perf_counter()
    for _ in range(queued):
        assert deliver_next(sessions, sender, triage=triage)
    elapsed = perf_counter() - started

    with sessions() as session:
        latencies = session.scalars(text("""
            SELECT EXTRACT(epoch FROM (job.sent_at - report.created_at)) AS seconds
            FROM telegram_jobs AS job
            JOIN reports AS report ON report.id = job.report_id
            JOIN triage_analyses AS analysis ON analysis.job_id = job.id
            WHERE job.kind = 'triage' AND job.state = 'sent'
            ORDER BY seconds
        """)).all()
    assert len(latencies) == len(evidence.received) == TRIAGE_JOBS
    p90 = latencies[ceil(TRIAGE_JOBS * 0.90) - 1]
    jobs_per_hour = TRIAGE_JOBS * 3600 / elapsed
    print(f"NFR-4/13 local fixture triage: p90={p90:.3f}s, {TRIAGE_JOBS} jobs in {elapsed:.3f}s ({jobs_per_hour:.1f}/hour).")
    assert 0 <= p90 <= 180
    assert jobs_per_hour >= 60
