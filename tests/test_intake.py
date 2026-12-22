# Exercise Telegram draft states, input confirmation, expiry, cancellation and idempotent report creation.
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import select

import conftest
from balagh import intake
from balagh.models import (
    CitizenAccount,
    Department,
    Draft,
    Report,
    ReportCategory,
    ReportEvent,
    TelegramChat,
    TelegramJob,
    TelegramUpdate,
)
from balagh.web import create_app
from balagh.worker import deliver_next
from conftest import DemoChat
from test_worker import FakeTelegram


def receipts(session):
    return session.scalars(
        select(TelegramJob).where(
            TelegramJob.report_id.is_not(None), TelegramJob.kind == "message"
        )
    ).all()


def test_requires_summary_confirmation_and_commits_one_report(chat, sessions):
    confirm = chat.confirmation()
    with sessions() as session:
        assert session.scalar(select(Report)) is None
        assert receipts(session) == []

    assert chat.post(chat.callback(confirm)).json()["method"] == "answerCallbackQuery"
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert (report.category, report.description) == (
            "water",
            "تسرب مياه عند مدخل الشارع",
        )
        assert (report.latitude, report.longitude) == (31.5311, 35.0950)
        assert session.get(Draft, report.draft_id).state == "submitted"
        assert report.department_id is None
        assert session.get(Department, report.provisional_department_id).code == "water"
        event = session.scalars(select(ReportEvent)).one()
        assert event.action == "submitted"
        assert event.new_department_id is None
        (job,) = receipts(session)
        assert report.reference in job.payload["text"]
        assert job.state == "pending"


def test_resumed_draft_without_input_method_requires_description_before_confirmation(chat, sessions):
    chat.confirmation()
    photo = [{"file_id": "historic-photo", "width": 40, "height": 40}]
    assert chat.post(chat.message(photo=photo)).status_code == 200
    original = chat.button("confirm")
    with sessions.begin() as session:
        draft = session.scalars(select(Draft)).one()
        draft.input_method = None
    assert chat.post(chat.callback(original)).status_code == 200
    with sessions() as session:
        draft = session.scalars(select(Draft)).one()
        assert draft.state == "description"
        assert draft.photo_file_ids == ["historic-photo"] and draft.latitude == 31.5311
        assert session.scalar(select(Report)) is None
    assert "قديم" in chat.post(chat.callback(original)).json()["text"]
    assert chat.post(chat.message(text="تسرب مياه بجانب المدخل")).status_code == 200
    assert chat.post(chat.callback(chat.button("confirm"))).status_code == 200
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert report.input_method == "text"
        assert report.latitude == 31.5311
        assert session.scalar(select(TelegramJob).where(TelegramJob.kind == "observe_photo")).report_id == report.id


def test_missing_department_keeps_the_report_available_for_manual_routing(
    chat, sessions
):
    with sessions.begin() as session:
        category = session.scalars(
            select(ReportCategory).where(ReportCategory.code == "water")
        ).one()
        category.department_id = None

    chat.submit()
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert report.category == "water"
        assert report.department_id is None and report.provisional_department_id is None
        assert session.scalars(select(ReportEvent)).one().new_department_id is None
        (receipt,) = receipts(session)
        assert receipt.report_id == report.id and receipt.state == "pending"


def test_missing_or_invalid_pin_leaves_the_draft_open(chat, sessions):
    chat.enter_description()
    assert chat.post(chat.message(text="قرب المدرسة")).status_code == 200
    assert (
        chat.post(chat.message(location={"latitude": 91, "longitude": 35})).status_code
        == 200
    )
    with sessions() as session:
        assert session.scalars(select(Draft)).one().state == "location"
        assert session.scalar(select(Report)) is None


def test_resume_survives_a_new_app_and_cancel_requires_confirmation(
    chat, sessions, settings
):
    original_button = chat.confirmation()
    with TestClient(create_app(settings), raise_server_exceptions=False) as restarted_app:
        resumed = replace(chat, client=restarted_app)
        assert resumed.post(resumed.message(text="/start")).status_code == 200
        assert resumed.post(resumed.callback(resumed.button("resume_draft"))).status_code == 200
        assert resumed.button("confirm") == original_button

        assert resumed.post(resumed.message(text="/cancel")).status_code == 200
        canceled = resumed.button("cancel_draft")
        with sessions() as session:
            draft = session.scalars(select(Draft)).one()
            assert draft.state == "confirm" and draft.cancel_requested

        assert resumed.post(resumed.callback(resumed.button("resume_draft"))).status_code == 200
        assert "قديم" in resumed.post(resumed.callback(canceled)).json()["text"]
        assert resumed.post(resumed.message(text="/cancel")).status_code == 200
        assert resumed.post(resumed.callback(resumed.button("cancel_draft"))).status_code == 200
    with sessions() as session:
        assert session.scalar(select(Draft)) is None
        assert session.scalar(select(Report)) is None
        assert receipts(session) == []


def test_restarted_app_resumes_and_redelivered_confirmation_has_one_receipt(chat, sessions, settings):
    settings = settings.model_copy(update={"pilot_workflow_enabled": True})
    with TestClient(create_app(settings), raise_server_exceptions=False) as original_app:
        initial = replace(chat, client=original_app)
        original_button = initial.confirmation("roads")

    with TestClient(create_app(settings), raise_server_exceptions=False) as restarted_app:
        resumed = replace(chat, client=restarted_app)
        assert resumed.post(resumed.message(text="/start")).status_code == 200
        assert resumed.post(resumed.callback(resumed.button("resume_draft"))).status_code == 200
        assert resumed.button("confirm") == original_button
        update = resumed.callback(original_button)
        assert resumed.post(update).status_code == 200
        assert resumed.post(update).status_code == 200

    sender = FakeTelegram()
    for _ in range(25):
        if not deliver_next(sessions, sender):
            break
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert report.category == "roads" and report.status == "submitted"
        assert session.get_one(Draft, report.draft_id).state == "submitted"
        assert session.scalars(select(ReportEvent)).one().action == "submitted"
        (receipt,) = receipts(session)
        assert receipt.state == "sent" and receipt.report_id == report.id
        assert sum(report.reference in message["text"] for message in sender.deliveries) == 1


def test_expired_draft_can_be_replaced_and_old_confirmation_cannot_create_report(
    chat, sessions
):
    old_button = chat.confirmation()
    with sessions.begin() as session:
        draft = session.scalars(select(Draft)).one()
        draft.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        old_id = draft.id
    assert chat.post(chat.message(text="/start")).status_code == 200
    assert "قديم" in chat.post(chat.callback(old_button)).json()["text"]
    assert chat.post(chat.callback("menu:new")).status_code == 200
    assert chat.button("water").split(":")[1] != old_id.hex
    with sessions() as session:
        assert session.get_one(Draft, old_id).state == "expired"
        assert session.scalar(select(Report)) is None
        assert session.scalar(
            select(TelegramJob).where(TelegramJob.event_key == f"draft-expired:{old_id.hex}")
        ) is not None


def test_worker_expires_draft_at_deadline_and_sends_one_notice(chat, sessions):
    chat.enter_description()
    now = datetime.now(UTC)
    with sessions.begin() as session:
        draft = session.scalars(select(Draft)).one()
        draft_id = draft.id
        draft.expires_at = now + timedelta(seconds=1)
        assert not intake.expire_next_idle_draft(session, now)
        assert draft.state == "location"
        draft.expires_at = now
    sender = FakeTelegram()
    for _ in range(12):
        if not deliver_next(sessions, sender):
            break
    assert sum("انتهت مهلة" in entry["text"] for entry in sender.deliveries) == 1
    assert not deliver_next(sessions, sender)
    with sessions() as session:
        assert session.get_one(Draft, draft_id).state == "expired"


def test_citizen_menu_preserves_private_identity_draft_and_report_scope(chat, sessions):
    chat.submit()
    chat.submit("roads")
    chat.confirmation()
    with sessions.begin() as session:
        first, other = session.scalars(select(Report).order_by(Report.id)).all()
        first_ref, foreign_ref = first.reference, other.reference
        session.add(TelegramChat(id=1122))
        session.flush()
        session.get_one(Draft, other.draft_id).chat_id = 1122
        draft = session.scalar(select(Draft).where(Draft.state == "confirm"))
        active_id, active_version = draft.id, draft.version
    start = chat.message(text="/start")
    start["message"]["from"]["language_code"] = "ar-SA"
    assert chat.post(start).status_code == 200
    with sessions() as session:
        menu = session.scalar(select(TelegramJob).order_by(TelegramJob.id.desc()).limit(1))
        assert {
            entry["callback_data"] for row in menu.payload["reply_markup"]["inline_keyboard"]
            for entry in row if entry["callback_data"].startswith("menu:")
        } == {"menu:new", "menu:reports", "menu:ask", "menu:website", "menu:help", "menu:cancel"}
        assert session.scalars(select(CitizenAccount)).one().locale == "ar-SA"
    assert chat.post(chat.callback("menu:reports")).status_code == 200
    with sessions() as session:
        listing = session.scalar(select(TelegramJob).order_by(TelegramJob.id.desc()).limit(1))
        assert first_ref in listing.payload["text"] and foreign_ref not in listing.payload["text"]
        assert session.get_one(Draft, active_id).version == active_version
    with sessions.begin() as session:
        session.scalars(select(CitizenAccount)).one().blocked = True
        jobs_before = session.scalars(select(TelegramJob.id)).all()
    assert chat.post(chat.callback(f"confirm:{active_id.hex}:{active_version}")).status_code == 200
    assert chat.post(chat.callback("menu:reports")).status_code == 200
    with sessions() as session:
        assert set(session.scalars(select(TelegramJob.id))) == set(jobs_before)
        assert len(session.scalars(select(Report)).all()) == 2


def test_retry_of_same_update_does_not_create_another_report(chat, sessions):
    update = chat.callback(chat.confirmation())
    assert chat.post(update).status_code == 200
    assert chat.post(update).status_code == 200
    with sessions() as session:
        assert len(session.scalars(select(Report)).all()) == 1
        assert len(receipts(session)) == 1


def test_concurrent_distinct_confirm_updates_share_one_report_and_receipt(
    chat, sessions
):
    confirm = chat.confirmation()
    updates = [chat.callback(confirm), chat.callback(confirm)]
    start = Barrier(2, timeout=5)

    def confirm_at_the_same_time(update):
        start.wait()
        return chat.post(update)

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(confirm_at_the_same_time, updates))
    assert [response.status_code for response in responses] == [200, 200]
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        (job,) = receipts(session)
        assert report.reference in job.payload["text"]
        assert (
            sum(
                report.reference in response.json().get("text", "")
                for response in responses
            )
            == 1
        )
        assert session.scalars(select(ReportEvent)).one().report_id == report.id


def test_stale_confirmation_cannot_submit_an_edited_draft(chat, sessions):
    old_confirm = chat.confirmation()
    assert chat.post(chat.callback(chat.button("edit_text"))).status_code == 200
    assert chat.post(chat.message(text="تسرب كبير من الأنبوب")).status_code == 200
    current_confirm = chat.button("confirm")
    assert chat.post(chat.callback(old_confirm)).status_code == 200
    with sessions() as session:
        assert session.scalar(select(Report)) is None
    assert chat.post(chat.callback(current_confirm)).status_code == 200
    with sessions() as session:
        assert (
            session.scalars(select(Report)).one().description == "تسرب كبير من الأنبوب"
        )


def test_failed_receipt_enqueue_rolls_back_the_entire_confirmation(
    chat, sessions, monkeypatch
):
    update = chat.callback(chat.confirmation())

    def fail_after_report_flush(*args, **kwargs):
        raise RuntimeError("Simulated transaction failure")

    with monkeypatch.context() as patch:
        patch.setattr(intake, "queue_message", fail_after_report_flush)
        assert chat.post(update).status_code == 500
    with sessions() as session:
        assert session.scalar(select(Report)) is None
        assert session.scalar(select(ReportEvent)) is None
        assert session.get(TelegramUpdate, update["update_id"]) is None
        assert session.scalars(select(Draft)).one().state == "confirm"
    assert chat.post(update).status_code == 200
    with sessions() as session:
        assert session.scalars(select(Report)).one()
        assert len(receipts(session)) == 1


def test_webhook_ignores_unapproved_and_non_private_chats(chat, sessions, caplog):
    bad_secret = chat.client.post("/telegram/webhook", json=chat.message(text="/start"))
    assert bad_secret.status_code == 403
    unknown = chat.message(text="/start")
    unknown["message"]["chat"]["id"] = 42
    unknown["message"]["from"]["id"] = 42
    group = chat.message(text="/start")
    group["message"]["chat"]["type"] = "group"
    assert chat.post(unknown).status_code == 200
    assert chat.post(group).status_code == 200
    assert "Telegram update rejected because webhook credentials were invalid." in caplog.text
    assert caplog.text.count("Telegram update ignored because the chat context was unauthorized.") == 2
    assert "/start" not in caplog.text
    with sessions() as session:
        assert session.scalar(select(TelegramUpdate)) is None
        assert session.scalar(select(Draft)) is None
        assert session.scalar(select(Report)) is None
        assert session.scalar(select(TelegramJob)) is None


def test_public_access_accepts_new_private_citizens_and_preserves_scope(settings, sessions, monkeypatch):
    public_settings = settings.model_copy(update={
        "telegram_public_access_enabled": True, "telegram_test_chat_ids": "",
    })
    with TestClient(create_app(public_settings)) as client:
        chat = DemoChat(client, sessions, count(1000))
        first_id = conftest.CHAT_ID
        chat.submit("roads")
        second_id = first_id + 1
        monkeypatch.setattr(conftest, "CHAT_ID", second_id)
        chat.submit("water")
        with sessions() as session:
            first, second = session.scalars(select(Report).order_by(Report.id)).all()
            assert (first.citizen_id, second.citizen_id) == (first_id, second_id)
            first_ref, second_ref = first.reference, second.reference
        assert chat.post(chat.callback("menu:reports")).status_code == 200
        with sessions() as session:
            listing = session.scalar(select(TelegramJob).order_by(TelegramJob.id.desc()).limit(1))
            assert listing.payload["chat_id"] == second_id
            assert second_ref in listing.payload["text"]
            assert first_ref not in listing.payload["text"]
            job_count = len(session.scalars(select(TelegramJob)).all())
        group = chat.message(text="/start")
        group["message"]["chat"]["type"] = "group"
        mismatched_sender = chat.callback("menu:new")
        mismatched_sender["callback_query"]["from"]["id"] = first_id
        missing_secret = chat.message(text="/start")
        assert chat.post(group).status_code == 200
        assert chat.post(mismatched_sender).status_code == 200
        assert client.post("/telegram/webhook", json=missing_secret).status_code == 403
        with sessions.begin() as session:
            for update in (group, mismatched_sender, missing_secret):
                assert session.get(TelegramUpdate, update["update_id"]) is None
            session.get_one(CitizenAccount, second_id).blocked = True
        assert chat.post(chat.message(text="/start")).status_code == 200
        with sessions() as session:
            assert len(session.scalars(select(TelegramJob)).all()) == job_count
            assert len(session.scalars(select(Report)).all()) == 2
