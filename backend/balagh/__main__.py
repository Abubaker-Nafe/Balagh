# Operator CLI for preparing a database, seeding staff accounts and inspecting or registering Telegram webhooks.
import argparse
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.config import Settings
from balagh.db import open_database
from balagh.intake import Update
from balagh.models import DEMO_MUNICIPALITY, Municipality, StaffUser
from balagh.staff import password_hasher
from balagh.telegram import TelegramClient, TelegramError
from balagh.triage.demo import seed_triage_demo

WEBHOOK_PATH = "/telegram/webhook"


# Prepare the private application schema before the migration service runs.
def prepare_supabase(settings: Settings) -> None:
    if settings.database_schema != "balagh":
        raise SystemExit("Set DATABASE_SCHEMA=balagh for the Supabase database.")
    engine = open_database(settings.database_url, settings.database_schema)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS balagh")
            connection.exec_driver_sql("REVOKE ALL ON SCHEMA balagh FROM PUBLIC")
    finally:
        engine.dispose()
    print("Balagh database schema ready.")


# Create or update the configured demonstration account using a password hash.
def seed_reviewer(settings: Settings) -> None:
    username = settings.demo_reviewer_username.strip().casefold()
    password = settings.demo_reviewer_password.get_secret_value()
    if not 0 < len(username) <= 80 or not 12 <= len(password) <= 256:
        raise SystemExit(
            "Set DEMO_REVIEWER_USERNAME and a 12–256 character DEMO_REVIEWER_PASSWORD."
        )
    password_hash = password_hasher.hash(password)
    statement = insert(StaffUser).values(
        municipality_id=DEMO_MUNICIPALITY,
        username=username,
        password_hash=password_hash,
        role="reviewer",
        active=True,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["username"],
        set_={"password_hash": password_hash, "role": "reviewer", "active": True},
        where=and_(StaffUser.municipality_id == DEMO_MUNICIPALITY, StaffUser.role == "reviewer"),
    ).returning(StaffUser.id)
    engine = open_database(settings.database_url, settings.database_schema)
    try:
        with Session(engine) as session, session.begin():
            if session.scalar(statement) is None:
                raise SystemExit("That username belongs to an existing non-reviewer or another municipality.")
    finally:
        engine.dispose()
    print("Demo reviewer ready.")


# Provision an initial municipal Administrator from operator-supplied settings.
def seed_admin(settings: Settings) -> None:
    username = settings.pilot_admin_username.strip().casefold()
    password = settings.pilot_admin_password.get_secret_value()
    if not 0 < len(username) <= 80 or not 12 <= len(password) <= 256:
        raise SystemExit("Set PILOT_ADMIN_USERNAME and a 12–256 character PILOT_ADMIN_PASSWORD.")
    engine = open_database(settings.database_url, settings.database_schema)
    try:
        with Session(engine) as session, session.begin():
            session.get_one(Municipality, DEMO_MUNICIPALITY, with_for_update=True)
            if session.scalar(select(StaffUser.id).where(
                StaffUser.municipality_id == DEMO_MUNICIPALITY, StaffUser.role == "admin"
            ).limit(1)) is not None:
                raise SystemExit("A municipal Admin already exists.")
            statement = insert(StaffUser).values(
                municipality_id=DEMO_MUNICIPALITY, username=username,
                password_hash=password_hasher.hash(password), role="admin", active=True,
            ).on_conflict_do_nothing(index_elements=["username"]).returning(StaffUser.id)
            if session.scalar(statement) is None:
                raise SystemExit("That username is unavailable.")
    finally:
        engine.dispose()
    print("Municipal Admin ready.")


def show_test_chats(telegram: TelegramClient) -> None:
    updates = telegram.call(
        "getUpdates", {"allowed_updates": ["message"], "timeout": 0}
    )
    chats = set()
    for raw_update in updates:
        update = Update.model_validate(raw_update)
        chat_id = update.private_chat_id()
        if chat_id is not None and update.message and update.message.text == "/start":
            chats.add(chat_id)
    if chats:
        print(
            "Private chat IDs with a pending /start:",
            ", ".join(str(chat_id) for chat_id in sorted(chats)),
        )
    else:
        print("Send /start to the dedicated bot in a private chat and try again.")


def webhook_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Supply the public HTTPS origin for Balagh.")
    return f"https://{parts.netloc.lower()}{WEBHOOK_PATH}"


# Validate the intended HTTPS origin and register the webhook without dropping pending updates.
def register_webhook(
    telegram: TelegramClient, settings: Settings, base_url: str
) -> None:
    try:
        url = webhook_url(base_url)
    except ValueError:
        raise SystemExit("Supply the public HTTPS origin for Balagh.") from None
    secret = settings.telegram_webhook_secret.get_secret_value()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
        raise SystemExit(
            "Set TELEGRAM_WEBHOOK_SECRET to 1–256 letters, digits, underscores, or hyphens."
        )
    if not settings.telegram_public_access_enabled and not settings.test_chat_ids():
        raise SystemExit("Set TELEGRAM_TEST_CHAT_IDS before registering the restricted bot.")
    telegram.call(
        "setWebhook",
        {
            "url": url,
            "secret_token": secret,
            "allowed_updates": ["message", "callback_query"],
            "drop_pending_updates": False,
        },
    )
    print("Webhook registered.")


def delivery_error_summary(message: object) -> str:
    if not isinstance(message, str) or not message:
        return "none"
    status = re.match(r"Wrong response from the webhook: ([1-5]\d{2})\b", message)
    if status:
        return f"Webhook returned HTTP {status[1]}"
    message_lower = message.casefold()
    if "timeout" in message_lower or "timed out" in message_lower:
        return "Connection or response timed out"
    if "ssl" in message_lower or "certificate" in message_lower:
        return "TLS connection failed"
    return "Delivery error reported"


# Compare Telegram's registered endpoint with the configured origin and report delivery health.
def show_webhook_status(
    telegram: TelegramClient, settings: Settings, *, check: bool = False
) -> None:
    identity = telegram.call("getMe", {})
    status = telegram.call("getWebhookInfo", {})
    if not isinstance(identity, dict) or not isinstance(status, dict):
        raise SystemExit("Telegram returned an invalid webhook diagnostic response.")

    username = identity.get("username")
    valid_username = isinstance(username, str) and re.fullmatch(r"[A-Za-z0-9_]{1,32}", username)
    print("Bot:", f"@{username}" if valid_username else "unavailable")
    registered = status.get("url")
    configured = isinstance(registered, str) and bool(registered)
    print("Webhook configured:", configured)
    expected = None
    if settings.app_base_url:
        try:
            expected = webhook_url(settings.app_base_url)
        except ValueError:
            print("APP_BASE_URL must be a public HTTPS origin.")
    if expected:
        print("Expected webhook:", expected)
    matches = expected is not None and registered == expected
    if configured:
        print("Registered webhook:", expected if matches else "different from APP_BASE_URL")
    pending = status.get("pending_update_count")
    print("Pending updates:", pending if type(pending) is int else "unavailable")
    print("Last delivery error:", delivery_error_summary(status.get("last_error_message")))
    when = status.get("last_error_date")
    timestamp = "none"
    if type(when) is int and when > 0:
        try:
            timestamp = datetime.fromtimestamp(when, UTC).isoformat(timespec="seconds")
        except (OverflowError, OSError, ValueError):
            timestamp = "unavailable"
    print("Last delivery error time (UTC):", timestamp)
    if check and (not valid_username or not matches):
        raise SystemExit("Webhook check failed. Check the bot identity, tunnel, and APP_BASE_URL.")


# Parse the explicit operator command before opening database or Telegram connections.
def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m balagh")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare-supabase")
    commands.add_parser("seed-reviewer")
    commands.add_parser("seed-admin")
    commands.add_parser("seed-triage-demo")
    commands.add_parser("test-chats")
    webhook = commands.add_parser("set-webhook")
    webhook.add_argument("base_url")
    status = commands.add_parser("webhook-status")
    status.add_argument("--check", action="store_true", help="Fail if the webhook does not match APP_BASE_URL.")
    args = parser.parse_args()
    settings = Settings()
    if args.command == "prepare-supabase":
        prepare_supabase(settings)
        return
    if args.command == "seed-reviewer":
        seed_reviewer(settings)
        return
    if args.command == "seed-admin":
        seed_admin(settings)
        return
    if args.command == "seed-triage-demo":
        seed_triage_demo(settings)
        return

    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN for the dedicated demo bot.")
    try:
        with httpx.Client(timeout=10) as client:
            telegram = TelegramClient(token, client)
            if args.command == "test-chats":
                show_test_chats(telegram)
            elif args.command == "set-webhook":
                register_webhook(telegram, settings, args.base_url)
            else:
                show_webhook_status(telegram, settings, check=args.check)
    except TelegramError as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
