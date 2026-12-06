# Balagh Implementation Plan

This plan targets a ten-working-day graduation demo for the scope in [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Days are estimates. A phase advances when its required checks pass. Track actual completion in [PROGRESS.md](PROGRESS.md).

| Phase | Target days | Demo milestone |
| --- | --- | --- |
| 1. Foundation and text intake | 1–2 | On staging, a citizen receives a reference and the report appears under its category and department. A reviewer can correct the department. |
| 2. Voice and photo intake | 3–4 | A confirmed voice transcript and a photo observation reach the same queue. |
| 3. Agent triage | 5–6 | The reviewer sees cited routing and priority suggestions and possible duplicates. |
| 4. AI evaluation | 7–8 | The team can reproduce both staged comparisons and explain the errors. |
| 5. Deployment and demo | 9–10 | The deployed voice and photo flow reaches a recorded staff decision and recovers from a worker restart. |

## How to use the checks

The commands below are planned entry points for tests and scripts to add during the corresponding phase. Confirm the actual commands against the repo when implementing and record any change here. Run the current phase checks and `python -m pytest -q` for regression before closing each phase. Log manual checks separately with the environment and observed result. The Phase 1 receipt retry scenario covers demo notification recovery. For the full SRS pilot, FR-32–FR-36 trace to the notification integration tests and E2E-20 for retry, dead-letter, and manual recovery.

## Phase 1. Foundation and text intake

1. **1.1** Scaffold FastAPI, PostgreSQL migrations, and pytest. Add a health endpoint and document local startup and configuration names. Set up Docker Compose and CI with a PostgreSQL test database. As soon as the health endpoint runs, try the [primary staging option](#deployment-options) and verify the host's TLS connection to PostgreSQL and ability to run a worker.
2. **1.2** Persist a guided draft with category, description, and a pin for the issue. Show the summary before confirmation. Verify the Telegram webhook secret, deduplicate the incoming update, and enforce a unique draft nonce and current version at confirmation. In one transaction, save the report with the matching department when configured, record its initial audit event, finalize the draft, and enqueue the receipt and any configured post-submission jobs. Acknowledge the update after its state change or pending work is durable.
3. **1.3** Serve a staff queue with separate Roads and Water cards on the same page. Each card lists that category's active reports and shows Open and In progress counts. Give an authenticated reviewer access to both categories and their details. Let the reviewer correct a department with an audited decision.
4. **1.4** Run the receipt job via the PostgreSQL worker with bounded retries and recovery of expired claims. A repeated confirmation gets the existing reference. An ambiguous Telegram send may deliver that reference twice. Use one receipt job per submission. Exercise live staging with a dedicated bot and known test accounts. Probe ASR with a staged Palestinian Arabic voice note when credentials are available and log the result or blocker for Phase 2.

**Required automated check** `python -m pytest -q tests/test_health.py tests/test_intake.py tests/test_staff.py tests/test_worker.py`

- CI starts PostgreSQL, applies the migrations, and passes the health and regression checks.
- A valid confirmation creates one report with the selected category, pin, reference, and matching department when configured. Reports without a matching department stay visible as unassigned. A missing or invalid pin leaves the draft open. A stale confirmation cannot submit a changed draft.
- Replaying the same update or processing two concurrent Confirm callbacks with distinct update IDs yields one report, one reference, and one receipt job. A crash after commit leaves the job recoverable. A failed transaction leaves the draft available for retry.
- The authorized reviewer can filter by category and correct a department with AI disabled. Reports stay in their submitted category cards after a department correction. Signed-out users opening the staff queue or a report page sign in and return to the requested page. Out-of-scope reads and unauthorized decisions are denied.

**Required walkthrough** Follow the [live Telegram steps and expected results](../README.md#live-telegram-walkthrough). Confirm a text report with a pin while the worker is stopped. Verify the assigned department and queue filter, restart the worker, and match the receipt to the staff view. Verify a reviewer correction with AI disabled. Record the host, webhook response timing, worker recovery, and any remaining remote-host checks. Use the local HTTPS tunnel if hosted setup is pending.

## Phase 2. Voice and photo intake

**Depends on** Phase 1 verified.

1. **2.1** Use the Phase 1 worker for draft transcription so the webhook can acknowledge a voice update before calling ASR. Show the transcript for confirmation or editing and allow a retry or switch to text. Apply the result only while its draft version is current.
2. **2.2** Accept one optional photo and validate and store it privately. Enqueue the observation job on report confirmation and run it after commit. Keep the original media, confirmed description, and factual photo observation distinguishable in the staff view.
3. **2.3** Expose processing status on the report. Keep manual review available when a provider fails or an observation is delayed. Limit media access to authorized reviewers.

**Required automated check** `python -m pytest -q tests/test_multimedia.py`

- A voice note does not create a report before confirmation. An edited transcript becomes the saved description.
- Transcription failure keeps the text path available. A late result cannot replace edited text or revive a canceled draft.
- A photo result is attached to the correct report and is distinguishable from the citizen description. A failed analysis leaves the report available and an out-of-scope staff account cannot access the photo.

**Required walkthrough** Submit a staged Palestinian Arabic voice note and photo on staging with live providers. Compare the confirmed transcript and pin with the staff view, verify the separate photo observation, and note any transcript edits. Exercise text fallback with the ASR adapter forced to fail. Record live and simulated results separately.

## Phase 3. Agent triage

**Depends on** Phase 2 verified and [sample priority rules](DEMO_PRIORITY_POLICY.md) available. Use clearly labeled demo rules until approved municipal rules are available.

1. **3.1** Reuse the category-to-department mapping from intake and seed a small set of versioned demo priority rules with explicit conditions and document section or page references.
2. **3.2** Keep the LangGraph workflow small. Extract observations from confirmed text and any available photo description, look up the applicable rules before proposing priority, and derive department from the mapped category. Check that the evidence supports the rule's conditions. Show the versioned citation and supporting observations. Withhold unsupported priority suggestions and flag conflicts for manual review.
3. **3.3** Rank possible duplicates by location, time, and normalized text. Show the reason for each match. Let staff record a same-incident link or dismissal while preserving both reports and their current workflow states.
4. **3.4** Approve supported suggestions automatically. Persist the analysis, official fields, and system audit record together. Hold uncertain suggestions for review and reject stale decisions. Let staff start triage once on older reports without a job.

**Required automated check** `python -m pytest -q tests/test_triage.py tests/test_duplicates.py`

- A known report yields the configured department and a priority whose conditions are supported by the cited observations and policy version.
- Missing or conflicting evidence, or a real policy citation whose conditions are unmet, leads to manual review. Include a school mention that falls short of the escalation rule.
- A true duplicate can be linked by staff without changing either report's workflow state. A same-location recurrence after a completed repair stays a separate incident. Recorded links and dismissals persist.
- A supported suggestion becomes official with one system audit record. A stale suggestion cannot change official fields. An interrupted job can be retried without duplicating approvals or overwriting a reviewer correction. Completed analysis cannot be run again from the staff page.

**Required walkthrough** Follow the [live triage walkthrough](../README.md#live-triage-walkthrough). Verify automatic approval of a supported priority, manual review when evidence is insufficient, and a duplicate and repair recurrence. Refresh and confirm the decisions, audit records, and continued visibility of both reports.

## Phase 4. AI evaluation

**Depends on** Phase 3 verified and access to the chosen live providers.

1. **4.1** Add multilingual embeddings as an optional signal and preserve the location and lexical baseline. Apply the same municipality, category, age, repair, and distance checks, the same minimum text score, and the same result limit in both runs. Test the worker's fallback when embeddings are unavailable.
2. **4.2** Stage about 30 synthetic cases. Agree on expected department, supported priority or abstention, and duplicate IDs or no match before running the evaluation. Include wrong citizen-selected categories, conflicting and irrelevant photos, paraphrased duplicates, and new incidents at previously reported locations. Keep tuning cases separate from final cases.
3. **4.3** For routing, score the configured category mapping against evidence-based suggestions from **confirmed text** and **confirmed text plus photo observations**. Keep the live department assignment under application control. Compare priority decisions from the same paired runs and compare **location and lexical ranking** with **the same ranker augmented by embeddings**. Report correct routes and priorities, unsupported or missed high and critical priorities, abstentions, top-3 duplicate recall, and false matches on cases with no duplicate. Include raw counts and representative errors. Summarize transcript corrections and fallback outcomes observed in Phase 2.

**Required checks**

- Run `python -m pytest -q tests/test_eval.py tests/test_duplicates.py` on fixed fixtures. Check scoring on a known match, a missed duplicate, a false match on a no-duplicate case, an abstention, and a wrong priority.
- Run `python -m evals.run --split tuning` and `python -m evals.run --split final` with the selected providers. Keep settings fixed for the final split and compare paired outputs on the same held-out cases. Store settings, fixture revisions, and case counts with the results. See the [evaluation guide](../evals/README.md) for reproduction steps.

## Phase 5. Deployment and demo

**Depends on** Phase 4 verified and a hosting environment ready for the Telegram webhook, FastAPI service, and worker.

1. **5.1** Reuse Phase 1's Docker and CI setup. Deploy the API with staff view and the worker to the verified demo host. Apply migrations, seed the sample policies, use a dedicated bot, and confirm that media storage is private.
2. **5.2** Rehearse an Arabic voice report with a photo and pin, then a repeated report for the same incident. Show the policy citation and the recorded staff decisions. Prepare the staged evaluation results for the presentation.

**Required checks**

- Run `docker compose config -q`, start the services, and confirm the health endpoint and a passing CI run for the demo revision.
- On the deployed host, run the complete flow with live providers. Match the Telegram reference to the staff view, verify the evidence and policy version, record a staff decision, and refresh to confirm it was saved.
- Restart the worker with an unfinished receipt or analysis job. Confirm the report stays visible, the worker resumes or retries the job, and the report and decision records remain consistent. Keep a Compose rehearsal available and record its results separately from hosted verification.

### Staff status and History

Reviewers can move a report between Open, In progress, and Closed. History lists closed reports and supports an inclusive UTC closure date range, category, and description search. Reopening returns the report to its queue card. Preserve the status changes in the report audit and put reports with a pre-existing repair date in History on upgrade.

For verification, run `python -m pytest -q tests/test_staff_workflow.py tests/test_staff.py tests/test_duplicates.py`. Walk through closing and reopening a report, checking the queue counts, applying all three filters, and reading the audit history. Test the `0004` to `0005` migration against pre-existing open and repaired reports.

## Deployment options

Hosting terms checked on 2026-12-04. These are hosting estimates. Confirm account availability, quotas, and separate AI provider costs during Phase 1.

| Option | When to use it |
| --- | --- |
| **Northflank Sandbox and Supabase Free** | First choice for hosted staging and demo. Use Northflank Cloud for two continuously running services within the Sandbox allowance. Publish the API's managed HTTPS endpoint and run the worker privately from the same image with a different command. Northflank requires a valid payment method. Use Supabase for PostgreSQL, including the demo's bounded private photo storage. The free database limit is 500 MB, and inactivity can pause the project. [Northflank pricing](https://northflank.com/pricing), [HTTPS ports](https://northflank.com/docs/v1/application/network/configure-ports), [Supabase Free](https://supabase.com/pricing) |
| **Local Compose and Cloudflare Quick Tunnel** | Free early Telegram test and rehearsal if hosted setup takes longer. Tunnel only the FastAPI port. The workstation and tunnel must stay online, and a new tunnel changes the webhook URL. [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) |
| **Oracle Cloud Always Free VM** | Free hosted alternative if a suitable instance is available in the account's home region. Run Compose and configure HTTPS. Verify image architecture and capacity during setup. Oracle can reclaim idle free instances. [Always Free compute](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) |
| **DigitalOcean Basic Droplet** | Paid fallback if the free hosted options fail. A 1 GiB Droplet is $6/month before any extras. Run the API and worker together on the VM with PostgreSQL and media on Supabase. Test memory headroom in staging. The 2 GiB option is $12/month. Two always-on Render services start at $14/month for compute. [DigitalOcean pricing](https://www.digitalocean.com/pricing/droplets), [Render pricing](https://render.com/pricing), [Render free limits](https://render.com/docs/free) |

## Follow-on releases

Revisit written locations, assignment through resolution, citizen tracking and status updates, public municipal Q&A, the remaining pilot categories, maps, exports, and management analytics after verifying the triage demo and agreeing the next release scope.
