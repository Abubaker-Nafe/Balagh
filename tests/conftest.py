# Shared pytest fixtures isolate each case in a disposable PostgreSQL schema and simulate Telegram updates without live services.
import os
from dataclasses import dataclass
from itertools import count
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import make_url, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from balagh.config import Settings
from balagh.db import open_database
from balagh.models import TelegramJob
from balagh.web import create_app

CHAT_ID = 5_123_456_789
WEBHOOK_SECRET = "phase-one-test-webhook"


# Reject non-loopback test database URLs and create a unique schema for this test.
@pytest.fixture
def database_engine():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.fail("Set TEST_DATABASE_URL to a local or CI PostgreSQL test database.")
    url = make_url(database_url)
    if url.host not in ("127.0.0.1", "localhost", "::1") or (
        url.query.keys() & {"host", "hostaddr", "service"}
    ):
        pytest.fail("TEST_DATABASE_URL must use a loopback PostgreSQL test database.")
    admin_engine = open_database(url)
    schema = f"balagh_test_{uuid4().hex}"
    with admin_engine.begin() as connection:
        connection.execute(CreateSchema(schema))

    engine = open_database(
        admin_engine.url.update_query_dict({"options": f"-csearch_path={schema}"})
    )
    try:
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin_engine.dispose()


# Apply the actual Alembic revisions before returning test database sessions.
@pytest.fixture
def sessions(database_engine):
    with database_engine.connect() as connection:
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    return sessionmaker(database_engine)


# Use fixture credentials and explicit disabled live integrations for the test app.
@pytest.fixture
def settings(sessions):
    return Settings(
        database_url=sessions.kw["bind"].url.render_as_string(hide_password=False),
        staff_session_secret="phase-one-test-session-secret-at-least-32",
        staff_secure_cookie=False,
        app_base_url="",
        knowledge_base_enabled=False,
        pilot_workflow_enabled=False,
        map_tile_url="",
        analytics_database_url="",
        telegram_webhook_secret=WEBHOOK_SECRET,
        telegram_test_chat_ids=str(CHAT_ID),
        telegram_public_access_enabled=False,
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), raise_server_exceptions=False) as test_client:
        yield test_client


# Build realistic private-chat messages and callback updates for the application webhook.
@dataclass
class DemoChat:
    client: TestClient
    sessions: sessionmaker[Session]
    update_ids: count

    def message(self, **content):
        return {
            "update_id": next(self.update_ids),
            "message": {
                "chat": {"id": CHAT_ID, "type": "private"},
                "from": {"id": CHAT_ID},
                **content,
            },
        }

    def callback(self, data):
        update_id = next(self.update_ids)
        return {
            "update_id": update_id,
            "callback_query": {
                "id": str(update_id),
                "from": {"id": CHAT_ID},
                "message": {"chat": {"id": CHAT_ID, "type": "private"}},
                "data": data,
            },
        }

    def post(self, update):
        return self.client.post(
            "/telegram/webhook",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
        )

    def button(self, action):
        with self.sessions() as session:
            job = session.scalar(
                select(TelegramJob)
                .where(TelegramJob.kind == "message")
                .order_by(TelegramJob.id.desc())
                .limit(1)
            )
            assert job is not None
            rows = job.payload.get("reply_markup", {}).get("inline_keyboard", [])
        return next(
            button["callback_data"]
            for row in rows
            for button in row
            if button["callback_data"].startswith(action + ":")
        )

    def enter_category(self, category="water"):
        assert self.post(self.message(text="/start")).status_code == 200
        assert self.post(self.callback("menu:new")).status_code == 200
        assert self.post(self.callback(self.button(category))).status_code == 200

    def enter_description(self, category="water"):
        self.enter_category(category)
        description = {"roads": "حفرة في الطريق", "water": "تسرب مياه عند مدخل الشارع"}
        assert self.post(self.message(text=description[category])).status_code == 200

    def confirmation(self, category="water"):
        self.enter_description(category)
        self.finish_photo_step_if_present()
        assert (
            self.post(
                self.message(location={"latitude": 31.5311, "longitude": 35.0950})
            ).status_code
            == 200
        )
        return self.button("confirm")

    def finish_photo_step_if_present(self):
        try:
            finish = self.button("finish_photos")
        except StopIteration:
            return
        assert self.post(self.callback(finish)).status_code == 200

    def submit(self, category="water"):
        assert self.post(self.callback(self.confirmation(category))).status_code == 200


@pytest.fixture
def chat(client, sessions):
    return DemoChat(client, sessions, count(10))
