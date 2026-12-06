# Balagh

Balagh accepts synthetic roads and water reports through Telegram with a written description or a confirmed voice transcript, a map pin, and an optional photo. The worker approves supported priority and routing suggestions and records the cited evidence. Staff review exceptions and decide whether to link reports about the same incident. See the [project scope](docs/PROJECT_CONTEXT.md) and [phase checklist](docs/ROADMAP.md).

## Repository layout

| Location | Contents |
| --- | --- |
| [backend/balagh/](backend/balagh/) | FastAPI app, staff routes, Telegram intake, provider adapters, background worker, and the triage workflow in `triage/`. |
| [frontend/balagh_ui/](frontend/balagh_ui/) | Staff page templates in `templates/` and styles and images in `static/`. FastAPI serves both from the shared application package. |
| [backend/migrations/](backend/migrations/) | Alembic schema setup and revisions. |
| [tests/](tests/) | PostgreSQL-backed tests for the API, intake, staff pages, and worker. |
| [evals/](evals/) | Synthetic evaluation corpus, evaluation runner, and recorded comparisons. |
| [docs/](docs/) | Project context, roadmap, verification history, and the handoff for the next session. |
| [Dockerfile](Dockerfile), [Compose](compose.yaml), [Supabase override](compose.supabase.yaml), [CI workflow](.github/workflows/ci.yml) | Shared app and worker image, database service configurations, and GitHub Actions checks. |

Run setup, Compose, and test commands from the repository root.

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
| `GROQ_API_KEY` | Add one Groq API key to the local `.env` for speech, photo observations, and triage evidence extraction. Text intake and manual routing work without this key. [Create a key](https://console.groq.com/keys) |
| `GROQ_ASR_MODEL`, `GROQ_VISION_MODEL`, and `GROQ_TRIAGE_MODEL` | Optional model overrides. Speech defaults to `whisper-large-v3`. Vision and triage extraction default to `qwen/qwen3.8-27b`. [Speech models](https://console.groq.com/docs/speech-to-text), [Qwen model](https://console.groq.com/docs/model/qwen/qwen3.8-27b) |
| `BALAGH_PORT` and `BALAGH_DB_PORT` | Local ports, defaulting to `8000` and `55432`. |

```powershell
docker compose config -q
docker compose up --build -d --wait api
curl.exe --fail http://127.0.0.1:8000/health
docker compose exec -T api alembic check
```

Expect HTTP 200 with `{"status":"ok","database":"ready"}` and Alembic reporting no new upgrade operations. Open [the local staff sign-in](http://127.0.0.1:8000/) and use the reviewer credentials from your local configuration.

## Automated checks

Run the foundation, multimedia, triage, duplicate, and full regression suites with the local PostgreSQL container running. Each database test migrates an isolated schema and cleans it up.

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
subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_triage.py", "tests/test_duplicates.py"], env=environment, check=True)
subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_eval.py", "tests/test_duplicates.py"], env=environment, check=True)
subprocess.run([sys.executable, "-m", "pytest", "-q"], env=environment, check=True)
'@ | & $balaghPython -X utf8 -
```

The checks use fixture Telegram delivery and provider responses. They cover intake, evidence access, policy conditions, stale decisions, duplicate review, and worker recovery.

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

3. Open the tunnel's `/health` and expect HTTP 200. Open `/staff` in a private browser window. Expect the sign-in page, then the queue after signing in. Repeat from a known `/staff/reports/{id}` link with a fresh browser session and expect that report to open after sign-in.
4. In Telegram send `/start`, pick **المياه**, and enter `تسرب مياه تجريبي عند مدخل الشارع`. Try typing a landmark when asked for the location. The bot should ask for a pin, and the staff queue should stay unchanged. Send a synthetic map pin and verify the category, description, and coordinates in the summary.
5. Run `docker compose stop worker` after the summary arrives. One tap on **تأكيد الإرسال** submits the report. Tap a second time for the duplicate-confirmation check. In the staff queue, expect one newly open report in the **Water** card, assigned to **Water**. Its detail page should show the submitted pin, assignment audit entry, and pending receipt.
6. Run `docker compose start worker`. Match the Telegram reference to the report and verify the receipt shows **Sent**. To exercise the reviewer correction on this synthetic fixture, choose **Roads** in **Manual routing**, save, and refresh. Confirm the audit shows **Water → Roads**, the reviewer, and the timestamp. Restore the department to **Water** afterward.
7. Record the environment, report reference, webhook response times from `docker compose logs --tail 50 api`, and the result in [PROGRESS.md](docs/PROGRESS.md). Stop the tunnel with `docker compose stop tunnel` when done.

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
5. Record the reference, observed transcription corrections, and photo and fallback outcomes in [PROGRESS.md](docs/PROGRESS.md). Keep live provider observations separate from the fixture results.

## Live triage walkthrough

Use the same `.env` and active worker as the voice and photo walkthrough. Phase 3 uses the [versioned demo priority policy](docs/DEMO_PRIORITY_POLICY.md) and the existing Groq key. From the repository root, apply the new migration and seed the four synthetic cases.

```powershell
docker compose build api worker migrate
docker compose stop worker
docker compose --profile tunnel up -d --wait api worker
docker compose exec -T api python -m balagh seed-triage-demo
```

The seed command prints the four report references. Running it again prints the same references with their saved decisions. Follow the steps from the beginning on a fresh seed. For an older report with no analysis job, use **Run triage** once. New submissions queue triage automatically and wait for any attached photo job to finish.

1. Sign in and open **Repeated school leak**. After the worker finishes, expect **Automatically approved**, official priority **High**, department **Water**, and demo policy **v1.0 §3.1** with supporting evidence. Refresh and check that **Suggestion automatically approved** and the official priority change appear in the audit history.
2. Submit a Roads report with a vague description such as “Please check the street” and a synthetic pin. Expect **Manual review** and official priority **Awaiting review**. **Edit suggestion** lets staff enter values and **Dismiss suggestion** records a dismissal.
3. Under **Possible duplicates**, check that **Earlier school leak** is suggested with distance, time, and shared terms. Click **Link as same incident**. Refresh both reports and check that the link is shown on both pages and each report has its own reference and routing.
4. Open **New leak after repair**. Expect **No possible duplicates found** for the matching report that has a completed repair. Find **Repaired leak** in **History** and check its **Repair completed** timestamp.
5. Record the references, system approval, policy citation, and reviewer decisions in [PROGRESS.md](docs/PROGRESS.md). Use `tests/test_triage.py` and `tests/test_duplicates.py` to retest unsupported evidence, stale suggestions, worker recovery, and duplicate decisions.

## Staff report status and History

1. Open a report from **Report queue**, choose **In progress** in **Report status**, and select **Save status**. Check that the report remains in its category and the card's counts reflect the new status.
2. Set the report to **Closed**. Open **History** beside **Report queue** and look for the same reference. Try its UTC closure date, category, and a phrase from its description in the filters.
3. Reopen the report by setting it to **Open** or **In progress**. Check that it returns to the queue and review the transitions in **Audit history**.

## Phase 4 evaluation

The [evaluation guide](evals/README.md) describes the synthetic cases, how to reproduce both live comparisons, and how to enable the optional multilingual model. The [recorded results](evals/RESULTS.md) give the raw counts and example errors.

## Supabase database

Create or choose a Supabase project. In its dashboard, select **Connect → Session pooler** and copy the PostgreSQL URI. Replace the password placeholder with the project's database password and URL-encode any special characters in the password. Save the whole URI under `SUPABASE_DATABASE_URL` in your ignored `.env`. Balagh enables TLS for this connection and keeps its tables in the private `balagh` schema. Keep that schema out of the Supabase Data API's exposed schemas. [Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres), [Data API security](https://supabase.com/docs/guides/api/securing-your-api)

Use these commands for a fresh hosted database. If you need your existing local reports on Supabase, arrange the data transfer before switching the running API and worker.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml config -q
docker compose -f compose.yaml -f compose.supabase.yaml build migrate
docker compose -f compose.yaml -f compose.supabase.yaml run --rm --no-deps migrate
docker compose -f compose.yaml -f compose.supabase.yaml --profile tunnel up -d --wait api worker
curl.exe --fail http://127.0.0.1:8000/health
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api alembic check
docker compose stop db
```

The migration initializes the schema, policy, and demo reviewer. The local database volume remains available for development and regression tests. Use both Compose files in later service commands when connected to Supabase. If you need the Telegram tunnel on first startup, include `tunnel` in the `up` targets and register its HTTPS URL as described above.

## Hosted staging

For Northflank and Supabase, deploy the same Docker image as two services. Use its default API command for the public HTTPS endpoint and `python -m balagh.worker` for the private worker. Set `DATABASE_URL` to the Supabase URI and `DATABASE_SCHEMA=balagh` on both services and the migration job. Run `python -m balagh prepare-supabase`, `alembic upgrade head`, and `python -m balagh seed-reviewer` before starting the services. Register the bot against the hosted HTTPS base URL. [Deployment options](docs/ROADMAP.md#deployment-options)
