# Exercise voice editing/fallback, image validation, media-job retries and separate evidence provenance.
import json
from datetime import UTC, datetime, timedelta
from io import BytesIO

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from balagh.config import Settings
from balagh.jobs import JobError
from balagh.media import GroqMediaProvider, MediaModels, MediaProcessor, validated_photo
from balagh.media_progress import media_attempts, transcription_jobs
from balagh.models import (
    Department,
    Draft,
    MunicipalAISettings,
    Municipality,
    Report,
    ReportPhoto,
    StaffUser,
    TelegramJob,
)
from balagh.telegram import TelegramClient, TelegramError
from balagh.worker import (
    LEASE_DURATION,
    MAX_ATTEMPTS,
    claim_next,
    deliver_next,
    finish_claim,
)
from test_staff import csrf, seed_staff, sign_in
from test_worker import FakeTelegram

PIN = {"latitude": 31.5311, "longitude": 35.0950}
VOICE = {"file_id": "voice", "duration": 6, "file_size": 20}
PHOTO = [
    {"file_id": "thumbnail", "width": 3, "height": 2},
    {"file_id": "photo", "width": 30, "height": 20},
]
TRANSCRIPT = "في مي بتتسرّب عند مدخل الشارع"
CORRECTED = "في مي بتتسرّب من الأنبوب عند مدخل الشارع"
OBSERVATION = "تظهر بقعة مياه على سطح الطريق."
OGG = b"OggS fixture audio"
MEDIA_MODELS = MediaModels("Fixture", "voice-model-v1", "vision-model-v1")


@pytest.mark.parametrize("image_format", ["PNG", "WEBP"])
def test_pilot_photo_allowlist_and_byte_limit(image_format):
    buffer = BytesIO()
    Image.new("RGB", (20, 20), "teal").save(buffer, image_format)
    data = buffer.getvalue()
    assert validated_photo(data, max_bytes=1024, pilot=True).startswith(b"\xff\xd8")
    with pytest.raises(JobError, match="too large"):
        validated_photo(data, max_bytes=len(data) - 1, pilot=True)
    with pytest.raises(JobError, match="JPEG"):
        validated_photo(data, max_bytes=1024, pilot=False)


class FixtureMedia(FakeTelegram):
    def __init__(self, jpeg):
        super().__init__()
        self.files = {"voice": OGG, "photo": jpeg}
        self.downloads = []
        self.provider = MediaProcessor(self, self, models=MEDIA_MODELS)

    def download_file(self, file_id, limit):
        self.downloads.append(file_id)
        assert len(self.files[file_id]) <= limit
        return self.files[file_id]

    def transcribe(self, audio):
        assert audio == OGG
        return TRANSCRIPT

    def observe(self, jpeg):
        assert jpeg == self.files["photo"]
        return OBSERVATION


@pytest.fixture
def media():
    buffer = BytesIO()
    Image.new("RGB", (30, 20), "teal").save(buffer, format="JPEG")
    return FixtureMedia(buffer.getvalue())


def drain(sessions, media):
    for _ in range(25):
        if not deliver_next(sessions, media, media.provider):
            return
    pytest.fail("The worker did not finish the ready jobs")


def send_voice(chat):
    chat.enter_category()
    update = chat.message(voice=VOICE)
    assert chat.post(update).status_code == 200
    return update


def submit_photo(chat):
    chat.confirmation()
    assert chat.post(chat.message(photo=PHOTO)).status_code == 200
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200


def test_voice_is_durable_and_corrected_text_requires_final_confirmation(
    chat, client, sessions, media
):
    seed_staff(sessions)
    sign_in(client)
    update = send_voice(chat)
    assert chat.post(update).status_code == 200
    with sessions() as session:
        draft = session.scalars(select(Draft)).one()
        assert (draft.state, draft.description) == ("transcribing", None)
        job = session.scalars(
            select(TelegramJob).where(TelegramJob.kind == "transcribe")
        ).one()
        assert job.state == "pending"
        assert job.payload["version"] == draft.version
        assert session.scalar(select(Report)) is None
    assert media.downloads == []

    drain(sessions, media)
    assert media.downloads == ["voice"]
    assert TRANSCRIPT in media.deliveries[-1]["text"]
    assert chat.post(chat.callback(chat.button("use_text"))).status_code == 200
    assert chat.post(chat.message(text=CORRECTED)).status_code == 200
    assert chat.post(chat.message(location=PIN)).status_code == 200
    assert chat.post(chat.message(photo=PHOTO)).status_code == 200
    confirm = chat.button("confirm")
    with sessions() as session:
        assert session.scalar(select(Report)) is None
    assert chat.post(chat.callback(confirm)).status_code == 200
    drain(sessions, media)
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert report.description == CORRECTED
        assert report.input_method == "voice"
        assert (report.latitude, report.longitude) == tuple(PIN.values())
        assert session.get(ReportPhoto, (report.id, 1)).observation == OBSERVATION
        draft = session.get(Draft, report.draft_id)
        assert draft.voice_file_id is None and draft.transcript is None
        [voice_job] = transcription_jobs(session, report)
        [voice_attempt] = media_attempts(voice_job.payload)
        assert voice_attempt.model == MEDIA_MODELS.transcription
        assert voice_attempt.state == "succeeded"
        assert voice_attempt.finished_at >= voice_attempt.started_at
        assert TRANSCRIPT not in str(voice_job.payload)
        report_id = report.id
    detail = client.get(f"/staff/reports/{report_id}")
    assert detail.status_code == 200
    assert "Confirmed voice transcript" in detail.text and "<dt>Input method</dt>" in detail.text
    assert "Media processing" in detail.text
    assert "Voice transcription" in detail.text and "Photo 1" in detail.text
    assert MEDIA_MODELS.transcription in detail.text and MEDIA_MODELS.vision in detail.text
    assert TRANSCRIPT not in detail.text


@pytest.mark.parametrize("retry", [False, True])
def test_asr_failure_allows_text_or_a_retry(chat, sessions, media, monkeypatch, retry):
    def unexpected_request(request):
        pytest.fail("A worker with a missing key should fail before calling Groq")

    send_voice(chat)
    settings = Settings(_env_file=None, database_url="unused", groq_api_key="")
    transport = httpx.MockTransport(unexpected_request)
    with httpx.Client(transport=transport) as client, monkeypatch.context() as patch:
        patch.setattr(
            media, "transcribe", GroqMediaProvider(settings, client).transcribe
        )
        drain(sessions, media)
    with sessions() as session:
        assert session.scalars(select(Draft)).one().state == "voice_failed"
        assert session.scalar(select(Report)) is None
        job = session.scalars(
            select(TelegramJob).where(TelegramJob.kind == "transcribe")
        ).one()
        assert (job.state, job.last_error) == ("failed", "Groq API key is missing")
    if retry:
        assert chat.post(chat.callback(chat.button("retry_voice"))).status_code == 200
        drain(sessions, media)
        assert chat.post(chat.callback(chat.button("accept_voice"))).status_code == 200
    else:
        assert chat.post(chat.message(text=CORRECTED)).status_code == 200
    assert chat.post(chat.message(location=PIN)).status_code == 200
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    drain(sessions, media)
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert report.description == (TRANSCRIPT if retry else CORRECTED)
        assert report.reference in media.deliveries[-1]["text"]
        assert [media_attempts(job.payload)[0].state for job in transcription_jobs(session, report)] == (
            ["failed", "succeeded"] if retry else ["failed"]
        )


@pytest.mark.parametrize("cancel", [False, True])
def test_late_transcript_cannot_mutate_the_changed_draft(
    chat, sessions, media, monkeypatch, cancel
):
    send_voice(chat)

    def delayed_transcript(audio):
        if cancel:
            assert chat.post(chat.message(text="/cancel")).status_code == 200
            assert chat.post(chat.callback(chat.button("cancel_draft"))).status_code == 200
            chat.enter_category("roads")
        else:
            assert chat.post(chat.message(text=CORRECTED)).status_code == 200
        return TRANSCRIPT

    monkeypatch.setattr(media, "transcribe", delayed_transcript)
    drain(sessions, media)
    with sessions() as session:
        draft = session.scalars(select(Draft)).one()
        assert draft.transcript is None
        assert draft.state == ("description" if cancel else "location")
        assert draft.description == (None if cancel else CORRECTED)
        assert session.scalar(select(Report)) is None
        job = session.scalar(select(TelegramJob).where(TelegramJob.kind == "transcribe"))
        assert media_attempts(job.payload)[0].state == "superseded"
    assert all(TRANSCRIPT not in item["text"] for item in media.deliveries)


def test_exhausted_transcription_lease_releases_draft_to_text(chat, sessions, media):
    send_voice(chat)
    with sessions.begin() as session:
        job = session.scalars(
            select(TelegramJob).where(TelegramJob.kind == "transcribe")
        ).one()
        job.state = "sending"
        job.attempts = MAX_ATTEMPTS
        job.lease_until = datetime.now(UTC) - timedelta(seconds=1)
    drain(sessions, media)
    with sessions() as session:
        assert session.scalars(select(Draft)).one().state == "voice_failed"
    assert media.downloads == []
    assert "تعذّر تحويل التسجيل" in media.deliveries[-1]["text"]


def test_optional_photo_jobs_are_atomic_and_evidence_is_separate(
    chat, client, sessions, media, monkeypatch
):
    seed_staff(sessions)
    sign_in(client)
    chat.submit("roads")
    old_confirm = chat.confirmation()
    assert chat.post(chat.message(photo=PHOTO)).status_code == 200
    assert chat.post(chat.callback(old_confirm)).json().get("text")
    assert (
        chat.post(
            chat.message(photo=[{"file_id": "other", "width": 50, "height": 50}])
        ).status_code
        == 200
    )
    confirm = chat.button("confirm")
    with sessions() as session:
        assert session.scalar(select(ReportPhoto)) is None
        assert (
            session.scalar(
                select(TelegramJob).where(TelegramJob.kind == "observe_photo")
            )
            is None
        )
    assert chat.post(chat.callback(confirm)).status_code == 200
    assert chat.post(chat.callback(confirm)).json().get("text")
    with sessions() as session:
        photo = session.scalars(select(ReportPhoto)).one()
        report = session.get(Report, photo.report_id)
        assert report.category == "water"
        assert photo.telegram_file_id == "photo"
        assert photo.observation is None
        assert sorted(
            session.scalars(
                select(TelegramJob.kind).where(TelegramJob.report_id == report.id)
            )
        ) == ["message", "observe_photo", "triage"]
        path = f"/staff/reports/{report.id}"

    assert "Analysis queued" in client.get(path).text
    assert client.get(f"{path}/photo").status_code == 404

    def observe(jpeg):
        assert jpeg == media.files["photo"]
        assert "Processing" in client.get(path).text
        assert client.get(f"{path}/photo").content == jpeg
        return OBSERVATION

    monkeypatch.setattr(media, "observe", observe)
    drain(sessions, media)
    assert media.downloads == ["photo"]
    detail = client.get(path)
    assert (
        "Confirmed description" in detail.text
        and "تسرب مياه عند مدخل الشارع" in detail.text
    )
    assert "AI photo observation" in detail.text and OBSERVATION in detail.text
    photo_response = client.get(f"{path}/photo")
    assert photo_response.headers["cache-control"] == "no-store"
    assert photo_response.headers["content-type"] == "image/jpeg"
    assert photo_response.headers["x-content-type-options"] == "nosniff"
    assert photo_response.content == media.files["photo"]
    client.cookies.clear()
    assert client.get(f"{path}/photo").status_code == 401
    sign_in(client)
    with sessions.begin() as session:
        session.scalars(select(StaffUser)).one().role = "viewer"
    assert client.get(f"{path}/photo").status_code == 403
    with sessions.begin() as session:
        session.add(Municipality(id="other", name="Other municipality"))
        session.flush()
        session.scalars(select(StaffUser)).one().role = "reviewer"
        session.scalars(
            select(Report).where(Report.category == "water")
        ).one().municipality_id = "other"
    assert client.get(f"{path}/photo").status_code == 404


def test_photo_can_be_removed_without_submitting_an_old_summary(chat, sessions):
    chat.enter_description()
    assert chat.post(chat.message(photo=PHOTO)).status_code == 200
    assert chat.post(chat.message(location=PIN)).status_code == 200
    old = chat.button("confirm")
    assert chat.post(chat.callback(chat.button("remove_photo"))).status_code == 200
    assert chat.post(chat.callback(old)).json().get("text")
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    with sessions() as session:
        assert session.scalars(select(Report)).one()
        assert session.scalar(select(ReportPhoto)) is None


@pytest.mark.parametrize("valid_jpeg", [True, False])
def test_failed_photo_job_leaves_manual_routing_available(
    chat, client, sessions, media, monkeypatch, valid_jpeg
):
    def unavailable(jpeg):
        raise JobError("Fixture vision failure", retryable=False)

    seed_staff(sessions)
    sign_in(client)
    submit_photo(chat)
    if not valid_jpeg:
        media.files["photo"] = b"not a jpeg"
    monkeypatch.setattr(media, "observe", unavailable)
    drain(sessions, media)
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        path = f"/staff/reports/{report.id}"
        photo = session.get(ReportPhoto, (report.id, 1))
        assert photo.observation is None
        assert (photo.jpeg_bytes is not None) is valid_jpeg
        roads = session.scalar(select(Department.id).where(Department.code == "roads"))
    detail = client.get(path)
    assert "Analysis unavailable" in detail.text
    if valid_jpeg:
        assert client.get(f"{path}/photo").content == media.files["photo"]
    else:
        assert client.get(f"{path}/photo").status_code == 404
    route = {"csrf_token": csrf(detail), "version": 1, "department_id": roads}
    assert (
        client.post(f"{path}/route", data=route, follow_redirects=False).status_code
        == 303
    )
    assert "Unassigned → Roads" in client.get(path).text


def test_vision_retry_uses_the_stored_original(chat, sessions, media, monkeypatch):
    submit_photo(chat)

    def unavailable(jpeg):
        raise JobError("Fixture vision timeout")

    with monkeypatch.context() as patch:
        patch.setattr(media, "observe", unavailable)
        drain(sessions, media)
    with sessions.begin() as session:
        job = session.scalars(
            select(TelegramJob).where(TelegramJob.kind == "observe_photo")
        ).one()
        assert job.state == "pending" and job.attempts == 1
        job.run_at = datetime.now(UTC) - timedelta(seconds=1)
    drain(sessions, media)
    assert media.downloads == ["photo"]
    with sessions() as session:
        assert session.scalars(select(ReportPhoto)).one().observation == OBSERVATION
        job = session.scalar(select(TelegramJob).where(TelegramJob.kind == "observe_photo"))
        assert [attempt.state for attempt in media_attempts(job.payload)] == ["retrying", "succeeded"]


@pytest.mark.parametrize("kind", ["transcribe", "observe_photo"])
def test_invalid_groq_media_output_retries_a_bounded_number_of_times(chat, sessions, media, kind):
    if kind == "transcribe":
        send_voice(chat)
        reply = {"text": "  "}
    else:
        submit_photo(chat)
        reply = {"choices": [{"finish_reason": "stop", "message": {"content": "invalid\x00output"}}]}
    settings = Settings(_env_file=None, database_url="unused", groq_api_key="fixture-key")
    calls = []

    def invalid_response(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=reply)

    with httpx.Client(transport=httpx.MockTransport(invalid_response)) as client:
        provider = GroqMediaProvider(settings, client)
        media.provider = MediaProcessor(media, provider, models=provider.models)
        for _ in range(MAX_ATTEMPTS):
            drain(sessions, media)
            with sessions.begin() as session:
                job = session.scalar(select(TelegramJob).where(TelegramJob.kind == kind))
                if job.state == "pending":
                    job.run_at = datetime.now(UTC) - timedelta(seconds=1)
        assert len(calls) == MAX_ATTEMPTS
    with sessions() as session:
        job = session.scalar(select(TelegramJob).where(TelegramJob.kind == kind))
        assert job.state == "failed"
        assert [attempt.state for attempt in media_attempts(job.payload)] == ["retrying", "retrying", "failed"]
        assert "invalid" not in str(job.payload)
        if kind == "transcribe":
            assert session.scalars(select(Draft)).one().state == "voice_failed"
        else:
            assert session.scalars(select(ReportPhoto)).one().observation is None


def test_groq_adapters_submit_ogg_and_private_jpeg_directly(media):
    def groq(request):
        assert request.headers["authorization"] == "Bearer fixture-key"
        assert request.url.host == "api.groq.com"
        if request.url.path.endswith("/audio/transcriptions"):
            assert b'name="language"\r\n\r\nar' in request.content
            assert b"whisper-large-v3" in request.content
            assert OGG in request.content
            return httpx.Response(200, json={"text": TRANSCRIPT})
        assert request.url.path.endswith("/chat/completions")
        payload = json.loads(request.content)
        assert payload["model"] == "qwen/qwen3.8-27b"
        image = payload["messages"][0]["content"][1]["image_url"]["url"]
        assert image.startswith("data:image/jpeg;base64,")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": OBSERVATION}}
                ]
            },
        )

    settings = Settings(
        _env_file=None,
        database_url="unused",
        groq_api_key="fixture-key",
        groq_asr_model="whisper-large-v3",
        groq_vision_model="qwen/qwen3.8-27b",
    )
    with httpx.Client(transport=httpx.MockTransport(groq)) as client:
        provider = GroqMediaProvider(settings, client)
        assert provider.transcribe(OGG) == TRANSCRIPT
        assert provider.observe(media.files["photo"]) == OBSERVATION


def test_paused_media_uses_text_fallback_and_stores_photo_for_staff(chat, client, sessions, media, monkeypatch):
    seed_staff(sessions)
    sign_in(client)
    send_voice(chat)
    with sessions.begin() as session:
        session.add(MunicipalAISettings(
            municipality_id="demo", transcription=False, photo_observation=False,
        ))

    def unexpected_provider(*args):
        pytest.fail("Paused AI must not call the provider")

    monkeypatch.setattr(media, "transcribe", unexpected_provider)
    monkeypatch.setattr(media, "observe", unexpected_provider)
    while deliver_next(sessions, media, media.provider, municipal_ai_settings_enabled=True):
        pass
    assert media.downloads == []
    assert "تعذّر تحويل التسجيل" in media.deliveries[-1]["text"]
    assert chat.post(chat.message(text=CORRECTED)).status_code == 200
    assert chat.post(chat.message(location=PIN)).status_code == 200
    assert chat.post(chat.message(photo=PHOTO)).status_code == 200
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    while deliver_next(sessions, media, media.provider, municipal_ai_settings_enabled=True):
        pass
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        photo = session.get_one(ReportPhoto, (report.id, 1))
        assert report.description == CORRECTED and photo.observation is None
        assert photo.jpeg_bytes == media.files["photo"]
        [voice] = transcription_jobs(session, report)
        assert media_attempts(voice.payload)[0].state == "disabled"
        path = f"/staff/reports/{report.id}"
    assert media.downloads == ["photo"]
    assert "Analysis paused" in client.get(path).text
    assert client.get(f"{path}/photo").content == media.files["photo"]


def test_telegram_download_enforces_byte_limit_without_relying_on_metadata():
    def telegram(request):
        assert request.url.host == "api.telegram.org"
        if request.url.path.endswith("/getFile"):
            return httpx.Response(
                200, json={"ok": True, "result": {"file_path": "photos/file.jpg"}}
            )
        assert request.url.path == "/file/botfixture-token/photos/file.jpg"
        return httpx.Response(200, content=b"fake")

    with httpx.Client(transport=httpx.MockTransport(telegram)) as client:
        telegram_client = TelegramClient("fixture-token", client)
        assert telegram_client.download_file("photo", 4) == b"fake"
        with pytest.raises(TelegramError, match="too large"):
            telegram_client.download_file("photo", 3)


def test_reclaimed_media_records_expired_attempt_and_rejects_late_result(chat, sessions):
    send_voice(chat)
    claimed_at = datetime.now(UTC)
    new_models = MediaModels("Fixture", "voice-model-v2", "vision-model-v2")
    with sessions.begin() as session:
        first = claim_next(session, claimed_at, ("transcribe",), media_models=MEDIA_MODELS)
        assert first is not None
    recovered_at = claimed_at + LEASE_DURATION
    with sessions.begin() as session:
        second = claim_next(session, recovered_at, ("transcribe",), media_models=new_models)
        assert second is not None and second.token != first.token
        assert finish_claim(session, first, recovered_at, None, "Superseded worker output") is None
    with sessions.begin() as session:
        assert finish_claim(session, second, recovered_at + timedelta(seconds=1), None, TRANSCRIPT) == "sent"
        draft = session.scalars(select(Draft)).one()
        assert draft.transcript == TRANSCRIPT
        first_attempt, second_attempt = media_attempts(session.get_one(TelegramJob, first.job_id).payload)
        assert (first_attempt.state, first_attempt.model, first_attempt.finished_at) == (
            "lease_expired", MEDIA_MODELS.transcription, recovered_at,
        )
        assert (second_attempt.state, second_attempt.model) == ("succeeded", new_models.transcription)
