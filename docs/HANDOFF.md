# Balagh handoff

Last updated 2026-12-20. See [local UI refresh](PROGRESS.md#2026-12-20-local-ui-refresh), [Windows patch verification](PROGRESS.md#2026-12-18-windows-patch-verification), [P17 timing and backup](PROGRESS.md#2026-12-18-p17-analytics-timing-and-encrypted-backup-runner), [backup activation instructions](DATABASE_RECOVERY.md#configure-the-prepared-runner-after-approval) and [current SRS count](UNIFIED_SRS_VERIFICATION.md#current-srs-v35-requirement-count).

## Latest checkpoint — locally verified UI candidate (2026-12-20)

- Branch `main`, base `2c7291f2d87aab86cbfca7b9de306e52f35fd34a`; current frontend and documentation edits are uncommitted. UI changes are in [shared staff stylesheet](../frontend/balagh_ui/static/staff.css), [staff base](../frontend/balagh_ui/templates/base.html), [mobile menu](../frontend/balagh_ui/static/workspace-menu.js), [queue](../frontend/balagh_ui/templates/queue.html), [report](../frontend/balagh_ui/templates/report.html), [audit](../frontend/balagh_ui/templates/audit_log.html), [notifications](../frontend/balagh_ui/templates/notifications.html), management/knowledge/map templates and citizen templates. No backend or schema change; no new feature setting.
- Isolated HTTPS preview on local port 8000 with disposable synthetic PostgreSQL passed the Admin, Head, Employee and citizen responsive browser and action walkthroughs. Full regression 220/220 and final focused regression 27/27 passed, with exact commands and results in [Progress](PROGRESS.md#2026-12-20-local-ui-refresh). No live Telegram checks were performed for this visual batch. Preview retired and only the required local Worker remained running. Render, Supabase and existing webhook were untouched; the local port is no longer serving the temporary preview.
- **Next task:** obtain approval for publishing the UI candidate, or continue the previously recorded P18 hosted acceptance and P17 operational checks independently. For UI rollout, review and commit the existing diff, push only after approval, deploy the tested revision on Render and repeat normal hosted role/sign-in and report action smoke while keeping the local Worker aligned. No migration or webhook change required by the UI.

### What I need from you for the next phase

Nothing needed from you to start the next phase of independent verification. Approval to publish the local UI changes to GitHub and deploy on Render is needed only for rollout. The user-reported Render public-access flag activation still requires the existing fresh private-chat and hosted ownership smoke. Retain all previously documented operational and release acceptance prerequisites below.

## Public Telegram access rollout checkpoint (2026-12-19)

Approved public access code committed and pushed as a2cd37ca72acd65f8ed10b702895d4b3f4261f93. Local Docker Worker rebuilt to image d2f5f10be879, local .env TELEGRAM_PUBLIC_ACCESS_ENABLED=true, matching web.py hash and fresh heartbeat. Keep old Worker rollback tag. Render was awakened after historical HTTP 502; Telegram queued updates drained and menu job 438 was delivered to original pilot chat. Current webhook matches Render, pending zero; Supabase 0029 preserved. [Progress](PROGRESS.md#2026-12-19-public-access-pushed-and-local-worker-aligned).

**Next task:** user must set TELEGRAM_PUBLIC_ACCESS_ENABLED=true in Render Environment and deploy a2cd37c. Verify healthy hosted API and a new friend's private /start, synthetic report, isolated own-report list and citizen website. Existing user menu passed. New-citizen live access awaits Render activation. No new migration or webhook change is needed. Revert flag false on Render if necessary.

## Current hosted checkpoint (2026-12-19)

Render Free serves the [API/frontend](https://balagh-kh1c.onrender.com/staff) from main commit 7afb384. Local Docker Worker cdf2f9299b62 uses the same Render APP_BASE_URL and Supabase schema 0029. Existing bot webhook matches Render. New BLG-000026 is visible on hosted report page, Submitted with Triage suggestions. Receipt job 436 and triage job 437 Sent first attempt, actual receipt confirmed. The original 15 reports plus new report are preserved, all 383 jobs Sent and zero pending/error. Old local API and tunnel stopped, Worker and model volume retained. [Live cutover evidence](PROGRESS.md#2026-12-19-render-hybrid-cutover-verified).

**Next task:** P18 hosted hybrid smoke with actual voice/photos, staff question/reply, assignment/closure/delivery, citizen sign-in/ownership/feedback and approved Jenin citation. P17 NFR-18 recurring backup still requires owner/storage/runner/alert decisions and approval. Other NFR and final sign-off remain. Keep Worker running while bot is used; Render Free may sleep after inactivity. Keep the API and Worker versions aligned. New hosted migration or webhook change requires separate approval. Earlier local checkpoint below is historical.

## Where to resume

| Item | Current checkpoint |
| --- | --- |
| Phase and task | Deployment paused. FR-38 passed live feedback retest. All 64 FRs and NFR-6 have meeting evidence. NFR-18 encrypted recovery passed; daily activation remains open. 65 of 82 accepted, 17 NFRs and eight phases open. |
| Branch and schema | Local `main` base `bf6076a7ce5bbe599cdf1c16a5799f2c9536c648`, tracking `origin/main`, with applied patch and verification records uncommitted. Patch SHA-256 `618d3d7fa05356ee00555e93d05fc342f807e02eb1a29aa48e3e85851101538d`. Supabase `0029`, 15 reports. Prior tested backup-source fingerprint `db765695201e84d8acab7570a5a2c46df8e892b4da6836be70946873cb6b8bda`. |
| Images and rollback | Current API `ce318dc979d392e63933c3838ca97834d9eec8567052118f241967c550ecf211`, Worker `757d72b1657712fba202accad1e6e8e6df47ea10a7bfd7c91babc1909672f40f`. Prior R1 `e300902698b4` / `1ebda6594d26` preserved as `balagh:rollback-before-predeployment-patch` and `balagh-worker:rollback-before-predeployment-patch`. Earlier rollback tags retained. |
| Last automated verification | Targeted 26 passed. Full `BALAGH_RUN_CAPACITY=1 BALAGH_PROFILE_ANALYTICS=1 python -B tests/run_disposable.py -rs` passed 218, zero failures/skips (399.63 s, one warning). Separate native Chromium HTTPS fixture passed one. Ruff, Compose and Git checks passed. [Windows results](PROGRESS.md#2026-12-18-windows-patch-verification). Prior encrypted backup restore remains recorded. |
| P11 live retest | [BLG-000023](http://127.0.0.1:8000/staff/reports/23#triage) analysis 243 was a real positive Critical with policy/model evidence and explicit Head application. Independent Apply/Dismiss and stale 409 passed. The user confirmed the paired multi-photo FR-63 check. P11 local functional acceptance is complete. |
| First eligible task | P17 NFR-18. [Standby encrypted runner and workflow](DATABASE_RECOVERY.md#configure-the-prepared-runner-after-approval) ready. Pending private runner repository, approved R2 bucket/account, recovery owner/key, alert recipient, scoped live backup login and activation approval. Independent NFR checks can proceed. Deployment remains paused. |
| P16/P18 rollout | Live scoped staff jobs and restricted Analytics reader worked at `0029`. NFR-6 passed for all 12 API and 12 normal browser questions (p90 11.058/12.681 s, maximum 11.165/13.160 s, all 24 sent on first attempt). Existing Worker health remains enabled. Repeat timing only as part of final hosted rehearsal. |
| Open decisions and dependencies | Media storage/retention, SPA/API and data-model as-built contract, NFR-18 backup owner/schedule/storage, and mentor sign-off remain. Additional municipal publication and D3/P18 hosted rehearsal retain separate approval. User accepted the historical Unrecorded exception. |
| Running services and D3 | `balagh-api-1` serves `127.0.0.1:8000`; `balagh-worker-1` has no published port. Both rebuilt and read same `0029` database and 15 reports. Original `balagh-tunnel-1` preserved; local/HTTPS health 200, webhook matched with zero pending/no error. |
| P14 rollout checkpoint | Use `JENIN_ADMIN_USERNAME` and `JENIN_ADMIN_PASSWORD` from `.env` at [Knowledge Base](http://127.0.0.1:8000/staff/knowledge). `JENIN_RAG_ENABLED=true` and the read-only corpus mount `knowledge_base/jenin/approved-pilot` remain. [Document 1 v2](http://127.0.0.1:8000/staff/knowledge/1/versions/2) and [document 10 v1](http://127.0.0.1:8000/staff/knowledge/10/versions/1) were cited by actual Telegram jobs 319 and 318. Cactus and Internal Orchid jobs 320/321 abstained. Synthetic Internal doc 12 was deactivated after the confirmed test, retains its indexed version and public source 99 is 404. Doc 14 has zero active versions. Demo uploads remain excluded. Additional public publication and project board write access retain their prerequisites. |
| Backups and retired data | The restored pre-`0029` archive is `.balagh-backups/supabase-before-0029-20261214T185215Z/balagh.dump`. Its protected manifest records the UTC point and SHA-256. The new encrypted S3 fixture rehearsal restored the report/exact JPEG/audit with a restricted read-only backup identity, 23-hour RPO and 2.047-second isolated recovery. Stale and corrupt copies were denied. Actual off-workstation activation and any live restore remain pending separate approval. |
| Preview and current fixtures | The retired `balagh-review-69c0e36f` volume contains recoverable `0018` and `0013` databases. Keep it read-only and ask before importing. Six newly created QA staff accounts 32–37 are inactive. Category `qa_vfy_a8f116` is inactive, `qa_roads` evidence flag restored. BLG-000020 (duplicate primary) now Closed/Verified with resolution photos and delivery. BLG-000021 remains Closed/Duplicate linked. BLG-000023 official Critical via Head decision. BLG-000017 is Under review via system queue event 84. BLG-000019 returned Under review after synthetic rejection/reopening. Existing non-test reports and public documents were preserved. |
| Browser and Telegram check | BLG-000018 saved 4/5 after native HTTPS fix and live 303/200. Jenin Admin FAQ job 413 cited 89, unsupported 414 abstained. Fresh Telegram job 418 Sent with real receipt and citation 89; client visual appearance not independently observed. Map outage/retry and pins passed; actual tile URL unresolved `approved-provider.example`. Approved URL and attribution still needed. |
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

The subsequent real browser 403 was fixed by the applied patch. Disposable native HTTPS and actual BLG-000018 feedback passed, including persisted 4/5 and 303/200 redirect. FR-38 accepted. Retain final end-to-end smoke for hosted acceptance.

## Release smoke on port 8000

This is the reusable integrated smoke for the release rehearsal. The user has accepted the corresponding local FRs. Retain the hosted acceptance gate and obtain approval before deployment.

1. In the existing private `@balagh_bot_bot` chat, send `/start`, choose **إرسال بلاغ جديد**, and select Roads. Record a short voice note saying `اختبار فقط: توجد حفرة صغيرة بجانب البوابة الشمالية لمدرسة الأرز.` Check or correct the transcript, add one synthetic JPEG, tap **تم**, send a test pin and confirm. Expect one `BLG-…` receipt. Open that reference from [Report queue](http://127.0.0.1:8000/staff) as Pilot Admin. The page should show the confirmed description, a pin and its own photo. ASR and vision provenance should be visible after processing.
2. As Pilot Admin, click **Start review**, then **Report action → Request information**. Ask `Which gate?` Expect **Waiting for information** and a real bot message. In the same chat, copy the bot's `/reply` command with its reference and request number, then add `The north gate`. Expect **Submitted** and the answer in **Audit**. Start review again, choose **Accept report** with **Roads**, then use **Work assignment → Save assignment** to assign an active Roads Employee with the reason `Release smoke field check`. Acceptance and assignment should be separate audit events.
3. Sign in as that Roads Employee through [Staff login](http://127.0.0.1:8000/staff/login). Open the assigned report, click **Start work**, then **Mark resolved** with the summary `TEST ONLY: pothole patched`. For a category that requires evidence, attach synthetic before and after photos. Expect **Resolved**. As Roads Head or Pilot Admin, open the report from the [verification queue](http://127.0.0.1:8000/staff?verification=true), choose **Report action → Verify and close**, and enter `Synthetic repair verified`. Expect **Closed**, an audit event, and a Telegram status message. As Pilot Admin, verify **Sent** in [Notifications](http://127.0.0.1:8000/staff/notifications) for the same reference.
4. Choose **فتح الموقع** in the bot and promptly open the new link. Expect the same owned reference and public status. Open the same sign-in link in an incognito window and expect a fresh link prompt. If a second allowlisted citizen is available, opening the first citizen's report detail path in that separate session should return 404. Open the report photo while signed in as authorized staff. Retry the same photo URL as a signed-out guest and expect 401, or as unrelated department staff and expect 404. Keep the sign-in link and the signed staff attachment URL private.
5. In the same bot, send `/start`, tap **اسأل البلدية** and use the four exact questions in [FR-58](PRE_DEPLOYMENT_VERIFICATION.md#fr-58--supported-source-citation-and-safe-abstention). Verify both citations and both abstentions. The current pilot user confirmation and actual Telegram deliveries 318–321 passed. The repeat test belongs to the final release rehearsal.

Open [Notifications](http://127.0.0.1:8000/staff/notifications) as Pilot Admin and check **Worker responding** and the overdue job age. The existing enabled setting and live check-in have been read back on the rebuilt app. NFR-6 passed the current pilot timings for the four representative questions in the [Analytics profile](../tests/test_analytics_latency.py). Repeat the same representative sample on the approved hosted environment during final release rehearsal.

## What I need from you for the next phase

**P17 operational readiness, then P18 release acceptance.** Nothing needed from you to start the next phase of independent NFR verification. FR-38 passed. Recurring backup activation, approved real tile provider and final hosted acceptance retain their prerequisites below.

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
| An approved street-tile URL and attribution for `MAP_TILE_URL` and `MAP_TILE_ATTRIBUTION` | Replaces unresolved placeholder `approved-provider.example` for real street imagery. Browser retry and pins verified. | Later live basemap testing |
| Pilot staff for keyboard and accessibility review and a representative allowlisted notification sample | P17 usability review and the SRS reachable-user delivery target | Live testing |
| Intended Groq daily/monthly caps and contracted model rates | P17 cap enforcement and cost estimates for the active usage page | Configuration |
| Approve the private media storage and original-voice retention policy | P6 media rollout and historical retention design | Needed before implementing the chosen storage and retention policy |

## Before switching devices or agents

1. Update this checkpoint with the first unfinished action, repo relative paths, the next test command, and any missing setup or credentials. Record credential names only.
2. Preserve the working tree. When the user approves sharing it, commit the code and matching notes on the same branch and push to the shared remote.
3. On the next device, check the branch, read [AGENTS.md](../AGENTS.md) and [PROGRESS.md](PROGRESS.md), and continue from the first executable task above.
