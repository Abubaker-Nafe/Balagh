# Verify webhook preflight and explicit registration with fixture Telegram responses.
import json

import httpx
import pytest

from balagh.__main__ import register_webhook, show_webhook_status
from balagh.config import Settings
from balagh.telegram import TelegramClient

ORIGIN = "https://balagh.example.test"
SECRET = "synthetic-webhook-secret"
BOT_TOKEN = "synthetic-bot-token"


def cli_settings():
    return Settings(
        _env_file=None,
        database_url="unused",
        app_base_url=ORIGIN,
        telegram_webhook_secret=SECRET,
        telegram_test_chat_ids="1234",
    )


@pytest.mark.parametrize("registered", ["", "https://old.example.test/private-data", ORIGIN + "/telegram/webhook"])
def test_webhook_preflight_is_read_only_and_redacts_provider_errors(registered, capsys):
    methods = []

    def bot_api(request):
        method = request.url.path.rsplit("/", 1)[-1]
        methods.append(method)
        result = {
            "getMe": {"username": "balagh_test_bot"},
            "getWebhookInfo": {
                "url": registered,
                "pending_update_count": 2,
                "last_error_date": 1_735_689_600,
                "last_error_message": "Wrong response from the webhook: 530 private-data",
            },
        }[method]
        return httpx.Response(200, json={"ok": True, "result": result})

    with httpx.Client(transport=httpx.MockTransport(bot_api)) as client:
        telegram = TelegramClient(BOT_TOKEN, client)
        if registered == ORIGIN + "/telegram/webhook":
            show_webhook_status(telegram, cli_settings(), check=True)
        else:
            with pytest.raises(SystemExit, match="Webhook check failed"):
                show_webhook_status(telegram, cli_settings(), check=True)

    output = capsys.readouterr().out
    assert methods == ["getMe", "getWebhookInfo"]
    assert "@balagh_test_bot" in output
    assert "Pending updates: 2" in output
    assert "2025-01-01T00:00:00+00:00" in output
    assert "Webhook returned HTTP 530" in output
    assert "private-data" not in output
    assert BOT_TOKEN not in output


def test_webhook_registration_accepts_an_origin_and_preserves_updates(capsys):
    requests = []

    def bot_api(request):
        requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    with httpx.Client(transport=httpx.MockTransport(bot_api)) as client:
        telegram = TelegramClient(BOT_TOKEN, client)
        with pytest.raises(SystemExit, match="public HTTPS origin"):
            register_webhook(telegram, cli_settings(), ORIGIN + "/unexpected")
        register_webhook(telegram, cli_settings(), ORIGIN + "/")

    assert requests == [("setWebhook", {
        "url": ORIGIN + "/telegram/webhook",
        "secret_token": SECRET,
        "allowed_updates": ["message", "callback_query"],
        "drop_pending_updates": False,
    })]
    assert SECRET not in capsys.readouterr().out


def test_public_webhook_registration_allows_an_empty_test_allowlist():
    requests = []

    def bot_api(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": True})

    settings = cli_settings().model_copy(update={
        "telegram_test_chat_ids": "", "telegram_public_access_enabled": False,
    })
    with httpx.Client(transport=httpx.MockTransport(bot_api)) as client:
        telegram = TelegramClient(BOT_TOKEN, client)
        with pytest.raises(SystemExit, match="TELEGRAM_TEST_CHAT_IDS"):
            register_webhook(telegram, settings, ORIGIN)
        register_webhook(telegram, settings.model_copy(update={
            "telegram_public_access_enabled": True,
        }), ORIGIN)

    assert len(requests) == 1
    assert requests[0]["drop_pending_updates"] is False
    assert requests[0]["secret_token"] == SECRET
