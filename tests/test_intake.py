from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import select

from balagh import intake
from balagh.models import (
    Department,
    Draft,
    Report,
    ReportEvent,
    TelegramJob,
    TelegramUpdate,
)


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
        assert session.get(Department, report.department_id).code == "water"
        event = session.scalars(select(ReportEvent)).one()
        assert event.action == "submitted"
        assert event.new_department_id == report.department_id
        (job,) = receipts(session)
        assert report.reference in job.payload["text"]
        assert job.state == "pending"


def test_missing_department_keeps_the_report_available_for_manual_routing(
    chat, sessions
):
    with sessions.begin() as session:
        department = session.scalars(
            select(Department).where(Department.code == "water")
        ).one()
        department.code = "maintenance"

    chat.submit()
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert report.category == "water"
        assert report.department_id is None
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


def test_webhook_ignores_unapproved_and_non_private_chats(chat, sessions):
    bad_secret = chat.client.post("/telegram/webhook", json=chat.message(text="/start"))
    assert bad_secret.status_code == 403
    unknown = chat.message(text="/start")
    unknown["message"]["chat"]["id"] = 42
    unknown["message"]["from"]["id"] = 42
    group = chat.message(text="/start")
    group["message"]["chat"]["type"] = "group"
    assert chat.post(unknown).status_code == 200
    assert chat.post(group).status_code == 200
    with sessions() as session:
        assert session.scalar(select(TelegramUpdate)) is None
        assert session.scalar(select(Draft)) is None
