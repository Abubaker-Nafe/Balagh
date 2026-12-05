# Balagh handoff

Last updated 2026-12-05. Keep the history of completed checks in [PROGRESS.md](PROGRESS.md).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Phase 1, CI verification in task 1.1 of [ROADMAP.md](ROADMAP.md#phase-1-foundation-and-text-intake). |
| Last completed work | Refreshed the sign-in, queue, and report detail screens and updated the running HTTPS demo. |
| Branch or revision | Working tree on `main`, based on `08b1995`. Check the branch and working tree when resuming. |
| Last verification | The 18 regression tests and Chrome desktop and mobile checks passed. The deployed staff queue displays the automatic Roads assignment and sent receipt for `BLG-000003`. See [PROGRESS.md](PROGRESS.md). |
| Blockers or unfinished changes | GitHub Actions has no recorded run for the implementation in the current working tree. Primary hosted account access and the optional ASR provider probe are pending. |
| First action | Record the result of the [CI workflow](.github/workflows/ci.yml) on the implementation revision. Verify PostgreSQL startup, migration, and the regression check on the runner. |
| Relevant files | [Setup and tests](README.md), [intake](balagh/intake.py), [staff routes](balagh/staff.py), [receipt worker](balagh/worker.py), and [deployment options](ROADMAP.md#deployment-options). |
| Next verification | Record the CI run link and result in [PROGRESS.md](PROGRESS.md). The API, database, worker, and temporary tunnel are running. Use the [live walkthrough](README.md#live-telegram-walkthrough) to repeat the report flow if needed. Close Phase 1 when its required checks pass. |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Commit the code and matching planning notes on the same working branch. Push that branch to your shared remote when ready to switch devices.
3. On the next device, open the same branch and pull the latest committed work. Give the next assistant repo access or supply the relevant files. Ask it to read [AGENTS.md](AGENTS.md) and resume from this checkpoint after checking the code and [PROGRESS.md](PROGRESS.md).
