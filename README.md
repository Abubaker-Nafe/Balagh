# Balagh

Balagh is a municipal reporting pilot. Citizens submit reports through Telegram using text or a confirmed Arabic voice transcript, a map pin or written location, and up to three photos in the pilot workflow. The selected category determines provisional queue placement. Staff review and assign reports, request information, and verify resolutions. The worker records AI recommendations with supporting evidence. Authorized staff decide official priority, routing, and duplicate links.

Use the [staff sign-in on port 8000](http://127.0.0.1:8000/staff/login) and the existing allowlisted Telegram bot for manual testing. See the [unified walkthrough](#unified-end-to-end-walkthrough), the [current checkpoint](docs/HANDOFF.md), and the [project scope](docs/PROJECT_CONTEXT.md).

## Repository layout

| Location | Contents |
| --- | --- |
| [backend/balagh/](backend/balagh/) | FastAPI app, staff routes, Telegram intake, provider adapters, background worker, and the triage workflow in `triage/`. |
| [frontend/balagh_ui/](frontend/balagh_ui/) | Staff page templates in `templates/` and styles and images in `static/`. FastAPI serves both from the shared application package. |
| [backend/migrations/](backend/migrations/) | Alembic schema setup and revisions. |
| [tests/](tests/) | PostgreSQL-backed tests for the API, intake, staff pages, and worker. |
| [evals/](evals/) | Synthetic evaluation corpus, evaluation runner, and recorded comparisons. |
| [knowledge_base/jenin/](knowledge_base/jenin/) | Jenin municipal source documents, review metadata, and the approved pilot corpus. |
| [docs/](docs/) | Project context, roadmap, verification history, and the handoff for the next session. |
| [Dockerfile](Dockerfile), [Compose](compose.yaml), [Supabase override](compose.supabase.yaml), [CI workflow](.github/workflows/ci.yml) | Shared app and worker image, database service configurations, and GitHub Actions checks. |

Run setup, Compose, and test commands from the repository root.

## Before you start

- Run Docker Desktop or another Docker Engine with Compose. Use Python 3.12 for the host-side checks. Compose builds an API image and a worker image from the same source.
- For the live Telegram test, create a dedicated bot with BotFather and have a tester send `/start` in a private chat. Keep the bot token, local credentials, and deployed credentials in environment settings. Use only synthetic reports and pins during the walkthrough. [Telegram bot setup](https://core.telegram.org/bots/tutorial)

## Local setup

Use this setup for a fresh checkout with a local PostgreSQL database. For the existing Windows pilot connected to Supabase, follow [Unified local instance](#unified-local-instance). Create a local configuration if needed.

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
| `TELEGRAM_PUBLIC_ACCESS_ENABLED` | Defaults to `false`. Set to `true` on the hosted API to let any Telegram user start the bot in a private chat without registering their ID. The webhook secret, sender/chat identity validation, citizen ownership, and Admin blocking still apply. |
| `DRAFT_IDLE_MINUTES` | Optional inactivity timeout in minutes. Defaults to 30. |
| `GROQ_API_KEY` | Add one Groq API key to the local `.env` for speech, photo observations, and triage evidence extraction. Text intake and manual routing work without this key. [Create a key](https://console.groq.com/keys) |
| `GROQ_ASR_MODEL`, `GROQ_VISION_MODEL`, and `GROQ_TRIAGE_MODEL` | Optional model overrides. Speech defaults to `whisper-large-v3`. Vision and triage extraction default to `qwen/qwen3.8-27b`. [Speech models](https://console.groq.com/docs/speech-to-text), [Qwen model](https://console.groq.com/docs/model/qwen/qwen3.8-27b) |
| `BALAGH_PORT` and `BALAGH_DB_PORT` | Local ports, defaulting to `8000` and `55432`. |

```powershell
docker compose -f compose.yaml config -q
docker compose -f compose.yaml up --build -d --wait api
curl.exe --fail http://127.0.0.1:8000/health
docker compose -f compose.yaml exec -T api alembic check
```

Expect HTTP 200 with `{"status":"ok","database":"ready"}` and Alembic reporting no new upgrade operations. Open [the local staff sign-in](http://127.0.0.1:8000/staff/login) and use the configured reviewer credentials.

Migration `0009` stores staff sessions server-side. Reviewers sign in again after upgrading. The upgrade from `0005` preserves earlier reports and decisions. Use a tested backup when rolling back an environment with expired drafts or delivery attempt history.

## Automated checks

Run the regression suite on disposable PostgreSQL 17 with the pgvector extension available. The unified API and worker can continue to use Supabase while the fixture suite runs with isolated database and provider settings. For a concise repeatable command and the individual FR walkthroughs, see the [pre-deployment verification guide](docs/PRE_DEPLOYMENT_VERIFICATION.md).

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
    "docker", "run", "--rm", "-d", "--name", name, "--memory", "384m",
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
        os.environ,
        DATABASE_URL=database_url, TEST_DATABASE_URL=database_url,
        SUPABASE_DATABASE_URL=database_url, ANALYTICS_DATABASE_URL="",
        TELEGRAM_BOT_TOKEN="", TELEGRAM_TEST_CHAT_IDS="", TELEGRAM_PUBLIC_ACCESS_ENABLED="false",
        TELEGRAM_WEBHOOK_SECRET="fixture-webhook-only", GROQ_API_KEY="",
        GROQ_USAGE_ENABLED="false", GROQ_MODEL_RATES_USD="{}",
        DUPLICATE_EMBEDDINGS_ENABLED="false", REPORT_EMBEDDING_CACHE_ENABLED="false",
        PILOT_WORKFLOW_ENABLED="false", KNOWLEDGE_BASE_ENABLED="false",
        JENIN_RAG_ENABLED="false", JENIN_MODEL_ALLOW_DOWNLOAD="false",
        STAFF_AGENT_JOBS_ENABLED="false", WORKER_HEALTH_ENABLED="false",
        MUNICIPAL_AI_SETTINGS_ENABLED="false", APP_BASE_URL="", MAP_TILE_URL="",
    )
    for setting in ("DATABASE_SCHEMA", "GROQ_DAILY_REQUEST_LIMIT", "GROQ_MONTHLY_REQUEST_LIMIT"):
        environment.pop(setting, None)
    subprocess.run([
        sys.executable, "-B", "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
    ], env=environment, check=True)
finally:
    subprocess.run(["docker", "stop", name], check=True, stdout=subprocess.DEVNULL)
'@ | & $balaghPython -X utf8 -
```

The suite uses fixture Telegram delivery and provider responses. It covers intake, evidence access, staff permissions, policy decisions, duplicate review, migrations, and worker recovery. See the [latest regression and rollout evidence](docs/PROGRESS.md#2026-12-14-approved-0029-schema-upgrade).

Set `BALAGH_RUN_CAPACITY=1` before running the disposable database checks to include the pilot measurements in `tests/test_pilot_capacity.py`. They time synthetic webhook confirmations, citizen reads, staff queue reads, Knowledge Base retrieval, and read-only analytics. Record these observations separately from live provider and hosted acceptance.

## Unified local instance

Open [the staff dashboard](http://127.0.0.1:8000/staff) and use the configured `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD`. The browser and dedicated Telegram bot share the Windows API and private `balagh` schema in Supabase. The worker has no published port. Cloudflare forwards the bot webhook to the API, so Telegram testing requires the PC, Docker, and tunnel to be running.

The pilot database is at `0029` after the verified backup and upgrade. Roads, Water, Waste, and Street lighting are active. Administrators can configure additional categories and map them to departments. New drafts use the pilot workflow. Existing reports retain their original workflows. Queued staff jobs and the scoped Analytics reader are active. Worker health requires the tested candidate images and separate approval to set `WORKER_HEALTH_ENABLED=true` on the API and worker. The live Analytics timing check also awaits the candidate rollout. [Pilot status](docs/HANDOFF.md#where-to-resume)

For citizen sign-in links, `APP_BASE_URL` must match the registered HTTPS origin. Set `FORWARDED_ALLOW_IPS` to the active tunnel's Docker IP so the API recognizes HTTPS. The approved 2026-12-18 local recovery restored the public citizen entry and matched the webhook. Use the [read-only webhook check](#check-the-unified-webhook) after a tunnel restart and before testing the website link.

For an approved API and worker rollout against the current schema, use both Compose files and target the two application services. Keep the working tunnel container so its registered HTTPS address stays valid.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml config -q
docker compose -f compose.yaml -f compose.supabase.yaml build api worker
docker compose -f compose.yaml -f compose.supabase.yaml up -d --no-deps --no-build --wait api worker
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api alembic current
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api python -m balagh webhook-status --check
```

For a schema change, back up and rehearse the migration on disposable PostgreSQL before applying the approved revision to Supabase. The Supabase Compose override puts the migration job under a separate profile. The local Knowledge Base correction was rebuilt against the existing `0029` schema. Worker health activation and online deployment retain their separate approval gates. [Database recovery and rollout](docs/DATABASE_RECOVERY.md)

General municipal document ingestion uses revisions `0022` and `0023`, a cached multilingual embedding model, and `KNOWLEDGE_BASE_ENABLED=true` on both services. An Admin uploads a PDF, UTF-8 text or Markdown document in **Knowledge Base**, waits for **Ready**, reviews the extracted text, and activates the version. The Jenin-configured Telegram bot retrieves active, approved public uploads in the Jenin municipality alongside the separately reviewed corpus. Sign in with the Jenin Admin account for those uploads. Demo-municipality uploads remain in their own scope. Staff open **Search policies** and citizens choose **اسأل البلدية** in Telegram. Use synthetic documents on a disposable database. Public release of municipal sources needs explicit approval.

### Jenin corpus and publication

The Jenin path requires revision `0027` or later and `JENIN_RAG_ENABLED=true` on both services. Use a municipality that already exists and an active Administrator belonging to that municipality. Set `JENIN_MUNICIPALITY_ID` and `JENIN_SYNC_ADMIN_USERNAME` for the local worker. Compose mounts the corpus read-only and retains the CPU E5 model in the `jenin_model_cache` volume. Allow the public model download with `JENIN_MODEL_ALLOW_DOWNLOAD=true` for an initial cache fill. Later worker starts can use the cache offline.

The current reviewed corpus has one approved public section, **المشاريع والإعلانات**. In the test bot, ask `أين أجد مشاريع وإعلانات بلدية جنين؟` under **اسأل البلدية** for the official Jenin website citation. The already active Jenin upload `01_municipality_and_scope` also answers `هل البوت يصدر رخصة؟` with its own version and section citation. The `approved-pilot` directory is the configured worker corpus root; manually uploaded documents are stored and indexed through the application database. Ordinary uploads use their matching MiniLM index, and the reviewed corpus uses its pinned E5 index. Results are combined by rank and source eligibility is checked again before the response. [Jenin verification checkpoint](docs/PRE_DEPLOYMENT_VERIFICATION.md#fr-58--supported-source-citation-and-safe-abstention)

1. Keep the original Markdown documents `01`–`07` in `knowledge_base/jenin/documents/`. The configured worker reads only `knowledge_base/jenin/approved-pilot/documents/` and the source registry and system prompt in that root's `config/`. Add reviewed, explicitly approved sections to that configured root for corpus synchronization.
2. Verify each proposed citizen section against its source. Use the document filename and the full breadcrumb joined with ` / ` as the keys in `config/section_reviews.json`. Enter `source_id`, the exact registry `source_url`, the section's SHA-256 from `read_document()`, `audience`, and `checked_on`. Set `valid_from` and `valid_until` where applicable. Variable information requires a validity end date. A verified replacement for the unavailable community guide also needs `replaces_source` set to `community_guide`.
3. After approval of the schema rollout, use `JENIN_RAG_ENABLED=true` and restart the local worker to synchronize the corpus. An unchanged scan reuses the indexed version. An edit creates a new Ready version and retires the superseded version when the scan commits.
4. Sign in as the scoped Administrator and open **Knowledge Base** → the document → **Review extracted text**. Confirm the section review, audience, source, and dates. Return to the version and confirm public release when activating it. Unmapped sections and staff-only versions remain outside citizen retrieval.
5. In the allowlisted Telegram chat, choose **اسأل البلدية** and ask about the approved section. Expect a traceable excerpt and source link. Check that an unsupported question receives the no-source reply and a question about your own report points to **بلاغاتي** or **فتح الموقع**.

The HTTP API queues questions and performs staff text search in PostgreSQL. The CPU worker owns E5 chunking and inference, hybrid ranking, Groq evidence selection, and Telegram delivery. Keep Jenin examples and review data in disposable PostgreSQL during development.

### Unified end-to-end walkthrough

Sign in at `http://127.0.0.1:8000/staff/login` with `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD`. The account label should read **Administrator**. The configured demo Reviewer has the older review permissions and sees neither **Staff accounts** nor **Notifications**. Use [Staff accounts](http://127.0.0.1:8000/staff/accounts) to create a Head or Employee with a department. A Head sees that department's queue and can review its new reports. An Employee sees only reports assigned to them.

Start a fresh Telegram draft and use its receipt reference. Reports submitted under the original demo workflow retain the legacy status form. The unified app also has [History](http://127.0.0.1:8000/staff/history), [Categories](http://127.0.0.1:8000/staff/categories), [Departments](http://127.0.0.1:8000/staff/departments), and [Citizen access](http://127.0.0.1:8000/staff/citizens).

To create a category as Administrator, go to [Add category](http://127.0.0.1:8000/staff/categories#add-category). Set a unique code, staff and Arabic labels, department mapping and targets. Leave **Available in Telegram intake** checked to publish the category. Start a fresh Telegram draft to see it. See the [SRS verification matrix](docs/UNIFIED_SRS_VERIFICATION.md) for earlier walkthroughs and remaining checks.

1. In the private bot chat, send `/start`. If a draft is open, cancel it and confirm cancellation to test the pilot with a new draft. Choose **إرسال بلاغ جديد** and select Roads, Water, Waste, or Street lighting. Enter a synthetic description such as `Pilot test: pothole next to Cedar School`. Tap **تخطي** to skip images or **تم** after adding up to three JPEG, PNG, or WebP images. Use Telegram's **Send as file** to preserve PNG and WebP. Send a pin or a written street with a landmark, then confirm once and save the `BLG-…` reference from the Telegram receipt.
2. In Chrome, open the same reference from its category card. As Admin, a **Submitted** report has **Start review**, a provisional department and its review deadline. When the matching Head opens the active department queue, eligible new reports on that page move to **Under review** automatically. Under **Report action**, choose **Request information**, enter a synthetic question, and submit. Expect **Waiting for information**, a Telegram delivery status on the report, and an audit event. Admin can also open **View deliveries** beside the receipt or visit [Notifications](http://127.0.0.1:8000/staff/notifications). Successful report messages appear in **All deliveries**. Use **Failures and retries** to find delivery failures. **Retry notification** appears on a failed delivery.
3. In the same private Telegram chat, use the `/reply BLG-… request-number answer` command shown in the bot's message. A stale request number leaves the report waiting. A valid reply produces an acknowledgement, shows the answer in the staff audit, returns the report to **Submitted**, and pushes the review deadline out by the wait.
4. Start review again and accept the report for its department. Assign it to an active Employee in that department with a reason. Sign in as that Employee and use **Start work**. In **Work questions**, choose **Ask citizen for work details** and send a synthetic question. Reply using the exact Telegram command. The reply appears in **Work questions**. The report stays **In progress** and keeps its resolution deadline. Unrelated department reports return HTTP 404.
5. For media and triage, try a second synthetic report with a short Arabic voice note and staged photo. Confirm or edit the transcript before submission. Expect separately displayed photo observations and pending recommendations where evidence supports them. Test **Apply** or **Dismiss** and read the decision in **Audit**.
6. In **Categories**, use a test category to require before and after photos. On the assigned **In progress** report, submit **Mark resolved** with a short resolution note. A missing required photo prevents the transition. Submit both synthetic photos, then expect **Resolved**, an entry in the verification queue, signed photo links for scoped staff, and a Telegram status notice. Staff can also add an internal note from the report.
7. After the [webhook and origin check](#check-the-unified-webhook) passes, choose **فتح الموقع** from the bot menu and open the link promptly. Its default lifetime is three minutes. Expect the signed-in citizen's own reports and public history. Reopen the original link in an incognito window and expect a fresh link request. Submit feedback for the resolved report. Use the report page's reopening form or Telegram's `/reopen BLG-… reason`. As Head or Admin, accept the request to return the report to **In progress** or decline it with a reason. Resolve again if needed and use **Verify and close**. An assigned Employee receives a permission denial for verification. Expect **Closed** after Head or Admin verification.
8. To test duplicates, submit two fresh synthetic reports with the same category, description, and pin. In Chrome, open the second report after triage finishes. Choose **Start review**, then **Link and close duplicate** under **Possible duplicates**. Expect the secondary report in **History**, an audit entry, a citizen notification, and the earlier report in its prior state. A report submitted after a verified repair should remain a separate incident.
9. On a synthetic report with a finished analysis, sign in as Admin, the matching Head, or the assigned Employee and click **Request re-analysis** in **Triage suggestions**. Expect a new version with **Analysis processing** and **Earlier analyses**. Inspect **Audit** as Head or Admin for the staff request and earlier decisions. An assigned Employee can review a current Low or Medium suggestion while working if official priority is unset or matches. For closure correction, Admin can close existing assigned work administratively and a Head or Admin can choose **Correct closure and return to work** with a reason. Expect **In progress** with the same assignment and deadline.
10. Open [Workload](http://127.0.0.1:8000/staff/workload) as Admin or Head. Filter by UTC submission dates, category and status. Check counts, recorded review and resolution times, and target rates. Choose **This week** or **This month** to update the range, then **Download reports CSV** or **Download management PDF**. Confirm the files match the filters. Use **Download report PDF** on a matching report. Admin gets municipal totals, Head gets their department, and Employee export requests receive HTTP 403.
11. In **Workload**, confirm the reassignment, citizen feedback, and processing panels follow the same filters. Open **Show reports on map** and select a pin to reach its report. A Roads Head sees authorized Roads pins and cells. A citizen opens **خريطة بلاغاتي** from their HTTPS report site and sees only their own pins.
12. Open [Audit log](http://127.0.0.1:8000/staff/audit) as Admin or Head. Filter by UTC event date or enter the number from a report reference. Download **Audit CSV**. Admin can include municipal settings. Heads see department-scoped report events. Open a report to read its full authorized timeline.

### Map tiles and Analytics Agent

Report pins and hotspots render with the bundled Leaflet library. To enable street tiles, set an approved OpenStreetMap-compatible `MAP_TILE_URL` with the `{z}`, `{x}`, and `{y}` placeholders and a `MAP_TILE_ATTRIBUTION` label. Click **Show street map** above the map to load tiles for the visible area. If all visible tiles fail, the report pins stay available and the button can retry. [Leaflet documentation](https://leafletjs.com/download.html) · [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/)

The Analytics Agent requires a dedicated PostgreSQL login role for the same database and schema as the app. With approved database access, provision a role with no inherited roles or write privileges and grant the column-level permissions in [analytics_db.py](backend/balagh/analytics_db.py). Store its connection URI as `ANALYTICS_DATABASE_URL` in `.env`. The Analytics page shows its setup status until the connection is configured.

After an approved upgrade to `0028`, set `STAFF_AGENT_JOBS_ENABLED=true` on the API and worker. **Search policies** and **Analytics** show a queued run and a link to refresh its result. The Analytics API returns HTTP 202 and a `Location` result URL for a queued question. The job keeps the submitting staff scope and rechecks it when running and displaying results. On the configured Jenin worker, the same setting also makes corpus synchronization a recoverable job. Administrators can inspect its outcome in **Knowledge Base**. Publishing a reviewed version still requires the regular scoped Admin action.

As Admin or Head, open [Analytics](http://127.0.0.1:8000/staff/analytics). Ask `Which department has the most overdue reports?` or `Which areas have the most water complaints?`. Check the data source, dates, filters, definition, and numeric rows. A request to delete reports is refused and recorded in the audit. Employees receive HTTP 403. The agent uses a fixed set of reporting tools and answers only supported question types.

## Historical preview fixtures

The retired preview used synthetic reports, staff accounts, and queued failures. The [verification matrix](docs/UNIFIED_SRS_VERIFICATION.md) preserves its recorded observations. Run its regression scenarios through the [disposable PostgreSQL checks](#automated-checks).

- **F03** exercises a grounded High recommendation. Applying it records the official fields and staff actor. Dismissing leaves the official priority awaiting review. A stale submission returns HTTP 409. [Triage tests](tests/test_triage.py)
- **F17** uses a report and a photo from different locations. Staff can apply the department recommendation while official priority stays **Awaiting review**. [Grounding tests](tests/test_eval.py)
- **Staff and recovery fixtures** cover the centered department card, out-of-scope denial, and retry history using a fixture Telegram sender. [Staff scope tests](tests/test_staff_scope.py) · [Notification tests](tests/test_notifications.py)

## Local pilot walkthrough

Use the [unified end-to-end walkthrough](#unified-end-to-end-walkthrough) for the full staff workflow, or follow the [release smoke checklist](docs/HANDOFF.md#release-smoke-on-port-8000) for one synthetic report from Telegram to verified closure. `PILOT_WORKFLOW_ENABLED=true` selects the pilot intake and lifecycle for new drafts. `INFORMATION_WAIT_HOURS` sets the response window for new requests and defaults to 168 hours.

## Live Telegram walkthrough

In restricted mode, `TELEGRAM_TEST_CHAT_IDS` lists the numeric IDs of approved private chats. To open the deployed pilot to new users, enable `TELEGRAM_PUBLIC_ACCESS_ENABLED=true` in the hosted API's environment and redeploy the tested release. Keep the local Worker's configuration aligned. No new webhook registration or database migration is needed. In a private chat, send `/start` to open the menu. **إرسال بلاغ جديد** starts a report, **بلاغاتي** lists the citizen's own reports, and **فتح الموقع** sends a secure single-use website link when the HTTPS origin matches. **اسأل البلدية** can answer from approved public Jenin sources. The bot abstains when it lacks a suitable source. [Pilot walkthrough](#unified-end-to-end-walkthrough)

### Check the unified webhook

Run these read-only checks from the repository root.

```powershell
curl.exe --fail http://127.0.0.1:8000/health
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api python -m balagh webhook-status --check
```

Check the bot identity, the registered `/telegram/webhook` path, pending updates, and any last delivery error. If the registration differs from `APP_BASE_URL`, verify which address the current tunnel serves before proposing a repair. A bot with a working webhook can still send an outdated citizen website link when its local origin setting is stale. Obtain approval before changing the webhook.

Use the response's `X-Request-ID` to find a request in the application logs. Worker logs give the job ID, kind, attempt and state. Administrators can open **Notifications** to check the backlog and recent delivery outcomes.

### Historical demo setup

For a fresh, dedicated demo bot on a separate development database, use [Local setup](#local-setup). Add the test bot's token and webhook secret to `.env`. Send `/start` in a private chat, then use `docker compose -f compose.yaml run --rm --no-deps api python -m balagh test-chats` to discover the chat ID from pending updates before registration. Save the allowed IDs in `TELEGRAM_TEST_CHAT_IDS`.

Start the development worker and tunnel with `docker compose -f compose.yaml --profile tunnel up -d --wait api worker tunnel`. The tunnel logs show the assigned HTTPS hostname. Configure that origin in `APP_BASE_URL` and trust the tunnel's Docker IP in `FORWARDED_ALLOW_IPS` before reloading the services. After explicit webhook approval, run `docker compose -f compose.yaml exec -T api python -m balagh set-webhook https://your-tunnel.trycloudflare.com` with the verified origin. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) · [Telegram webhook setup](https://core.telegram.org/bots/api#setwebhook)

On the isolated demo instance, stop the worker after a pin-based report reaches its confirmation screen. Confirm twice. Expect one report with provisional category routing and a pending receipt. Restart the worker and match the delivered reference to the staff report. The [worker tests](tests/test_worker.py) cover receipt recovery and expired claims with a fixture sender.

## Live voice and photo walkthrough

1. Use a short synthetic Arabic voice note, for example `في مي بتتسرّب من الأنبوب عند مدخل الشارع`. Wait for the transcript, then confirm or edit it. The draft stays out of the staff queue until final confirmation.
2. Attach a synthetic JPEG, tap **تم**, send a test pin and confirm. Match the Telegram reference in the staff queue. Check the corrected description, input provenance, and the photo observation after processing. The photo requires a scoped staff session.
3. Use the [multimedia tests](tests/test_multimedia.py) for failed transcription, text fallback, and image rejection. They use fixture providers and the [disposable PostgreSQL setup](#automated-checks).

## Live triage walkthrough

Submit a fresh synthetic report and open **Triage suggestions** as the appropriate Head or Admin. When evidence supports a recommendation, the suggested department and priority remain pending. Apply or dismiss a field and confirm the decision and actor in **Audit**. Use the [grounding fixtures](#historical-preview-fixtures) to reproduce the approved High case and the unrelated photo case.

On two eligible synthetic reports about the same incident, inspect **Possible duplicates**. A Head or Admin can review the proposed link and close the secondary report as a duplicate. Check that the primary keeps its own status and reference. The [pilot workflow tests](tests/test_pilot_workflow.py) cover these decisions, stale forms, and role denials.

## Staff report status and History

On a pilot report, start review, accept for a department, and assign an active Employee. The assignee can start work and mark it resolved. A Head or Admin verifies the resolution and closes it. Find the reference in **History**, try its category, closure date, or a phrase from its description, and check the status events in **Audit**. The [release smoke checklist](docs/HANDOFF.md#release-smoke-on-port-8000) lists the corresponding Telegram deliveries and permission checks.

## Phase 4 evaluation

The [evaluation guide](evals/README.md) describes the synthetic cases, how to reproduce both live comparisons, and how to enable the optional multilingual model. The [recorded results](evals/RESULTS.md) give the raw counts and example errors.

## Groq request limits and monthly cost review

After migration `0024` is approved and applied, set `GROQ_USAGE_ENABLED=true` for the API and worker. Set `GROQ_DAILY_REQUEST_LIMIT` and/or `GROQ_MONTHLY_REQUEST_LIMIT` to the agreed request caps. Leave an optional cap unset to track without that cap. A zero cap pauses Groq requests. The caps use UTC calendar days and months, cover the shared Groq credential across models, and count reserved attempts even if the provider times out. Telegram intake and manual review can continue when a cap is reached.

Open **Provider usage** as Admin and select a month. The table shows only your municipality. To estimate costs, set `GROQ_MODEL_RATES_USD` to a JSON map keyed by the exact deployed model names. Each model can have `input_per_million` and `output_per_million` in USD, or `audio_per_hour` for transcription. A request with missing rates or usage remains unpriced. Estimates use the rates configured when requests run and the transcription billing minimum. Compare them with the provider statement. [Groq speech-to-text limits](https://console.groq.com/docs/speech-to-text)

The tracking ledger stores model names, request outcomes and usage totals. Use the same cap settings on every worker sharing the credential. The cap covers Balagh worker requests. Standalone evaluation scripts make their own provider requests.

## Pilot report embeddings

After approval and migration `0025`, enable `REPORT_EMBEDDING_CACHE_ENABLED` on the worker to reuse pilot duplicate embeddings. Use it with `DUPLICATE_EMBEDDINGS_ENABLED` and the existing cached multilingual model. Stored embeddings belong to their report and model version. A Knowledge Base ingestion job can reuse a vector when the chunk exactly matches an embedded input from its municipality and model version. Routine report views and citizen questions do not populate this cache.

## Supabase database

For a new environment, open **Connect → Session pooler** in the Supabase project and copy the PostgreSQL URI. Replace the password placeholder with the project's database password and URL-encode special characters in it. Save the URI as `SUPABASE_DATABASE_URL` in your ignored `.env`. Balagh uses TLS and the private `balagh` schema. Keep that schema out of the Data API's exposed schemas. [Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres) · [Data API security](https://supabase.com/docs/guides/api/securing-your-api)

Use the following initialization only for a fresh database where applying the checkout's full migration history is approved. The migration service prepares the private schema, applies the revisions, and seeds the demo reviewer. Start the API first. Add the Worker when the bot is configured.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml config -q
docker compose -f compose.yaml -f compose.supabase.yaml --profile migration build migrate
docker compose -f compose.yaml -f compose.supabase.yaml --profile migration run --rm --no-deps migrate
docker compose -f compose.yaml -f compose.supabase.yaml up -d --build --wait api
curl.exe --fail http://127.0.0.1:8000/health
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api alembic check
```

For an existing pilot, rehearse and apply only the approved revision using the [recovery guide](docs/DATABASE_RECOVERY.md). Arrange a separate approved data transfer if a new Supabase environment needs existing local reports.

## Backup and recovery

The pre-`0029` pilot archive was restored in disposable PostgreSQL and upgraded before the live migration. The upgrade preserved 36 existing application tables, 11 sequences, and audit history. Keep local cutover archives and their integrity manifests in restricted, Git-ignored storage. [Restore and upgrade evidence](docs/PROGRESS.md#2026-12-14-approved-0029-schema-upgrade)

The one-shot backup tool runs `python -m balagh.backup_database export --directory $env:BALAGH_BACKUP_DIRECTORY` with PostgreSQL client tools and an operator-configured connection. Its separate `check` action verifies the latest archive's age and integrity. The prepared [remote backup runner](ops/backup_remote.py) encrypts each dump and manifest with age, uploads to a private R2 bucket, verifies the downloaded ciphertext and publishes a completion marker and heartbeat. The [GitHub Actions template](ops/backup-workflow.yml) runs twice daily when installed and explicitly enabled in the approved private repository. The encrypted disposable PostgreSQL/S3 rehearsal passed. Actual recurring activation and the off-workstation recovery drill await the operating decisions and approval. [Backup plan and rehearsal commands](docs/DATABASE_RECOVERY.md#daily-backup-and-recovery-evidence)

## Hosted staging

The current pilot runs the API and Worker on Windows and uses Supabase for PostgreSQL. Online deployment requires separate approval. For approved hosting, build the `api` Docker target for the HTTPS endpoint and the `worker` target for private background processing. Confirm the Worker host, Jenin E5 model cache, settings and database connection in the rollout plan. Run only approved migration revisions and obtain approval before changing the Telegram webhook. [Deployment options](docs/ROADMAP.md#deployment-options) · [Release handoff](docs/HANDOFF.md)
