# Balagh Implementation Plan

The graduation demo uses the scope in [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). The pilot phases below address the [Proposal and SRS audit](../BALAGH_REQUIREMENTS_AUDIT.md). Work in approved batches and record actual completion in [PROGRESS.md](PROGRESS.md).

| Phase | Target days | Demo milestone |
| --- | --- | --- |
| 1. Foundation and text intake | 1–2 | On staging, a citizen receives a reference and the report appears under its category and department. A reviewer can correct the department. |
| 2. Voice and photo intake | 3–4 | A confirmed voice transcript and a photo observation reach the same queue. |
| 3. Agent triage | 5–6 | The reviewer sees cited routing and priority suggestions and possible duplicates. |
| 4. AI evaluation | 7–8 | The team can reproduce both staged comparisons and explain the errors. |
| 5. Deployment and demo | 9–10 | The deployed voice and photo flow reaches a recorded staff decision and recovers from a worker restart. |

## How to use the checks

Run each phase's targeted checks and `python -m pytest -q` for regression across the batch. Log manual checks separately with the environment and observed result. Continue independent work while manual checks or external approvals are pending. Mark a phase verified after all its required checks pass. Pilot notification integration covers FR-32–36 and E2E-20 for retry, dead-letter review, and manual recovery.

## Phase 1. Foundation and text intake

1. **1.1** Scaffold FastAPI, PostgreSQL migrations, and pytest. Add a health endpoint and document local startup and configuration names. Set up Docker Compose and CI with a PostgreSQL test database. As soon as the health endpoint runs, try the [primary staging option](#deployment-options) and verify the host's TLS connection to PostgreSQL and ability to run a worker.
2. **1.2** Persist a guided draft with category, description, and a pin for the issue. Show the summary before confirmation. Verify the Telegram webhook secret, deduplicate the incoming update, and enforce a unique draft nonce and current version at confirmation. In one transaction, save the report and provisional department, record its initial audit event, finalize the draft, and enqueue the receipt and any configured post-submission jobs. Acknowledge the update after its state change or pending work is durable.
3. **1.3** Serve a staff queue with separate Roads and Water cards on the same page. Each card lists that category's active reports and shows Open and In progress counts. Give an authenticated reviewer access to both categories and their details. Let the reviewer correct a department with an audited decision.
4. **1.4** Run the receipt job via the PostgreSQL worker with bounded retries and recovery of expired claims. A repeated confirmation gets the existing reference. An ambiguous Telegram send may deliver that reference twice. Use one receipt job per submission. Exercise live staging with a dedicated bot and known test accounts. Probe ASR with a staged Palestinian Arabic voice note when credentials are available and log the result or blocker for Phase 2.

**Required automated check** `python -m pytest -q tests/test_health.py tests/test_intake.py tests/test_staff.py tests/test_worker.py`

- CI starts PostgreSQL, applies the migrations, and passes the health and regression checks.
- A valid confirmation creates one report with the selected category, pin, reference, and provisional department when configured. Reports without a matching department stay visible as unassigned. A missing or invalid pin leaves the draft open. A stale confirmation cannot submit a changed draft.
- Replaying the same update or processing two concurrent Confirm callbacks with distinct update IDs yields one report, one reference, and one receipt job. A crash after commit leaves the job recoverable. A failed transaction leaves the draft available for retry.
- The authorized reviewer can filter by category and correct a department with AI disabled. Reports stay in their submitted category cards after a department correction. Signed-out users opening the staff queue or a report page sign in and return to the requested page. Out-of-scope reads and unauthorized decisions are denied.

**Required walkthrough** Follow the [live Telegram steps and expected results](../README.md#live-telegram-walkthrough). Confirm a text report with a pin while the worker is stopped. Verify provisional routing and the queue filter, restart the worker, and match the receipt to the staff view. Verify a reviewer correction with AI disabled. Record the host, webhook response timing, worker recovery, and any remaining remote-host checks.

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
4. **3.4** Persist recommendations for staff review and validate freshness when staff decide. Apply can change the official fields and record the acting reviewer in one transaction. Let staff start triage once on older reports without a job.

**Required automated check** `python -m pytest -q tests/test_triage.py tests/test_duplicates.py`

- A known report yields the configured department and a priority whose conditions are supported by the cited observations and policy version.
- Missing or conflicting evidence, or a real policy citation whose conditions are unmet, leads to manual review. Include a school mention that falls short of the escalation rule.
- A true duplicate can be linked by staff without changing either report's workflow state. A same-location recurrence after a completed repair stays a separate incident. Recorded links and dismissals persist.
- An authorized Apply records one staff decision and updates official values. Dismiss preserves official values. Stale forms and worker retries preserve staff decisions.

**Required walkthrough** Follow the [live triage walkthrough](../README.md#live-triage-walkthrough). Verify the pending recommendation, staff decision, manual review for insufficient evidence, and duplicate and repair recurrence. Refresh and confirm the decisions, audit records, and continued visibility of both reports.

## Phase 4. AI evaluation

**Depends on** Phase 3 verified and access to the chosen live providers.

1. **4.1** Add multilingual embeddings as an optional signal and preserve the location and lexical baseline. Apply the same municipality, category, age, repair, and distance checks, the same minimum text score, and the same result limit in both runs. Test the worker's fallback when embeddings are unavailable.
2. **4.2** Stage about 30 synthetic cases. Agree on expected department, supported priority or abstention, and duplicate IDs or no match before running the evaluation. Include wrong citizen-selected categories, conflicting and irrelevant photos, paraphrased duplicates, and new incidents at previously reported locations. Keep tuning cases separate from final cases.
3. **4.3** For routing, score the configured category mapping against evidence-based suggestions from **confirmed text** and **confirmed text plus photo observations**. Keep the live department assignment under application control. Compare priority decisions from the same paired runs and compare **location and lexical ranking** with **the same ranker augmented by embeddings**. Report correct routes and priorities, unsupported or missed high and critical priorities, abstentions, top-3 duplicate recall, and false matches on cases with no duplicate. Include raw counts and representative errors. Summarize transcript corrections and fallback outcomes observed in Phase 2.

**Required checks**

- Run `python -m pytest -q tests/test_eval.py tests/test_duplicates.py` on fixed fixtures. Check scoring on a known match, a missed duplicate, a false match on a no-duplicate case, an abstention, and a wrong priority.
- Run `python -m evals.run --split tuning` and `python -m evals.run --split final` with the selected providers. Keep settings fixed for the final split and compare paired outputs on the same held-out cases. Store settings, fixture revisions, and case counts with the results. See the [evaluation guide](../evals/README.md) for reproduction steps.

## Phase 5. Deployment and demo

**D1. Staff approval** Restore pending routing and priority recommendations under FR-42 and FR-64. Verify provisional category placement, Apply, Dismiss, staff attribution, concurrent and stale decisions, and authorization in the fixture tests and [unified walkthrough](../README.md#unified-end-to-end-walkthrough).

**D2. Evidence grounding** Require photo evidence used to elevate priority under SRS §8.4.3 to support the same incident. F17 must abstain and explain the evidence gap. F03 must remain a cited, pending High. Run the fixed regressions and the local preview. Preserve the original evaluation results.

**D3. Local live rehearsal and hosted follow-up** Use the unified Windows API and worker with the dedicated Telegram bot, the existing HTTPS tunnel, and Supabase. Verify a new Telegram report, matched browser reference, staff information request, citizen reply, notification delivery, and audit trail. Run the [unified walkthrough](../README.md#unified-end-to-end-walkthrough) locally. Hosted rehearsal remains deferred and requires approval of the host and live changes.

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
| **Local Compose and Cloudflare Quick Tunnel** | Current unified setup for manual testing and rehearsal. The local API and worker share the current image and connect to Supabase. The workstation and tunnel stay online for Telegram. A new tunnel can change the URL and requires approval before updating the webhook. [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) |
| **Oracle Cloud Always Free VM** | Free hosted alternative if a suitable instance is available in the account's home region. Run Compose and configure HTTPS. Verify image architecture and capacity during setup. Oracle can reclaim idle free instances. [Always Free compute](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) |
| **DigitalOcean Basic Droplet** | Paid fallback if the free hosted options fail. A 1 GiB Droplet is $6/month before any extras. Run the API and worker together on the VM with PostgreSQL and media on Supabase. Test memory headroom in staging. The 2 GiB option is $12/month. Two always-on Render services start at $14/month for compute. [DigitalOcean pricing](https://www.digitalocean.com/pricing/droplets), [Render pricing](https://render.com/pricing), [Render free limits](https://render.com/docs/free) |

## Municipal pilot

Use the audit matrix for the requirements that span multiple phases. Complete independent local work while the hosted rehearsal or a product decision is pending.

Batch 2 exercised the role policy, Admin account and department forms, citizen menu, status notifications, and Admin retries using the existing staff pages. The scoped assignment form requires an official department and a reason. P5 and P8A add the acceptance precondition and operational targets. The pilot SPA and versioned API contract remain open. See the [batch results](PROGRESS.md#batch-2-verification).

Batch 3 added the pilot workflow, category configuration, assignment and start rules, three-photo intake, written locations, and append-only audit controls. The [unified instance](../README.md#unified-local-instance) enables the pilot for new Telegram drafts and preserves earlier report workflows. Use disposable PostgreSQL and fixture providers for automated checks. See the [batch results](PROGRESS.md#batch-3-verification).

Batch 4 added the pilot media, resolution, citizen website, and duplicate slices below. The 2026-12-10 recheck verified role-specific sign-in and staff creation, custom category intake, Start review, and real Telegram request/reply on the unified instance. Use the [SRS verification matrix](UNIFIED_SRS_VERIFICATION.md) for the other live checks, scope gaps and requirements assigned to later phases. P10 remained paused for the recheck.

| Phase | Dependencies and acceptance |
| --- | --- |
| P1. Staff identity and authorization | The live Admin and Employee sign-ins, audited Employee creation/deactivation, scoped Roads queue and access denial passed on 8000. Keep the pilot API and UI scope, complete permission matrix and hosted session checks open. FR-40, FR-45, Table 3.1, N-08. |
| P2. Categories and targets | The Admin created Roads QA, mapped it to Roads and set a 24-hour review target. Its real Telegram submission reached the correct staff queue. See fixtures for inactive intake, foreign mappings, target validation and retained references. FR-5, FR-46–47, FR-50. |
| P3. Citizen identity and draft recovery | Complete the citizen account, permissions, and menu work alongside the persisted draft slice. Verify expiry, cancellation confirmation, replay, and resume after restart. Connect My Reports and Q&A in P9 and P14. FR-2–4, FR-13, FR-16–17, E2E-6, N-06. |
| P4. Notification delivery | The real QA receipt, in-review update, staff question, and reply acknowledgement have successful Telegram delivery evidence on 8000. Retry, dead letters and history passed on disposable PostgreSQL. Controlled live recovery and representative delivery targets remain open. FR-32–36, E2E-20. |
| P5. Submission, review, and information requests | Live Start review, staff request, waiting queue, owner reply with Audit, and the resumed deadline passed on 8000. Acceptance, rejection, Admin reopening, and no-response closure have fixture evidence. Resolve Employee request authority between Tables 3.1 and 5.2 and automatic review on Head queue entry. FR-15, FR-18–20, FR-23–25, FR-29, FR-31, E2E-5/21. |
| P6. Private media and intake | JPEG, PNG, and WebP validation, configurable size, separate photo jobs, and expiring staff-scoped links passed automated checks. Verify the real Telegram formats, ASR edit and fallback, and protected browser links. Complete the dedicated private object bucket and approved original-audio retention policy. FR-9 and FR-41, E2E-1–3. |
| P7. Location and clarification | Verify pin and written paths, one location clarification, up to two deterministic detail questions, and owner correction of reports waiting outside the active queue. Expand detail detection with Citizen Assistant policy if required. FR-10, FR-14, FR-18, E2E-4. |
| P8A. Assignments and work start | Verify acceptance without assignment, same-department assignment, reasoned reassignment with preserved or audited reset targets, scoped work start, and denied colleague or foreign-department access. FR-21–22, FR-40–41, E2E-8–9, N-01–03. |
| P8B. Resolution and closure | Scoped resolution notes and photos, Head/Admin verification and return to work, typed closure, internal notes, and reasoned reopening passed automated checks. Verify the real browser and Telegram lifecycle, including notification delivery and required before/after evidence. FR-19–20, FR-26–28, FR-41, E2E-10–11. |
| P9. Citizen tracking | The Telegram menu, HTTPS single-use links, own reports and public history, feedback, and reopening passed automated checks. Verify real link delivery, sign-in, and ownership with allowlisted test chats on the unified tunnel. FR-2–3, FR-28, FR-37–39, E2E-7/11, N-04/05/07/12. |
| P10. AI jobs and re-analysis | Evidence, priority, and duplicate stages checkpoint to the existing AI job payload with typed results, provider metadata and lease checks. Successful stages survive retry. Head/Admin can request a new version and prior staff decisions remain visible. Close remaining multimedia provenance and live outage drills. FR-59–62, E2E-12–13, NFR-9. |
| P11. Advisory triage | Pilot triage considers observations from all submitted photos, retaining each source. The same-incident priority rule and staff approval still apply. Clear Roads/Water mismatches are advisory. Pending and confirmed Critical escalation is scoped to Head/Admin, with the confirmation enforced server-side. Full category coverage, municipal feature settings and remaining live paths are open. FR-41–44, FR-48–50, FR-63–64. |
| P12. Pilot duplicates | The configurable 90-day and 150-metre search, related departments, written locations and typed closure work with existing jobs. Pilot semantic matching retries independently and keeps lexical candidates when the model fails. Search and review share eligibility checks. Durable model-versioned embeddings and exact municipal input reuse in knowledge ingestion passed locally. Confirm municipal matching policy and run the live match, recurrence and closure notice after an approved rollout. FR-19 and FR-30, E2E-14/22. |
| P13. Municipal Knowledge Base | Administrator upload, quarantine, version scopes, durable parse/chunk/embed/index, review, activation, re-index and deletion pass on disposable pgvector PostgreSQL. Rehearse approval and rollout of `0022`–`0023`, test with approved municipal sources, and measure representative Arabic extraction and retrieval at pilot volume. FR-55–57, N-09, §8.10.1–2 and §8.10.5–6. |
| P14. Scoped retrieval and citizen Q&A | Staff policy search and Telegram Q&A use active-version hybrid retrieval, cited excerpts and conservative abstention. Public queries and source links exclude internal content. Verify live replies, citations and resume with approved sources after P13 is enabled. FR-3, FR-58, E2E-15–18, §8.10.3–4. |
| P15. Management views | Scoped workload, timing, compliance, reassignment, feedback, processing metrics and report exports are available. The staff map shows date-filtered pins and hotspots. The citizen map shows owned pins. Audit reads and CSV apply report or municipal scope. Confirm the live citizen map, approved street tiles, and remaining ASR/photo processing coverage as provenance becomes available. FR-40, FR-43–44, FR-51, §8.11.4, §8.12.1/§8.12.4, Proposal §2.3. |
| P16. Analytics Agent | Seven registered reporting tools, scoped read-only queries, dates and result limits, answer definitions, refusals, and audit pass on disposable PostgreSQL. Confirm the dedicated Supabase role, `ANALYTICS_DATABASE_URL`, and the live Admin/Head/Employee walkthrough before acceptance. FR-52–54, E2E-19, N-10–11. |
| P17. Operational readiness | Use the disposable capacity, scoped authorization, failure recovery and timed restore checks as local evidence. Check privacy-safe request and worker logs, read-only webhook diagnostics and Admin notification health on the unified app. Provider usage is live at `0024` and restricted to Administrators. Groq caps, cost estimates and embedding reuse passed isolated checks. Confirm a real usage entry and compare configured estimates with provider statements. Continue staff accessibility, core coverage, hosted backup and availability, and measure the notification target with a representative sample. NFR-1–18. |
| P18. Pilot acceptance and rollout | Run the release-candidate regression suite and migration rehearsal locally. Check every restricted action in the SRS matrix, including N-01 assignment denial and its audit entry. Complete exact-revision CI, hosted drills with approval, the as-built SRS, and mentor sign-off. SRS §15.6 and §16. |
