# Balagh handoff

Last updated 2026-12-13. See the [Provider usage rollout](PROGRESS.md#2026-12-13-provider-usage-rollout), [SRS verification matrix](UNIFIED_SRS_VERIFICATION.md), and [pilot phases](ROADMAP.md#municipal-pilot).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | P17 Provider usage is active on port 8000. Chrome verified Administrator access and the demo Reviewer denial. The live Telegram voice-note check awaits tunnel recovery. P18 local authorization and restart and P12 durable embeddings passed on disposable PostgreSQL. |
| Branch and schema | `main` at `e04d19c`. API and worker share image `6273b3b65a64` with Supabase at `0024`. The disposable migration head is `0025`. The prior image is tagged `balagh:rollback-before-provider-controls`. |
| Last automated verification | The current Provider usage and migration selection passed 12 tests on disposable PostgreSQL. The previous full suite passed 158 on Windows and 158 in image `6273b3b65a64`, plus all five opt-in capacity cases. Disposable upgrades and schema checks passed at `0025`. A separate old-schema fixture proved intake still works at `0021` with rollout options disabled. |
| First independent task | Continue P10 multimedia job provenance. Start with `process_media` and `finish_job` in [worker.py](../backend/balagh/worker.py) and the report-scoped diagnostics. Record ASR and vision stage outcomes and provider/model metadata while preserving retries, late-result rejection, and text/manual fallback. Extend [the multimedia checks](../tests/test_multimedia.py) and use the [disposable setup](../README.md#automated-checks). |
| Open decisions and dependencies | Confirm P6 audio retention and private storage, P5 Employee information requests and automatic Head review, and the SPA/API contract. P10 live failure drills remain. P11 still needs municipal flags, broader category support, a live multi-photo case and a positive Critical suggestion. P12 still needs the approved rollout, live duplicate closure and its Telegram notice, and a recurrence after repair. D3 hosted rehearsal remains pending approval. |
| Running services and D3 | `balagh-api-1` on `127.0.0.1:8000` and `balagh-worker-1` use Provider usage on `0024`. The restarted `balagh-tunnel-1` serves `https://apps-pieces-montgomery-instrument.trycloudflare.com` with health HTTP 200. Telegram still registers the previous hostname, which failed DNS resolution. Recheck the tunnel and await approval before registering the new webhook. Use [the read-only webhook check](../README.md#check-the-unified-webhook). |
| Backups and retired data | The verified pre-`0024` Balagh schema archive is `.balagh-backups/supabase-balagh-before-provider-usage-20261212T214847Z.dump`. Its SHA-256 file is beside it. Keep the prior Batch 4 archives, `balagh:rollback-before-0021`, the full Supabase backup, and the volumes in `.balagh-backups/retired-local-volumes.json`. Any live restore requires separate approval. |
| Preview and current fixtures | The retired `balagh-review-69c0e36f` volume contains recoverable `0018` and `0013` databases. Keep the original volume read-only and ask before importing. The preceding app image is `balagh:rollback-before-durable-triage`. Roads QA remains active. The user advanced synthetic `BLG-000016` to Resolved before this batch. Re-analysis added version 2 and did not change that status or its official fields. The synthetic staff account used for Employee/Head checks was deactivated, and the category created for the form test is inactive. |
| Browser and Telegram check | Use [the unified walkthrough](../README.md#unified-end-to-end-walkthrough) at `http://127.0.0.1:8000/staff`. Telegram accepted all six menu actions for the fresh `/start` at 21:24:32 Hebron time on 2026-12-12, and the tester saw the menu. The previous request/reply evidence remains on BLG-000017. The citizen map, fresh request/reply, multi-photo, positive Critical, and duplicate closure cases still need a live tester. |
| Relevant files | [Provider usage](../backend/balagh/provider_usage.py), [monthly review](../backend/balagh/staff_provider_usage.py), [versioned embeddings](../backend/balagh/triage/report_embeddings.py), [worker](../backend/balagh/worker.py), [staff authorization](../backend/balagh/staff.py), and [webhook diagnostics](../backend/balagh/__main__.py). |

## What I need from you for the next phase

**P10 multimedia job provenance, with P18 hosted acceptance pending.** Nothing needed from you to start the next phase.

| Item or decision | What it unlocks | When needed |
| --- | --- | --- |
| Approval to provision a SELECT-only Supabase role and configure `ANALYTICS_DATABASE_URL` with its connection | P16 answers and live Admin/Head/Employee authorization checks on port 8000 | Live rollout |
| Approval to back up Supabase and apply `0025` | P12 persistent report embeddings | Rollout |
| Approved municipal source documents and access scopes | P13 ingestion and P14 cited public answers using the existing app and bot | Live rollout |
| An approved street-tile URL and attribution for `MAP_TILE_URL` and `MAP_TILE_ATTRIBUTION` | P15 street basemap verification | Live basemap testing |
| Pilot staff for keyboard and accessibility review and a representative allowlisted notification sample | P17 usability review and the SRS reachable-user delivery target | Live testing |
| Intended Groq daily/monthly caps and contracted model rates | P17 cap enforcement and cost estimates for the active usage page | Configuration |
| Approval to register `https://apps-pieces-montgomery-instrument.trycloudflare.com/telegram/webhook` and align the local origin and tunnel IP | Telegram delivery to the restarted local tunnel and the P17 live voice-note test | Live testing |
| A tester using the existing allowlisted Telegram chat | Citizen-owned map, fresh request/reply, multi-photo grounding, positive Critical, and duplicate closure delivery checks | Live testing |
| Hosting target and deployment approval, plus separate approval for any webhook change | D3 hosted rehearsal and the P17/P18 release drills | Hosted rollout |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Preserve the working tree. When the user approves sharing it, commit the code and matching notes on the same branch and push to the shared remote.
3. On the next device, check the branch, read [AGENTS.md](../AGENTS.md) and [PROGRESS.md](PROGRESS.md), and continue from the first executable task above.
