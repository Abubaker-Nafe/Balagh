# Balagh project context

Balagh is the Cellula Technologies graduation project for Nafe and Mohammad. Its core task is to turn a Palestinian Arabic municipal report, an optional photo, and a location pin into an evidence based triage brief a municipal staff member can review.

## Demo scope and success

- A citizen uses Telegram to submit a text report or record a voice note and confirm or correct the transcript. The first demo focuses on roads and water for one demo municipality.
- An authenticated reviewer sees the saved report, a separate photo observation when available, a suggested department and priority, supporting evidence and policy citations, and possible duplicates.
- The reviewer can accept, edit, or dismiss the suggestions. The record of the reviewer decision is visible after refresh.
- The team can show measured results for routing with and without photo evidence, and duplicate retrieval with and without embeddings.
- The team can run the flow on a deployed FastAPI backend with a worker and a staff screen.

## Proposed architecture

| Component | Responsibility |
| --- | --- |
| Telegram bot | Guided intake, transcript confirmation, location pin, and report reference. |
| FastAPI and PostgreSQL | Validate intake, persist reports and jobs, and enforce reviewer permissions. |
| Provider adapters | Transcribe speech during intake. Use replaceable adapters for speech, vision, language, and embeddings, with deterministic fakes for tests. |
| Background worker | Process saved reports through durable jobs for photo analysis and triage. |
| LangGraph triage workflow | Select relevant lookup tools, collect policy and duplicate evidence, and return structured suggestions with evidence and uncertainty. |
| Policy retrieval and duplicate search | Retrieve from a small versioned policy set. Combine location and lexical ranking with an optional multilingual embedding signal for duplicates. |
| Staff web screen | Review a report and record a human decision. |
| Delivery | Docker for reproducible runtime and CI for the automated suite. Use an HTTPS test deployment for the Telegram demo. |

## Decisions to preserve

- Capture the original report and the confirmed transcript separately from AI observations. A report with a usable pinned location can be saved through the text path when transcription is unavailable.
- Keep the submitted report available if optional AI processing fails. Store the job outcome and allow a retry without creating another report.
- Validate department IDs, priority values, and evidence references on the server. If no relevant policy supports a priority claim, return uncertainty and request staff review.
- Use mocked providers for automated gates and a small set of staged reports for live AI evaluation. Track the test cases, configurations, and observed results so a teammate can repeat the comparison.
- The ten working day implementation plan is a proposed demo scope based on the team discussion. The Balagh Proposal and SRS v3.5 describe the broader municipal platform. Citizen Q&A, full tracking portal, maps, exports, and management analytics are follow-on work in this plan.

See [ROADMAP.md](ROADMAP.md) for implementation and verification, [PROGRESS.md](PROGRESS.md) for the current phase, and [HANDOFF.md](HANDOFF.md) when resuming.
