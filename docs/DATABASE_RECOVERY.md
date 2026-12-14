# Balagh database recovery and rollout

NFR-18 sets a pilot recovery point objective of at most 24 hours and a recovery time objective of at most one business day. The disposable rehearsal measures the mechanics with synthetic data. The operational recovery clock includes detection, access to the archive, restoration, verification, and return to service.

## Rehearse locally

From the repository root, use the candidate API image and the locally cached `pgvector/pgvector:pg17` image. The rehearsal starts and removes two new network-isolated database containers. It runs migrations through the given API image, loads synthetic report, delivery, and audit records, and keeps the archive in memory. No Supabase or Telegram settings are required.

```powershell
& .\.venv\Scripts\python.exe -B tests/rehearse_recovery.py --api-image balagh:local
```

The rehearsal exports the private `balagh` schema at `0027`, hashes the custom archive, and rejects a damaged copy. `pg_restore --single-transaction --exit-on-error` restores the original to an empty database with the required extensions. Table digests and sequence values should match the source snapshot. Restored report, municipal, and delivery audit triggers should still block rewriting history. Report state and citizen foreign keys should still reject invalid writes. The saved receipt should survive and the synthetic job written after the export should be absent. Upgrading the restore to `0028` preserves the snapshot, passes `alembic check`, and accepts the three new job types. [PostgreSQL restore options](https://www.postgresql.org/docs/17/app-pgrestore.html)

## Approved live rollout checklist

**Current checkpoint.** The 2026-12-14 approvals cover the verified one-time backup, migration `0028`, staff-job activation, and the scoped Analytics role on the current pilot. All four are active or complete. Record fresh approvals for future hosted changes or a live restore. Keep the existing tunnel and webhook registration.

1. Record the candidate API and worker image IDs, the rollback image pair, the current revision and private schema, and the working bot and origin check. Verify the archive destination has access controls and space. Use the existing Supabase connection settings without printing the connection string. Keep the Analytics reader separate from the migration identity.
2. Export `balagh` with a compatible `pg_dump` using `--format=custom --schema=balagh`. Record the UTC recovery point, revision, SHA-256, size, and a data comparison from the same stable snapshot. Retain the archive and checksum in approved protected storage. Check archive contents and restore to disposable PostgreSQL with matching extension placement. Run the table, sequence, audit and migration checks there. A private-schema dump should be paired with a separately recorded role and grant inventory for disaster recovery. [Supabase backup coverage](https://supabase.com/docs/guides/platform/backups)
3. With the jobs flag disabled, apply the exact target `alembic upgrade 0028` under the approved migration identity. Verify `balagh.alembic_version` is `0028`, run `alembic check`, and compare preserved data from the paused cutover. If these checks fail, keep the feature disabled and use the captured migration error and backup to evaluate recovery with the operator.
4. After flag approval, set `STAFF_AGENT_JOBS_ENABLED=true` for both the API and worker from the same `.env`, then recreate the two services. Verify their database, schema, image sources, setting, origin and existing tunnel. At port `8000`, a Jenin Admin policy search should show a queued run and then its scoped result. Verify current corpus synchronization in **Knowledge Base** and confirm that the one approved public Jenin version is still active. Repeat the existing test chat citation check.
5. After reader approval, give the dedicated Analytics identity only the required read privileges and set `ANALYTICS_DATABASE_URL` in `.env`. Verify PostgreSQL read-only access in a transaction and exercise the authorized Admin and Head views plus Employee denial. An asynchronous Analytics result should remain scoped to its requestor. Record the audit reference, refusal, and final result access separately.
6. If the new feature causes a failure, first disable the flag on both services. Retain recorded jobs and the database while checking the previous API and worker pair. The `0028` downgrade refuses to remove the constraint support once new job kinds exist. A live restore or other destructive recovery requires separate approval.

## Daily backup and recovery evidence

Check the actual Supabase plan and available recovery features. Use point-in-time recovery where approved and available. For a plan without it, schedule a daily protected export with an off-workstation copy. Verify that backups succeed on the configured schedule. [Supabase backup schedules and PITR](https://supabase.com/docs/guides/platform/backups)

Record the owner, UTC schedule, protected destination, retention period, and who receives a failed or missed backup alert. For each run, retain its start and finish time, verified latest restore point, revision, archive checksum where applicable, and outcome. Alert when the approved copy would become older than the 24-hour target. Keep archive files and credentials out of Git.

The approved local `.balagh-backups` directory holds one-time cutover archives. The scheduled job remains pending until the following operating choices are recorded.

| Setting | Required for the recurring job |
| --- | --- |
| Owner | A named operator responsible for checking the job, access, and recovery drills |
| Schedule | A UTC time and a runner that stays available, or approved managed recovery with a checked restore-point history |
| Retention | The approved number of days or copies to retain, including who may delete expired archives |
| Alert recipient | The operator or approved channel that can receive failures and restore-point age alerts |
| Storage | The approved protected off-workstation destination and the identity allowed to write there |

Use the same private schema, archive hash and restore inventory as the release drill. Track the last successful, restorable backup and record a skipped, failed, unverifiable, or late run where it occurs. Make the alert check independent of the backup runner so a stopped runner can be detected.

In an approved recovery drill, choose the latest valid point at or before a simulated incident, restore to a separate environment, verify app and worker health, scope checks, existing reports, audit and notification state, then record the UTC service-ready time. Compare incident time to the last verified restore point for RPO. Compare incident time to service-ready time for RTO. Record the dataset size and which failure paths were exercised. Restore private media separately when it is stored outside PostgreSQL. [Supabase data and Storage objects](https://supabase.com/docs/guides/platform/backups)
