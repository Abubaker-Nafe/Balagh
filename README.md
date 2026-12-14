# Balagh

Balagh accepts synthetic roads and water reports through Telegram with a written description or a confirmed voice transcript, a map pin, and an optional photo. The selected category determines provisional queue placement. The worker records pending recommendations and cited evidence. Staff decide official priority, routing, and duplicate links. See the [project scope](docs/PROJECT_CONTEXT.md) and [phase checklist](docs/ROADMAP.md).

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

- Run Docker Desktop or another Docker Engine with Compose. Use Python 3.12 or newer for host-side tests. Compose builds an API image and a worker image from the same source.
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
| `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD` | Optional settings for the explicit `python -m balagh seed-admin` command. Use a distinct username and a password of at least 12 characters on the intended pilot database. |
| `STAFF_SECURE_COOKIE` | Set `false` for loopback HTTP and `true` for HTTPS staging. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and `TELEGRAM_TEST_CHAT_IDS` | Configure these for the live test. Use a random webhook secret with letters, digits, underscores, or hyphens and comma-separated private chat IDs. Keep each dedicated test bot on its own database. |
| `DRAFT_IDLE_MINUTES` | Optional inactivity timeout in minutes. Defaults to 30. |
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

Migration `0009` stores staff sessions server-side. Reviewers sign in again after upgrading. The upgrade from `0005` preserves earlier reports and decisions. Use a tested backup when rolling back an environment with expired drafts or delivery attempt history.

## Automated checks

Run the regression suite on disposable PostgreSQL 17 with the pgvector extension available. The unified API and worker can continue to use Supabase while the fixture suite runs with isolated database and provider settings.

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
import time
from uuid import uuid4

name = f"balagh-test-{uuid4().hex[:8]}"
password = uuid4().hex
subprocess.run([
    "docker", "run", "--rm", "-d", "--name", name, "--memory", "256m",
    "--publish", "127.0.0.1::5432", "--env", "POSTGRES_USER=balagh",
    "--env", f"POSTGRES_PASSWORD={password}", "--env", "POSTGRES_DB=balagh_test",
    "pgvector/pgvector:pg17",
], check=True, stdout=subprocess.DEVNULL)
try:
    for _ in range(40):
        ready = subprocess.run([
            "docker", "exec", name, "pg_isready", "-h", "127.0.0.1",
            "-U", "balagh", "-d", "balagh_test",
        ], stdout=subprocess.DEVNULL)
        if ready.returncode == 0:
            break
        time.sleep(0.3)
    else:
        raise SystemExit("Disposable PostgreSQL did not become ready.")
    port = subprocess.check_output(["docker", "port", name, "5432/tcp"], text=True)
    port = port.strip().rsplit(":", 1)[1]
    database_url = f"postgresql+psycopg://balagh:{password}@127.0.0.1:{port}/balagh_test"
    environment = dict(
        os.environ, DATABASE_URL=database_url, TEST_DATABASE_URL=database_url,
        TELEGRAM_BOT_TOKEN="", GROQ_API_KEY="", DUPLICATE_EMBEDDINGS_ENABLED="false",
        PILOT_WORKFLOW_ENABLED="false", KNOWLEDGE_BASE_ENABLED="false", APP_BASE_URL="",
    )
    environment.pop("DATABASE_SCHEMA", None)
    subprocess.run([
        sys.executable, "-B", "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
    ], env=environment, check=True)
finally:
    subprocess.run(["docker", "stop", name], check=True, stdout=subprocess.DEVNULL)
'@ | & $balaghPython -X utf8 -
```

The checks use fixture Telegram delivery and provider responses. They cover intake, evidence access, policy conditions, stale decisions, duplicate review, and worker recovery.

Set `BALAGH_RUN_CAPACITY=1` before running the disposable database checks to include the pilot measurements in `tests/test_pilot_capacity.py`. They time synthetic webhook confirmations, citizen reads, staff queue reads, Knowledge Base retrieval, and read-only analytics. Record these observations separately from live provider and hosted acceptance.

## Unified local instance

Open [the staff dashboard](http://127.0.0.1:8000/staff) and use the configured `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD`. Chrome and the dedicated Telegram bot share the local API and the private `balagh` schema in Supabase. Cloudflare forwards the bot webhook to the API. Leave the PC, Docker, and tunnel running for Telegram testing.

Use this instance for routine manual testing. The workstation's `.env` selects both Compose files and the tunnel profile by default. It enables `PILOT_WORKFLOW_ENABLED`, `BALAGH_BUILD_EMBEDDINGS`, and `DUPLICATE_EMBEDDINGS_ENABLED`. Newly started drafts use the pilot workflow. Existing reports retain their original workflows. Roads, Water, Waste, and Street lighting are active in the unified database.

`APP_BASE_URL` contains the HTTPS origin already registered to the dedicated bot. `FORWARDED_ALLOW_IPS` contains the exact Docker IP of the active tunnel, so the API can recognize HTTPS safely. If the tunnel is replaced, verify its origin and IP and obtain approval for any webhook change before updating the configuration. Citizen sign-in links open through HTTPS from Telegram.

For a local code-only rebuild against the current schema, use both Compose files. Keep the working tunnel container so its registered HTTPS address stays valid.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml config -q
docker compose -f compose.yaml -f compose.supabase.yaml build api worker
docker compose -f compose.yaml -f compose.supabase.yaml up -d --no-deps --no-build --wait api worker
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api alembic current
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api python -m balagh webhook-status
```

For a schema change, back up and rehearse the migration on disposable PostgreSQL before applying the approved migration to Supabase. The Supabase Compose override keeps the migration job under an explicit profile so routine starts involve only the API, worker, and tunnel. The verified cutover backups and their SHA-256 files are in the ignored `.balagh-backups/` directory. Its retired-volume manifest records all preserved local PostgreSQL volumes. Resuming an old backup or changing the webhook requires its own approval.

Use the [database recovery and rollout guide](docs/DATABASE_RECOVERY.md) to rehearse a private-schema restore, review the `0028` rollout steps, and record the operator's recovery measurements.

The Knowledge Base and public Q&A require revisions `0022` and `0023`, the cached multilingual embedding model, and `KNOWLEDGE_BASE_ENABLED=true` on both services. Keep this setting false against revision `0021`. With the feature enabled on an approved migrated database, an Admin uploads a PDF, UTF-8 text or Markdown document in **Knowledge Base**, waits for **Ready**, reviews the extracted text, and activates the version. Public release requires confirmation. Staff open **Search policies** and citizens choose **اسأل البلدية** in Telegram. Use synthetic source documents on a disposable database and approved municipal documents for public service.

### Jenin corpus and publication

The Jenin path requires revision `0027` and explicit activation on both services. Use a municipality that already exists and an active Administrator belonging to that municipality. Set `JENIN_MUNICIPALITY_ID` and `JENIN_SYNC_ADMIN_USERNAME` for the local worker. Compose mounts the corpus read-only and retains the CPU E5 model in the `jenin_model_cache` volume. Allow the public model download with `JENIN_MODEL_ALLOW_DOWNLOAD=true` for an initial cache fill. Later worker starts can use the cache offline.

1. Put eligible Markdown documents `01`–`07` in `knowledge_base/jenin/documents/`. The worker reads the source registry and system prompt from `config/`.
2. Verify each proposed citizen section against its source. Use the document filename and the full breadcrumb joined with ` / ` as the keys in `config/section_reviews.json`. Enter `source_id`, the exact registry `source_url`, the section's SHA-256 from `read_document()`, `audience`, and `checked_on`. Set `valid_from` and `valid_until` where applicable. Variable information requires a validity end date. A verified replacement for the unavailable community guide also needs `replaces_source` set to `community_guide`.
3. After approval of the schema rollout, use `JENIN_RAG_ENABLED=true` and restart the local worker to synchronize the corpus. An unchanged scan reuses the indexed version. An edit creates a new Ready version and retires the superseded version when the scan commits.
4. Sign in as the scoped Administrator and open **Knowledge Base** → the document → **Review extracted text**. Confirm the section review, audience, source, and dates. Return to the version and confirm public release when activating it. Unmapped sections and staff-only versions remain outside citizen retrieval.
5. In the allowlisted Telegram chat, choose **اسأل البلدية** and ask about the approved section. Expect a traceable excerpt and source link. Check that an unsupported question receives the no-source reply and a question about your own report points to **بلاغاتي** or **فتح الموقع**.

The HTTP API queues questions and performs staff text search in PostgreSQL. The CPU worker owns E5 chunking and inference, hybrid ranking, Groq evidence selection, and Telegram delivery. Keep Jenin examples and review data in disposable PostgreSQL during development.

### Unified end-to-end walkthrough

Sign in at `http://127.0.0.1:8000/staff/login` with `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD`. The account label should read **Administrator**. The configured demo Reviewer has the older review permissions and sees neither **Staff accounts** nor **Notifications**. Use [Staff accounts](http://127.0.0.1:8000/staff/accounts) to create a Head or Employee with a department. A Head sees that department's queue and can review its new reports. An Employee sees only reports assigned to them.

The old preview had its own database and seeded reports, staff, triage cases, and a failed test notification. For the pilot walkthrough, start a fresh Telegram draft and use its receipt reference. Older reports, such as `BLG-000011`, keep the legacy status form. The unified app also has [History](http://127.0.0.1:8000/staff/history), [Categories](http://127.0.0.1:8000/staff/categories), [Departments](http://127.0.0.1:8000/staff/departments), and [Citizen access](http://127.0.0.1:8000/staff/citizens).

To create a category as Administrator, go to [Add category](http://127.0.0.1:8000/staff/categories#add-category). Set a unique code, staff and Arabic labels, department mapping and targets. Leave **Available in Telegram intake** checked to publish the category. Start a fresh Telegram draft to see it. The completed live request-and-reply example is [BLG-000016](http://127.0.0.1:8000/staff/reports/16). Its **Roads QA** category remains available for synthetic retests. See the [SRS verification matrix](docs/UNIFIED_SRS_VERIFICATION.md) for the walkthrough evidence and remaining checks.

1. In the private bot chat, send `/start`. If a draft is open, cancel it and confirm cancellation to test the pilot with a new draft. Choose **إرسال بلاغ جديد** and select Roads, Water, Waste, or Street lighting. Use a synthetic description such as `Pilot test: pothole next to Cedar School` and a pin or a written street plus landmark. Use **تخطي** to skip images or **تم** after adding up to three JPEG, PNG, or WebP images. Use Telegram's **Send as file** for PNG and WebP so Telegram preserves the format. Confirm once and save the `BLG-…` reference from the Telegram receipt.
2. In Chrome, open the same reference from its category card. As Admin, a **Submitted** report has **Start review**, a provisional department and its review deadline. When the matching Head opens the active department queue, eligible new reports on that page move to **Under review** automatically. Under **Report action**, choose **Request information**, enter a synthetic question, and submit. Expect **Waiting for information**, a Telegram delivery status on the report, and an audit event. Admin can also open **View deliveries** beside the receipt or visit [Notifications](http://127.0.0.1:8000/staff/notifications). Successful report messages appear in **All deliveries**. Use **Failures and retries** to find delivery failures. **Retry notification** appears on a failed delivery.
3. In the same private Telegram chat, use the `/reply BLG-… request-number answer` command shown in the bot's message. A stale request number leaves the report waiting. A valid reply produces an acknowledgement, shows the answer in the staff audit, returns the report to **Submitted**, and pushes the review deadline out by the wait.
4. Start review again and accept the report for its department. Assign it to an active Employee in that department with a reason. Sign in as that Employee and use **Start work**. In **Work questions**, choose **Ask citizen for work details** and send a synthetic question. Reply using the exact Telegram command. The reply appears in **Work questions**. The report stays **In progress** and keeps its resolution deadline. Unrelated department reports return HTTP 404.
5. For media and triage, try a second synthetic report with a short Arabic voice note and staged photo. Confirm or edit the transcript before submission. Expect separately displayed photo observations and pending recommendations where evidence supports them. Test **Apply** or **Dismiss** and read the decision in **Audit**.
6. In **Categories**, use a test category to require before and after photos. On the assigned **In progress** report, submit **Mark resolved** with a short resolution note. A missing required photo prevents the transition. Submit both synthetic photos, then expect **Resolved**, an entry in the verification queue, signed photo links for scoped staff, and a Telegram status notice. Staff can also add an internal note from the report.
7. From the bot menu, choose **Open Website** and open the link promptly. Its default lifetime is three minutes. Expect the signed-in citizen's reports and public history, with no internal notes. Reopen the original link in an incognito window and expect a fresh link request. Submit feedback for the resolved report. Use the report page's reopening form or Telegram's `/reopen BLG-… reason`. As Head or Admin, accept the request to return the report to **In progress** or decline it with a reason. Resolve again if needed and use **Verify and close**. An assigned Employee cannot verify. Expect **Closed** after Head or Admin verification.
8. To test duplicates, submit two fresh synthetic reports with the same category, description, and pin. In Chrome, open the second report after triage finishes. Choose **Start review**, then **Link and close duplicate** under **Possible duplicates**. Expect the secondary report in **History**, an audit entry, a citizen notification, and the earlier report in its prior state. A report submitted after a verified repair should remain a separate incident.
9. On a synthetic report with a finished analysis, sign in as Admin, the matching Head, or the assigned Employee and click **Request re-analysis** in **Triage suggestions**. Expect a new version with **Analysis processing** and **Earlier analyses**. Inspect **Audit** as Head or Admin for the staff request and earlier decisions. An assigned Employee can review a current Low or Medium suggestion while working if official priority is unset or matches. For closure correction, Admin can close existing assigned work administratively and a Head or Admin can choose **Correct closure and return to work** with a reason. Expect **In progress** with the same assignment and deadline.
10. Open [Workload](http://127.0.0.1:8000/staff/workload) as Admin or Head. Filter by UTC submission dates, category and status. Check counts, recorded review and resolution times, and target rates. Choose **This week** or **This month** to update the range, then **Download reports CSV** or **Download management PDF**. Confirm the files match the filters. Use **Download report PDF** on a matching report. Admin gets municipal totals, Head gets their department, and Employee export requests receive HTTP 403.
11. In **Workload**, confirm the reassignment, citizen feedback, and processing panels follow the same filters. Open **Show reports on map** and select a pin to reach its report. A Roads Head sees authorized Roads pins and cells. A citizen opens **خريطة بلاغاتي** from their HTTPS report site and sees only their own pins.
12. Open [Audit log](http://127.0.0.1:8000/staff/audit) as Admin or Head. Filter by UTC event date or enter the number from a report reference. Download **Audit CSV**. Admin can include municipal settings. Heads see department-scoped report events. Open a report to read its full authorized timeline.

### Map tiles and Analytics Agent

Report pins and hotspots render with the bundled Leaflet library. To enable street tiles, set an approved OpenStreetMap-compatible `MAP_TILE_URL` with the `{z}`, `{x}`, and `{y}` placeholders and a `MAP_TILE_ATTRIBUTION` label. Clicking **Show street map** loads tiles for the visible area. [Leaflet documentation](https://leafletjs.com/download.html) · [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/)

The Analytics Agent requires a dedicated PostgreSQL login role for the same database and schema as the app. With approved database access, provision a role with no inherited roles or write privileges and grant the column-level permissions in [analytics_db.py](backend/balagh/analytics_db.py). Store its connection URI as `ANALYTICS_DATABASE_URL` in `.env`. The Analytics page shows its setup status until the connection is configured.

After an approved upgrade to `0028`, set `STAFF_AGENT_JOBS_ENABLED=true` on the API and worker. **Search policies** and **Analytics** show a queued run and a link to refresh its result. The Analytics API returns HTTP 202 and a `Location` result URL for a queued question. The job keeps the submitting staff scope and rechecks it when running and displaying results. On the configured Jenin worker, the same setting also makes corpus synchronization a recoverable job. Administrators can inspect its outcome in **Knowledge Base**. Publishing a reviewed version still requires the regular scoped Admin action.

As Admin or Head, open [Analytics](http://127.0.0.1:8000/staff/analytics). Ask `Which department has the most overdue reports?` or `Which areas have the most water complaints?`. Check the data source, dates, filters, definition, and numeric rows. A request to delete reports is refused and recorded in the audit. Employees receive HTTP 403. The agent uses a fixed set of reporting tools and answers only supported question types.

## Historical preview fixtures

The former preview is retired. Use the unified instance for normal browser and Telegram checks. The following commands record how the exact F03 and F17 fixtures were reproduced on disposable PostgreSQL. The automated tests in `tests/test_triage.py` and `tests/test_eval.py` preserve those exact cases without running another staff server.

```powershell
$balaghRun = [guid]::NewGuid().ToString('N').Substring(0, 8)
$balaghBox = "balagh-review-$balaghRun"
$balaghDb = "balagh_review_$balaghRun"
docker run --rm -d --name $balaghBox --memory 256m --publish '127.0.0.1::5432' --env 'POSTGRES_USER=balagh' --env 'POSTGRES_PASSWORD=local-preview-only' --env "POSTGRES_DB=$balaghDb" pgvector/pgvector:pg17
if ($LASTEXITCODE -ne 0) { throw 'Could not start the local preview database.' }
for ($balaghWait = 0; $balaghWait -lt 40; $balaghWait++) {
    docker exec $balaghBox pg_isready -U balagh -d $balaghDb | Out-Null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Milliseconds 300
}
if ($LASTEXITCODE -ne 0) { throw 'The local preview database did not become ready.' }
$balaghPort = (docker port $balaghBox 5432/tcp).Split(':')[-1].Trim()
$env:BALAGH_PREVIEW_DATABASE_URL = "postgresql+psycopg://balagh:local-preview-only@127.0.0.1:$balaghPort/$balaghDb"
$env:TEST_DATABASE_URL = $env:BALAGH_PREVIEW_DATABASE_URL
$env:PYTHONPATH = (Get-Location).Path
$balaghPython = '.venv\Scripts\python.exe'
& $balaghPython -B -m pytest -q -p no:cacheprovider tests/test_intake.py tests/test_worker.py tests/test_staff_scope.py tests/test_notifications.py
if ($LASTEXITCODE -ne 0) { throw 'A local acceptance check failed.' }
& $balaghPython -B tests/manual_preview.py --role admin --port 28009
```

Expect the tests to pass and the preview to print four report URLs and a notification recovery link. On a fresh preview database, `--role head` shows a single Roads card for the department queue. `--role employee` shows the same department card with only the first assigned report. Both views omit the Water card and global category filters. The login comes from the same `.env` settings for each role.

1. Open **Apply High (F03)**. Expect provisional Roads, an unassigned official department, and a cited High recommendation. Click **Apply suggestion**. Refresh and confirm Roads and High are official and the audit shows the reviewer.
2. Open **Dismiss High (F03)** and click **Dismiss suggestion**. Expect official priority to remain **Awaiting review** and the department to remain **Unassigned**. The audit records the dismissal.
3. Open **Stale form (F03)** in two tabs. Close the report in one tab. Click **Apply suggestion** in the other tab and expect HTTP 409 with a refresh instruction. The closed report remains in History. Reopen and confirm that the old suggestion stays **Outdated**.
4. Open **Unrelated photo (F17)**. The report names Cedar School and the photo observation names Olive School. Expect a same-incident review message and a department-only recommendation. Applying the department leaves official priority **Awaiting review**.
5. Sign out and open a report URL again. Expect staff sign-in. The targeted tests also exercise deactivation, cookie replay after logout, draft cancellation and expiry, and receipt retry and recovery.
6. Press Ctrl+C to stop the preview, then run `docker stop $balaghBox` to remove the disposable database container.

In the Admin preview, **Staff accounts** allows creating or deactivating a synthetic Employee or Head. **Manage departments** allows adding the code `parks` with name **Parks** and renaming it to **Green spaces**. **Notifications** starts with one synthetic failure. Click **Retry notification** and expect **Pending** with the prior failed attempt still visible. The worker tests exercise the subsequent delivery using a fixture sender. **Citizen access** displays the fixture account and lets an Admin block or unblock it.

## Local pilot walkthrough

Use the [unified end-to-end walkthrough](#unified-end-to-end-walkthrough) for normal manual testing. The historical pilot preview used `python -B tests/manual_preview.py --pilot --role admin --port 28109` with the [disposable database](#historical-preview-fixtures) and the two configured `DEMO_REVIEWER_*` values from `.env`.

- **Categories** shows four seeded entries. Roads and Water begin active. Try enabling Waste and saving a 24-hour review target. A zero-hour value or a department from another municipality fails validation.
- The first report starts **Submitted**. Start review, accept it for Roads, then assign an active Roads Employee with a reason. Acceptance leaves the employee unassigned. Assignment preserves the due time by default. Starting work without an assignee returns HTTP 409.
- The preview prints a usable written-location report and a waiting report. Open the waiting report from **Waiting for information**. An owned reply with a valid request number and a street plus landmark moves it into the active queue. Scope and expiry are verified by the fixture tests.
- Run a fresh preview with `--role employee` in place of `--role admin` to verify the centered Roads card, the seeded accepted assignment, **Start work**, and denial when opening an unrelated Water report.

On an app instance using local pilot data, `PILOT_WORKFLOW_ENABLED=true` switches new drafts to the pilot intake and lifecycle. `INFORMATION_WAIT_HOURS` sets the non-response timer for newly opened requests and defaults to 168. Apply migrations only to the intended database.

## Live Telegram walkthrough

Each value in `TELEGRAM_TEST_CHAT_IDS` is the numeric ID of an allowed private Telegram conversation. During chat discovery, `/start` can be queued while the worker and webhook are being set up. After activation, `/start` opens the menu. **إرسال بلاغ جديد** opens the category buttons. **بلاغاتي** lists the citizen's own references and public statuses. **فتح الموقع** sends a citizen sign-in link when `APP_BASE_URL` matches the active registered HTTPS origin. Municipal Q&A is pending P14. Use the steps below for historical demo intake and the [unified walkthrough](#unified-end-to-end-walkthrough) for current pilot intake.

### Check the unified webhook

Run the read-only status check from the repository root.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api python -m balagh webhook-status --check
```

Check that the displayed bot matches your chat and that the webhook matches `APP_BASE_URL` and ends in `/telegram/webhook`. Check the pending count and the UTC time of any last delivery error. Open `/health` on port 8000 and on the current tunnel, then send `/start` once from the existing allowlisted chat. If the tunnel address changes or the webhook is missing, confirm the new target before registering it. Registration preserves queued updates.

API responses include `X-Request-ID` for finding a request in the application logs. The logs use route templates, statuses and timings. Worker logs give the job ID, kind, attempt and state. Administrators can open **Notifications** to check current backlog and the acceptance rate for recently attempted report notices.

### Historical demo setup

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
4. In Telegram send `/start`, tap **إرسال بلاغ جديد**, pick **المياه**, and enter `تسرب مياه تجريبي عند مدخل الشارع`. Try typing a landmark when asked for the location. The bot should ask for a pin, and the staff queue should stay unchanged. Send a synthetic map pin and verify the category, description, and coordinates in the summary.
5. Run `docker compose stop worker` after the summary arrives. One tap on **تأكيد الإرسال** submits the report. Tap a second time for the duplicate-confirmation check. Expect one newly open report in the **Water** card with provisional Water routing. Its detail page should show the submitted pin, provisional routing audit entry, and pending receipt.
6. Run `docker compose start worker`. Match the Telegram reference to the report and verify the receipt shows **Sent**. To exercise the reviewer decision on this synthetic fixture, choose **Roads** in **Manual routing**, save, and refresh. Confirm the audit shows **Unassigned → Roads**, the reviewer, and the timestamp. Restore the department to **Water** afterward.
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

1. If a draft is open, send `/start` to see **متابعة البلاغ** and **إلغاء المسودة**. Exercise Resume, then send `/cancel` and confirm the cancellation. Start a new report and choose **المياه**. Record a Telegram voice note of up to 30 seconds, for example `في مي بتتسرّب من الأنبوب عند مدخل الشارع`. Expect a processing message and then the transcript with **اعتماد النص**, **تعديل النص**, and **إعادة التفريغ**. Check that the staff queue has no new report yet.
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

1. Sign in and open **Repeated school leak**. After the worker finishes, expect **Pending review**, a High recommendation citing demo policy **v1.0 §3.1**, provisional Water, and unassigned official fields. Click **Apply suggestion** and refresh. Confirm High and Water are official and **Suggestion applied** names the reviewer in the audit.
2. Submit a Roads report with a vague description such as “Please check the street” and a synthetic pin. Expect **Manual review** and official priority **Awaiting review**. **Set values manually** lets staff enter values, and **Dismiss suggestion** records a dismissal.
3. Under **Possible duplicates**, check that **Earlier school leak** is suggested with distance, time, and shared terms. Click **Link as same incident**. Refresh both reports and check that the link is shown on both pages and each report has its own reference and routing.
4. Open **New leak after repair**. Expect **No possible duplicates found** for the matching report that has a completed repair. Find **Repaired leak** in **History** and check its **Repair completed** timestamp.
5. Record the references, system approval, policy citation, and reviewer decisions in [PROGRESS.md](docs/PROGRESS.md). Use `tests/test_triage.py` and `tests/test_duplicates.py` to retest unsupported evidence, stale suggestions, worker recovery, and duplicate decisions.

## Staff report status and History

1. Open a report from **Report queue**, choose **In progress** in **Report status**, and select **Save status**. Check that the report remains in its category and the card's counts reflect the new status.
2. Set the report to **Closed**. Open **History** beside **Report queue** and look for the same reference. Try its UTC closure date, category, and a phrase from its description in the filters.
3. Reopen the report by setting it to **Open** or **In progress**. Check that it returns to the queue and review the transitions in **Audit history**.

## Phase 4 evaluation

The [evaluation guide](evals/README.md) describes the synthetic cases, how to reproduce both live comparisons, and how to enable the optional multilingual model. The [recorded results](evals/RESULTS.md) give the raw counts and example errors.

## Groq request limits and monthly cost review

After migration `0024` is approved and applied, set `GROQ_USAGE_ENABLED=true` for the API and worker. Set `GROQ_DAILY_REQUEST_LIMIT` and/or `GROQ_MONTHLY_REQUEST_LIMIT` to the agreed request caps. Leave an optional cap unset to track without that cap. A zero cap pauses Groq requests. The caps use UTC calendar days and months, cover the shared Groq credential across models, and count reserved attempts even if the provider times out. Telegram intake and manual review can continue when a cap is reached.

Open **Provider usage** as Admin and select a month. The table shows only your municipality. To estimate costs, set `GROQ_MODEL_RATES_USD` to a JSON map keyed by the exact deployed model names. Each model can have `input_per_million` and `output_per_million` in USD, or `audio_per_hour` for transcription. A request with missing rates or usage remains unpriced. Estimates use the rates configured when requests run and the transcription billing minimum. Compare them with the provider statement. [Groq speech-to-text limits](https://console.groq.com/docs/speech-to-text)

The tracking ledger stores model names, request outcomes and usage totals. Use the same cap settings on every worker sharing the credential. The cap covers Balagh worker requests. Standalone evaluation scripts make their own provider requests.

## Pilot report embeddings

After approval and migration `0025`, enable `REPORT_EMBEDDING_CACHE_ENABLED` on the worker to reuse pilot duplicate embeddings. Use it with `DUPLICATE_EMBEDDINGS_ENABLED` and the existing cached multilingual model. Stored embeddings belong to their report and model version. A Knowledge Base ingestion job can reuse a vector when the chunk exactly matches an embedded input from its municipality and model version. Routine report views and citizen questions do not populate this cache.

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

For approved hosting, build the `api` Docker target for the HTTPS endpoint. Use the `worker` target for private background processing. The Jenin E5 worker stays on the Windows workstation. Set `DATABASE_URL` to the Supabase URI and `DATABASE_SCHEMA=balagh` on the services and migration job. Run only the approved migration revisions before starting the services. Obtain approval for any registration change before pointing Telegram at the hosted origin. [Deployment options](docs/ROADMAP.md#deployment-options)
