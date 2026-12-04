# Balagh handoff

Last updated 2026-12-04. Replace this checkpoint when handing off an implementation session. Keep the history of completed checks in [PROGRESS.md](PROGRESS.md).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Phase 1, task 1.1 in [ROADMAP.md](ROADMAP.md). |
| Last completed work | The planning bundle is prepared. Record the actual repo state after opening it. |
| Branch or revision | Record the branch and revision from the repo when available. |
| Last verification | Phase 1 implementation checks are pending. See [PROGRESS.md](PROGRESS.md). |
| Blockers or unfinished changes | Confirm the checkout and available local development tools when starting Phase 1. |
| First action | Inspect the repository for an existing backend and test setup. Reuse it if present. Otherwise scaffold the FastAPI app with a health endpoint and a minimal test, then start the database migration. |
| Relevant files | [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), [ROADMAP.md](ROADMAP.md), and existing backend and test files once identified. |
| Next verification | After creating the health test, run `python -m pytest -q tests/test_health.py`. Run the Phase 1 intake checks and walkthrough before marking the phase verified. |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Commit the code and matching planning notes on the same working branch. Push that branch to your shared remote when ready to switch devices.
3. On the next device, open the same branch and pull the latest committed work. Give the next assistant repo access or supply the relevant files. Ask it to read [AGENTS.md](AGENTS.md) and resume from this checkpoint after checking the code and [PROGRESS.md](PROGRESS.md).
