# Balagh handoff

Last updated 2026-12-18. See the [P17 Analytics and encrypted backup checks](PROGRESS.md#2026-12-18-p17-analytics-timing-and-encrypted-backup-runner), the [user acceptance closeout](PROGRESS.md#2026-12-18-user-acceptance-closeout), the [prepared backup activation instructions](DATABASE_RECOVERY.md#configure-the-prepared-runner-after-approval) and the [current SRS count](UNIFIED_SRS_VERIFICATION.md#current-srs-v35-requirement-count).

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Deployment is paused. All 64 FRs have meeting/accepted evidence. NFR-6 is verified on the current pilot. NFR-18 runner and encrypted disposable recovery passed, and actual schedule/storage/alert activation remains open. The current tally is 65 of 82 accepted, 17 NFRs and eight phases open. Resume P17 with [approved off-workstation backup configuration](DATABASE_RECOVERY.md#configure-the-prepared-runner-after-approval) when available, or independent remaining NFR verification. |
| Branch and schema | Local `main` at base `056b32719caedad0d34506b003170966fc483698`, tracking `origin/main`, retains the prior KB changes and current backup-tool changes. Backup-source fingerprint `db765695201e84d8acab7570a5a2c46df8e892b4da6836be70946873cb6b8bda` identifies the tested runner/workflow/tests. The unchanged live R1 images `e300902698b4` and `1ebda6594d26` passed the timing sample. Supabase remains `0029` with 15 reports. |
| Images and rollback | The prior approved images were preserved as `balagh:rollback-before-public-upload-retrieval` (`7cd08f4a2d5c`) and `balagh-worker:rollback-before-public-upload-retrieval` (`2215ed1e1042`). The historical tested release-check pair remains `8f12399bd560` and `e71c2e8f9279`. Keep rollback images until the new build is accepted; obtain approval before an online deployment. |
| Last automated verification | `BALAGH_RUN_CAPACITY=1` and `BALAGH_PROFILE_ANALYTICS=1`, then `python -B tests/run_disposable.py -rs` passed all 216 tests, zero skips/failures (214.95 s, one existing dependency warning). The five new backup runner fixtures passed. `tests/rehearse_scheduled_backup.py --api-image balagh:local --encrypted-remote` passed actual age encryption with S3 fixture transport and disposable PostgreSQL restoration. [Latest commands and results](PROGRESS.md#2026-12-18-p17-analytics-timing-and-encrypted-backup-runner) |
| P11 live retest | [BLG-000023](http://127.0.0.1:8000/staff/reports/23#triage) analysis 243 was a real positive Critical with policy/model evidence and explicit Head application. Independent Apply/Dismiss and stale 409 passed. The user confirmed the paired multi-photo FR-63 check. P11 local functional acceptance is complete. |
| First eligible task | P17 NFR-18. The standby runner [ops/backup_remote.py](../ops/backup_remote.py) and [gated workflow](../ops/backup-workflow.yml) are tested. The next operational step requires the private repository, approved R2 account/bucket, recovery owner/key, alert recipient and approval to provision the restricted Supabase backup login and enable the schedule. Follow the [activation instructions](DATABASE_RECOVERY.md#configure-the-prepared-runner-after-approval), then retrieve and restore a genuine off-workstation point in disposable PostgreSQL and verify actual alert and recovery times. Continue independent other NFRs when activation is blocked. |
| P16/P18 rollout | Live scoped staff jobs and restricted Analytics reader worked at `0029`. NFR-6 passed for all 12 API and 12 normal browser questions (p90 11.058/12.681 s, maximum 11.165/13.160 s, all 24 sent on first attempt). Existing Worker health remains enabled. Repeat timing only as part of final hosted rehearsal. |
| Open decisions and dependencies | Media storage/retention, SPA/API and data-model as-built contract, NFR-18 backup owner/schedule/storage, and mentor sign-off remain. Additional municipal publication and D3/P18 hosted rehearsal retain separate approval. User accepted the historical Unrecorded exception. |
| Running services and D3 | `balagh-api-1` serves `127.0.0.1:8000`, `balagh-worker-1` has no published port, and `balagh-tunnel-1` supplies HTTPS. Local health and current image IDs passed read-back. The approved webhook remains, and genuine Q&A jobs 318–321 all delivered. Original reports were preserved and BLG-000024/000025 were added by the tester. [Latest verification](PROGRESS.md#2026-12-18-user-acceptance-closeout) |
| P14 rollout checkpoint | Use `JENIN_ADMIN_USERNAME` and `JENIN_ADMIN_PASSWORD` from `.env` at [Knowledge Base](http://127.0.0.1:8000/staff/knowledge). `JENIN_RAG_ENABLED=true` and the read-only corpus mount `knowledge_base/jenin/approved-pilot` remain. [Document 1 v2](http://127.0.0.1:8000/staff/knowledge/1/versions/2) and [document 10 v1](http://127.0.0.1:8000/staff/knowledge/10/versions/1) were cited by actual Telegram jobs 319 and 318. Cactus and Internal Orchid jobs 320/321 abstained. Synthetic Internal doc 12 was deactivated after the confirmed test, retains its indexed version and public source 99 is 404. Doc 14 has zero active versions. Demo uploads remain excluded. Additional public publication and project board write access retain their prerequisites. |
| Backups and retired data | The restored pre-`0029` archive is `.balagh-backups/supabase-before-0029-20261214T185215Z/balagh.dump`. Its protected manifest records the UTC point and SHA-256. The new encrypted S3 fixture rehearsal restored the report/exact JPEG/audit with a restricted read-only backup identity, 23-hour RPO and 2.047-second isolated recovery. Stale and corrupt copies were denied. Actual off-workstation activation and any live restore remain pending separate approval. |
| Preview and current fixtures | The retired `balagh-review-69c0e36f` volume contains recoverable `0018` and `0013` databases. Keep it read-only and ask before importing. Six newly created QA staff accounts 32–37 are inactive. Category `qa_vfy_a8f116` is inactive, `qa_roads` evidence flag restored. BLG-000020 (duplicate primary) now Closed/Verified with resolution photos and delivery. BLG-000021 remains Closed/Duplicate linked. BLG-000023 official Critical via Head decision. BLG-000017 is Under review via system queue event 84. BLG-000019 returned Under review after synthetic rejection/reopening. Existing non-test reports and public documents were preserved. |
| Browser and Telegram check | Use the [result ledger](UNIFIED_SRS_VERIFICATION.md#2026-12-18-executed-pre-deployment-verification) and [guide](PRE_DEPLOYMENT_VERIFICATION.md) for recorded local evidence and future release rehearsals. The user accepted all previously outstanding FR groups. No local FR acceptance task remains. The voice adapter selects Arabic (`ar`), consistent with FR-7; record the user's English-audio observation as the Arabic ASR scope. |
| Relevant files | [Scheduled export](../backend/balagh/backup_database.py), [encrypted runner](../ops/backup_remote.py), [workflow template](../ops/backup-workflow.yml), [backup drill](../tests/rehearse_scheduled_backup.py), [backup runner tests](../tests/test_backup_remote.py), [Worker health](../backend/balagh/worker_health.py), [stop/restart drill](../tests/test_worker_health.py), [Analytics profile](../tests/test_analytics_latency.py) and [the approved Jenin manifest](../knowledge_base/jenin/approved-pilot/config/section_reviews.json). |

## Local startup after Docker stops

Open Docker Desktop and wait for the Linux engine to respond. From the repository root, start the existing containers against the existing Supabase configuration:

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml start --wait --wait-timeout 90 api worker
docker compose -f compose.yaml -f compose.supabase.yaml start --wait --wait-timeout 60 tunnel
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api python -m balagh webhook-status --check
```

The `start` commands reuse existing containers and their data. If Docker engine commands hang, inspect the Desktop engine connection and use the [recorded recovery](PROGRESS.md#2026-12-18-local-docker-and-telegram-recovery) to guide diagnosis. A restarted Quick Tunnel can get a different public hostname. Check the actual HTTPS endpoint and current `APP_BASE_URL`, then obtain approval before updating Telegram's webhook and reloading the local origin. Do not invoke migration or seed jobs for a routine restart.

## Remaining live FR checks

All 14 formerly pending FRs were explicitly accepted by the user on 2026-12-18. Their current results are in the [47-FR ledger](UNIFIED_SRS_VERIFICATION.md#2026-12-18-executed-pre-deployment-verification). The independent regression passed 211 tests on R1. The original [verification guide](PRE_DEPLOYMENT_VERIFICATION.md) retains the reusable walkthrough steps.

| User-confirmed group | Follow-up evidence |
| --- | --- |
| FR-3/4/9/58 | User confirmed combined intake, Q&A and draft handling. BLG-000024 is Voice with three photos. Exact Q&A jobs 318–321 were actually sent, citing chunks 89 and 2 and then abstaining twice. Synthetic Internal document 12 was deactivated after the confirmed test. |
| FR-10/14 | BLG-000025, two description and one location clarification prompts reported. Live draft count is two, with Needs information→Submitted after the genuine location reply and a written location. |
| FR-19/28 | User confirmed the Employee question/reopening walkthrough. BLG-000025's actual formal reply, work/resolution and owner reopening request are recorded. Approve/decline and the independent Employee answer branches have passing fixtures. |
| FR-37–39 | User accepted the citizen website, prior actual exchange and passing replay/ownership/privacy/feedback fixtures. |
| FR-63 | User confirmed multi-photo evidence grounding, with the previously passing F03/F17 and per-photo evidence tests. |
| FR-30 | User confirmed recurrence, with previous duplicate relationship/closure/delivery and the passing isolated recurrence test. |
| FR-18 | User accepted the four historical Unrecorded methods (11–14) and the current Text/Voice behavior. |

The follow-up read-back did not independently show a new completed reopening decision, saved feedback entry, assigned Employee answer, or specific new paired/recurrence report reference. These groups have the user's explicit acceptance and their passing automated evidence. The ledger records the difference. No local FR is awaiting user confirmation. Retain the final end-to-end smoke for hosted acceptance.

## Release smoke on port 8000

This is the reusable integrated smoke for the release rehearsal. The user has accepted the corresponding local FRs. Retain the hosted acceptance gate and obtain approval before deployment.

1. In the existing private `@balagh_bot_bot` chat, send `/start`, choose **إرسال بلاغ جديد**, and select Roads. Record a short voice note saying `اختبار فقط: توجد حفرة صغيرة بجانب البوابة الشمالية لمدرسة الأرز.` Check or correct the transcript, add one synthetic JPEG, tap **تم**, send a test pin and confirm. Expect one `BLG-…` receipt. Open that reference from [Report queue](http://127.0.0.1:8000/staff) as Pilot Admin. The page should show the confirmed description, a pin and its own photo. ASR and vision provenance should be visible after processing.
2. As Pilot Admin, click **Start review**, then **Report action → Request information**. Ask `Which gate?` Expect **Waiting for information** and a real bot message. In the same chat, copy the bot's `/reply` command with its reference and request number, then add `The north gate`. Expect **Submitted** and the answer in **Audit**. Start review again, choose **Accept report** with **Roads**, then use **Work assignment → Save assignment** to assign an active Roads Employee with the reason `Release smoke field check`. Acceptance and assignment should be separate audit events.
3. Sign in as that Roads Employee through [Staff login](http://127.0.0.1:8000/staff/login). Open the assigned report, click **Start work**, then **Mark resolved** with the summary `TEST ONLY: pothole patched`. For a category that requires evidence, attach synthetic before and after photos. Expect **Resolved**. As Roads Head or Pilot Admin, open the report from the [verification queue](http://127.0.0.1:8000/staff?verification=true), choose **Report action → Verify and close**, and enter `Synthetic repair verified`. Expect **Closed**, an audit event, and a Telegram status message. As Pilot Admin, verify **Sent** in [Notifications](http://127.0.0.1:8000/staff/notifications) for the same reference.
4. Choose **فتح الموقع** in the bot and promptly open the new link. Expect the same owned reference and public status. Open the same sign-in link in an incognito window and expect a fresh link prompt. If a second allowlisted citizen is available, opening the first citizen's report detail path in that separate session should return 404. Open the report photo while signed in as authorized staff. Retry the same photo URL as a signed-out guest and expect 401, or as unrelated department staff and expect 404. Keep the sign-in link and the signed staff attachment URL private.
5. In the same bot, send `/start`, tap **اسأل البلدية** and use the four exact questions in [FR-58](PRE_DEPLOYMENT_VERIFICATION.md#fr-58--supported-source-citation-and-safe-abstention). Verify both citations and both abstentions. The current pilot user confirmation and actual Telegram deliveries 318–321 passed. The repeat test belongs to the final release rehearsal.

Open [Notifications](http://127.0.0.1:8000/staff/notifications) as Pilot Admin and check **Worker responding** and the overdue job age. The existing enabled setting and live check-in have been read back on the rebuilt app. NFR-6 passed the current pilot timings for the four representative questions in the [Analytics profile](../tests/test_analytics_latency.py). Repeat the same representative sample on the approved hosted environment during final release rehearsal.

## What I need from you for the next phase

**P17 operational readiness, followed by P18 release acceptance.** Nothing needed from you to start independent remaining NFR verification. NFR-6 is verified and NFR-18 is prepared and rehearsed locally. Live recurring activation and the operational restore drill require the specific owner, accounts, private credentials and approval below. Deployment remains paused.

| Item or decision | What it unlocks | When needed |
| --- | --- | --- |
| Approve private GitHub runner repository/owner, R2 Standard bucket/account/location, 02:17/14:17 UTC schedule, 14-day retention, primary/alternate recovery-key custody and alert recipient | NFR-18 off-workstation schedule. Set the exact [GitHub secrets and enable variable](DATABASE_RECOVERY.md#configure-the-prepared-runner-after-approval) privately. | Required only for live activation and recovery, not for completed runner implementation. |
| Approve provisioning the dedicated Supabase backup SELECT-only login and enabling the workflow after the bucket/monitor/recipient are configured | Genuine verified daily recovery copies and the operational RPO/RTO and missed-run/failure alert checks. | Separate live activation approval |
| Remaining Worker/notification health and hosted timing or availability evidence | NFR-10/11/15 and final hosted acceptance. | Later live verification and hosted rehearsal |
| Hosting target and separate deployment approval, plus separate approval for any webhook change | D3 hosted rehearsal and P18 deployment. | Final rollout |

Other later prerequisites retained from the broader roadmap.

| Item or decision | What it unlocks | When needed |
| --- | --- | --- |
| Use the Jenin-scoped Administrator to upload and approve any intended documents currently in the separate Demo municipality | Makes those additional documents eligible for the configured Jenin bot without crossing tenant boundaries | Additional publication, when needed |
| Approve each additional section against its source | Expands the public Jenin catalogue beyond the single reviewed section | P14 later publication |
| Authenticated GitHub Projects access and the existing board link | Creates or links the requested Jenin tracking card | Project tracking |
| An approved street-tile URL and attribution for `MAP_TILE_URL` and `MAP_TILE_ATTRIBUTION` | P15 street basemap verification | Live basemap testing |
| Pilot staff for keyboard and accessibility review and a representative allowlisted notification sample | P17 usability review and the SRS reachable-user delivery target | Live testing |
| Intended Groq daily/monthly caps and contracted model rates | P17 cap enforcement and cost estimates for the active usage page | Configuration |
| Approve the private media storage and original-voice retention policy | P6 media rollout and historical retention design | Needed before implementing the chosen storage and retention policy |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Preserve the working tree. When the user approves sharing it, commit the code and matching notes on the same branch and push to the shared remote.
3. On the next device, check the branch, read [AGENTS.md](../AGENTS.md) and [PROGRESS.md](PROGRESS.md), and continue from the first executable task above.
