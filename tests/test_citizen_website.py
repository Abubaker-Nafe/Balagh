# Verify secure link exchange, one-time use, ownership, feedback, reopening and revocation across citizen pages.
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import conftest
from balagh.models import (
    CitizenFeedback,
    CitizenWebSession,
    Report,
    ReportEvent,
    TelegramJob,
    TriageAnalysis,
    WebsiteLoginToken,
)
from balagh.report_workflow import record_transition
from balagh.web import create_app
from balagh.website_links import WebsiteLinks, token_hash
from balagh.worker import deliver_next
from conftest import CHAT_ID, DemoChat
from test_staff import csrf, seed_staff, sign_in
from test_worker import FakeTelegram

ORIGIN = "https://citizen.example.test"
EXCHANGE = "/api/v1/auth/website-exchange"
HEADERS = {"Origin": ORIGIN}


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={
        "app_base_url": ORIGIN, "pilot_workflow_enabled": True,
        "telegram_test_chat_ids": f"{CHAT_ID},{CHAT_ID + 1}",
    })


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), base_url=ORIGIN, raise_server_exceptions=False) as client:
        yield client


def get_link(chat, sessions, settings):
    assert chat.post(chat.message(text="/start")).status_code == 200
    assert chat.post(chat.callback("menu:website")).status_code == 200
    sender = FakeTelegram()
    for _ in range(40):
        if not deliver_next(sessions, sender, website_links=WebsiteLinks.from_settings(settings)):
            break
    matches = [re.search(r"#token=([A-Za-z0-9_-]{43})", payload["text"]) for payload in sender.deliveries]
    found = next(match for match in matches if match is not None)
    return found.group(1)


def test_single_use_grant_stores_no_raw_token_and_checks_https(client, settings, sessions):
    token = get_link(DemoChat(client, sessions, count(1)), sessions, settings)
    with sessions() as session:
        grant = session.scalars(select(WebsiteLoginToken)).one()
        assert grant.token_hash == token_hash(token)
        jobs = session.scalars(select(TelegramJob)).all()
        assert all(token not in str(job.payload) for job in jobs)
    assert client.get("/citizen").headers["Referrer-Policy"] == "no-referrer"
    assert client.post("http://citizen.example.test" + EXCHANGE, headers=HEADERS,
                       json={"token": token}).status_code == 403
    assert client.post(EXCHANGE, headers={"Origin": "https://other.example.test"},
                       json={"token": token}).status_code == 403
    response = client.post(EXCHANGE, headers=HEADERS, json={"token": token})
    assert response.status_code == 204
    cookie = response.headers["Set-Cookie"]
    assert "__Host-balagh_citizen" in cookie and all(
        field in cookie for field in ("HttpOnly", "SameSite=lax", "Secure", "Path=/")
    )
    assert client.get("/citizen/reports").status_code == 200
    assert client.post(EXCHANGE, headers=HEADERS, json={"token": token}).status_code == 409


def test_expired_link_and_concurrent_exchange(client, settings, sessions):
    chat = DemoChat(client, sessions, count(1))
    expired = get_link(chat, sessions, settings)
    with sessions.begin() as session:
        session.get_one(WebsiteLoginToken, token_hash(expired)).expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert client.post(EXCHANGE, headers=HEADERS, json={"token": expired}).status_code == 409
    token = get_link(chat, sessions, settings)

    def exchange():
        with TestClient(create_app(settings), base_url=ORIGIN, raise_server_exceptions=False) as other:
            return other.post(EXCHANGE, headers=HEADERS, json={"token": token}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: exchange(), range(2))) == [204, 409]


def test_citizen_map_only_includes_signed_in_owner_pins(client, settings, sessions, monkeypatch):
    assert client.get("/citizen/map", follow_redirects=False).status_code == 303
    chat = DemoChat(client, sessions, count(1))
    chat.submit("roads")
    token = get_link(chat, sessions, settings)
    with monkeypatch.context() as patch:
        patch.setattr(conftest, "CHAT_ID", CHAT_ID + 1)
        chat.submit("water")
    with sessions() as session:
        own_id, other_id = session.scalars(select(Report.id).order_by(Report.id)).all()
    assert client.post(EXCHANGE, headers=HEADERS, json={"token": token}).status_code == 204
    page = client.get("/citizen/map")
    assert page.status_code == 200
    data = json.loads(re.search(r'id="report-map-data">(.*?)</script>', page.text, re.DOTALL)[1])
    assert [pin["id"] for pin in data["pins"]] == [own_id]
    assert data["hotspots"] == [] and f"BLG-{other_id:06d}" not in page.text
    assert page.headers["Cache-Control"] == "no-store"


def test_dashboard_scope_public_history_feedback_and_reopening(client, settings, sessions, monkeypatch):
    chat = DemoChat(client, sessions, count(1))
    chat.submit("roads")
    own = get_link(chat, sessions, settings)
    with monkeypatch.context() as patch:
        patch.setattr(conftest, "CHAT_ID", CHAT_ID + 1)
        chat.submit("water")
        get_link(chat, sessions, settings)
    with sessions.begin() as session:
        report, foreign = session.scalars(select(Report).order_by(Report.id)).all()
        own_id, foreign_id = report.id, foreign.id
        session.add(ReportEvent(report_id=own_id, action="internal_note", reason="private fixture note"))
        triage = session.scalars(select(TelegramJob).where(
            TelegramJob.report_id == own_id, TelegramJob.kind == "triage",
        )).one()
        triage.state = "sent"
        session.add(TriageAnalysis(
            job_id=triage.id, report_version=report.version,
            observations=[], review_reason="private fixture AI review",
        ))
        report.status = "in_progress"
        record_transition(session, report, "resolved", datetime.now(UTC),
                          action="resolution_submitted", reason="Fixed the synthetic curb.")
    assert client.post(EXCHANGE, headers=HEADERS, json={"token": own}).status_code == 204
    queue = client.get("/citizen/reports")
    assert f"BLG-{own_id:06d}" in queue.text and f"BLG-{foreign_id:06d}" not in queue.text
    foreign_page = client.get(f"/citizen/reports/{foreign_id}")
    absent_page = client.get(f"/citizen/reports/{foreign_id + 10000}")
    assert foreign_page.status_code == absent_page.status_code == 404
    assert foreign_page.json() == absent_page.json() == {"detail": "Report not found."}
    path = f"/citizen/reports/{own_id}"
    detail = client.get(path)
    assert detail.headers["Referrer-Policy"] == "same-origin"
    assert "Fixed the synthetic curb." in detail.text and "private fixture note" not in detail.text
    assert "private fixture AI review" not in detail.text
    staff_report = f"/staff/reports/{own_id}"
    for private_path in (staff_report, f"/api/v1/reports/{own_id}/pdf", f"/api/v1/staff/audit?report_id={own_id}"):
        denied = client.get(private_path, follow_redirects=False)
        assert denied.status_code == 403
        assert denied.json() == {"detail": "Staff access is required."}
        assert denied.headers["Cache-Control"] == "no-store"
    assert client.post(staff_report + "/notes", data={
        "csrf_token": csrf(detail), "note": "Attempted citizen note",
    }).status_code == 403
    assert client.get("/staff/login").status_code == 200
    data = {"csrf_token": csrf(detail), "rating": 4, "comment": "Synthetic feedback"}
    assert client.post(path + "/feedback", headers={"Origin": "null"}, data=data).status_code == 403
    assert client.post(path + "/feedback", headers=HEADERS, data={**data, "csrf_token": "false"}).status_code == 403
    assert client.post(f"/citizen/reports/{foreign_id}/feedback", headers=HEADERS, data=data).status_code == 404
    assert client.post(path + "/feedback", headers=HEADERS, data=data, follow_redirects=False).status_code == 303
    assert client.post(path + "/feedback", headers=HEADERS, data=data).status_code == 409
    reopen = {"csrf_token": csrf(detail), "reason": "The synthetic damage is still present."}
    assert client.post(f"/citizen/reports/{foreign_id}/reopen", headers=HEADERS, data=reopen).status_code == 404
    assert client.post(path + "/reopen", headers=HEADERS, data=reopen, follow_redirects=False).status_code == 303
    assert client.post(path + "/reopen", headers=HEADERS, data=reopen).status_code == 409
    assert "Synthetic feedback" in client.get(path).text
    with sessions() as session:
        assert session.get_one(CitizenFeedback, own_id).rating == 4
        assert session.scalars(select(ReportEvent).where(ReportEvent.action == "reopen_requested")).one().actor_citizen_id == CHAT_ID
    assert client.post("/citizen/logout", headers=HEADERS, data={"csrf_token": csrf(detail)},
                       follow_redirects=False).status_code == 303
    assert client.get(path, follow_redirects=False).status_code == 303


def test_staff_block_revokes_sessions_and_unused_website_links(client, settings, sessions):
    seed_staff(sessions, role="admin")
    chat = DemoChat(client, sessions, count(1))
    first = get_link(chat, sessions, settings)
    unused = get_link(chat, sessions, settings)
    assert client.post(EXCHANGE, headers=HEADERS, json={"token": first}).status_code == 204
    sign_in(client)
    admin = "/staff/citizens"
    api = f"{admin}/{CHAT_ID}/access"
    for blocked in ("true", "false"):
        assert client.post(api, data={"csrf_token": csrf(client.get(admin)), "blocked": blocked},
                           follow_redirects=False).status_code == 303
    assert client.get("/citizen/reports", follow_redirects=False).status_code == 303
    assert client.post(EXCHANGE, headers=HEADERS, json={"token": unused}).status_code == 409
    with sessions() as session:
        assert session.scalars(select(CitizenWebSession)).one().revoked_at is not None
