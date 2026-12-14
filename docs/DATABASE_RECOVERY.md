# Balagh database recovery and rollout

NFR-18 sets a pilot recovery point objective of at most 24 hours and a recovery time objective of at most one business day. The disposable rehearsal measures the mechanics with synthetic data. The operational recovery clock includes detection, access to the archive, restoration, verification, and return to service.

## Rehearse locally

From the repository root, use the candidate API image and the locally cached `pgvector/pgvector:pg17` image. The rehearsal starts and removes two new network-isolated database containers. It runs migrations through the given API image, loads synthetic report, delivery, and audit records, and keeps the archive in memory. No Supabase or Telegram settings are required.

```powershell
& .\.venv\Scripts\python.exe -B tests/rehearse_recovery.py --api-image balagh:local
```

The rehearsal exports the private `balagh` schema at `0027`, hashes the custom archive, and rejects a damaged copy. `pg_restore --single-transaction --exit-on-error` restores the original to an empty database with the required extensions. Table digests and sequence values should match the source snapshot. Restored report, municipal, and delivery audit triggers should still block rewriting history. Report state and citizen foreign keys should still reject invalid writes. The saved receipt should survive and the synthetic job written after the export should be absent. Upgrading the restore to `0028` preserves the snapshot, passes `alembic check`, and accepts the three new job types. [PostgreSQL restore options](https://www.postgresql.org/docs/17/app-pgrestore.html)

Use the scheduled export rehearsal to verify the candidate's current schema, a synthetic photo's exact bytes, the restored audit guards, and the 24-hour freshness check.

```powershell
$balaghCandidateApi = 'balagh:release-check'
& .\.venv\Scripts\python.exe -B tests/rehearse_scheduled_backup.py --api-image $balaghCandidateApi
```

## Approved live rollout checklist

**Current checkpoint.** The pilot is at `0029` after the approved 2026-12-14 one-time backup and upgrade. All 36 pre-existing application tables, 11 sequences, and 10 audit triggers matched before and after commit. The earlier `0028` rollout activated staff jobs and the scoped Analytics role. Worker health and recurring exports need separate approval. See [the cutover evidence](PROGRESS.md#2026-12-14-approved-0029-schema-upgrade).

1. Record the candidate API and worker image IDs, the rollback image pair, the current revision and private schema, and the working bot and origin check. Verify the archive destination has access controls and space. Use the existing Supabase connection settings without printing the connection string. Keep the Analytics reader separate from the migration identity.
2. Export `balagh` with a compatible `pg_dump` using `--format=custom --schema=balagh`. Record the UTC recovery point, revision, SHA-256, size, and a data comparison from the same stable snapshot. Retain the archive and checksum in approved protected storage. Check archive contents and restore to disposable PostgreSQL with matching extension placement. Run the table, sequence, audit and migration checks there. A private-schema dump should be paired with a separately recorded role and grant inventory for disaster recovery. [Supabase backup coverage](https://supabase.com/docs/guides/platform/backups)
3. Rehearse the exact target on the fresh restored copy. For the approved `0029` cutover, use the verified candidate to run `alembic upgrade 0029` and `alembic check` inside a single transaction. Compare all existing application data, sequence positions, and audit triggers in that transaction before committing. Read back `balagh.alembic_version` and the new empty `worker_check_ins` table after commit. Run the local and tunnel health checks with the current stack.
4. After separate Worker health approval, select the verified candidate image pair, set `WORKER_HEALTH_ENABLED=true` for both services, and recreate the API and Worker. In Admin **Notifications**, check for a timely Worker check-in. Use a direct schema readback or the candidate's Alembic scripts while the running pilot image still has migrations through `0028`.
5. The dedicated Analytics login already uses `ANALYTICS_DATABASE_URL` and can read its scoped data after the migration. After candidate rollout, exercise Admin and Head answers, Employee denial, scoped results, and the open end-to-end timing target. Repeat the existing approved Jenin citation in the test chat.
6. If Worker health causes a failure after activation, first disable its flag on both services. Use the previous API and Worker pair while diagnosing the failure. The `0028` downgrade refuses to remove the constraint support once new job kinds exist. A live restore or other destructive recovery requires separate approval.

## Daily backup and recovery evidence

The pilot owner confirmed that Supabase is on the Free plan and **Database → Backups** shows no managed backup or restore point. Use the prepared private-schema export and off-workstation storage for the proposed recurring plan. [Supabase backup schedules and PITR](https://supabase.com/docs/guides/platform/backups)

Record the owner, UTC schedule, protected destination, retention period, and who receives a failed or missed backup alert. For each run, retain its start and finish time, verified latest restore point, revision, archive checksum where applicable, and outcome. Alert when the approved copy would become older than the 24-hour target. Keep archive files and credentials out of Git.

The local `.balagh-backups` directory holds one-time cutover archives. The recurring schedule is a proposed setup.

| Setting | Proposed configuration | Decision before activation |
| --- | --- | --- |
| Owner | A primary operator and alternate with access to the recovery procedure, archive and decryption key | Name both and choose the protected location for key recovery |
| Runner | GitHub-hosted Linux in a dedicated private repository under the approved GitHub owner. Run at **02:17 and 14:17 UTC** and allow an authorized manual rerun. | Approve the GitHub owner or repository and the times. GitHub may delay or drop scheduled jobs. [GitHub Actions scheduling](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) |
| Database access | A dedicated read-only backup login with narrowly scoped access to the `balagh` schema and its sequences. It uses the Supabase Session pooler and TLS. Store connection settings privately in the runner's secret store. | Approve provisioning the backup login as part of live activation. [Supabase connection methods](https://supabase.com/docs/guides/database/connecting-to-postgres) |
| Storage | A private Cloudflare R2 Standard bucket owned by the project. Encrypt the archives and manifests with the recovery owner's public key before upload. Use a bucket-scoped token for the runner and separate recovery access for the operators. | Approve the Cloudflare account, billing, and storage jurisdiction. R2 offers a 10 GB-month Standard storage allowance. [Private bucket controls](https://developers.cloudflare.com/r2/buckets/public-buckets/), [R2 pricing](https://developers.cloudflare.com/r2/pricing/), [data location](https://developers.cloudflare.com/r2/reference/data-location/) |
| Retention | Keep **14 days** of copies, up to about 28 scheduled points, with time-based bucket protection and lifecycle expiration. Restrict policy changes to the owner. | Approve the retention duration and the operator allowed to manage expiration. [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/) |
| Alerts | Use an independent heartbeat such as Healthchecks.io. Report success only after checking the uploaded object's checksum. Alert on a failed run or an 18-hour gap since the last acknowledged success. The heartbeat carries status only. | Name the alert recipient and channel. The operator checks the latest valid point and reruns an export while it is still within the 24-hour window. [Healthchecks.io cron monitoring](https://healthchecks.io/docs/monitoring_cron_jobs/) |

Use the same private schema, archive hash and restore inventory as the release drill. Track the last successful, restorable backup and record a skipped, failed, unverifiable, or late run where it occurs. Make the alert check independent of the backup runner so a stopped runner can be detected.

For scheduled exports, install PostgreSQL client tools compatible with the source on the approved runner. Configure its explicit target using `PGSERVICE` or `PGHOST`, `PGUSER`, and `PGDATABASE`. Supply credentials through the runner's secret store or a protected libpq password file. The backup command runs once and publishes a private-schema archive with a manifest after verifying its catalog and revision. Run the independent freshness command against the protected recovery copy and forward a nonzero exit to the approved recipient. Set runner time limits, retention, and access controls when activating the schedule.

```powershell
python -m balagh.backup_database export --directory $env:BALAGH_BACKUP_DIRECTORY
```

```powershell
python -m balagh.backup_database check --directory $env:BALAGH_BACKUP_DIRECTORY
```

In the first approved off-workstation recovery drill, retrieve and decrypt the latest valid copy from the bucket using the recorded recovery access. Verify the checksum, restore to disposable PostgreSQL, and check a report, its photo, audit history, app and Worker health, and staff scope. Track detection, key and archive retrieval, restore, and verification for the one-business-day target. Confirm that the alert reaches the operator and that actual successful recovery points stay within 24 hours. Keep approved role and grant recovery instructions with the runbook. Restore private media separately if it is moved outside PostgreSQL. [Supabase data and Storage objects](https://supabase.com/docs/guides/platform/backups)
