# Verify request reservation limits, period rollover, model pricing and recovery without leaking provider content.
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from balagh.config import Settings
from balagh.groq import GroqClient
from balagh.jobs import JobError
from balagh.media import GroqMediaProvider
from balagh.models import (
    Department,
    Draft,
    Municipality,
    ProviderRequest,
    Report,
    StaffUser,
    TelegramJob,
)
from balagh.provider_usage import GroqUsage, provider_municipality
from balagh.triage.evidence import GroqEvidenceProvider
from balagh.web import create_app
from test_multimedia import CORRECTED, OGG, PIN, FixtureMedia, drain, send_voice
from test_staff import seed_staff, sign_in
from test_triage import run_worker, submit_report


def usage_settings(**overrides):
    return Settings(
        _env_file=None, database_url="unused", groq_api_key="fixture-groq-key",
        groq_usage_enabled=True, **overrides,
    )


def completion(request):
    return httpx.Response(200, json={
        "choices": [{"finish_reason": "stop", "message": {"content": "synthetic private response"}}],
        "usage": {"prompt_tokens": 1024, "completion_tokens": 100},
    })


def test_groq_limits_apply_before_dispatch_across_workers_and_models(sessions):
    settings = usage_settings(groq_daily_request_limit=2, groq_monthly_request_limit=10)
    waiting = Barrier(6)
    dispatched = []

    def send(request):
        dispatched.append(request.url.path)
        return completion(request)

    def call(index):
        # Each instance uses its own database transaction and sends through the same provider.
        usage = GroqUsage(sessions, settings)
        with httpx.Client(transport=httpx.MockTransport(send)) as client:
            waiting.wait(timeout=10)
            groq = GroqClient("fixture-key", client, usage)
            try:
                return groq.complete({"model": f"model-{index}"})
            except JobError as error:
                assert not error.retryable
                return str(error)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(call, range(6)))

    assert results.count("synthetic private response") == len(dispatched) == 2
    assert results.count("Groq daily request limit reached") == 4
    with sessions() as session:
        rows = session.scalars(select(ProviderRequest)).all()
        assert len(rows) == 2 and all(row.outcome == "responded" for row in rows)


@pytest.mark.parametrize("limit", ["daily", "monthly"])
def test_period_rollover_and_reserved_attempts_survive_worker_restart(sessions, limit):
    now = datetime.now(UTC)
    previous_period = (
        now.replace(hour=0, minute=0, second=0, microsecond=0)
        if limit == "daily" else now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    ) - timedelta(seconds=1)
    with sessions.begin() as session:
        session.add(ProviderRequest(
            municipality_id="demo", provider="groq", model="model", operation="vision",
            requested_at=previous_period, outcome="responded",
        ))

    settings = usage_settings(**{f"groq_{limit}_request_limit": 1})
    GroqUsage(sessions, settings).reserve("transcription", "model")
    with pytest.raises(JobError, match=f"{limit} request limit reached") as denied:
        GroqUsage(sessions, settings).reserve("vision", "model")
    assert not denied.value.retryable
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ProviderRequest)) == 2


def test_groq_usage_rates_and_timeout_keep_only_usage_metadata(sessions):
    settings = usage_settings(groq_model_rates_usd={
        "chat-model": {"input_per_million": "0.5", "output_per_million": "1.2"},
        "whisper-large-v3": {"audio_per_hour": "0.36"},
    })
    usage = GroqUsage(sessions, settings)

    def send(request):
        if request.url.path.endswith("/audio/transcriptions"):
            assert b"verbose_json" in request.content
            return httpx.Response(200, json={"text": "private fixture transcript", "duration": 3.5})
        if b"timeout-model" in request.content:
            raise httpx.ReadTimeout("private provider error", request=request)
        return completion(request)

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        assert GroqMediaProvider(settings, http, usage).transcribe(OGG) == "private fixture transcript"
        groq = GroqClient("fixture-groq-key", http, usage)
        groq.complete({"model": "chat-model", "messages": [{"content": "private fixture prompt"}]})
        with pytest.raises(JobError, match="Groq connection or response timeout"):
            groq.complete({"model": "timeout-model"})

    with sessions() as session:
        audio, chat, failed = session.scalars(select(ProviderRequest).order_by(ProviderRequest.id)).all()
        assert (audio.operation, audio.audio_seconds, audio.estimated_cost_usd) == (
            "transcription", Decimal("3.5"), Decimal("0.001"),
        )
        assert (chat.input_tokens, chat.output_tokens, chat.estimated_cost_usd) == (1024, 100, Decimal("0.000632"))
        assert failed.outcome == "failed" and failed.estimated_cost_usd is None
        for record in (audio, chat, failed):
            assert "private" not in str(vars(record))
            assert "fixture-groq-key" not in str(vars(record))


def test_missing_ledger_fails_before_provider_dispatch(database_engine):
    def reject_dispatch(request):
        pytest.fail("A provider call escaped without a durable reservation.")

    with httpx.Client(transport=httpx.MockTransport(reject_dispatch)) as http:
        groq = GroqClient("fixture-key", http, GroqUsage(sessionmaker(database_engine), usage_settings()))
        with pytest.raises(JobError, match="Groq usage could not be reserved"):
            groq.complete({"model": "chat-model"})


def test_groq_limits_require_tracking():
    with pytest.raises(ValidationError, match="GROQ_USAGE_ENABLED"):
        Settings(_env_file=None, database_url="unused", groq_daily_request_limit=10)


def test_zero_budget_preserves_telegram_text_fallback(chat, sessions, monkeypatch):
    media = FixtureMedia(b"")
    send_voice(chat)
    settings = usage_settings(groq_daily_request_limit=0)

    def reject_dispatch(request):
        pytest.fail("No Groq request should be dispatched with a zero budget.")

    with httpx.Client(transport=httpx.MockTransport(reject_dispatch)) as http:
        provider = GroqMediaProvider(settings, http, GroqUsage(sessions, settings))
        monkeypatch.setattr(media, "transcribe", provider.transcribe)
        drain(sessions, media)
        with sessions() as session:
            job = session.scalars(select(TelegramJob).where(TelegramJob.kind == "transcribe")).one()
            assert job.state == "failed" and job.last_error == "Groq daily request limit reached"
            assert session.scalars(select(Draft)).one().state == "voice_failed"
        assert chat.post(chat.message(text=CORRECTED)).status_code == 200
        assert chat.post(chat.message(location=PIN)).status_code == 200
        assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
        drain(sessions, media)

    with sessions() as session:
        assert session.scalars(select(Report)).one().description == CORRECTED
        assert session.scalar(select(func.count()).select_from(ProviderRequest)) == 0


def test_triage_worker_attributes_usage_to_the_reports_municipality(chat, sessions):
    report_id = submit_report(chat, sessions)
    with sessions.begin() as session:
        session.add(Municipality(id="outside", name="Other municipality"))
        session.flush()
        session.get_one(Report, report_id).municipality_id = "outside"

    def send(request):
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": '{"findings":[]}'}}],
        })

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        groq = GroqClient("fixture-key", http, GroqUsage(sessions, usage_settings()))
        run_worker(sessions, GroqEvidenceProvider(groq, "chat-model"))
    with sessions() as session:
        request = session.scalars(select(ProviderRequest)).one()
        assert (request.municipality_id, request.operation, request.outcome) == ("outside", "triage", "responded")
        assert session.get_one(Report, report_id).priority is None


def test_provider_usage_monthly_review_is_scoped_and_read_only(settings, sessions):
    seed_staff(sessions, role="admin")
    with sessions.begin() as session:
        session.add(Municipality(id="elsewhere", name="Other municipality"))
    usage = GroqUsage(sessions, usage_settings(groq_model_rates_usd={
        "current-model": {"input_per_million": "0.5", "output_per_million": "1.2"},
    }))
    row_id = usage.reserve("triage", "current-model")
    usage.finish(row_id, "triage", "current-model", {"usage": {"prompt_tokens": 1024, "completion_tokens": 100}})
    usage.reserve("vision", "pending-model")
    with provider_municipality("elsewhere"):
        usage.reserve("triage", "foreign-private-model")
    previous_month = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    with sessions.begin() as session:
        session.add(ProviderRequest(
            municipality_id="demo", provider="groq", model="previous-model", operation="vision",
            requested_at=previous_month, outcome="failed",
        ))

    page = "/staff/provider-usage"
    with TestClient(create_app(settings.model_copy(update={"groq_usage_enabled": True}))) as client:
        assert client.get(page, follow_redirects=False).status_code == 303
        sign_in(client)
        for _ in range(2):
            current = client.get(page)
            assert current.status_code == 200
            assert "current-model" in current.text and "pending-model" in current.text
            assert "1 of 2 requests priced" in current.text and "0.00063200" in current.text
            assert "previous-model" not in current.text and "foreign-private-model" not in current.text
        past = client.get(page, params={"month": previous_month.date().isoformat()[:7]})
        assert "previous-model" in past.text and "current-model" not in past.text
        assert client.get(page, params={"month": "0000-01"}).status_code == 422
        with sessions.begin() as session:
            staff = session.scalars(select(StaffUser)).one()
            staff.role = "head"
            staff.department_id = session.scalar(select(Department.id).where(Department.code == "roads"))
        assert client.get(page).status_code == 403
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ProviderRequest)) == 4
