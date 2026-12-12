# Balagh handoff

Last updated 2026-12-12. See the [provider controls and acceptance batch](PROGRESS.md#2026-12-12-provider-controls-and-acceptance-batch), [SRS verification matrix](UNIFIED_SRS_VERIFICATION.md), and [pilot phases](ROADMAP.md#municipal-pilot).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | P17 request limits and monthly cost review, P18 local authorization and restart, and P12 durable embeddings passed on disposable PostgreSQL. Keep hosted and manual outcomes separate from automated evidence. |
| Branch and schema | Resumed on `main` at `8fc1611` with the previous Telegram and N-01 fixes in the working tree. The new work is also in the working tree. API and worker share image `6273b3b65a64` with Supabase at `0021`. The disposable migration head is `0025`. The prior image is tagged `balagh:rollback-before-provider-controls`. |
| Last automated verification | `python -B -m pytest -q --tb=short -p no:cacheprovider` passed 158 on Windows and 158 in image `6273b3b65a64`. All five opt-in capacity cases passed separately with `BALAGH_RUN_CAPACITY=1`. Disposable upgrades and schema checks passed at `0025`. A separate old-schema fixture proved intake still works at `0021` with rollout options disabled. |
| First independent task | Continue P10 multimedia job provenance. Start with `process_media` and `finish_job` in [worker.py](../backend/balagh/worker.py) and the report-scoped diagnostics. Record ASR and vision stage outcomes and provider/model metadata while preserving retries, late-result rejection, and text/manual fallback. Extend [the multimedia checks](../tests/test_multimedia.py) and use the [disposable setup](../README.md#automated-checks). |
| Open decisions and dependencies | Confirm P6 audio retention and private storage, P5 Employee information requests and automatic Head review, and the SPA/API contract. P10 live failure drills remain. P11 still needs municipal flags, broader category support, a live multi-photo case and a positive Critical suggestion. P12 still needs the approved rollout, live duplicate closure and its Telegram notice, and a recurrence after repair. D3 hosted rehearsal remains pending approval. |
| Running services and D3 | `balagh-api-1` on `127.0.0.1:8000`, `balagh-worker-1` with no published port, and `balagh-tunnel-1` forwarding to `http://api:8000`. The approved Telegram webhook still points to this tunnel, with zero pending updates. The new usage, embedding and knowledge options remain gated at `0021`. Use [the read-only webhook check](../README.md#check-the-unified-webhook) before proposing any new registration. |
| Backups and retired data | Batch 4's schema archives and SHA-256 files are in `.balagh-backups/`. The pre-migration archive is `supabase-balagh-before-batch4-migration-20261209T062717Z.dump`. Keep `balagh:rollback-before-0021`, the prior full Supabase backup, and the five local PostgreSQL volumes in `.balagh-backups/retired-local-volumes.json`. Any database restore requires separate approval. |
| Preview and current fixtures | The retired `balagh-review-69c0e36f` volume contains recoverable `0018` and `0013` databases. Keep the original volume read-only and ask before importing. The preceding app image is `balagh:rollback-before-durable-triage`. Roads QA remains active. The user advanced synthetic `BLG-000016` to Resolved before this batch. Re-analysis added version 2 and did not change that status or its official fields. The synthetic staff account used for Employee/Head checks was deactivated, and the category created for the form test is inactive. |
| Browser and Telegram check | Use [the unified walkthrough](../README.md#unified-end-to-end-walkthrough) at `http://127.0.0.1:8000/staff`. Telegram accepted all six menu actions for the fresh `/start` at 21:24:32 Hebron time on 2026-12-12, and the tester saw the menu. The previous request/reply evidence remains on BLG-000017. The citizen map, fresh request/reply, multi-photo, positive Critical, and duplicate closure cases still need a live tester. |
| Relevant files | [Provider usage](../backend/balagh/provider_usage.py), [monthly review](../backend/balagh/staff_provider_usage.py), [versioned embeddings](../backend/balagh/triage/report_embeddings.py), [worker](../backend/balagh/worker.py), [staff authorization](../backend/balagh/staff.py), and [webhook diagnostics](../backend/balagh/__main__.py). |

## What I need from you for the next phase

**P10 multimedia job provenance, with P18 hosted acceptance pending.** Nothing needed from you to start the next phase.

| Item or decision | What it unlocks | When needed |
| --- | --- | --- |
| Approval to provision a SELECT-only Supabase role and configure `ANALYTICS_DATABASE_URL` with its connection | P16 answers and live Admin/Head/Employee authorization checks on port 8000 | Live rollout |
| Approval to back up Supabase and apply `0022`–`0025` | Schema for P12 embeddings, P13/P14 knowledge and Q&A, and P17 provider usage | Rollout |
| Approved municipal source documents and access scopes | P13 ingestion and P14 cited public answers using the existing app and bot | Live rollout |
| An approved street-tile URL and attribution for `MAP_TILE_URL` and `MAP_TILE_ATTRIBUTION` | P15 street basemap verification | Live basemap testing |
| Pilot staff for keyboard and accessibility review and a representative allowlisted notification sample | P17 usability review and the SRS reachable-user delivery target | Live testing |
| Intended Groq daily/monthly caps and contracted model rates for estimates | P17 provider enforcement and cost reconciliation on the unified instance | Rollout |
| A tester using the existing allowlisted Telegram chat | Citizen-owned map, fresh request/reply, multi-photo grounding, positive Critical, and duplicate closure delivery checks | Live testing |
| Hosting target and deployment approval, plus separate approval for any webhook change | D3 hosted rehearsal and the P17/P18 release drills | Hosted rollout |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Preserve the working tree. When the user approves sharing it, commit the code and matching notes on the same branch and push to the shared remote.
3. On the next device, check the branch, read [AGENTS.md](../AGENTS.md) and [PROGRESS.md](PROGRESS.md), and continue from the first executable task above.
