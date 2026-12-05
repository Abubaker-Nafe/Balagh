# Balagh handoff

Last updated 2026-12-05. Keep the history of completed checks in [PROGRESS.md](PROGRESS.md).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Phase 2, required live walkthrough in [ROADMAP.md](ROADMAP.md#phase-2-voice-and-photo-intake). |
| Last completed work | Implemented Phase 2, upgraded local HTTPS staging to migration `0002`, and reloaded the worker with the Groq key. |
| Branch or revision | Phase 2 working tree on `main`, based on `074a7b0`. Check the branch and working tree when resuming. |
| Last verification | 13 multimedia tests and 31 total tests passed with fixtures. Both Groq models appeared as active and vision returned an observation for a synthetic JPEG. HTTPS health returned 200 and Telegram's webhook had no pending updates. See [PROGRESS.md](PROGRESS.md). |
| Blockers or unfinished changes | Live Phase 2 acceptance awaits a tester's staged voice note, photo, and pin in Telegram. Primary hosted staging access remains pending. |
| First action | Send a staged Palestinian Arabic voice note to the dedicated Telegram bot and follow the [voice and photo walkthrough](README.md#live-voice-and-photo-walkthrough). The worker and tunnel are running. |
| Relevant files | [Voice and photo walkthrough](README.md#live-voice-and-photo-walkthrough), [intake](balagh/intake.py), [media adapters](balagh/media.py), [worker](balagh/worker.py), and [multimedia tests](tests/test_multimedia.py). |
| Next verification | Compare the staged transcript and pin to the staff report. Verify the separate photo observation, protected media access, and text fallback with the ASR adapter forced to fail. Record outcomes before marking Phase 2 verified. |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Commit the code and matching planning notes on the same working branch. Push that branch to your shared remote when ready to switch devices.
3. On the next device, open the same branch and pull the latest committed work. Give the next assistant repo access or supply the relevant files. Ask it to read [AGENTS.md](AGENTS.md) and resume from this checkpoint after checking the code and [PROGRESS.md](PROGRESS.md).
