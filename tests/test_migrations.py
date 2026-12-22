# Rehearse old-to-current schema upgrades and ensure reports, sessions, jobs and settings remain compatible.
from datetime import UTC, datetime
from itertools import count
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from balagh.config import Settings
from balagh.models import (
    CitizenAccount,
    Draft,
    Report,
    ReportCategory,
    ReportEvent,
    ReportPhoto,
    TelegramJob,
    TriageAnalysis,
)
from balagh.web import create_app
from conftest import CHAT_ID, WEBHOOK_SECRET, DemoChat
from test_staff import seed_staff, sign_in


def test_knowledge_upgrade_preserves_pilot_settings(database_engine):
    with database_engine.connect() as connection:
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "0021")
        connection.execute(text("UPDATE report_categories SET review_hours = 27 WHERE code = 'roads'"))
        connection.commit()
        command.upgrade(config, "head")
        assert connection.scalar(text("SELECT review_hours FROM report_categories WHERE code = 'roads'")) == 27
        assert connection.scalar(text("SELECT count(*) FROM knowledge_ingestion_jobs")) == 0
        assert connection.scalar(text("SELECT count(*) FROM knowledge_conversations")) == 0
        assert connection.scalar(text("SELECT count(*) FROM provider_requests")) == 0
        assert connection.scalar(text("SELECT count(*) FROM report_embeddings")) == 0


def test_new_runtime_accepts_telegram_on_0021_with_optional_features_disabled(database_engine):
    with database_engine.connect() as connection:
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "0021")
    settings = Settings(
        _env_file=None, database_url=database_engine.url.render_as_string(hide_password=False),
        staff_session_secret="old-schema-synthetic-session-secret",
        telegram_webhook_secret=WEBHOOK_SECRET, telegram_test_chat_ids=str(CHAT_ID),
        groq_usage_enabled=False, report_embedding_cache_enabled=False, knowledge_base_enabled=False,
    )
    sessions = sessionmaker(database_engine)
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/staff/provider-usage").status_code == 404
        chat = DemoChat(client, sessions, count(100))
        chat.submit("roads")
    with sessions() as session:
        assert session.scalars(select(Report)).one().category == "roads"


def test_0024_runtime_and_upgrade_keep_report_and_job_data(database_engine):
    config = Config("alembic.ini")
    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0024")
    settings = Settings(
        _env_file=None, database_url=database_engine.url.render_as_string(hide_password=False),
        staff_session_secret="old-schema-synthetic-session-secret",
        staff_secure_cookie=False, telegram_webhook_secret=WEBHOOK_SECRET,
        telegram_test_chat_ids=str(CHAT_ID), pilot_workflow_enabled=True, groq_usage_enabled=True,
    )
    sessions = sessionmaker(database_engine)
    seed_staff(sessions, role="admin")
    with TestClient(create_app(settings)) as client:
        sign_in(client)
        chat = DemoChat(client, sessions, count(200))
        chat.submit("roads")
        assert client.get("/staff/ai-settings").status_code == 404
        assert client.get("/staff/provider-usage").status_code == 200
        assert client.get("/staff/workload").status_code == 200
        with sessions() as session:
            report = session.scalars(select(Report)).one()
            snapshot = report.id, report.description, report.status, report.draft_id
            jobs = session.execute(
                select(TelegramJob.id, TelegramJob.event_key, TelegramJob.state, TelegramJob.payload)
                .order_by(TelegramJob.id)
            ).all()
        assert client.get(f"/staff/reports/{snapshot[0]}").status_code == 200

    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        command.check(config)
        assert connection.scalar(text("SELECT count(*) FROM municipal_ai_settings")) == 0
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert snapshot == (report.id, report.description, report.status, report.draft_id)
        assert session.execute(
            select(TelegramJob.id, TelegramJob.event_key, TelegramJob.state, TelegramJob.payload)
            .order_by(TelegramJob.id)
        ).all() == jobs
    after_upgrade = settings.model_copy(update={"municipal_ai_settings_enabled": True})
    with TestClient(create_app(after_upgrade)) as client:
        sign_in(client)
        assert client.get("/staff/ai-settings").status_code == 200


def test_0028_preserves_existing_jobs_and_accepts_staff_runs(database_engine):
    config = Config("alembic.ini")
    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0027")
    with Session(database_engine) as session, session.begin():
        session.add(TelegramJob(
            event_key="fixture-existing-receipt", kind="message", payload={"text": "Synthetic receipt"},
        ))
    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0028")
    with Session(database_engine) as session, session.begin():
        existing = session.scalar(select(TelegramJob).where(TelegramJob.event_key == "fixture-existing-receipt"))
        assert (existing.kind, existing.state, existing.payload) == (
            "message", "pending", {"text": "Synthetic receipt"},
        )
        session.add_all([
            TelegramJob(event_key=f"fixture-{kind}", kind=kind, payload={})
            for kind in ("staff_policy", "staff_analytics", "jenin_sync")
        ])
    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        command.check(config)
        assert connection.scalar(text("SELECT count(*) FROM worker_check_ins")) == 0
        assert connection.scalar(text("SELECT count(*) FROM telegram_jobs")) == 4


def test_upgrade_from_0005_keeps_reports_drafts_jobs_and_approval_history(database_engine):
    config = Config("alembic.ini")
    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0005")

    submitted_id, active_id = uuid4(), uuid4()
    with database_engine.begin() as connection:
        connection.execute(text("INSERT INTO telegram_chats (id) VALUES (123)"))
        connection.execute(
            text(
                "INSERT INTO report_drafts (id, chat_id, state, version, description) "
                "VALUES (:submitted, 123, 'submitted', 4, 'Legacy report'), "
                "(:active, 123, 'description', 2, 'Unfinished description')"
            ),
            {"submitted": submitted_id, "active": active_id},
        )
        department_id = connection.scalar(
            text("SELECT id FROM departments WHERE code = 'water'")
        )
        report_id = connection.scalar(
            text(
                "INSERT INTO reports (municipality_id, draft_id, category, description, "
                "latitude, longitude, department_id, version, priority, status, closed_at) "
                "VALUES ('demo', :draft, 'water', 'Legacy report', 31.5311, 35.095, "
                ":department, 2, 'high', 'closed', now()) RETURNING id"
            ),
            {"draft": submitted_id, "department": department_id},
        )
        connection.execute(
            text("INSERT INTO report_photos (report_id, jpeg_bytes) VALUES (:report, :photo)"),
            {"report": report_id, "photo": b"legacy synthetic bytes"},
        )
        receipt_id = connection.scalar(
            text(
                "INSERT INTO telegram_jobs (event_key, report_id, payload, state, attempts) "
                "VALUES ('receipt:legacy', :report, '{}', 'pending', 1) RETURNING id"
            ),
            {"report": report_id},
        )
        analysis_id = connection.scalar(
            text(
                "INSERT INTO telegram_jobs (event_key, report_id, kind, payload, state) "
                "VALUES ('triage:legacy', :report, 'triage', '{}', 'sent') RETURNING id"
            ),
            {"report": report_id},
        )
        policy_id = connection.scalar(
            text("SELECT id FROM policy_rules WHERE code = 'DEMO-WATER-SCHOOL'")
        )
        connection.execute(
            text(
                "INSERT INTO triage_analyses (job_id, report_version, policy_rule_id, observations) "
                "VALUES (:analysis, 1, :policy, '[]')"
            ),
            {"analysis": analysis_id, "policy": policy_id},
        )
        approval_id = connection.scalar(
            text(
                "INSERT INTO report_events (report_id, analysis_id, action, new_priority) "
                "VALUES (:report, :analysis, 'triage_auto_approved', 'high') RETURNING id"
            ),
            {"report": report_id, "analysis": analysis_id},
        )

    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        command.check(config)

    with Session(database_engine) as session:
        report = session.get_one(Report, report_id)
        assert report.reference == f"BLG-{report_id:06d}"
        assert (report.department_id, report.priority, report.status) == (
            department_id, "high", "closed"
        )
        assert report.provisional_department_id is None and report.closed_at is not None
        assert report.assignee_id is None
        assert not report.pilot_workflow and report.citizen_id == 123
        assert report.input_method is None
        category = session.scalars(
            select(ReportCategory).where(ReportCategory.code == "water")
        ).one()
        assert category.active and category.department_id == department_id
        assert (category.review_hours, category.resolution_hours) == (48, 168)
        assert session.get_one(ReportPhoto, (report_id, 1)).jpeg_bytes == b"legacy synthetic bytes"
        draft = session.get_one(Draft, active_id)
        assert (draft.state, draft.version) == ("description", 2)
        assert draft.expires_at > datetime.now(UTC)
        assert session.get_one(CitizenAccount, 123).locale == "ar"
        receipt = session.get_one(TelegramJob, receipt_id)
        assert (receipt.state, receipt.attempts) == ("pending", 1)
        assert receipt.retry_from_attempt == 0
        assert session.get_one(TriageAnalysis, analysis_id).policy_snapshot is None
        approval = session.get_one(ReportEvent, approval_id)
        assert approval.action == "triage_auto_approved" and approval.actor_id is None

    # No new draft expiry or delivery records exist in this upgrade fixture.
    with database_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0005")
        command.upgrade(config, "head")
        command.check(config)
