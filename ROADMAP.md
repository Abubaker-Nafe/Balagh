# Balagh Implementation Plan

This plan targets a ten working day graduation demo. Days are estimates. A phase advances when its required checks pass. Track actual completion in [PROGRESS.md](PROGRESS.md).

| Phase | Target days | Demo milestone |
| --- | --- | --- |
| 1. Foundation and text intake | 1–2 | A Telegram report is visible to a staff reviewer. |
| 2. Voice and photo intake | 3–4 | A confirmed voice transcript and a photo observation reach the same queue. |
| 3. Agent triage | 5–6 | The reviewer sees cited routing and priority suggestions and possible duplicates. |
| 4. AI evaluation | 7–8 | The team can reproduce and explain the results of both comparisons. |
| 5. Deployment and demo | 9–10 | A live Telegram report reaches a recorded staff decision in the deployed app. |

## How to use the checks

The commands below are planned entry points for tests and scripts to add during the corresponding phase. Confirm the actual commands against the repo when implementing and record any change here. Run the current phase checks and `python -m pytest -q` for regression before closing each phase. Log manual checks separately with the environment and observed result.

## Phase 1. Foundation and text intake

1. **1.1** Set up the FastAPI app, a PostgreSQL test database, migrations, and the test runner. Add a health endpoint, environment variable names, and local setup steps.
2. **1.2** Define the report fields and handle a Telegram text report with a location pin. Save before replying with a reference. Use the Telegram update ID to handle a retry safely.
3. **1.3** Add a minimal authenticated staff queue and report detail view.

**Required automated check** `python -m pytest -q tests/test_health.py tests/test_intake.py`

- The health endpoint responds when the development API is ready.
- A valid text report creates one row with the selected category, location, and reference.
- Replaying the same Telegram update leaves one report. A missing pin keeps the draft open.
- The authorized reviewer sees the saved report. An unauthenticated request cannot read the queue.

**Required walkthrough** Submit a text report in a local integration fixture or development bot and open it in the staff view. Match the displayed reference and location.

## Phase 2. Voice and photo intake

**Depends on** Phase 1 verified.

1. **2.1** Add an Arabic speech to text adapter. Show the transcript and allow the citizen to confirm it, edit it, or switch to text.
2. **2.2** Accept an optional photo, store it privately, and show a factual description after the report is saved. Use a persistent job and worker for optional processing. Reuse that worker in Phase 3.
3. **2.3** Preserve the report and expose processing status when photo analysis fails.

**Required automated check** `python -m pytest -q tests/test_multimedia.py`

- A voice note does not create a report before confirmation. An edited transcript becomes the saved description.
- Transcription failure keeps the text path available. Photo analysis failure leaves the confirmed report visible.
- A photo result is attached to the correct report and is distinguishable from the citizen description.

**Required walkthrough** Submit a staged voice note and photo through the development flow. Compare the staff view with the confirmed transcript, pin, and resulting photo observation. Record whether the development flow used fake or live providers.

## Phase 3. Agent triage

**Depends on** Phase 2 verified and sample policies available. Use clearly labeled demo rules until approved municipal rules are available.

1. **3.1** Index a small set of routing and priority rules with document IDs and section or page references.
2. **3.2** Build the LangGraph workflow. Use the confirmed report to select policy or nearby report lookup. Combine text and photo evidence when both are available. Validate suggested category, department, priority, citations, and uncertainty.
3. **3.3** Rank possible duplicates by location and lexical similarity using seeded reports. Show why a candidate was surfaced. Record a reviewer accepting, editing, or dismissing a suggestion.

**Required automated check** `python -m pytest -q tests/test_triage.py tests/test_duplicates.py`

- A known report yields the configured department, a supported priority recommendation, and valid evidence references.
- A case with missing or conflicting evidence is flagged for review. A report without a matching policy has no unsupported priority claim.
- A seeded duplicate is surfaced. Staff approval is recorded separately from every AI suggestion.
- An interrupted job can be retried while retaining the original report and avoiding duplicate suggestions.

**Required walkthrough** Open a seeded, already reported water issue and a nearby unrelated issue. Read the evidence for each suggestion and record a reviewer decision.

## Phase 4. AI evaluation

**Depends on** Phase 3 verified and access to the chosen live providers.

1. **4.1** Add multilingual embeddings to the duplicate ranker as an optional signal. Preserve the location and lexical baseline.
2. **4.2** Stage about 30 synthetic cases with expected department and duplicate IDs where applicable. Include vague or conflicting reports, paraphrased duplicates, and different issues at the same location. Keep cases used to tune the workflow separate from the cases used for the final comparison.
3. **4.3** Run paired comparisons using the same cases and provider settings. Compare **confirmed text versus text plus photo observations** for routing accuracy. Compare **lexical plus location ranking versus the same ranking with embeddings** for top 3 duplicate recall. Record false matches on cases without a duplicate, cases flagged for review, and representative errors.

**Required checks**

- Run `python -m pytest -q tests/test_eval.py tests/test_duplicates.py` using fixed fixtures. Check scoring on a known positive, a missed duplicate, and a case without any duplicate.
- Run the planned live evaluation entry point `python -m evals.run` once the script and local credentials are configured. Store the reproduction steps and aggregate results under `evals/`, with model identifiers, case counts, and the exact settings.
- Both comparisons use the same evaluation inputs for both configurations and report raw counts. Record what helped, hurt, or made no observable difference. A measured improvement is an outcome to report when observed.

## Phase 5. Deployment and demo

**Depends on** Phase 4 verified and a hosting environment ready for the Telegram webhook, FastAPI service, and worker.

1. **5.1** Add Docker configuration for the API and worker. Document setup, migrations, environment variables, and startup. Configure CI to run the automated tests.
2. **5.2** Deploy the API, worker, and staff screen to the chosen demo host with HTTPS. Use a dedicated demo bot and synthetic data.
3. **5.3** Rehearse an Arabic voice report with a photo and pin, then a repeat report. Show the policy citation, duplicate suggestion, and reviewer decision. Prepare the evaluation results for the presentation.

**Required checks**

- Run `docker compose config -q`, start the services, and confirm the health endpoint and a passing CI run for the demo revision.
- On the deployed environment, run the complete flow with live providers. Match the Telegram reference to the staff view, verify the displayed evidence, record approval, and refresh to confirm it was saved.
- Restart the worker with a staged pending job. Confirm the report stays visible and the worker resumes or retries the job without duplicating the report.

## Follow-on releases

Add public municipal Q&A, citizen tracking, maps, exports, and management analytics after verifying the triage demo.
