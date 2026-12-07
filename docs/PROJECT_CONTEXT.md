# Balagh project context

Balagh is the Cellula Technologies graduation project for Nafe and Mohammad. Its core task is to turn a Palestinian Arabic municipal report, an optional photo, and a location pin into an evidence-based triage brief a municipal staff member can review.

## Demo scope and success

The ten-working-day [roadmap](ROADMAP.md) defines the graduation demo. The Balagh Proposal and SRS v3.5 describe the broader municipal pilot. Use the roadmap's milestones and acceptance checks when reporting the demo scope to the mentor.

- One demo municipality handles roads and water reports from a dedicated Telegram bot. A citizen confirms a text description or a corrected voice transcript, shares a pin for the issue, optionally attaches a photo, and receives a reference. A missing or invalid pin keeps the draft open.
- New reports receive provisional placement based on the confirmed category and its municipal department mapping. Each category card lists active reports and shows separate Open and In progress counts. Authorized staff decide the official department while reports remain under their submitted category.
- Reviewers can change a report between Open, In progress, and Closed. Closed reports appear in History, with filters for closure date in UTC, category, and description. Reopening clears the current closure date and returns the report to the queue. Each transition records the reviewer, timestamp, and previous and new statuses. A workflow closure and a recorded repair have separate timestamps.
- The worker records routing and priority recommendations as pending. Authorized reviewers apply, manually edit, or dismiss them. Staff decide whether candidates are the same incident. Each demo duplicate decision preserves both reports and their workflow states.
- Staged comparisons explain what photo observations and embeddings add on the demo cases. The deployed flow uses live Telegram, the selected AI providers, and the same staff screen.
- Written-location intake, full assignment and resolution, citizen status notifications beyond the receipt, citizen tracking, public municipal Q&A, maps, exports, and management analytics are pilot work.

## Proposed architecture

| Component | Responsibility |
| --- | --- |
| Telegram bot | Guided intake, transcript and summary confirmation, issue pin, and report reference. |
| FastAPI and Supabase PostgreSQL | Validate intake, persist drafts, reports and jobs, and enforce reviewer permissions. Use a private Balagh schema for hosted data and local PostgreSQL for isolated development and tests. |
| Staff frontend | Render the queue and report views from Jinja templates and static assets in the [frontend package](../frontend/balagh_ui/). FastAPI packages and serves them together with the [backend](../backend/balagh/). |
| Provider adapters | Replaceable speech, vision, language, and embedding adapters with deterministic fakes for tests. |
| Background worker | Deliver receipts, transcribe draft voice notes, and run optional analysis on submitted reports using durable jobs. |
| LangGraph triage workflow | Extract observations, look up applicable policies before suggesting priority, and return structured suggestions with evidence and uncertainty. |
| Policy retrieval and duplicate search | Seed versioned demo rules and reuse the intake category-to-department mapping. Rank eligible nearby reports using lexical and location signals, with multilingual embeddings as an optional addition. |
| Delivery | Use the same Docker image for the API and worker, with CI and an HTTPS staging test in Phase 1. See [deployment options](ROADMAP.md#deployment-options). |

## Decisions to preserve

- Use a dedicated bot per demo database and accept Telegram updates from allowlisted private test chats. Use the Telegram update ID for delivery replays and a unique nonce per draft for report creation. Confirm the current draft version. Save the report, its initial audit record, draft completion, and job records for the receipt and enabled analysis in one transaction. Execute jobs after commit. Key each notification by its specific event so different events of the same type can both be delivered.
- Store the citizen's confirmed text and pin separately from photo observations and AI suggestions. Voice confirmation happens in the draft. A failed or stale transcript leaves the text path available. A post-submission processing failure leaves the report and manual review available. The default draft idle limit is 30 minutes and can be set with DRAFT_IDLE_MINUTES.
- For the demo, use Groq speech and vision adapters with one credential. Keep one validated Telegram JPEG of up to 2 MiB per report in private PostgreSQL storage. The worker saves the photo before calling vision and the API checks reviewer scope on every photo request. Keep the confirmed description even if the photo cannot be downloaded or analyzed.
- The triage workflow uses the same Groq credential to extract facts from numbered excerpts of the confirmed description and available photo observation. The worker records the most urgent supported recommendation from the [versioned demo priority policy](DEMO_PRIORITY_POLICY.md) and the policy snapshot. The review endpoint checks the current report, mapping, and policy before applying a staff decision. Earlier system approvals remain visible under their original attribution.
- Duplicate candidates use same-category reports from the past three days within 150 meters and with sufficiently similar text. A closure or recorded repair before the new report makes it a separate incident. The optional multilingual CPU model augments the lexical score and uses the same cutoff. The worker can rank by lexical similarity alone when the model is unavailable. Staff decide on same-incident links and dismissals.
- Phase 4 uses a fixed synthetic corpus with separate tuning and held-out cases. In D2, F17 and F03 exercise same-incident evidence for elevated priority. The regression tests use the published case inputs and keep the historical benchmark results available. See the [evaluation guide](../evals/README.md).
- During confirmation, persist the match to the municipality's department as the provisional route. A report with no matching department enters the queue as unassigned.
- Store staff session hashes server-side with expiry and revocation. Sign-out revokes the session, and protected requests check account activity. Track each Telegram message attempt, including expired claims and available Telegram message IDs, without duplicating the message body in the attempt record.
- Pilot staff access is municipal for Admins, departmental for Heads, and limited to assigned reports for Employees. Head and Employee queues show one card for their own department, including authorized reports whose submitted category differs. Heads can review provisionally routed reports in their own department. Keep the demo Reviewer role for the existing walkthrough.
- Key citizen accounts by validated numeric Telegram identity. My Reports returns citizen-safe references and statuses from the caller's own drafts. Keep the website session and grounded Q&A behind their pilot phases.
- Enqueue report status notices with the status event. An Admin retry grants a new attempt budget and retains all prior delivery outcomes and the actor who requested recovery.
- Enforce municipality and reviewer scope on the server for queue, detail, media, and decision actions. Record who changed the official fields, the previous and new values, and the related suggestion when applicable. Reject decisions against stale report or suggestion versions.
- Use configured department IDs and validate evidence and policy references on the server. A priority recommendation must match the conditions of a current, versioned rule and cite the supporting report evidence. Flag missing or conflicting evidence for manual review.
- Use synthetic reports, staged media, and clearly marked sample policies. Keep media private and secrets out of Git. Separate automated fixture results from live checks and report measurements as observations on the staged cases.

See [ROADMAP.md](ROADMAP.md) for implementation and verification, [PROGRESS.md](PROGRESS.md) for the current phase, and [HANDOFF.md](HANDOFF.md) when resuming.
