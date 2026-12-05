# Balagh

Balagh accepts synthetic roads and water reports through Telegram and assigns a department from the confirmed category. A designated reviewer can filter the authenticated queue by category and correct the routing. See the [project scope](PROJECT_CONTEXT.md) and [phase checklist](ROADMAP.md#phase-1-foundation-and-text-intake).

## Before you start

- Run Docker Desktop or another Docker Engine with Compose. Use Python 3.12 or newer for host-side tests. The API and worker run in the shared container image.
- For the live Telegram test, create a dedicated bot with BotFather and have a tester send `/start` in a private chat. Keep the bot token, local credentials, and deployed credentials in environment settings. Use only synthetic reports and pins during the walkthrough. [Telegram bot setup](https://core.telegram.org/bots/tutorial)

## Local setup

From the repository root, create a local configuration if needed.

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
```

| Setting | What to enter |
| --- | --- |
| `POSTGRES_PASSWORD` and `DATABASE_URL` | Use a local password and the matching PostgreSQL URL. Compose connects to the hostname `db`. |
| `STAFF_SESSION_SECRET` | Use a random value of at least 32 characters. |
| `DEMO_REVIEWER_USERNAME` and `DEMO_REVIEWER_PASSWORD` | Choose the staff login and a password of at least 12 characters. The migration service seeds the reviewer. |
| `STAFF_SECURE_COOKIE` | Set `false` for loopback HTTP and `true` for HTTPS staging. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and `TELEGRAM_TEST_CHAT_IDS` | Configure these for the live test. Use a random webhook secret with letters, digits, underscores, or hyphens and comma-separated private chat IDs. Keep each dedicated test bot on its own database. |
| `BALAGH_PORT` and `BALAGH_DB_PORT` | Local ports, defaulting to `8000` and `55432`. |

```powershell
docker compose config -q
docker compose up --build -d --wait api
curl.exe --fail http://127.0.0.1:8000/health
docker compose exec -T api alembic check
```

Expect HTTP 200 with `{"status":"ok","database":"ready"}` and Alembic reporting no new upgrade operations. Open [the local staff sign-in](http://127.0.0.1:8000/) and use the reviewer credentials from your local configuration.

## Automated checks

Run the Phase 1 suite and the full regression suite with the local PostgreSQL container running. Each test migrates an isolated schema and cleans it up.

```powershell
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
}
$balaghPython = '.venv\Scripts\python.exe'
& $balaghPython -m pip install -e '.[test]'
@'
import os
import subprocess
import sys

from dotenv import dotenv_values
from sqlalchemy import make_url

from balagh.config import Settings

port = int(os.getenv("BALAGH_DB_PORT") or dotenv_values(".env").get("BALAGH_DB_PORT") or 55432)
url = make_url(Settings().database_url).set(host="127.0.0.1", port=port)
environment = dict(os.environ, TEST_DATABASE_URL=url.render_as_string(hide_password=False))
targets = ["tests/test_health.py", "tests/test_intake.py", "tests/test_staff.py", "tests/test_worker.py"]
subprocess.run([sys.executable, "-m", "pytest", "-q", *targets], env=environment, check=True)
subprocess.run([sys.executable, "-m", "pytest", "-q"], env=environment, check=True)
'@ | & $balaghPython -X utf8 -
```

Both runs should pass. They cover pin validation, repeated and concurrent confirmation, rollback, interrupted delivery, retry limits, staff permissions, category filtering, and automatic routing with a reviewer correction that survives refresh. Telegram delivery uses fixtures in these tests.

## Live Telegram walkthrough

Each value in `TELEGRAM_TEST_CHAT_IDS` is the numeric ID of a private Telegram conversation. It authorizes that tester to submit reports. During chat discovery, `/start` can be queued in Telegram while the worker and webhook are being set up. The bot sends its category buttons once the allowlist, webhook, and worker are active.

1. Add the dedicated bot's token and the webhook secret to `.env`. Send the bot `/start` in a private chat. On a fresh bot, run `docker compose run --rm --no-deps api python -m balagh test-chats` to see the IDs of private chats with a pending `/start`. Set `TELEGRAM_TEST_CHAT_IDS` to the agreed testers. An already registered bot can reuse its known chat IDs.
2. Set `STAFF_SECURE_COOKIE=true` in `.env`, then run the commands below. Copy the HTTPS hostname printed by the tunnel and use it in the webhook registration command.

   ```powershell
   docker compose --profile tunnel up -d api worker tunnel
   docker compose logs --tail 35 tunnel
   docker compose exec -T api python -m balagh set-webhook https://your-tunnel.trycloudflare.com
   docker compose exec -T api python -m balagh webhook-status
   ```

   Expect a registered webhook. Keep the tunnel running during the walkthrough. Re-register the bot with the new URL when the tunnel changes. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/), [Telegram webhook setup](https://core.telegram.org/bots/api#setwebhook)

3. Open the tunnel's `/health` and expect HTTP 200. In a browser without a staff session, open `/staff` and expect HTTP 401. Sign in from the tunnel's home page and leave the queue open.
4. In Telegram send `/start`, pick **المياه**, and enter `تسرب مياه تجريبي عند مدخل الشارع`. Try typing a landmark when asked for the location. The bot should ask for a pin, and the staff queue should stay unchanged. Send a synthetic map pin and verify the category, description, and coordinates in the summary.
5. Run `docker compose stop worker` after the summary arrives. One tap on **تأكيد الإرسال** submits the report. Tap a second time for the duplicate-confirmation check. In the staff queue, expect one report assigned to **Water**, visible under **Water**. Its detail page should show the submitted pin, the assignment in the audit history, and a pending receipt.
6. Run `docker compose start worker`. Match the Telegram reference to the report and verify the receipt shows **Sent**. To exercise the reviewer correction on this synthetic fixture, choose **Roads** in **Manual routing**, save, and refresh. Confirm the audit shows **Water → Roads**, the reviewer, and the timestamp. Restore the department to **Water** afterward.
7. Record the environment, report reference, webhook response times from `docker compose logs --tail 50 api`, and the result in [PROGRESS.md](PROGRESS.md). Stop the tunnel with `docker compose stop tunnel` when done.

## Hosted staging

For Northflank and Supabase, deploy the same Docker image as two services. Use its default API command for the public HTTPS endpoint and `python -m balagh.worker` for the private worker. Set `DATABASE_URL` to the staging PostgreSQL connection string with TLS. Use the Supabase session pooler when a direct connection is unavailable from the host. Apply `alembic upgrade head` and run `python -m balagh seed-reviewer` with staging settings before the first API deployment. Register the bot against the hosted HTTPS base URL and use the same walkthrough with the host's worker controls. [Deployment options](ROADMAP.md#deployment-options), [Supabase connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres)
