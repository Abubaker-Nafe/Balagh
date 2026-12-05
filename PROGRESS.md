# Balagh progress

Last updated 2026-12-05 after the staff interface refresh and deployed browser checks. The implementation is in the working tree on `main`, based on `08b1995`.

## Current checkpoint

- **Active phase** Phase 1. Foundation and text intake.
- **Completed locally** FastAPI and PostgreSQL migrations, Compose and CI configuration, transactional Telegram text intake, default department assignment, audited routing corrections, and the receipt worker. The staff interface has responsive sign-in, report queue, and report detail pages.
- **Verified locally** The PostgreSQL regression suite passed 18 tests. Chrome checks at 320, 390, 768, and 1440 pixels covered the responsive queue and report detail. The rebuilt HTTPS demo passed sign-in, category filtering, report detail, and sign-out checks.
- **Verified live** `BLG-000001` proved double-confirmation handling, receipt recovery, and manual routing. The submission audit for `BLG-000003` shows automatic assignment to Roads, and its Telegram receipt is Sent.
- **Next** Record a passing GitHub Actions run for the implementation revision. Primary hosted staging and the optional ASR probe still need access. See [HANDOFF.md](HANDOFF.md).

| Phase | State | Latest verification |
| --- | --- | --- |
| 1. Foundation and text intake | In progress | Local suites, live receipt recovery, default assignment, manual routing, and responsive HTTPS staff screens passed. The GitHub Actions run and primary hosted staging are pending. |
| 2. Voice and photo intake | Not started | Pending |
| 3. Agent triage | Not started | Pending |
| 4. AI evaluation | Not started | Pending |
| 5. Deployment and demo | Not started | Pending |

Use **Not started**, **In progress**, **Blocked**, or **Verified**. Keep a phase **In progress** while required checks remain pending. Use **Verified** after all required checks have passed.

## Verification log

Add a row for each required run or walkthrough. Include the date and implementation revision or environment so a teammate can reproduce the result. For a skipped or blocked check, include the reason and next action.

| Date | Phase and task | Command or scenario | Revision or environment | Observed result and evidence |
| --- | --- | --- | --- | --- |
| 2026-12-04 | Planning review | Compare proposal and SRS v3.5 with the demo roadmap | `main` at `08b1995` before edits | Demo boundaries and acceptance checks recorded in [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and [ROADMAP.md](ROADMAP.md). |
| 2026-12-04 | Phase 1 host research | Review host service types, free limits, and fallback rates | Public provider documentation | Northflank Sandbox with Supabase Free selected for first hosted test. Local tunnel and remote fallbacks documented in [deployment options](ROADMAP.md#deployment-options). Account access, resource fit, and live traffic remain to be tested. |
| 2026-12-04 | Phase 1 local readiness | `python --version`, `docker compose version`, and `docker info` | Current Windows workstation | The `python` command resolves to the Microsoft Store alias and reports no Python runtime. Compose v5.7.0 is present. The Docker Linux engine pipe was unavailable. |
| 2026-12-04 | Planning verification | `git diff --check` and local Markdown link and anchor checks | Working tree on `main` | Passed. The diff covers the four planning files, and the handoff points to Phase 1, task 1.1. |
| 2026-12-04 | Phase 1, Tasks 1.1–1.4 | `python -m pytest -q tests/test_health.py tests/test_intake.py tests/test_staff.py tests/test_worker.py` and `python -m pytest -q` | Python 3.12.14 in the project `.venv`, Docker PostgreSQL 17.12 | Both passed with 16 tests and two dependency deprecation warnings. The initial FastAPI health failure came from an OpenTelemetry API incompatibility. The app disables the unused integration. [Automated checks](README.md#automated-checks). |
| 2026-12-04 | Phase 1, Task 1.1 | `docker compose config -q`, `docker compose up --build -d --wait api`, `alembic current`, `alembic check` | Docker Engine 29.9.3, Compose v5.7.0 | API and database healthy. Migration `0001` at head, with no schema drift. Loopback health, seeded reviewer sign-in, staff queue and CSS passed. |
| 2026-12-04 | Phase 1, Tasks 1.1 and 1.4 | Cloudflare Quick Tunnel HTTPS preflight | Local Compose with secure staff cookies | HTTPS health 200, anonymous staff access 401, secure login cookie, and webhook without a secret 403. The tunnel was stopped afterward. |
| 2026-12-04 | Phase 1, Tasks 1.1 and 1.4 | Hosted staging, live Telegram receipt, ASR probe, and GitHub Actions | Northflank/Supabase and dedicated bot | Pending. Hosted access and provider credentials are unverified. The live bot token and test chat IDs were absent. CI was configured and its migration and test commands ran locally. |
| 2026-12-05 | Phase 1, Task 1.4 | Telegram bot identity, webhook status, and pending private messages | Local Compose and the configured test bot | Telegram accepted the bot token. The bot had no webhook and no pending private `/start` to identify a tester. The HTTPS fallback passed its health and access checks. The tunnel was stopped while waiting for a new message. |
| 2026-12-05 | Phase 1, Task 1.4 | Live `/start` to the dedicated bot and category reply | Local Compose, Cloudflare Quick Tunnel, live Telegram | Added the test chat in ignored local settings and registered the HTTPS webhook. The webhook returned HTTP 200 in 42.1 ms. PostgreSQL recorded the update, and Telegram accepted the category reply on attempt one. Telegram reported zero pending updates and no delivery error. |
| 2026-12-05 | Phase 1, Task 1.4 | Live text, pin, and summary before confirming | Local Compose, Cloudflare Quick Tunnel, live Telegram | The tester received the water report summary. The worker was stopped for the recovery drill. PostgreSQL had a draft awaiting confirmation with zero saved reports and zero receipt jobs. |
| 2026-12-05 | Phase 1, Task 1.4 | Double confirmation with the worker stopped, receipt recovery, and manual routing | Local Compose, Cloudflare Quick Tunnel, live Telegram | Two distinct updates returned HTTP 200 in 41.5 ms and 23.9 ms. The staff screen showed one unassigned report and one pending receipt for `BLG-000001`. After worker restart, Telegram accepted the receipt on the first attempt and the staff screen displayed Sent. The Water routing decision and its reviewer audit entry were saved and visible after refresh. |
| 2026-12-05 | Phase 1 regression | `python -m pytest -q`, `alembic check`, and Telegram webhook status | Project `.venv`, Docker PostgreSQL 17.12, live test bot | 16 tests passed with two dependency deprecation warnings. Alembic found no schema drift. The webhook had zero pending updates and no reported delivery error. The worker and tunnel were running. |
| 2026-12-05 | Phase 1, Tasks 1.2 and 1.3 | Required pytest files, full regression, and rebuilt HTTPS staff queue | Docker PostgreSQL 17.12 and the existing Cloudflare Quick Tunnel | Both runs passed 18 tests with fixture Telegram delivery. Verified default routing for Roads and Water, unassigned fallback, category filtering, and audited correction. The staging filters showed the existing report under Water and preserved its audit history. Alembic found no schema drift. |
| 2026-12-05 | Phase 1, Task 1.3 | Staff interface review and regression | Headless Chrome, Docker PostgreSQL 17.12, and the existing Cloudflare Quick Tunnel | Inspected desktop and phone captures. At widths from 320 to 1440 pixels, checked page layout and report navigation. The deployed pages loaded the new styles and photograph, and sign-in, filters, routing controls, audit visibility, and sign-out worked. The 18 regression tests passed. |

## Sign-in photograph

[civic-street.webp](balagh/static/civic-street.webp) was generated with built-in ImageGen and encoded as WebP for the web.

```text
Use case: photorealistic-natural
Asset type: portrait editorial photograph filling the right side of the Balagh municipal staff sign-in page.
Show a fictional Levantine neighborhood at pedestrian scale: warm pale limestone buildings with contemporary simple details, an olive tree beside a small civic square, and a walkable narrow sloping street continuing into the middle distance. Street-level architectural photography, roughly 4:5 portrait framing, quiet natural daylight, grounded and realistic, muted stone and olive green, crisp tactile details. Make the photograph full bleed and keep the street and tree centered enough to survive a tall crop. No text, signs, people, cars, flags, logos, watermarks, or recognizable landmarks.
```
