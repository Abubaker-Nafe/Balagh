# Balagh handoff

Last updated 2026-12-07. See [Batch 2 verification](PROGRESS.md#batch-2-verification) and the [pilot phases](ROADMAP.md#municipal-pilot).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Batch 2 added P1 staff scopes and account controls, P2 department editing, P3 citizen access and menu, P4 notification recovery, and initial P8A work assignment. The follow-up limits Head and Employee queues to one department card. User manual checks remain pending. |
| Branch and schema | The working tree is based on `main` at `ba4c706`. Local checks reached schema `0013`. The last recorded staging schema is `0005`. The audit Markdown remains the baseline snapshot. |
| Last local verification | The queue follow-up passed 19 targeted and 89 total tests. The preceding batch passed Ruff, `0005` upgrade compatibility, and the loopback Admin preview with notification retry and stale replay. |
| First independent task | Continue P2 with active municipal categories, explicit department mappings, and validated review/resolution targets. Keep the Roads and Water demo scope and legacy references. Then extend P5 with the pilot transition table and outbox events. Resolve Employee information-request authority before implementing the disputed transition. |
| Remaining P1, P3, P4, and P8A | The pilot SPA and versioned API are open. The citizen website and authoritative municipal answers belong to P9/P14. P4 status notices and manual recovery use local fixtures. Remaining lifecycle event notices depend on P5/P8B/P12. P8A still needs the accepted-state precondition and target handling. |
| D3 and current bot | The dedicated bot uses the replacement Quick Tunnel container `balagh-tunnel-recovery-wamw7x` on the Windows PC. The failed Compose tunnel was stopped. Telegram cleared three queued updates, and the worker recorded three replies sent. Retest with `docker exec balagh-api-1 python -m balagh webhook-status` and a private `/start`. A restarted Quick Tunnel can get a new hostname. The live build uses Supabase revision `0005`. The user is comfortable with migration for the compatible build update. Confirm the deployment target before releasing the candidate and rehearsing D3. |
| Manual check | The refreshed preview at `http://127.0.0.1:28009/staff` uses the original disposable database and current queue code. Sign in with the existing Roads Employee account and confirm the single Roads card is centered. For a fresh preview of either scoped role, use the [local batch walkthrough](../README.md#local-batch-walkthrough) and the existing reviewer settings in `.env`. Both batches' user checks are still pending. The user deferred D3 hosting while implementation continues locally. |
| Relevant files | [Staff decisions](../backend/balagh/staff_triage.py), [evidence grounding](../backend/balagh/triage/evidence.py), [staff guards](../backend/balagh/staff.py), [draft workflow](../backend/balagh/intake.py), [worker](../backend/balagh/worker.py), [schema compatibility test](../tests/test_migrations.py). |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Preserve the working tree. When the user approves sharing it, commit the code and matching notes on the same branch and push to the shared remote.
3. On the next device, check the branch, read [AGENTS.md](../AGENTS.md) and [PROGRESS.md](PROGRESS.md), and continue from the first executable task above.
