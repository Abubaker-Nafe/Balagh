# Balagh repository instructions

## Start or resume implementation

1. Read [PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md), [ROADMAP.md](docs/ROADMAP.md), [PROGRESS.md](docs/PROGRESS.md), and [HANDOFF.md](docs/HANDOFF.md). The roadmap defines the work and required checks. Progress records what has been verified. Handoff identifies the next action.
2. In a Git checkout, run `git status --short --branch` and inspect the latest commit if there is one. Check that the recorded handoff matches the current branch, files, and test state. Preserve existing work. If the code and notes differ, inspect the relevant changes and record the actual state before continuing.
3. Use the phases requested by the user. For a general resume request, use the first executable task in the handoff and retain outstanding manual checks in the progress log. State the task and the checks you expect to run.

## Build and verify approved batches

- Keep the roadmap phases and their acceptance checks. In an approved batch, run each phase's targeted checks and continue with independent work when a manual check or external dependency is pending.
- Add the checks specified for the feature as part of its implementation. Use deterministic fixtures and fake providers for routine automated tests. Run live provider and Telegram checks where the roadmap calls for them.
- Before marking a phase **Verified**, run its required automated checks, the existing regression suite, and any required manual check. Record the command or scenario, the environment, the observed outcome, and a reference to evidence if available.
- If a required check fails, investigate and rerun it after the fix. If it cannot run, record that it was skipped or blocked and why. Keep the phase open until the required checks have actually passed.
- Run the regression suite across the batch. Record automated, manual, and hosted outcomes separately. Ask before deploying, migrating a hosted database, or changing a Telegram webhook.
- Give a short update at each phase boundary. Every phase completion update and final batch report must include a section titled **What I need from you for the next phase**. Name the next phase. For each prerequisite, name the exact item or decision, explain what it unlocks, and say whether it is needed to start implementation or only for live testing or rollout.
- If nothing is needed to begin implementation, say **Nothing needed from you to start the next phase.** List later approvals or live test prerequisites separately. Continue independent work when part of a phase is blocked.

## Leave a handoff after each work session

- Update [PROGRESS.md](docs/PROGRESS.md) with the phase status, completed tasks, and the latest verification results. Record the implementation revision when useful and available.
- Update [HANDOFF.md](docs/HANDOFF.md) with the first unfinished task, relevant files, how to reproduce or retest, and any blocker. Use paths relative to the repo so another device can follow them.
- Record the next phase and its implementation, live test, and rollout prerequisites in [HANDOFF.md](docs/HANDOFF.md) at the end of each batch.
- Update [ROADMAP.md](docs/ROADMAP.md) when a phase or acceptance check changes. Record lasting design decisions in [PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md).

## Project rules

- Keep Telegram intake and staff authorization under application control. Store the report before optional AI processing. Category mapping provides provisional queue placement. Keep recommendations pending until authorized staff act, and record the decision in the audit. Staff decide duplicate links.
- Tie priority recommendations to available evidence and a relevant policy source. Treat transcripts and photo observations as separate pieces of evidence. Flag uncertain matches for review.
- Use synthetic reports and sample policy documents for the demo. Keep credentials, private citizen media, and provider tokens out of Git. Document configuration names and setup steps in the repo when they are introduced.
