# Balagh handoff

Last updated 2026-12-05. Keep the history of completed checks in [PROGRESS.md](PROGRESS.md).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Phase 4 verified. Phase 5, task 5.1 is the next implementation task. |
| Last completed work | Ran the paired evidence and duplicate comparisons on 30 fixed cases. Staging uses the lexical ranker after the optional hybrid produced five false-match cases in the held-out run. |
| Branch or revision | Phase 4, Phase 3, and the repository reorganization are in the working tree on `main`, based on `1d3b28b`. Supabase migration is `0004`. |
| Last verification | 12 Phase 4 acceptance tests and 56 total tests passed. Live Groq and the Docker embedding model completed both splits. Authenticated Chrome, public HTTPS health, and Telegram webhook status passed after the Supabase upgrade. [Verification log](PROGRESS.md#verification-log) |
| Blockers or unfinished changes | Phase 5 needs a selected demo host and a live dedicated-bot rehearsal. The evaluation found an unsupported High when an observation referred to a different school, and the staged cases are the scope of the benchmark. |
| First action | Confirm the Phase 5 host from the [deployment options](ROADMAP.md#deployment-options). The existing HTTPS tunnel and Supabase stack are available for the rehearsal. Use [both Compose files](../README.md#supabase-database) for that stack. |
| Relevant files | [Evaluation results](../evals/RESULTS.md), [reproduction steps](../evals/README.md), [Supabase Compose override](../compose.supabase.yaml), and [live triage walkthrough](../README.md#live-triage-walkthrough). |
| Next verification | Submit a synthetic Water report through the dedicated Telegram bot and match the new receipt and staff record on Supabase. For Phase 5 acceptance, rehearse Arabic voice and photo intake, repeat a report for the same incident, record a duplicate decision, and recover an unfinished job after worker restart. |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Commit the code and matching planning notes on the same working branch. Push that branch to your shared remote when ready to switch devices.
3. On the next device, open the same branch and pull the latest committed work. Give the next assistant repo access or supply the relevant files. Ask it to read [AGENTS.md](../AGENTS.md) and resume from this checkpoint after checking the code and [PROGRESS.md](PROGRESS.md).
