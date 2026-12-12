# Balagh handoff

Last updated 2026-12-10. See the [management, analytics and capacity batch](PROGRESS.md#2026-12-10-management-analytics-and-capacity-batch), [previous SRS verification matrix](UNIFIED_SRS_VERIFICATION.md), and [pilot phases](ROADMAP.md#municipal-pilot).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | P15 added reassignment, feedback, processing, staff/citizen maps and scoped audit read/export. P16 FR-52–54 passed with a separate read-only role on disposable PostgreSQL. P17 added bounded queue pagination and local NFR-1/2/3/5/6 capacity checks. Keep live outcomes separate from automated evidence. |
| Branch and schema | The clean resume checkpoint was `main` at `8bf8a59`. The older workload export routes and report PDF link were present in that commit. The latest batch is in the working tree. API and worker share image `b601e4b4c545` and Supabase revision `0021`. Knowledge migrations are verified at disposable revision `0023`. The previous image is tagged `balagh:rollback-before-management-analytics`. |
| Last automated verification | The full regression command `python -B -m pytest -q --tb=short -p no:cacheprovider` passed 138 on Windows and 138 in image `b601e4b4c545`. Each default run skipped five opt-in capacity cases. All five passed separately with `BALAGH_RUN_CAPACITY=1`. Disposable `alembic check` found no drift. See the progress log for commands and measurements. |
| First independent task | Continue P17 with security and accessibility checks, provider/notification failure drills in isolation, and timed restore verification. Reproduce the five local measurements with the [disposable check setup](../README.md#automated-checks) and `BALAGH_RUN_CAPACITY=1`. In parallel, prepare the approved rollout and live walkthroughs for P13/P14 and P16 once their prerequisites are met. P18 release acceptance follows. |
| Open decisions and dependencies | Confirm P6 audio retention and private storage, P5 Employee information requests and automatic Head review, and the SPA/API contract. P10 multimedia provenance and failure drills remain. P11 still needs municipal flags, broader category support, a live multi-photo case and a positive Critical suggestion. P12 still needs stored versioned embeddings, live duplicate closure and its Telegram notice, and a recurrence after repair. D3 hosted rehearsal remains pending approval. |
| Running services and D3 | `balagh-api-1` on `127.0.0.1:8000`, `balagh-worker-1` with no published port, and `balagh-tunnel-1` forwarding the existing Telegram HTTPS URL to `http://api:8000`. Both application services share the image and Supabase settings. Both health checks, Admin login, the HTTPS citizen entry, a rejected unknown grant, and the webhook target passed. `APP_BASE_URL` uses the registered origin and `FORWARDED_ALLOW_IPS` trusts the current tunnel container's specific IP. The existing tunnel and webhook stayed in place. Online hosting and hosted rehearsal remain deferred. |
| Backups and retired data | Batch 4's schema archives and SHA-256 files are in `.balagh-backups/`. The pre-migration archive is `supabase-balagh-before-batch4-migration-20261209T062717Z.dump`. Keep `balagh:rollback-before-0021`, the prior full Supabase backup, and the five local PostgreSQL volumes in `.balagh-backups/retired-local-volumes.json`. Any database restore requires separate approval. |
| Preview and current fixtures | The retired `balagh-review-69c0e36f` volume contains recoverable `0018` and `0013` databases. Keep the original volume read-only and ask before importing. The preceding app image is `balagh:rollback-before-durable-triage`. Roads QA remains active. The user advanced synthetic `BLG-000016` to Resolved before this batch. Re-analysis added version 2 and did not change that status or its official fields. The synthetic staff account used for Employee/Head checks was deactivated, and the category created for the form test is inactive. |
| Browser and Telegram check | Use [the unified walkthrough](../README.md#unified-end-to-end-walkthrough) at `http://127.0.0.1:8000/staff`. Chrome rechecked Admin sign-in, Workload, Leaflet pins, report and audit downloads, and the Analytics configuration gate. The previous real Telegram request/reply evidence remains on BLG-000017. The citizen map, fresh request/reply, multi-photo, positive Critical, and duplicate closure cases still need a live tester. |
| Relevant files | [Management metrics](../backend/balagh/operations_metrics.py), [map queries](../backend/balagh/report_map.py), [scoped audit](../backend/balagh/staff_audit.py), [analytics tools](../backend/balagh/analytics.py), [read-only role and limits](../backend/balagh/analytics_db.py), [queue](../backend/balagh/staff.py), and [capacity checks](../tests/test_pilot_capacity.py). |

## What I need from you for the next phase

**P17 operational readiness.** Nothing needed from you to start the next phase.

| Item or decision | What it unlocks | When needed |
| --- | --- | --- |
| Approval to provision a SELECT-only Supabase role and configure `ANALYTICS_DATABASE_URL` with its connection | P16 answers and live Admin/Head/Employee authorization checks on port 8000 | Live rollout |
| Approval to back up Supabase and apply `0022`–`0023`, plus approved municipal source documents and their access scopes | P13 ingestion and P14 cited public answers using the existing app and bot | Live rollout |
| An approved street-tile URL and attribution for `MAP_TILE_URL` and `MAP_TILE_ATTRIBUTION` | P15 street basemap verification | Live basemap testing |
| A tester using the existing allowlisted Telegram chat | Citizen-owned map, fresh request/reply, multi-photo grounding, positive Critical, and duplicate closure delivery checks | Live testing |
| Hosting target and deployment approval, plus separate approval for any webhook change | D3 hosted rehearsal and the P17/P18 release drills | Hosted rollout |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Preserve the working tree. When the user approves sharing it, commit the code and matching notes on the same branch and push to the shared remote.
3. On the next device, check the branch, read [AGENTS.md](../AGENTS.md) and [PROGRESS.md](PROGRESS.md), and continue from the first executable task above.
