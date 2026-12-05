# Balagh project context

Balagh is the Cellula Technologies graduation project for Nafe and Mohammad. Its core task is to turn a Palestinian Arabic municipal report, an optional photo, and a location pin into an evidence-based triage brief a municipal staff member can review.

## Demo scope and success

The ten-working-day [roadmap](ROADMAP.md) defines the graduation demo. The Balagh Proposal and SRS v3.5 describe the broader municipal pilot. Use the roadmap's milestones and acceptance checks when reporting the demo scope to the mentor.

- One demo municipality handles roads and water reports from a dedicated Telegram bot. A citizen confirms a text description or a corrected voice transcript, shares a pin for the issue, optionally attaches a photo, and receives a reference. A missing or invalid pin keeps the draft open.
- New reports enter the department that matches the confirmed category. The designated reviewer can filter the queue by Roads or Water, find unassigned reports, and correct the routing. The staff screen shows the initial assignment and any reviewer correction in the audit history.
- The same reviewer can accept, edit, or dismiss evidence-backed routing and priority suggestions and record whether a possible duplicate is the same incident. The duplicate decision preserves both reports and their workflow states.
- Staged comparisons explain what photo observations and embeddings add on the demo cases. The deployed flow uses live Telegram, the selected AI providers, and the same staff screen.
- Written-location intake, full assignment and resolution, citizen status notifications beyond the receipt, citizen tracking, public municipal Q&A, maps, exports, and management analytics are follow-on work.

## Proposed architecture

| Component | Responsibility |
| --- | --- |
| Telegram bot | Guided intake, transcript and summary confirmation, issue pin, and report reference. |
| FastAPI and PostgreSQL | Validate intake, persist drafts, reports and jobs, and enforce reviewer permissions. Serve the minimal staff view from the same app. |
| Provider adapters | Replaceable speech, vision, language, and embedding adapters with deterministic fakes for tests. |
| Background worker | Deliver receipts, transcribe draft voice notes, and run optional analysis on submitted reports using durable jobs. |
| LangGraph triage workflow | Extract observations, look up applicable policies before suggesting priority, and return structured suggestions with evidence and uncertainty. |
| Policy retrieval and duplicate search | Seed versioned demo rules and reuse the intake category-to-department mapping. Rank eligible nearby reports using lexical and location signals, with multilingual embeddings as an optional addition. |
| Delivery | Use the same Docker image for the API and worker, with CI and an HTTPS staging test in Phase 1. See [deployment options](ROADMAP.md#deployment-options). |

## Decisions to preserve

- Use a dedicated bot per demo database and accept Telegram updates from allowlisted private test chats. Use the Telegram update ID for delivery replays and a unique nonce per draft for report creation. Confirm the current draft version. Save the report, its initial audit record, draft completion, and job records for the receipt and enabled analysis in one transaction. Execute jobs after commit. Key each notification by its specific event so different events of the same type can both be delivered.
- Store the citizen's confirmed text and pin separately from photo observations and AI suggestions. Voice confirmation happens in the draft. A failed or stale transcript must leave the text path available. A post-submission processing failure leaves the report and manual review available.
- For the demo, use Groq speech and vision adapters with one credential. Keep one validated Telegram JPEG of up to 2 MiB per report in private PostgreSQL storage. The worker saves the photo before calling vision and the API checks reviewer scope on every photo request. Keep the confirmed description even if the photo cannot be downloaded or analyzed.
- During confirmation, match the selected category to the municipality's department code and record the initial assignment with the report. A report with no matching department enters the queue as unassigned.
- Enforce municipality and reviewer scope on the server for queue, detail, media, and decision actions. Record who changed the official fields, the previous and new values, and the related suggestion when applicable. Reject decisions against stale report or suggestion versions.
- Use configured department IDs and validate evidence and policy references on the server. A priority recommendation must match the conditions of a current, versioned rule and cite the supporting report evidence. Flag missing or conflicting evidence for manual review.
- Use synthetic reports, staged media, and clearly marked sample policies. Keep media private and secrets out of Git. Separate automated fixture results from live checks and report measurements as observations on the staged cases.

See [ROADMAP.md](ROADMAP.md) for implementation and verification, [PROGRESS.md](PROGRESS.md) for the current phase, and [HANDOFF.md](HANDOFF.md) when resuming.
