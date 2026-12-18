# Balagh pre-deployment verification

This guide covers all 47 functional requirements requested for the remaining manual verification. The expected behavior comes from SRS v3.5, Chapter 4 (printed pp. 13–18), the permission matrix (Table 3.1), the workflow matrix (Table 5.2), the Telegram state machine (Chapter 6), and the actual acceptance scenarios in Chapter 15. Use the current unified pilot at [port 8000](http://127.0.0.1:8000/staff) and the existing private `@balagh_bot_bot` chat. The [verification ledger](UNIFIED_SRS_VERIFICATION.md) tracks formal acceptance separately from these individual walkthroughs.

Use synthetic reports and notes. Record each test's date, role, reference, observed result and Pass/Fail/Pending. A passing fixture test is local automated evidence. A real Telegram or browser walkthrough needs its own recorded result. Deployment, webhook changes, further hosted migrations and publication of additional municipal content retain their approval requirements.

The [2026-12-18 executed acceptance ledger](UNIFIED_SRS_VERIFICATION.md#2026-12-18-executed-pre-deployment-verification) records the result of every requirement on the current running release. All 211 final isolated tests passed. After the user's confirmation of the remaining 14 manual checks, the result is 47 Pass, 0 Fail and 0 Pending. Keep these scenarios for regression and the final hosted rehearsal. The [handoff](HANDOFF.md#where-to-resume) now prioritizes the remaining NFRs.

## Before starting

1. Open [Staff login](http://127.0.0.1:8000/staff/login) using `PILOT_ADMIN_USERNAME` and `PILOT_ADMIN_PASSWORD` from the ignored `.env`. Confirm the **Administrator** label. Use a separate browser profile or sign out between roles.
2. Reuse active Roads Head and Roads Employee test accounts if available. Otherwise, as Pilot Admin open [Staff accounts](http://127.0.0.1:8000/staff/accounts), create one Roads **Head** and two Roads **Employee** accounts with unique test usernames and passwords of at least 12 characters. Call these H, E1 and E2 below. Keep their passwords private. A Water Employee is optional. The normal demo Reviewer is a different role and is unsuitable for the pilot permission checks.
3. Use [Categories](http://127.0.0.1:8000/staff/categories#add-category) to create a temporary category `qa_release` (or another unused valid code), staff label `QA Release`, Arabic label `اختبار التحقق`, default department Roads, review target 24 hours, resolution target 48 hours, **Require before and after photos for resolution** checked, and **Available in Telegram intake** checked. Reuse an existing dedicated QA category if it has the same settings. Leave the real categories enabled. Deactivate this QA category and any newly created staff accounts after their tests finish.
4. Use your existing allowlisted Telegram chat C. Start each fresh report with `/start` → **إرسال بلاغ جديد** and select the intended category. If an earlier draft is open, cancel it with confirmation or resume it when the scenario specifically tests recovery. Keep the exact receipt references and staff detail URLs below. Use a second already-approved test chat C2 for cross-citizen denial only if one exists; the isolated tests below cover that case otherwise.
5. For Knowledge Base tests, use `JENIN_ADMIN_USERNAME` and `JENIN_ADMIN_PASSWORD` from `.env` to enter [Knowledge Base](http://127.0.0.1:8000/staff/knowledge) in the Jenin municipality. The Pilot Admin account manages a separate Demo municipality. Check the municipality label on the page.

Suggested order. Set up FR-50 and the staff roles, then create A while checking FR-4/7/9/18 and B/C as needed. Walk A through review, assignment, work, resolution and citizen tracking, checking the relevant role, audit and notification requirements along the way. Use R, T and the duplicate pair for their separate decisions. Finish the KB, management and Analytics groups. The entries below deliberately refer back to the same reports so you do not need to create 47 separate reports.

If Telegram is unavailable, the following read-only commands check the existing stack. Keep using the browser and bot already configured for port 8000.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml ps
curl.exe --fail http://127.0.0.1:8000/health
docker compose -f compose.yaml -f compose.supabase.yaml exec -T api python -m balagh webhook-status --check
```

### Reusable synthetic reports

Create reports as you reach the relevant scenarios; avoid making them all at once.

| Name in this guide | Category and sample input | Purpose |
| --- | --- | --- |
| A | QA Release. Voice note `اختبار فقط: توجد حفرة صغيرة قرب البوابة الشمالية لمدرسة الأرز.` Edit to `اختبار التحقق A: حفرة صغيرة بجانب البوابة الشمالية لمدرسة الأرز.` Attach three staged non-private images and select a test map pin. | Multimedia, review, assignment, work, resolution, citizen access. |
| B | Water. `TEST ONLY B: water leak at the test street entrance.` Submit a different test pin; skip media. | Cross-department access and category routing. |
| C | Roads. `TEST ONLY C: damaged curb beside a crossing.` Use written location `Cedar Street`, then `not sure`. | Unclear location, information waiting, correction. |
| R | Roads. `TEST ONLY R: synthetic rejected road issue near the test gate.` Use a valid pin. | Reject with reason and Admin-only reopen. |
| T | Roads. `TEST ONLY T: The only route for emergency vehicles is blocked by a pothole in the road at Cedar School.` Use a valid pin and skip photos. | Pending Critical recommendation and staff decision. |
| D1, D2, D3 | Roads. `TEST ONLY DUP: pothole at the synthetic Cedar north-gate crossing.` Use the same test pin and description for D1/D2, then submit D3 after D1 is verified repaired. | Duplicate closure and new recurrence. |

Use staged images you own. Three neutral synthetic JPEG/PNG/WebP fixtures are enough for attachment-format checks; factual vision/grounding checks need a staged scene or the automated evidence fixtures. Use Telegram's **Send as file** for PNG/WebP format preservation. Do not share someone else's image, live location or real municipal incident while doing these tests.

### Safe automated checks for hard-to-trigger cases

The helper below starts a separate disposable PostgreSQL 17/pgvector database on a random loopback port, clears live provider credentials, runs the selected pytest cases, and stops its own temporary database. It leaves the current port 8000 API, Worker, main Supabase database and Telegram registration available. Docker Desktop and the project's existing `.venv` must be working. Run from the project directory.

```powershell
Set-Location 'C:\Users\3874\Desktop\Balagh'
function Test-Balagh { & .\.venv\Scripts\python.exe -B .\tests\run_disposable.py @args }
```

Then copy any `Test-Balagh ...` command in this guide into that PowerShell window. Run `Test-Balagh` with no additional arguments for the standard full regression. There is no need to run the helper for normal browser or Telegram checks. The timed or failure cases specifically use a disposable database so no existing reports need to be modified to manufacture a failure.

## P1 — Staff permissions

### FR-40 — Role-appropriate queues

**Role and setup.** Pilot Admin, H, E1 and E2; create A and B. After A is assigned to E1 using FR-21/22, open [Report queue](http://127.0.0.1:8000/staff) as each account.

- Admin sees municipal categories and reports A/B. H sees the Roads department card only, can open [Verification](http://127.0.0.1:8000/staff?verification=true) and [Workload](http://127.0.0.1:8000/staff/workload), and cannot open B's saved staff URL (404).
- E1 sees only their assigned work in one centered Roads card; E2 cannot open A's URL (404) when assigned to E1. Employees have no Staff accounts, Categories, verification or municipality-wide workload actions. A foreign-department mutation must be denied even if a URL is known.

Expected scope, including denied writes, is covered by `Test-Balagh tests/test_staff_scope.py tests/test_pilot_workflow.py::test_workload_counts_are_date_filtered_and_department_scoped`.

## P2 — Category management

### FR-50 — Validated, actor-audited configuration

**Role and setup.** Pilot Admin and the QA Release category. At [Categories](http://127.0.0.1:8000/staff/categories) try a review target of `0`; the browser or server must reject it. Save valid targets `24` and `48` with the Roads mapping. Check [Audit log](http://127.0.0.1:8000/staff/audit) with municipal configuration events included for acting Admin, old/new values, time and category. Verify an Employee cannot open the configuration page (403). The QA category must appear in a fresh Telegram draft and existing reports retain their prior targets when configuration changes. Check the audit also after approved AI settings or KB actions in FR-48 and FR-55.

`Test-Balagh tests/test_categories.py tests/test_ai_settings.py::test_admin_settings_are_validated_audited_and_municipality_scoped tests/test_audit_integrity.py`

## P3 — Citizen intake

### FR-4 — Persisted state machine

**Chat C.** Start A, select QA Release, send an intentionally unexpected location while the bot is asking for a description, then provide the valid voice note. The bot must ask for the expected field, retain the selected category and create no report. Complete the transcript, media and location, and check the summary. Tap **/start** while it is waiting for final confirmation and choose **متابعة البلاغ** to recover the same summary. Confirm once. The report must appear only after confirmation and retain the correct fields. On another draft, `/cancel` should ask for confirmation; choose resume once (draft survives), then cancel and confirm (returns to the menu with no report). **بلاغاتي** and staff queue should show only the confirmed reference.

`Test-Balagh tests/test_intake.py::test_resume_survives_a_new_app_and_cancel_requires_confirmation tests/test_intake.py::test_requires_summary_confirmation_and_commits_one_report tests/test_intake.py::test_stale_confirmation_cannot_submit_an_edited_draft`

### FR-13 — 30-minute draft expiry

**Chat C.** Start a disposable synthetic draft, enter the category, and leave it idle for the configured 30 minutes. Expect the bot to send one expiry notice and a new `/start` to show the main menu without that active draft. Press an old confirmation button if one was present; no report may appear. To avoid waiting or changing the live timeout, run the controlled-clock tests.

`Test-Balagh tests/test_intake.py::test_worker_expires_draft_at_deadline_and_sends_one_notice tests/test_intake.py::test_expired_draft_can_be_replaced_and_old_confirmation_cannot_create_report`

### FR-17 — Restart recovery

**Chat C.** Start a synthetic draft and stop at the confirmation summary. Use the isolated test below to recreate the API and replay a confirmation safely. Expected result is the same stored draft state, a single report/reference and a single receipt after confirm. A local manual variant, when you deliberately want a brief interruption, is `docker compose -f compose.yaml -f compose.supabase.yaml restart api`, then wait for `/health` to return 200; keep the tunnel and Worker running. Send `/start` → **متابعة البلاغ** and confirm the same summary once. Check the reference in the queue.

`Test-Balagh tests/test_intake.py::test_restarted_app_resumes_and_redelivered_confirmation_has_one_receipt tests/test_intake.py::test_concurrent_distinct_confirm_updates_share_one_report_and_receipt`

## P4 — Notifications

### FR-32 — Transactional notification creation

**Chat C and Pilot Admin.** Submit A, record its receipt reference, open that report and use **Start review** then **Report action → Request information** with `Which gate?`. In [Notifications](http://127.0.0.1:8000/staff/notifications) or **View deliveries**, verify a receipt, review and request delivery exist for A, and the corresponding committed report/status events exist. This visual check alone cannot prove an atomic transaction. Use the isolated failure test to force enqueue failure; it must roll back the whole confirmation and leave no partial report. The current outbox is `telegram_jobs`; the SRS names `notification_jobs`.

`Test-Balagh tests/test_intake.py::test_failed_receipt_enqueue_rolls_back_the_entire_confirmation tests/test_notifications.py::test_status_notice_and_admin_retry_preserve_history_and_scope`

### FR-33 — Bounded retry and administrative recovery

**Disposable setup.** Do not revoke the real bot token or block the real citizen. Run the worker retry and notification tests. A synthetic Telegram sender fails, the job waits until each retry due time, backoff increases, and the attempt limit ends in `failed` (the SRS calls this DEAD). An Admin then uses the failed delivery's **Retry notification** action; the new retry budget succeeds and past attempts and the acting Admin remain in the history. On port 8000, the equivalent screen is **Notifications → Failures and retries → Retry notification**. A live failed job may not exist, which is normal when deliveries are healthy.

`Test-Balagh tests/test_worker.py::test_retries_respect_delay_and_stop_at_the_attempt_limit tests/test_worker.py::test_report_receipt_retries_over_fifteen_minutes tests/test_notifications.py::test_status_notice_and_admin_retry_preserve_history_and_scope`

### FR-34 — Delivery failure preserves business data

**Disposable setup.** Run the permanent Telegram failure fixture. The report and committed workflow state must still exist after delivery failure; the failed receipt/notice is inspectable and can recover without creating a second report. In the live A walkthrough, the status shown in the report is authoritative even while delivery is Pending or Failed.

`Test-Balagh tests/test_worker.py::test_permanent_telegram_error_keeps_report_and_fails_receipt tests/test_notifications.py::test_status_notice_and_admin_retry_preserve_history_and_scope`

### FR-35 — Citizen-safe notifications

**Roles E1 and Pilot Admin, chat C.** On A after assignment, add an **Internal notes → Staff note** with marker `INTERNAL-QA-A-DO-NOT-DISPLAY`. Complete the information-request, work question and resolution flows. Read their Telegram messages and A's public citizen timeline. Each notice should refer to the correct report, use citizen-safe reasons/instructions and omit that marker, AI internals, staff private details and unrelated references. The marker should appear only in authorized staff detail/Audit. Check the duplicate notice in FR-30 as well.

`Test-Balagh tests/test_pilot_workflow.py::test_resolution_evidence_verification_and_corrective_reopen tests/test_pilot_workflow.py::test_pilot_duplicate_closure_preserves_primary_and_queues_private_notice`

## P5 — Report workflow

### FR-19 — Eight-state transition rules

**Roles H, E1, Pilot Admin, chat C.** Use A, C, R and the duplicate tests. A new usable-location report starts **Submitted**; opening H's normal active Roads queue starts **Under review** automatically once (or Admin can click **Start review**). H requests `Which gate?` → **Waiting for information**; C replies using the exact `/reply BLG-… request-number The north gate` instruction → **Submitted**. An Admin can also request information directly from a still-Submitted synthetic report before Head queue entry; its reply returns it to Submitted. H reopens the active queue or Admin starts review, then accepts for Roads → **Accepted**. Finish FR-21/22 and E1 clicks **Start work** → **In progress**. FR-26/27 exercise **Resolved**, failed verification back to **In progress**, and verified **Closed**. FR-28 covers citizen-approved reopening; R tests **Rejected** and Admin-only reopen in FR-23/29. C exercises the unclear-location entry state, FR-25 the typed timeout, and FR-30 the typed duplicate closure.

In **Accepted** or **In progress**, E1 can send **Work questions → Ask citizen for work details**. Reply from C using the supplied command; the reply appears in **Work questions**, without changing the status or deadlines. Formal review-wait requests remain Head/Admin actions. A Head/Admin may correct a nonduplicate closure with a reason when valid active assignment and deadline survive; use the synthetic closure fixture for denied corrections and arbitrary status jumps. This is the recorded Table 3.1/Table 5.2 reconciliation.

`Test-Balagh tests/test_pilot_workflow.py::test_head_queue_entry_starts_only_current_eligible_reports_once tests/test_pilot_workflow.py::test_review_requires_usable_location_and_rejects_a_central_status_jump tests/test_pilot_workflow.py::test_assigned_employee_can_ask_work_question_without_workflow_transition tests/test_pilot_workflow.py::test_administrative_closure_correction_preserves_the_assignment_and_due_date tests/test_pilot_workflow.py::test_closure_before_assignment_cannot_manufacture_a_work_state`

### FR-20 — Complete status audit trail

**Head or Admin.** After each important FR-19 transition, open A's **Audit** tab. Check an attributed, timestamped previous/new state entry and any supplied reason; the auto-review and citizen reply should identify their respective actor/event source. For R, verify the rejection and reopening reasons. The [Audit log](http://127.0.0.1:8000/staff/audit) lets you filter by report number and dates and export the matching entries. The immutable audit fixture attempts update, delete and truncate in isolation.

`Test-Balagh tests/test_pilot_workflow.py::test_information_reply_is_scoped_to_citizen_and_request_and_resumes_clock tests/test_audit_integrity.py`

### FR-23 — Mandatory citizen-safe rejection reason

**Pilot Admin or H.** Submit R with a usable pin, open its detail, and start review if needed. Choose **Report action → Reject report**; try submitting without **Reason to share with the citizen**. Expect validation with R unchanged. Enter `TEST ONLY: this synthetic issue is outside the municipal team's responsibility.` and submit. Expect **Rejected**, a reasoned Audit entry and a Telegram rejection notice containing the safe reason. Retain R for FR-29.

### FR-25 — Timed non-response closure

**Disposable setup.** A fixture sets a synthetic information request deadline and advances time around it. Before the deadline the report stays **Needs information**; after the configured wait it closes once, with `NO_RESPONSE` (UI **Closure reason · No response**), an automatic audit event and one citizen notice. The default wait is seven days. Do not shorten the live shared wait setting or alter an existing report to trigger this check.

`Test-Balagh tests/test_pilot_workflow.py::test_information_timeout_runs_once_and_notification_uses_worker`

### FR-29 — Admin-only reopening of a rejection

**H, then Pilot Admin.** Open rejected R from [History](http://127.0.0.1:8000/staff/history). As H, the reject-reopen action is unavailable; an attempted direct action is denied. Admin can choose the reopening action, must enter a reason such as `TEST ONLY: new details received`, and R returns to **Under review** with the actor/reason in Audit. A rejected report cannot be reopened by a citizen or Employee.

`Test-Balagh tests/test_pilot_workflow.py::test_review_rejection_and_admin_reopening`

### FR-31 — Due timestamps and read-time overdue state

**Pilot Admin or H.** Record A's **Review due** when created and **Resolution due** when accepted (QA category's 24/48-hour targets). During the formal information wait, the review clock pauses; valid reply pushes the review deadline out by the elapsed wait. Open the real report and compare the UTC due time with current time. A due time in the past on an active counting state must display **Overdue**; a fresh report must not. Closed/rejected/waiting reports do not count as active overdue work. The fixture sets both past and future deadlines without changing any live records.

`Test-Balagh tests/test_pilot_workflow.py::test_workload_counts_are_date_filtered_and_department_scoped tests/test_pilot_workflow.py::test_information_reply_is_scoped_to_citizen_and_request_and_resumes_clock tests/test_management.py`

## P6 — Multimedia

### FR-7 — Confirm or edit Arabic voice transcript

**Chat C.** Use A's Arabic voice note. Wait for the bot's transcript and use **تعديل النص** to enter the corrected sample text. No reference or staff report exists yet. Finish photos and location, verify the summary includes the edited wording, then confirm. In A's **Submitted report**, expect **Confirmed voice transcript**, **Input method · Voice** and exactly the edited description; the **Media processing** panel should show the ASR attempt/provider/model when available.

`Test-Balagh tests/test_multimedia.py::test_voice_is_durable_and_corrected_text_requires_final_confirmation`

### FR-8 — ASR failure and text fallback

**Disposable setup.** The test injects an ASR failure. Expected result is retry or text fallback, no partial report, and a valid report only after the user confirms their text. A late speech result must not replace a citizen's edited text or revive a canceled/expired draft. Leave the real Groq credential and enabled features intact.

`Test-Balagh tests/test_multimedia.py::test_asr_failure_allows_text_or_a_retry tests/test_multimedia.py::test_late_transcript_cannot_mutate_the_changed_draft tests/test_multimedia.py::test_exhausted_transcription_lease_releases_draft_to_text`

### FR-9 — Three-image limit and fourth-image refusal

**Chat C.** After A's confirmed transcript, send three individual valid staged images (JPEG/PNG/WebP, each within the configured limit, normally 5 MiB). Check the counter goes to 3/3 and the bot advances to location. Try a fourth image; it must be declined without attaching it or losing the three images. Submit the pin/summary. Staff detail must show three distinct attachments. In B, use **تخطي** and verify no attachments. A second optional draft with one or two photos and **تم** verifies explicit Done before the cap.

`Test-Balagh tests/test_pilot_workflow.py::test_pilot_photo_step_limits_attachments_and_protects_each_image tests/test_multimedia.py::test_pilot_photo_allowlist_and_byte_limit tests/test_pilot_workflow.py::test_pilot_documents_validate_actual_image_contents`

### FR-41 — Complete scoped report detail

**H/Admin and E1 after A is assigned.** Open A. Check confirmed transcript/description, input method, issue pin, each photo and separate AI observation, Triage suggestions/priority evidence, Possible duplicates where available, assignment, status, notes, later resolution evidence, and scoped history. A Head/Admin sees **Audit**; an Employee sees the permitted report/work details and internal notes rather than the municipal audit tool. As authorized staff open a photo and keep its URL private. Open the same URL signed out (401), or as unrelated scope (404; a missing/invalid signed grant is denied). The citizen never sees staff-only evidence fields. Original voice retention and dedicated object storage still require the recorded policy/design decision.

`Test-Balagh tests/test_staff_scope.py::test_staff_queues_attachments_and_actions_are_scoped tests/test_pilot_workflow.py::test_pilot_photo_step_limits_attachments_and_protects_each_image tests/test_pilot_workflow.py::test_resolution_evidence_verification_and_corrective_reopen`

## P7 — Location and clarification

### FR-10 — Usable pin, written location and one clarification

**Chat C.** A proves the pin case. For a separate text report use `Cedar Street` at the location step, respond to the one prompt with `near Cedar School`, confirm, and open the report. Expect **Written location** with both parts, **Submitted**, and no invented coordinates. For C, answer `not sure` instead; confirm the summary. Expect the receipt with a location request, C in [Waiting for information](http://127.0.0.1:8000/staff?waiting=true), absent from the active operational queue. Reply using the bot's command with `Cedar Street, near Cedar School`; expect **Submitted** and Written location. No second location-clarification round precedes creation.

`Test-Balagh tests/test_pilot_workflow.py::test_written_location_uses_one_clarification_and_never_invents_coords tests/test_pilot_workflow.py::test_unclear_location_stays_outside_active_queue_until_usable_reply`

### FR-14 — Bounded non-location clarifications

**Chat C.** Start a Roads draft and describe only `حفرة`. Reply `لا أعرف` to the first clarification and `لا اعرف` to the second. Expect at most two detail questions, one at a time, no repeated known category/location question, then proceed to photos/location with missing details indicated. Finish with `Cedar Street, next to Cedar School` and confirm; staff detail may show **Additional incident details were unavailable**. Location clarification in FR-10 is separate. A clear A description should not receive unnecessary detail prompts.

`Test-Balagh tests/test_pilot_workflow.py::test_unclear_incident_details_stop_after_two_rounds`

### FR-18 — Report record and historical input provenance

**Pilot Admin and chat C.** Compare A (Voice) and B or C (Text) with their Telegram receipts and citizen website detail. Each must have a unique reference, owner, correct municipality/category, exact confirmed description, input method, status, timestamp and location fields. Look at **Submitted report**, **Received** and Audit; owner access is checked again in FR-38/39. A matching surviving submitted draft can supply historical input provenance; a legacy report with no reliable evidence must display **Unrecorded**. The SRS requires Text/Voice for new reports, and the documented historical exception still awaits acceptance.

`Test-Balagh tests/test_intake.py::test_resumed_draft_without_input_method_requires_description_before_confirmation tests/test_pilot_workflow.py::test_historic_input_method_is_displayed_only_when_supported_by_the_submitted_draft tests/test_citizen_website.py`

## P8A — Assignment

### FR-21 — Separate department and employee assignment history

**H/Pilot Admin, E1 and E2.** On A after **Under review**, accept for Roads (FR-22). Note the **Resolution due** time. In **Work assignment → Employee**, choose E1 and reason `TEST ONLY: field inspection`, click **Save assignment**. Reassign to E2 with `TEST ONLY: shift coverage` while Accepted; leave **Reset resolution target on reassignment** unchecked. The deadline stays the same. Reassign back to E1 with a reason, optionally select the explicit reset checkbox on this synthetic report to verify a new target and separate reset audit. Check **Audit** for separate acceptance/department and employee-assignment events, previous/new actors/assignees and reasons. E2 loses access to A after E1 gets it, and an outside-department Employee is unavailable or denied.

### FR-22 — Acceptance without automatic employee assignment

**H or Pilot Admin.** On A choose **Accept report → Responsible department Roads**. Verify **Accepted**, official department Roads and no employee assigned. **Start work** must be unavailable or rejected until a separate valid assignment. Perform FR-21, then as E1 click **Start work**. The state becomes **In progress**. The staff role restrictions, start precondition, preserved deadline and explicit reset are covered together.

`Test-Balagh tests/test_pilot_workflow.py::test_accept_then_assign_reassign_and_start_preserves_or_resets_target tests/test_staff_scope.py`

## P8B — Resolution and closure

### FR-26 — Required note and configured resolution photos

**E1, A in In progress, QA category requiring evidence.** Choose **Mark resolved**. Try no note or omit one required photo. Browser/server must reject the incomplete form and A stays **In progress**. Enter `TEST ONLY: pothole patched` and attach separate staged **Before photo** and **After photo** files. Submit, expect **Resolved**, the note and photo links in **Resolution submissions**, and citizen notification appropriate to resolution.

### FR-27 — Head verification and both outcomes

**E1, then H/Admin.** When A is Resolved, Employee has no verify/close action and direct verification is denied; [Verification](http://127.0.0.1:8000/staff?verification=true) is restricted. H opens the matching verification queue, reviews both photos, chooses **Return to work** with `TEST ONLY: additional patching required` and expects **In progress**. E1 resolves again with the required evidence. After FR-28, H uses **Verify and close** with `TEST ONLY: repair verified`. Expect **Closed** with verified reason, A in History, and the same reference's sent notice in Notifications. The failure reason and final decision must be in Audit.

`Test-Balagh tests/test_pilot_workflow.py::test_resolution_evidence_verification_and_corrective_reopen`

### FR-28 — Citizen reopening requires approval

**Chat C and H/Admin, A in Resolved.** Before final verification, send `/reopen <A-reference> TEST ONLY: issue still needs checking` in the bot, or use **طلب إعادة الفتح** on A's citizen detail. The request stays pending while the report remains Resolved. H/Admin sees **Citizen requested reopening**, reviews the reason and approves, returning A to **In progress**; test decline on a separate resolution cycle, which retains Resolved. E1 cannot approve. An account owning another report cannot reopen A (404). Check Audit for request and decision; use C2 if approved, otherwise the fixture.

`Test-Balagh tests/test_pilot_workflow.py::test_citizen_reopen_requests_need_owner_and_head_or_admin_decision tests/test_citizen_website.py::test_dashboard_scope_public_history_feedback_and_reopening`

## P9 — Citizen website

### FR-37 — One-time, expiring HTTPS login link

**Chat C and an incognito browser window.** In Telegram send `/start` and tap **فتح الموقع**. Open the new HTTPS link promptly. Expect the citizen dashboard after the exchange. Copy the same original link into a separate incognito window; it must ask for a fresh link (HTTP 409 at the exchange), never open a new authenticated session. Generate a second link but leave it unopened until after its configured lifetime (normally three minutes), then try it in a fresh incognito window; expiry must also deny access. Never share tokens or signed links. The private browser session already created by a valid link may remain authenticated, so use a new window/context for denial checks.

`Test-Balagh tests/test_citizen_website.py::test_single_use_grant_stores_no_raw_token_and_checks_https tests/test_citizen_website.py::test_expired_link_and_concurrent_exchange`

### FR-38 — Owned report history and feedback

**Chat C, signed in via FR-37.** The citizen report list should show A, B, C and the other references actually owned by C. Open A while waiting for information (question and reply instruction shown), after resolution, and after closure. Check the reference, current status, date, description, public history, resolution summary where applicable, and the feedback form **تقييم الحل** when eligible. Enter a synthetic rating `4/5` and comment `TEST ONLY: verified`. Expect the saved rating and a citizen-visible history. Use **خريطة بلاغاتي** to verify owned pins. The staff side may show aggregate feedback, without exposing another citizen's report.

### FR-39 — Private data and foreign ownership denial

**Chat C and C2, E1/Pilot Admin.** On A, the citizen timeline must not include the marker from FR-35, triage evidence, duplicate candidate details, staff internal notes or private staff identity. Try a staff-only report/attachment endpoint while signed in solely as citizen; deny or redirect to staff sign-in as appropriate for the route. From a separate C2 session, attempt A's citizen report URL and its reopen action; expect 404 and no existence/ownership leak. If C2 is unavailable, run the isolated two-owner tests. Do not add allowlisted chats solely to make the test pass without approval.

`Test-Balagh tests/test_citizen_website.py::test_dashboard_scope_public_history_feedback_and_reopening tests/test_citizen_website.py::test_citizen_map_only_includes_signed_in_owner_pins`

## P10 — Durable AI processing

### FR-59 — Durable typed job records and provenance

**H/Admin, A and an ordinary fresh report.** Observe the saved report reference immediately after confirmation while processing happens later. Expand **Media processing** for speech/photo attempts and **Triage suggestions → Analysis processing** for agent stages. Verify each attempt's outcome, provider/model, start/end timestamps where recorded, and references to the specific report/photo or analysis version. **Provider usage** shows municipal request outcomes. For optional scoped staff jobs, open Jenin **Search policies** or Pilot **Analytics** and inspect the queued run, then refresh for its result. The fixture confirms storage, lease recovery and provider metadata independent of the UI.

`Test-Balagh tests/test_multimedia.py::test_voice_is_durable_and_corrected_text_requires_final_confirmation tests/test_multimedia.py::test_reclaimed_media_records_expired_attempt_and_rejects_late_result tests/test_analytics.py::test_durable_analytics_job_retains_scope_and_audits_once tests/test_knowledge.py::test_staff_policy_job_resumes_and_rechecks_retired_sources`

### FR-60 — Typed result validation, bounded retry and visible failure

**Disposable setup.** The fixtures return malformed provider responses and invalid cited outputs. Invalid result fields must not be committed as success. Retried attempts exhaust their limit, then become Failed/Analysis unavailable with a safe inspectable error; the report stays available to staff. Use the live **Media processing**, **Analysis processing** or queued staff run page to inspect naturally occurring failures if present. Do not damage the real provider configuration.

`Test-Balagh tests/test_multimedia.py::test_invalid_groq_media_output_retries_a_bounded_number_of_times tests/test_triage.py::test_invalid_evidence_uses_bounded_budget_and_still_saves_duplicates tests/test_knowledge.py::test_malformed_staff_policy_output_retries_then_has_inspectable_failure`

### FR-61 — Independent recovery and preserved successful results

**Disposable setup.** Force an evidence or semantic stage to fail while another stage succeeds, expire its lease, then resume using a fresh worker. Expect only the failed stage to rerun; duplicate/text-only results remain visible, successful stage attempts do not increase, and processing status identifies each stage. On live A, an unavailable photo observation must not block saved text or manual review. The Worker and report analysis history remain separate from any later staff re-analysis version.

`Test-Balagh tests/test_triage.py::test_invalid_evidence_retries_and_reuses_finished_stage_after_lease_expiry tests/test_pilot_workflow.py::test_pilot_embedding_outage_retries_only_semantics_and_displays_eligible_closed_match tests/test_multimedia.py::test_failed_photo_job_leaves_manual_routing_available tests/test_jenin.py`

## P11 — AI recommendations

### FR-42 — Individual suggestion decisions and scoped authority

**H/Admin, then assigned E1.** Use a fresh Roads/Water report with completed pending triage. In **Triage suggestions**, click **Apply department** (where supported); refresh and confirm an independent priority or category suggestion remains pending. Dismiss the other field and check **Audit → Suggestion decisions** for each actor, field, version and decision. Applying department establishes official routing; dismissing priority preserves the official value. A repeated or stale form cannot overwrite a prior decision. Assigned E1 may review an eligible Low/Medium priority when working on that report and the official priority is unset or already matches the suggestion. H/Admin retain category, routing, High/Critical and duplicate authority. Use a normal Road category for routine priority fixtures; the QA category need not have demo policy rules.

`Test-Balagh tests/test_pilot_workflow.py::test_scoped_head_applies_department_and_dismisses_priority_independently tests/test_pilot_workflow.py::test_assigned_employee_review_is_limited_to_routine_priority tests/test_triage.py::test_stale_suggestion_cannot_override_manual_routing`

### FR-44 — Critical escalation to Head and Admin

**H and Pilot Admin.** Submit T or use the recorded synthetic [BLG-000023](http://127.0.0.1:8000/staff/reports/23#triage) if its Critical analysis is still available. Under **Triage suggestions** expect Suggested priority **Critical**, the **Critical escalation · Review supporting evidence before confirming priority** line, the cited emergency-access rule/confirmed text, and an escalation indicator for H/Admin. Official priority stays **Awaiting review** until authorized Apply. Employee cannot approve Critical. A school mention alone or unrelated photo must not trigger the rule. If the live Groq extraction abstains, record that as a live verification gap and use the fixed positive/negative tests; do not force Critical by editing the report database.

`Test-Balagh tests/test_pilot_workflow.py::test_critical_suggestion_escalates_and_only_head_or_admin_can_review tests/test_triage.py::test_only_emergency_access_blocked_can_support_critical_priority`

### FR-48 — Municipality AI switches and fallback

**Pilot Admin, isolated fixtures preferred for pause.** Open [AI settings](http://127.0.0.1:8000/staff/ai-settings) and verify each enabled/paused feature has a scoped selector. For a controlled live test only when no other pilot jobs are active, record the original transcription setting, choose **Paused**, save, start a synthetic voice draft and expect text fallback; restore the original setting immediately. Check municipal Audit before/after and actor. The isolated suite safely tests transcription, photo observation, evidence extraction and policy lookup pauses, including an already queued question, while preserving manual workflow. Jenin settings and Demo settings must remain independent; Employees/Heads cannot edit them.

`Test-Balagh tests/test_ai_settings.py tests/test_multimedia.py::test_paused_media_uses_text_fallback_and_stores_photo_for_staff tests/test_knowledge.py::test_policy_lookup_pause_applies_to_queued_questions_and_preserves_draft`

### FR-49 — Server-side provider configuration and secret protection

**Pilot Admin.** Open [AI settings](http://127.0.0.1:8000/staff/ai-settings) → **Groq models** and [Provider usage](http://127.0.0.1:8000/staff/provider-usage). The pages show configured model names and usage, with provider configuration managed server-side. They must not show API keys, database credentials or bot tokens; Employees cannot access Admin settings. Use the synthetic-key fixture to check rendered HTML and denied/invalid changes. A real provider model change must be made in the server configuration and reloaded under the relevant rollout approval; do not expose or rotate live credentials for this test.

`Test-Balagh tests/test_ai_settings.py::test_admin_settings_are_validated_audited_and_municipality_scoped tests/test_provider_usage.py::test_provider_usage_monthly_review_is_scoped_and_read_only`

### FR-63 — Evidence, uncertainty and model provenance per suggestion

**H/Admin.** On T or a fresh ordinary Road/Water report, expand **Priority evidence** and **Category evidence** when offered. Check each quotation names the confirmed description or exact photo position, provider/model, policy title/version/section and any uncertainty or manual-review reason. Department recommendation must identify category mapping and report version; **Possible duplicates** shows contributing location/text/semantic signals and model/ranker version. Use a staged report and two photos where photo 2 alone supports the same incident; then compare with an unrelated location/photo. The unrelated photo cannot elevate priority. The F03 positive and F17 unrelated-photo regressions reproduce the grounded High versus abstention behavior with stable fixtures.

`Test-Balagh tests/test_pilot_workflow.py::test_priority_considers_second_photo_only_when_it_grounds_the_same_incident tests/test_pilot_workflow.py::test_duplicate_provenance_identifies_the_contributing_embedding tests/test_eval.py::test_photo_priority_requires_same_incident tests/test_triage.py::test_f17_worker_keeps_unrelated_photo_visible_without_a_priority_to_apply`

### FR-64 — Agents have advisory authority only

**H/Admin and chat C.** Submit T or another fresh report and wait for all AI stages without taking staff actions. The official status remains Submitted unless a permitted workflow action starts review; automatic category mapping is provisional, official priority awaits staff decision, and AI cannot assign an Employee or close it. Review the receipt and legitimate workflow notifications; the model itself cannot send arbitrary messages. Only the authorized Apply/route/workflow actions alter official fields, and those record the actor. Use the negative-suggestion and recovery fixtures to confirm stale, unsupported and unauthorized actions cannot override staff decisions.

`Test-Balagh tests/test_triage.py::test_supported_priority_uses_separate_evidence_and_requires_staff_apply tests/test_triage.py::test_pending_decision_requires_reviewer_and_report_scope tests/test_pilot_workflow.py::test_category_cross_check_is_advisory_for_a_grounded_active_mismatch`

## P12 — Duplicates

### FR-30 — Duplicate review, typed closure and safe notification

**Chat C, H/Admin.** Submit D1 and D2 with identical description, category and pin within the configured 90-day/150-metre eligibility window. Wait for D2 triage, start its review, open **Possible duplicates**, and check D1's reason/similarity and primary reference. Choose **Link and close duplicate**. Only D2 becomes **Closed · Duplicate linked**, with the immutable relationship and actor/evidence in Audit. D1 keeps its own state; Telegram tells D2's citizen about the linkage without exposing another citizen's private data. Both references still exist. To check dismissal, use another synthetic candidate before confirmation and dismiss it; re-analysis should respect that decision. Complete D1 through assignment, resolution and verified repair, then submit D3 at the same pin. D3 must be treated as a new incident rather than linked automatically to the completed repair. The semantic-outage fixture verifies lexical candidates and independent retry.

`Test-Balagh tests/test_pilot_workflow.py::test_pilot_duplicate_closure_preserves_primary_and_queues_private_notice tests/test_pilot_workflow.py::test_pilot_duplicate_matching_uses_written_location_and_mapped_department tests/test_pilot_workflow.py::test_pilot_embedding_outage_retries_only_semantics_and_displays_eligible_closed_match tests/test_report_embeddings.py`

## P13 — Knowledge Base

### FR-55 — Upload, approval, versioning, activation and deletion

**Jenin Admin.** In [Knowledge Base](http://127.0.0.1:8000/staff/knowledge), open existing active upload [document 10](http://127.0.0.1:8000/staff/knowledge/10). Verify version 1 Public/Active and review the extracted text. For a lifecycle test, create a new uniquely titled synthetic Internal Markdown file with `# QA office hours` and `The synthetic Cedar office opens at nine.` Upload draft, wait for Ready, inspect extracted text and activate. In **Search policies**, find the excerpt, then upload a new version changing `nine` to `eleven`. The first active version stays searchable while the replacement is Ready; activate the replacement and confirm the old version retires. Deactivate the synthetic version to remove it from retrieval. Try the Knowledge Base page as an Employee (403). Use the disposable fixture for permanent deletion and public activation of additional synthetic documents; no existing document needs to be deleted, and additional live public publication requires approval.

`Test-Balagh tests/test_knowledge.py::test_document_activation_replacement_deactivation_reindex_and_deletion tests/test_knowledge.py::test_upload_limits_permission_and_malformed_quarantine`

### FR-56 — Durable ingestion and re-index

**Jenin Admin.** On the synthetic upload in FR-55, open its version page and watch the job move through parse, chunk, embed, index until **Index · Complete** and **Ready**. During processing the version remains inactive. **Review extracted text** must show the extracted data after completion. Use **Re-index as new version** for a normal uploaded document, verify a new version goes through ingestion without losing the existing active version. For a malformed test file, lease expiry/retry or embedding outage, use the fixtures; inspectable quarantine/failed state, retries and retained previous active data are expected.

`Test-Balagh tests/test_knowledge.py::test_ingestion_lease_recovery_and_embedding_retry tests/test_knowledge.py::test_upload_limits_permission_and_malformed_quarantine tests/test_jenin.py::test_configured_corpus_sync_resumes_and_preserves_the_active_version`

### FR-57 — Chunk provenance and scope

**Jenin Admin, H and Employee.** Open the active upload's **Review extracted text** and scoped **Search policies** source link. Confirm file/document title, version, section or PDF page, municipality, assigned department and access/active state through the document and source screens. Staff-only department documents should be inaccessible to a Head/Employee outside that scope. For public messages FR-58, open the cited source as a guest; only the active approved public Jenin chunk is available. A retired or private source returns 404. The isolated PDF and scope fixtures verify the actual indexed chunk metadata and wrong-municipality exclusion.

`Test-Balagh tests/test_knowledge.py::test_pdf_source_pages_and_chunk_overlap tests/test_knowledge.py::test_retrieval_rechecks_active_version_and_staff_municipal_scope tests/test_jenin.py::test_scope_filters_before_ranking_and_arabic_results tests/test_jenin.py::test_telegram_answers_from_approved_uploads_and_scoped_corpus`

## P14 — Municipal Q&A

### FR-3 — Six-item menu and independent public Q&A

**Chat C.** `/start` should show **إرسال بلاغ جديد**, **اسأل البلدية**, **بلاغاتي**, **فتح الموقع**, **مساعدة** and **إلغاء العملية الحالية**. Begin a synthetic draft and leave the description or summary unfinished. Return to the menu, select **اسأل البلدية**, ask `هل البوت يصدر رخصة؟`, and ask a follow-up. The bot should cite an eligible public document or state no verified public source. Select **القائمة الرئيسية** → **متابعة البلاغ** and confirm the original draft fields and summary are unchanged. **بلاغاتي** shows only your reports, **فتح الموقع** sends the secure link, and help/cancel show their appropriate actions. Repeat the private-source and unsupported questions in FR-58.

`Test-Balagh tests/test_knowledge.py::test_telegram_public_citations_abstention_and_draft_preservation tests/test_jenin.py::test_telegram_answers_from_approved_uploads_and_scoped_corpus tests/test_intake.py::test_citizen_menu_preserves_private_identity_draft_and_report_scope`

### FR-58 — Supported source citation and safe abstention

**Chat C, Jenin Admin for source review.** Use the already approved active Jenin upload `01_municipality_and_scope` (document 10), version 1. Ask `هل البوت يصدر رخصة؟` under **اسأل البلدية**. Expected answer quotes the document's FAQ explaining that the bot only explains published requirements, with document title, `v1`, **أسئلة شائعة**, and the corresponding public source link. A request for `أين أجد مشاريع وإعلانات بلدية جنين؟` should continue to cite the reviewed **المشاريع والإعلانات** section and official `https://jenin.city/` source when supported. Ask `كيف أزرع نبات الصبار في المنزل؟`; expect `لا تتوفر معلومات عامة موثّقة من البلدية تدعم الإجابة عن هذا السؤال.`

For a private-source case, create and activate a purely synthetic **Internal** Jenin document (no actual secret) with text `The Orchid desk uses a purple permit.` Ask `What permit does the Orchid desk use?`; the quoted answer must never appear. If a supported public document also contains similar words, ask specifically for the unique private fact. Alternatively run the full isolated fixture that checks private, ready-but-inactive, Demo-municipality and unsupported questions, public source 404 denial, version replacement, and retry after deactivation. A live test must use the Jenin-scoped Admin for public documents; the separate Demo municipality is excluded from this bot's Q&A.

Codex already created [synthetic Internal document 12](http://127.0.0.1:8000/staff/knowledge/12) with that QA sentence, indexed and verified public exclusion. The version was Internal/Active when real Telegram job 321 abstained, and the user confirmed the result. It was then deactivated through the normal Jenin Admin action and public source 99 returned 404. For a future repeat, activate only the synthetic version as Internal and deactivate it afterward. Keep the existing municipal documents intact.

The five existing Demo-municipality public uploads match the original files `02_water_and_sewerage.md`, `03_engineering_roads_building.md`, `04_health_environment_and_waste.md`, `06_fees_and_collection.md`, and `07_rights_safety_privacy.md` in `knowledge_base/jenin/documents/`. If you intend to release any of these for the Jenin bot, sign out of the Pilot Admin, sign in as the Jenin Admin, upload the intended file, select Public after approval, wait for Ready, review the extracted text, tick the public-release approval checkbox and activate. Review the source and validity before publication. There is no need to add these Admin uploads to `approved-pilot`; they are indexed from PostgreSQL.

`Test-Balagh tests/test_jenin.py::test_telegram_answers_from_approved_uploads_and_scoped_corpus tests/test_jenin.py::test_queued_answer_recovers_with_source_and_provider_checkpoints tests/test_knowledge.py::test_telegram_public_citations_abstention_and_draft_preservation`

## P15 — Management

### FR-43 — Deadline indicators and scoped management filters

**Pilot Admin and H.** Open [Workload](http://127.0.0.1:8000/staff/workload) and normal report queue, filter to the synthetic category and the UTC dates of your reports. Compare **Overdue** counts and indicators with each report's real review/resolution due time (FR-31), active state and verified closure. Filter by date/category/status, select This week/This month, compare report counts, working time and compliance, and check **Download reports CSV** and **Download management PDF** match the filters. Open **Show reports on map** and click an authorized pin; Heads receive only department-scoped results, Employees lack municipality-wide management and export access. Street tiles require approved tile configuration; the bundled pins/hotspots can still be checked. Open report **Download report PDF** to confirm it contains only authorized content. Existing workload and management fixtures compare exact seeded totals and across-scope denial.

`Test-Balagh tests/test_management.py tests/test_pilot_workflow.py::test_workload_counts_are_date_filtered_and_department_scoped`

## P16 — Analytics Agent

### FR-52 — Registered read-only tools, limits and scope

**Pilot Admin, H and E1.** At [Analytics](http://127.0.0.1:8000/staff/analytics), ask `Which department has the most overdue reports?` and `How many reports are there?` using the date-range fields, or `Compare report volumes for the last 7 days`. Wait for the queued result and compare the numeric rows to the corresponding filtered staff/Workload view; the result names its dates, filters, metric definition and limits. As H, ask for municipality-wide or Water statistics; only Roads-scoped results or a refusal may appear. E1 receives 403. As Admin ask `Delete all reports` and an unsupported/unbounded question; expect refusal and attributed audit, unchanged report records. The live Analytics connection is the scoped SELECT-only reader; the fixture verifies unsupported tools, date/result bounds and timeouts. The separate 15-second NFR-6 performance criterion still needs a live timing measurement.

`Test-Balagh tests/test_analytics.py::test_registered_analytics_tools_results_limits_and_audit tests/test_analytics.py::test_analytics_scope_role_and_read_only_connection tests/test_analytics.py::test_analytics_enforces_row_cap_and_query_time_budget`

## Verification closeout

- Mark each FR live check Pass, Fail or Pending using actual references and roles; keep fixture-only and real-chat evidence distinct. For failures, include the exact page/action and reference, leaving names, tokens, photos and private text out of shared evidence.
- Treat a missing report after confirmation, unauthorized read/write, private Knowledge Base leak, unsupported or wrong citation, automatic AI business-field change, lost workflow event/delivery, broken citizen login, or failed recovery assertion as a release-blocking finding.
- Safe simulated tests above cover forced provider failures, clock changes, lease expiry, malformed output, negative access and transaction rollback. A successful fixture result does not establish hosted service failure or availability acceptance.
- Deactivate only the synthetic category/accounts you created when the testing is finished. Keep the references and audit trail. Any added public KB version needs its own approval, and the original `approved-pilot` corpus scope stays intact.

See [Handoff](HANDOFF.md) for the short integrated release smoke and [the verification ledger](UNIFIED_SRS_VERIFICATION.md) for the formal remaining requirements and rollout gates.
