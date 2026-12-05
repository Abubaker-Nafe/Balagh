# Balagh

Balagh accepts synthetic roads and water reports through Telegram with a written description or a confirmed voice transcript, a map pin, and an optional photo. A designated reviewer can filter the authenticated queue by category, review the evidence, and correct the routing. See the [project scope](PROJECT_CONTEXT.md) and [phase checklist](ROADMAP.md).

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
| `GROQ_API_KEY` | Add one Groq API key to the local `.env` for live speech and photo processing. Text reports work without this key. [Create a key](https://console.groq.com/keys) |
| `GROQ_ASR_MODEL` and `GROQ_VISION_MODEL` | Optional model overrides. The defaults are `whisper-large-v3` and `qwen/qwen3.8-27b`. [Speech models](https://console.groq.com/docs/speech-to-text), [vision models](https://console.groq.com/docs/vision) |
| `BALAGH_PORT` and `BALAGH_DB_PORT` | Local ports, defaulting to `8000` and `55432`. |

```powershell
docker compose config -q
docker compose up --build -d --wait api
curl.exe --fail http://127.0.0.1:8000/health
docker compose exec -T api alembic check
```

Expect HTTP 200 with `{"status":"ok","database":"ready"}` and Alembic reporting no new upgrade operations. Open [the local staff sign-in](http://127.0.0.1:8000/) and use the reviewer credentials from your local configuration.

## Automated checks

Run the Phase 1 suite, Phase 2 multimedia suite, and full regression with the local PostgreSQL container running. Each database test migrates an isolated schema and cleans it up.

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
subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_multimedia.py"], env=environment, check=True)
subprocess.run([sys.executable, "-m", "pytest", "-q"], env=environment, check=True)
'@ | & $balaghPython -X utf8 -
```

The checks cover pin validation, confirmation, worker recovery, routing, transcript edits and fallback, photo isolation, and reviewer access. They use fixture Telegram delivery and provider responses.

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

## Live voice and photo walkthrough

Use the dedicated test bot and HTTPS setup from the [live Telegram walkthrough](#live-telegram-walkthrough). Prepare one staged photo of a road or water issue and a synthetic location pin. Set `GROQ_API_KEY` in `.env`. Groq lists both default models on its free plan. Account limits apply. [Groq rate limits](https://console.groq.com/docs/rate-limits)

Run these commands when upgrading from Phase 1. If the Phase 2 image and migration are already deployed, run `docker compose up -d --no-deps --force-recreate worker` to load the new key. Check that the Telegram webhook still points to the running tunnel.

```powershell
docker compose build api worker migrate
docker compose stop worker
docker compose --profile tunnel up -d --wait api worker
docker compose exec -T api python -m balagh webhook-status
```

1. Send `/cancel` if a draft is open, then send `/start` and choose **المياه**. Record a Telegram voice note of up to 30 seconds, for example `في مي بتتسرّب من الأنبوب عند مدخل الشارع`. Expect a processing message and then the transcript with **اعتماد النص**, **تعديل النص**, and **إعادة التفريغ**. Check that the staff queue has no new report yet.
2. Tap **تعديل النص**, type a known correction, and send your synthetic pin. Attach one JPEG as a Telegram **Photo** before confirmation. The bot accepts one photo of up to 2 MiB and four megapixels. If you want to replace it, tap **إزالة الصورة** and attach the replacement. Check the corrected description and pin in the most recent summary, then tap **تأكيد الإرسال** once.
3. Match the Telegram reference to the Water queue. Open the report and compare the **Confirmed description** and **Issue pin** to the summary. Expect the photo status to move from **Analysis queued** or **Processing** to **Analyzed**. Open the original photo and check that **AI photo observation** describes visible evidence in the image. Confirm **Manual routing** is available and open the photo URL in a private browser window to check that it requires sign-in.
4. Exercise fallback by stopping the normal worker with `docker compose stop worker`. Start a temporary worker in a terminal with `docker compose run --rm --no-deps -e GROQ_API_KEY= worker`. This forces the ASR adapter to fail locally. Send `/start`, choose a category, and record another short note. Expect the failure prompt. Type a description, send a synthetic pin, and confirm that a staff report and Telegram receipt appear. Press Ctrl+C in the temporary worker's terminal, then run `docker compose start worker`.
5. Record the reference, observed transcription corrections, and photo and fallback outcomes in [PROGRESS.md](PROGRESS.md). Keep live provider observations separate from the fixture results.

## Hosted staging

For Northflank and Supabase, deploy the same Docker image as two services. Use its default API command for the public HTTPS endpoint and `python -m balagh.worker` for the private worker. Set `DATABASE_URL` to the staging PostgreSQL connection string with TLS. Use the Supabase session pooler when a direct connection is unavailable from the host. Apply `alembic upgrade head` and run `python -m balagh seed-reviewer` with staging settings before the first API deployment. Register the bot against the hosted HTTPS base URL and use the same walkthrough with the host's worker controls. [Deployment options](ROADMAP.md#deployment-options), [Supabase connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres)
