# Balagh · بلاغ

**Cellula Technologies capstone project**

Report a problem on Telegram. Track the repair online. Ask the municipality a question.

Balagh is a municipal reporting pilot. Citizens submit reports through Telegram using text or a confirmed Arabic voice transcript, a map pin or written location, and up to three photos in the pilot workflow. The selected category determines provisional queue placement. Staff review and assign reports, request information, and verify resolutions. The worker records AI recommendations with supporting evidence. Authorized staff decide official priority, routing, and duplicate links.

The pilot addresses municipal services in Jenin, Palestine, with an Arabic-first citizen experience and an English staff workspace. Staff can configure categories and departments. The enabled pilot categories include roads, water, waste and street lighting.

[![How Telegram, the website and Balagh services work together](docs/balagh-architecture.svg)](docs/balagh-architecture.svg)

## Try Balagh

- Open the [deployed public portal](https://balagh-kh1c.onrender.com/) or [local public portal](http://127.0.0.1:8000/) to choose staff sign-in or launch the citizen Telegram bot. The homepage supports Arabic and English.
- Open the [Telegram bot — @balagh_bot_bot](https://t.me/balagh_bot_bot) and send `/start` in a private chat to submit or track a report, or ask about approved municipal information.
- Sign in to the [staff dashboard](https://balagh-kh1c.onrender.com/staff) with an authorized staff account.
- The [API health endpoint](https://balagh-kh1c.onrender.com/health) returns HTTP 200 when the API can reach PostgreSQL.
- Citizen website access is available through **فتح الموقع** in Telegram, which issues a single-use sign-in link.

The hosted API/frontend runs on Render Free. The background Worker runs on Windows in Docker, and both use Supabase PostgreSQL. Public private-chat onboarding was enabled and a real menu delivery to a previously unlisted chat was verified on 2026-12-19 (job 441). Keep the local Worker online for Telegram responses, AI jobs, notifications, and document indexing. Render's free instance can sleep after inactivity and delay the first request while it wakes. [Free-tier limits](https://render.com/docs/free)

## Project resources

- [GitHub repository](https://github.com/Abubaker-Nafe/Balagh) and [GitHub Project board](https://github.com/users/Abubaker-Nafe/projects/2) capture the implementation and development milestones.
- [Balagh SRS v3.5](SRS%26Proposal/Balagh%20SRS.pdf) defines the requirements and acceptance criteria. Read the [proposal](SRS%26Proposal/Balagh%20Proposal.pdf) for project motivation.
- [Roadmap](docs/ROADMAP.md), [requirements audit](BALAGH_REQUIREMENTS_AUDIT.md), [verification ledger](docs/UNIFIED_SRS_VERIFICATION.md), [progress](docs/PROGRESS.md), and [handoff](docs/HANDOFF.md) link planned work to implementation and separate fixture checks from live walkthroughs.
- [AI presentation summary](docs/AI_PRESENTATION_SUMMARY.md) explains the models, two agent-style workflows, and a presentation script.

See the [current hosted pilot](#current-hosted-pilot) and [end-to-end walkthrough](#unified-end-to-end-walkthrough).

<a id="main-features"></a>

## For residents

- **Report a problem.** Send text or an Arabic voice note, review the transcript, add up to three photos and share a map pin or written location. Resume or cancel an unfinished draft.
- **Follow the repair.** Get a reference number, receive Telegram updates and view your timeline through a private link.
- **Give feedback.** Rate eligible resolved work, reply to requests for information, or request reopening if the problem returns.
- **Ask a question.** Get answers that cite approved public sources without losing your report draft.

## For municipal teams

| Task | What you can do |
| --- | --- |
| Review reports | Filter the queue, check photos and locations, and compare possible duplicates. |
| Coordinate repairs | Use department-scoped Admin, Head and Employee permissions to review and assign work, request information, track deadlines, record repair evidence, and verify closure. |
| Find guidance | Ask the Policy Assistant for answers that cite documents you have permission to read. |
| Measure performance | Map hotspots, compare response times, find overdue reports and export reports as CSV/PDF, and ask the read-only Analytics Agent. |
| Administration | Manage staff access, departments, categories and versioned knowledge documents, including ingestion and public-release approval. |

AI recommendations remain pending until authorized staff decide. Notification delivery, retries, audit history, and recovery help staff trace the report through its lifecycle.

## AI and agents

| Capability | Implementation |
| --- | --- |
| Arabic speech transcription | Groq `whisper-large-v3`, with citizen confirmation and text fallback. |
| Photo observation and evidence extraction | Groq `qwen/qwen3.8-27b`. Observations remain separate from the citizen's confirmed description. |
| Report Triage Agent | LangGraph coordinates evidence extraction, deterministic policy evaluation and duplicate search. Outputs are advisory until staff review. |
| Duplicate detection | Local `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` embeddings, lexical similarity, location and time constraints. |
| Jenin municipal Q&A | Local `intfloat/multilingual-e5-small` and multilingual MiniLM retrieval in PostgreSQL (separate indexes). Groq `openai/gpt-oss-120b` selects complete supported passages, and the bot presents their answer text and cites the source. |
| Staff policy search | Policy Assistant side panel uses scoped lexical and local MiniLM/E5 retrieval. Groq selects cited Public excerpts while authorized Internal excerpts are extracted locally. |
| Staff Analytics Agent | Rule-based question-to-tool selection with seven predefined read-only PostgreSQL reporting tools. |

The project's two agent-style decision workflows are the LLM-assisted **Report Triage Agent** ([LangGraph workflow](backend/balagh/triage/workflow.py)) and the deterministic **Staff Analytics Agent** ([tool orchestration](backend/balagh/analytics_agent.py)). Media adapters, retrieval pipelines, and the background Worker support them. The project uses three API-hosted models and two cached local embedding models.

A typical report begins with Telegram intake, including a durable transcription job for voice notes. After the citizen confirms the draft, the report is stored and the Worker processes photo and triage jobs as applicable. The triage pipeline extracts evidence from the confirmed text and individual photo observations, checks relevant policy rules, finds possible duplicates, and records proposals for human review. For municipal Q&A, ingestion extracts text, splits it by sections into chunks, embeds and indexes them. Public retrieval combines lexical and vector matches, filters by municipality, active version and audience, and validates the selected cited excerpts. Insufficient evidence produces a fallback. See [Jenin Q&A](backend/balagh/jenin_answers.py), [retrieval](backend/balagh/jenin_retrieval.py), [ingestion](backend/balagh/knowledge_ingestion.py) and [Staff Policy Assistant](backend/balagh/staff_policy.py).

## Repository layout

| Location | Contents |
| --- | --- |
| [backend/balagh/](backend/balagh/) | FastAPI app, staff routes, Telegram intake, provider adapters, background worker, and the triage workflow in `triage/`. |
| [frontend/balagh_ui/](frontend/balagh_ui/) | Staff page templates in `templates/` and styles and images in `static/`. FastAPI serves both from the shared application package. |
| [backend/migrations/](backend/migrations/) | Alembic schema setup and revisions. |
| [tests/](tests/) | PostgreSQL-backed tests for the API, intake, staff pages, and worker. |
| [evals/](evals/) | Synthetic evaluation corpus, evaluation runner, and recorded comparisons. |
| [knowledge_base/jenin/](knowledge_base/jenin/) | Jenin municipal source documents, review metadata, and the approved pilot corpus. |
| [docs/](docs/) | Project context, roadmap, verification history, the [AI presentation summary](docs/AI_PRESENTATION_SUMMARY.md), and handoff. |
| [ops/](ops/) | Prepared encrypted remote backup runner and gated schedule template. |
| [Dockerfile](Dockerfile), [Compose](compose.yaml), [Supabase override](compose.supabase.yaml), [CI workflow](.github/workflows/ci.yml) | Shared app and worker image, database service configurations, and GitHub Actions checks. |

Run setup, Compose, and test commands from the repository root.

## Before you start

- Run Docker Desktop or another Docker Engine with Compose. Use Python 3.12 for the host-side checks. Compose builds an API image and a worker image from the same source.
- For the live Telegram test, create a dedicated bot with BotFather and have a tester send `/start` in a private chat. Keep the bot token, local credentials, and deployed credentials in environment settings. Use only synthetic reports and pins during the walkthrough. [Telegram bot setup](https://core.telegram.org/bots/tutorial)

## Local setup

Use this setup for a fresh isolated development environment with a local PostgreSQL database. For the active Render/Supabase pilot, follow [Current hosted pilot](#current-hosted-pilot). Create a local configuration if needed.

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

Staff sessions are stored server-side. Sign in again after upgrading from an older revision. For a fresh local pilot, initialize the database before enabling the pilot feature flags. If you configured a new pilot Admin, seed it on that local database:

```powershell
docker compose -f compose.yaml exec -T api python -m balagh seed-admin
```

Use the [recovery guide](docs/DATABASE_RECOVERY.md) before upgrading an existing data store.

## Automated checks

Run tests on disposable PostgreSQL 17 with pgvector. The hosted pilot can continue using Supabase while the isolated runner overrides database URLs, tokens and AI settings.

```powershell
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
}
$balaghPython = '.venv\Scripts\python.exe'
& $balaghPython -m pip install -e '.[test]'
& $balaghPython -B tests/run_disposable.py -rs
```

For the complete suite including capacity and Analytics profiling:

```powershell
$env:BALAGH_RUN_CAPACITY = '1'
$env:BALAGH_PROFILE_ANALYTICS = '1'
& .\.venv\Scripts\python.exe -B tests/run_disposable.py -rs
```

The latest workflow correction passed **231 automated tests with zero failures or skips** on disposable PostgreSQL (2026-12-22), including capacity and Analytics profiling. Fixture runs use synthetic data and provider responses. The [pre-deployment verification guide](docs/PRE_DEPLOYMENT_VERIFICATION.md) covers individual functional checks, and the [progress log](docs/PROGRESS.md#2026-12-22-staff-workflow-conflict-recovery-fr-19-fr-20) records automated and live evidence separately. The fresh Telegram retest of the corrected FAQ answer text remains pending.

<a id="unified-local-instance"></a>

## Current hosted pilot

```mermaid
flowchart TD
    T[Telegram] --> A[Render API and frontend]
    B[Citizen and staff browsers] --> A
    A <--> S[(Supabase PostgreSQL)]
    W[Local Windows Docker Worker] <--> S
    W --> G[Groq API]
    W --> E[Local E5 and MiniLM models]
    W --> T
```

The API and frontend are one hosted web service. PostgreSQL uses the private `balagh` schema at revision `0029`. A single local Worker uses the same database and hosted HTTPS origin. The local API at [127.0.0.1:8000/staff](http://127.0.0.1:8000/staff) provides a development view backed by that pilot database. Telegram's registered webhook reaches Render, and the Worker has no public port requirement.

Roads, Water, Waste, and Street lighting have been enabled; Administrators may configure further categories with department mappings. The pilot workflow, Knowledge Base, Jenin RAG, duplicate embeddings, provider usage, municipal AI settings, scoped staff jobs, Analytics reader and Worker health are enabled. See [project scope](docs/PROJECT_CONTEXT.md) and [handoff](docs/HANDOFF.md).

To resume the current Worker after a PC restart, open Docker Desktop and run from the repo root:

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml up -d --no-deps --no-build worker
docker compose -f compose.yaml -f compose.supabase.yaml ps
docker compose -f compose.yaml -f compose.supabase.yaml exec -T worker python -m balagh webhook-status --check
```

Use the [hosted staff dashboard](https://balagh-kh1c.onrender.com/staff) with configured staff credentials. To open the existing local development API against the already-migrated Supabase pilot, run `docker compose -f compose.yaml -f compose.supabase.yaml up -d --no-deps --no-build api` and browse to [local staff](http://127.0.0.1:8000/staff). The local `APP_BASE_URL` must match the Render HTTPS origin for citizen links. The online API can accept incoming requests while the Worker is stopped, but Telegram responses, AI jobs and notifications will wait in the durable queue until it resumes.

Keep the cached E5 model volume and the current Worker image for recovery. For schema changes, back up and rehearse on disposable PostgreSQL before applying the approved revision to Supabase. [Database recovery and rollout](docs/DATABASE_RECOVERY.md)

General municipal document ingestion uses revisions `0022` and `0023`, a cached multilingual embedding model, and `KNOWLEDGE_BASE_ENABLED=true` on both services. An Admin uploads a PDF, UTF-8 text or Markdown document in **Knowledge Base**, waits for **Ready**, reviews the extracted text, and activates the version. The Jenin-configured Telegram bot retrieves active, approved public uploads in the Jenin municipality alongside the separately reviewed corpus. Sign in with the Jenin Admin account for those uploads. Demo-municipality uploads remain in their own scope. Staff open **Policy Assistant** from any authorized staff page and citizens choose **اسأل البلدية** in Telegram. Use synthetic documents on a disposable database. Public release of municipal sources needs explicit approval.

### Jenin corpus and publication

The Jenin path requires revision `0027` or later and `JENIN_RAG_ENABLED=true` on both services. Use a municipality that already exists and an active Administrator belonging to that municipality. Set `JENIN_MUNICIPALITY_ID` and `JENIN_SYNC_ADMIN_USERNAME` for the local worker. Compose mounts the corpus read-only and retains the CPU E5 model in the `jenin_model_cache` volume. Allow the public model download with `JENIN_MODEL_ALLOW_DOWNLOAD=true` for an initial cache fill. Later worker starts can use the cache offline.

The reviewed corpus includes the approved public section **المشاريع والإعلانات**. The separately approved public FAQ, document 16, covers report tracking and temporary website links. The Internal Roads guide, document 15, is scoped to Demo staff. The reviewed upload files are local source artifacts under `knowledge_base/pending-uploads/`. Keep the Internal guide private when preparing a public repository release. In the test bot, ask `أين أجد مشاريع وإعلانات بلدية جنين؟` under **اسأل البلدية** for the official Jenin website citation. The already active Jenin upload `01_municipality_and_scope` also answers `هل البوت يصدر رخصة؟` with its own version and section citation. The `approved-pilot` directory is the configured worker corpus root, while manually uploaded documents are stored and indexed through the application database. Ordinary uploads use their matching MiniLM index, and the reviewed corpus uses its pinned E5 index. Results are combined by rank and source eligibility is checked again before the response. [Jenin verification checkpoint](docs/PRE_DEPLOYMENT_VERIFICATION.md#fr-58--supported-source-citation-and-safe-abstention)

1. Keep the original Markdown documents `01`–`07` in `knowledge_base/jenin/documents/`. The configured worker reads only `knowledge_base/jenin/approved-pilot/documents/` and the source registry and system prompt in that root's `config/`. Add reviewed, explicitly approved sections to that configured root for corpus synchronization.
2. Verify each proposed citizen section against its source. Use the document filename and the full breadcrumb joined with ` / ` as the keys in `config/section_reviews.json`. Enter `source_id`, the exact registry `source_url`, the section's SHA-256 from `read_document()`, `audience`, and `checked_on`. Set `valid_from` and `valid_until` where applicable. Variable information requires a validity end date. A verified replacement for the unavailable community guide also needs `replaces_source` set to `community_guide`.
3. After approval of the schema rollout, use `JENIN_RAG_ENABLED=true` and restart the local worker to synchronize the corpus. An unchanged scan reuses the indexed version. An edit creates a new Ready version and retires the superseded version when the scan commits.
4. Sign in as the scoped Administrator and open **Knowledge Base** → the document → **Review extracted text**. Confirm the section review, audience, source, and dates. Return to the version and confirm public release when activating it. Unmapped sections and staff-only versions remain outside citizen retrieval.
5. In a private Telegram chat, choose **اسأل البلدية** and ask about the approved section. Expect a traceable excerpt and source link. Check that an unsupported question receives the no-source reply and a question about your own report points to **بلاغاتي** or **فتح الموقع**.

The HTTP API queues questions and staff search jobs. The CPU Worker handles E5 and MiniLM inference, hybrid retrieval, Groq excerpt selection and Telegram delivery. PostgreSQL stores document versions and indexed chunks. Keep Jenin examples and review data in disposable PostgreSQL during development.

### Unified end-to-end walkthrough

Sign in at `https://balagh-kh1c.onrender.com/staff/login` with `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD`. The account label should read **Administrator**. The configured demo Reviewer has the older review permissions and sees neither **Staff accounts** nor **Notifications**. Use [Staff accounts](https://balagh-kh1c.onrender.com/staff/accounts) to create a Head or Employee with a department. A Head sees that department's queue and can review its new reports. An Employee sees only reports assigned to them.

Start a fresh Telegram draft and use its receipt reference. Reports submitted under the original demo workflow retain the legacy status form. The unified app also has [History](https://balagh-kh1c.onrender.com/staff/history), [Categories](https://balagh-kh1c.onrender.com/staff/categories), [Departments](https://balagh-kh1c.onrender.com/staff/departments), and [Citizen access](https://balagh-kh1c.onrender.com/staff/citizens).

To create a category as Administrator, go to [Add category](https://balagh-kh1c.onrender.com/staff/categories#add-category). Set a unique code, staff and Arabic labels, department mapping and targets. Leave **Available in Telegram intake** checked to publish the category. Start a fresh Telegram draft to see it. See the [SRS verification matrix](docs/UNIFIED_SRS_VERIFICATION.md) for earlier walkthroughs and remaining checks.

1. In the private bot chat, send `/start`. If a draft is open, cancel it and confirm cancellation to test the pilot with a new draft. Choose **إرسال بلاغ جديد** and select Roads, Water, Waste, or Street lighting. Enter a synthetic description such as `Pilot test: pothole next to Cedar School`. Tap **تخطي** to skip images or **تم** after adding up to three JPEG, PNG, or WebP images. Use Telegram's **Send as file** to preserve PNG and WebP. Send a pin or a written street with a landmark, then confirm once and save the `BLG-…` reference from the Telegram receipt.
2. In Chrome, open the same reference from its category card. As Admin, a **Submitted** report has **Start review**, a provisional department and its review deadline. When the matching Head opens the active department queue, eligible new reports on that page move to **Under review** automatically. Under **Report action**, choose **Request information**, enter a synthetic question, and submit. Expect **Waiting for information**, a Telegram delivery status on the report, and an audit event. Admin can also open **View deliveries** beside the receipt or visit [Notifications](https://balagh-kh1c.onrender.com/staff/notifications). Successful report messages appear in **All deliveries**. Use **Failures and retries** to find delivery failures. **Retry notification** appears on a failed delivery.
3. In the same private Telegram chat, use the `/reply BLG-… request-number answer` command shown in the bot's message. A stale request number leaves the report waiting. A valid reply produces an acknowledgement, shows the answer in the staff audit, returns the report to **Submitted**, and pushes the review deadline out by the wait.
4. Start review again and accept the report for its department. Assign it to an active Employee in that department with a reason. Sign in as that Employee and use **Start work**. In **Work questions**, choose **Ask citizen for work details** and send a synthetic question. Reply using the exact Telegram command. The reply appears in **Work questions**. The report stays **In progress** and keeps its resolution deadline. Unrelated department reports return HTTP 404.
5. For media and triage, try a second synthetic report with a short Arabic voice note and staged photo. Confirm or edit the transcript before submission. Expect separately displayed photo observations and pending recommendations where evidence supports them. Test **Apply** or **Dismiss** and read the decision in **Audit**.
6. In **Categories**, use a test category to require before and after photos. On the assigned **In progress** report, submit **Mark resolved** with a short resolution note. A missing required photo prevents the transition. Submit both synthetic photos, then expect **Resolved**, an entry in the verification queue, signed photo links for scoped staff, and a Telegram status notice. Staff can also add an internal note from the report.
7. After the [webhook and origin check](#check-the-unified-webhook) passes, choose **فتح الموقع** from the bot menu and open the link promptly. Its default lifetime is three minutes. Expect the signed-in citizen's own reports and public history. Reopen the original link in an incognito window and expect a fresh link request. Submit feedback for the resolved report. Use the report page's reopening form or Telegram's `/reopen BLG-… reason`. As Head or Admin, accept the request to return the report to **In progress** or decline it with a reason. Resolve again if needed and use **Verify and close**. An assigned Employee receives a permission denial for verification. Expect **Closed** after Head or Admin verification.
8. To test duplicates, submit two fresh synthetic reports with the same category, description, and pin. In Chrome, open the second report after triage finishes. Choose **Start review**, then **Link and close duplicate** under **Possible duplicates**. Expect the secondary report in **History**, an audit entry, a citizen notification, and the earlier report in its prior state. A report submitted after a verified repair should remain a separate incident.
9. On a synthetic report with a finished analysis, sign in as Admin, the matching Head, or the assigned Employee and click **Request re-analysis** in **Triage suggestions**. Expect a new version with **Analysis processing** and **Earlier analyses**. Inspect **Audit** as Head or Admin for the staff request and earlier decisions. An assigned Employee can review a current Low or Medium suggestion while working if official priority is unset or matches. For closure correction, Admin can close existing assigned work administratively and a Head or Admin can choose **Correct closure and return to work** with a reason. Expect **In progress** with the same assignment and deadline.
10. Open [Workload](https://balagh-kh1c.onrender.com/staff/workload) as Admin or Head. Filter by UTC submission dates, category and status. Check counts, recorded review and resolution times, and target rates. Choose **This week** or **This month** to update the range, then **Download reports CSV** or **Download management PDF**. Confirm the files match the filters. Use **Download report PDF** on a matching report. Admin gets municipal totals, Head gets their department, and Employee export requests receive HTTP 403.
11. In **Workload**, confirm the reassignment, citizen feedback, and processing panels follow the same filters. Open **Show reports on map** and select a pin to reach its report. A Roads Head sees authorized Roads pins and cells. A citizen opens **خريطة بلاغاتي** from their HTTPS report site and sees only their own pins.
12. Open [Audit log](https://balagh-kh1c.onrender.com/staff/audit) as Admin or Head. Filter by UTC event date or enter the number from a report reference. Download **Audit CSV**. Admin can include municipal settings. Heads see department-scoped report events. Open a report to read its full authorized timeline.

### Map tiles and Analytics Agent

Report pins and hotspots render with the bundled Leaflet library. For a small synthetic demo, the following OpenStreetMap settings were verified in local Chromium.

```dotenv
MAP_TILE_URL=https://tile.openstreetmap.org/{z}/{x}/{y}.png
MAP_TILE_ATTRIBUTION=OpenStreetMap contributors
```

For local API startup, put them in `.env`. For the hosted pilot, add the same two variables to the Render web service's **Environment** after approval, then choose **Save and deploy** to apply them to the existing build. Render receives its own environment variables. Click **Show street map** above the map to request the tiles for the visible area. If all visible tiles fail, the report pins stay available and the button can retry. OpenStreetMap's shared tile service is best effort and is suitable for modest synthetic demonstration use subject to its policy. The tile service receives the viewed tile coordinates and browser origin. Use an appropriate approved provider for confidential locations and sustained municipal use. [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/) · [Render environment variables](https://render.com/docs/configure-environment-variables)

The Analytics Agent requires a dedicated PostgreSQL login role for the same database and schema as the app. With approved database access, provision a role with no inherited roles or write privileges and grant the column-level permissions in [analytics_db.py](backend/balagh/analytics_db.py). Store its connection URI as `ANALYTICS_DATABASE_URL` in `.env`. The Analytics page shows its setup status until the connection is configured.

After an approved upgrade to `0028`, set `STAFF_AGENT_JOBS_ENABLED=true` on the API and worker. **Policy Assistant** opens over the current staff page, displays the question and automatically polls for the answer when the Worker finishes. It shows verified excerpts and citation links above matching sources. Citation links open separately so the current report and filters stay available. The eight most recent questions and run references are available in the same browser tab during the current staff sign-in. Answers are retrieved from the server again when the assistant opens, and signing out or changing accounts clears the conversation. Use **Retry question** for a failed job or **Check result again** for a slow result. The configured `GROQ_API_KEY` enables the Worker to select cited excerpts from retrieved Public documents using `openai/gpt-oss-120b`. Internal passages stay local and use deterministic excerpt selection. A partial result displays the available guidance and identifies its limits. Unsupported questions abstain. The Analytics API returns HTTP 202 and a `Location` result URL for a queued question. Staff jobs keep the submitting staff scope and recheck it when running and displaying results. On the configured Jenin worker, the same setting also makes corpus synchronization a recoverable job. Administrators can inspect its outcome in **Knowledge Base**. Publishing a reviewed version still requires the regular scoped Admin action.

As Admin or Head, open [Analytics](https://balagh-kh1c.onrender.com/staff/analytics). Ask `Which department has the most overdue reports?` or `Which areas have the most water complaints?`. Check the data source, dates, filters, definition, and numeric rows. A request to delete reports is refused and recorded in the audit. Employees receive HTTP 403. The agent uses a fixed set of reporting tools and answers only supported question types.

## Historical preview fixtures

The retired preview used synthetic reports, staff accounts, and queued failures. The [verification matrix](docs/UNIFIED_SRS_VERIFICATION.md) preserves its recorded observations. Run its regression scenarios through the [disposable PostgreSQL checks](#automated-checks).

- **F03** exercises a grounded High recommendation. Applying it records the official fields and staff actor. Dismissing leaves the official priority awaiting review. A stale submission returns HTTP 409. [Triage tests](tests/test_triage.py)
- **F17** uses a report and a photo from different locations. Staff can apply the department recommendation while official priority stays **Awaiting review**. [Grounding tests](tests/test_eval.py)
- **Staff and recovery fixtures** cover the centered department card, out-of-scope denial, and retry history using a fixture Telegram sender. [Staff scope tests](tests/test_staff_scope.py) · [Notification tests](tests/test_notifications.py)

<a id="local-pilot-walkthrough"></a>

<a id="hosted-pilot-walkthrough"></a>

## Quick hosted demo

Use the [unified end-to-end walkthrough](#unified-end-to-end-walkthrough) for the full staff workflow, or follow the [release smoke checklist](docs/HANDOFF.md#release-smoke-on-port-8000) for one synthetic report from Telegram to verified closure. `PILOT_WORKFLOW_ENABLED=true` selects the pilot intake and lifecycle for new drafts. `INFORMATION_WAIT_HOURS` sets the response window for new requests and defaults to 168 hours.

## Live Telegram walkthrough

The deployed pilot enables `TELEGRAM_PUBLIC_ACCESS_ENABLED=true` for new users in private chats. Restricted development mode uses `TELEGRAM_TEST_CHAT_IDS`. Keep the hosted API and local Worker's configuration aligned. Switching the public-access mode requires an API redeploy; the existing database and webhook are compatible. In a private chat, send `/start` to open the menu. **إرسال بلاغ جديد** starts a report, **بلاغاتي** lists the citizen's own reports, and **فتح الموقع** sends a secure single-use website link when the HTTPS origin matches. **اسأل البلدية** can answer from approved public Jenin sources. The bot abstains when it lacks a suitable source. [Pilot walkthrough](#unified-end-to-end-walkthrough)

### Check the unified webhook

Run these read-only checks from the repository root.

```powershell
curl.exe --fail --max-time 90 https://balagh-kh1c.onrender.com/health
docker compose -f compose.yaml -f compose.supabase.yaml exec -T worker python -m balagh webhook-status --check
```

Verify that the registered webhook matches `https://balagh-kh1c.onrender.com/telegram/webhook`, pending updates are draining, and the Worker is responding on the hosted Notifications page. If Telegram reports a 502 after inactivity, open the health URL to wake Render, wait for 200, and retry a private `/start`. Inspect the last error timestamp to distinguish historical from current errors. If the registration differs from `APP_BASE_URL`, verify the intended hosted origin and obtain approval before changing the webhook.

Use the response's `X-Request-ID` to find a request in the application logs. Worker logs give the job ID, kind, attempt and state. Administrators can open **Notifications** to check the backlog and recent delivery outcomes.

### Historical demo setup

For a fresh, dedicated demo bot on a separate development database, use [Local setup](#local-setup). Add the test bot's token and webhook secret to `.env`. Send `/start` in a private chat, then use `docker compose -f compose.yaml run --rm --no-deps api python -m balagh test-chats` to discover the chat ID from pending updates before registration. Save the allowed IDs in `TELEGRAM_TEST_CHAT_IDS`.

Start the development worker and tunnel with `docker compose -f compose.yaml --profile tunnel up -d --wait api worker tunnel`. The tunnel logs show the assigned HTTPS hostname. Configure that origin in `APP_BASE_URL` and trust the tunnel's Docker IP in `FORWARDED_ALLOW_IPS` before reloading the services. After explicit webhook approval, run `docker compose -f compose.yaml exec -T api python -m balagh set-webhook https://your-tunnel.trycloudflare.com` with the verified origin. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) · [Telegram webhook setup](https://core.telegram.org/bots/api#setwebhook)

On the isolated demo instance, stop the worker after a pin-based report reaches its confirmation screen. Confirm twice. Expect one report with provisional category routing and a pending receipt. Restart the worker and match the delivered reference to the staff report. The [worker tests](tests/test_worker.py) cover receipt recovery and expired claims with a fixture sender.

<a id="live-voice-and-photo-walkthrough"></a>
<a id="live-triage-walkthrough"></a>
<a id="staff-report-status-and-history"></a>

## Additional verification scenarios

Build on the [end-to-end walkthrough](#unified-end-to-end-walkthrough) with these checks.

- **Voice and photos.** Try the synthetic Arabic voice note `في مي بتتسرّب من الأنبوب عند مدخل الشارع`. Correct the transcript, attach a staged JPEG, tap **تم**, send a test pin and confirm. Check confirmed text, input provenance and separate photo observations. The [multimedia tests](tests/test_multimedia.py) cover ASR fallback and image rejection.
- **Triage and duplicates.** Use the [grounding fixtures](#historical-preview-fixtures) to reproduce a supported High recommendation and the unrelated-photo case. Confirm staff decisions and duplicate links in Audit. The [pilot workflow tests](tests/test_pilot_workflow.py) also cover stale submissions and role denials.
- **History.** Find the reference of a verified closed report in **History** using category, closure date or a phrase from its description. The [release smoke checklist](docs/HANDOFF.md#release-smoke-on-port-8000) gives the associated Telegram delivery and permission checks.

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

<a id="hosted-staging"></a>

## Deployment and updates

The current deployment uses one Render Free Docker Web Service for FastAPI and the bundled frontend. The local Worker includes the latest FAQ answer correction. See the [handoff](docs/HANDOFF.md) for the current candidate and rollout state. The Render service uses the root Dockerfile's final `api` target, port `8000`, and health path `/health`.

Keep existing credentials private. On Render, `DATABASE_URL` is the Supabase Session pooler URI (the local `SUPABASE_DATABASE_URL` value), `DATABASE_SCHEMA=balagh`, `STAFF_SECURE_COOKIE=true`, and `APP_BASE_URL=https://balagh-kh1c.onrender.com`. Retain the verified hosted proxy configuration, webhook secret, matching staff session secret, Analytics reader connection and feature flags. The Telegram bot token and Groq credential are used by the local Worker.

For an approved code update:

1. Run the [isolated regression suite](#automated-checks), review the code and push the tested revision.
2. Deploy that same revision to Render and verify the hosted `/health` and staff sign-in.
3. Rebuild and restart only the local Worker against the existing Supabase configuration.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml build worker
docker compose -f compose.yaml -f compose.supabase.yaml up -d --no-deps --no-build worker
docker compose -f compose.yaml -f compose.supabase.yaml exec -T worker python -m balagh webhook-status --check
```

4. Test a new Telegram report from submission through analysis and staff workflow. Confirm the receipt and subsequent notifications, citizen sign-in and ownership, and cited Q&A. Keep the previous image available for rollback until checks pass.

Run only approved database migrations and obtain approval before changing the webhook. The hosted cutover and a new public-chat menu delivery passed. The verification ledger and handoff track outstanding live checks and recurring off-PC backup activation. See the [release handoff](docs/HANDOFF.md), [verification ledger](docs/UNIFIED_SRS_VERIFICATION.md), and [deployment options](docs/ROADMAP.md#deployment-options).
