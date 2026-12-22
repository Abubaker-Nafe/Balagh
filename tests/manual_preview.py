"""Open a local staff preview using the regression corpus and fixture providers."""

import argparse
import os
from datetime import timedelta
from itertools import count
from secrets import token_urlsafe

import uvicorn
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import make_url, select

from balagh.__main__ import seed_reviewer
from balagh.config import Settings
from balagh.db import open_database
from balagh.models import Department, Report, StaffUser, TelegramJob
from balagh.telegram import TelegramError
from balagh.web import create_app
from balagh.worker import deliver_next
from conftest import CHAT_ID, WEBHOOK_SECRET, DemoChat
from evals.cases import load_corpus
from test_triage import FixtureEvidence, finish_photo, run_worker, submit_report


class FailedDelivery:
    def send_message(self, payload: dict) -> None:
        raise TelegramError("Synthetic delivery failure", retryable=False)


# Require the preview configuration, seed the synthetic records and start the selected preview app.
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-only", action="store_true")
    parser.add_argument("--port", type=int, default=8009)
    parser.add_argument("--pilot", action="store_true", help="Seed reports in the pilot workflow.")
    parser.add_argument(
        "--role", choices=("reviewer", "employee", "head", "admin"), default="reviewer"
    )
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a loopback port between 1024 and 65535.")
    base_url = f"http://127.0.0.1:{args.port}"
    url = make_url(os.environ["BALAGH_PREVIEW_DATABASE_URL"])
    if url.host != "127.0.0.1" or not (url.database or "").startswith("balagh_review_"):
        raise SystemExit("Use a disposable loopback database named balagh_review_…")

    configured = dotenv_values(".env")
    for name in ("DEMO_REVIEWER_USERNAME", "DEMO_REVIEWER_PASSWORD"):
        if not configured.get(name):
            raise SystemExit(f"Set {name} in .env.")
    settings = Settings(
        _env_file=".env",
        database_url=url.render_as_string(hide_password=False),
        database_schema=None,
        staff_session_secret=token_urlsafe(32),
        staff_secure_cookie=False,
        app_base_url="",
        demo_reviewer_username=configured["DEMO_REVIEWER_USERNAME"],
        demo_reviewer_password=configured["DEMO_REVIEWER_PASSWORD"],
        telegram_bot_token="",
        telegram_webhook_secret=WEBHOOK_SECRET,
        telegram_test_chat_ids=str(CHAT_ID),
        groq_api_key="",
        duplicate_embeddings_enabled=False,
        pilot_workflow_enabled=args.pilot,
    )
    engine = open_database(settings.database_url)
    try:
        with engine.connect() as connection:
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    finally:
        engine.dispose()
    seed_reviewer(settings)

    app = create_app(settings)
    cases = {case.id: case for case in load_corpus().final}
    with TestClient(app) as client:
        chat = DemoChat(client, app.state.sessions, count(1))
        for label, case_id, fact in (
            ("Apply High", "F03", "road_damage"),
            ("Dismiss High", "F03", "road_damage"),
            ("Stale form", "F03", "road_damage"),
            ("Unrelated photo", "F17", "water_leak"),
        ):
            case = cases[case_id]
            report_id = submit_report(
                chat,
                chat.sessions,
                case.description,
                photo=True,
                category=case.submitted_category,
                pilot=args.pilot,
            )
            finish_photo(chat.sessions, report_id, case.photo_observation)
            run_worker(
                chat.sessions,
                FixtureEvidence(
                    (fact, 1, "present"), ("school_access_blocked", 2, "present")
                ),
            )
            print(
                f"{label} ({case_id})  {base_url}/staff/reports/{report_id}"
            )
        if args.pilot:
            for label, location in (
                ("Usable written location", "Cedar Street, next to Cedar School"),
                ("Unclear location", "Cedar Street"),
            ):
                chat.enter_category("roads")
                chat.post(chat.message(text="Synthetic damaged curb by the crossing"))
                chat.finish_photo_step_if_present()
                chat.post(chat.message(text=location))
                if label == "Unclear location":
                    chat.post(chat.message(text="Not sure"))
                chat.post(chat.callback(chat.button("confirm")))
                with chat.sessions() as session:
                    report_id = session.scalar(select(Report.id).order_by(Report.id.desc()).limit(1))
                print(f"{label}  {base_url}/staff/reports/{report_id}")
        with chat.sessions.begin() as session:
            account = session.scalar(select(StaffUser))
            account.role = args.role
            if args.role in ("head", "employee"):
                account.department_id = session.scalar(
                    select(Department.id).where(Department.code == "roads")
                )
            if args.role == "employee":
                report = session.scalars(select(Report).order_by(Report.id)).first()
                report.department_id = account.department_id
                report.assignee_id = account.id
                if args.pilot:
                    report.status = "accepted"
                    report.resolution_due_at = report.created_at + timedelta(
                        hours=report.resolution_target_hours
                    )
            if args.role == "admin":
                session.add(
                    TelegramJob(
                        event_key="preview:failed-notification",
                        report_id=report_id,
                        payload={
                            "chat_id": CHAT_ID,
                            "text": "Synthetic preview notification",
                        },
                    )
                )
        if args.role == "admin":
            deliver_next(chat.sessions, FailedDelivery())
            print(f"Notification recovery  {base_url}/staff/notifications")
    if not args.seed_only:
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
