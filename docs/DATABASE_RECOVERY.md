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

**Current checkpoint.** The pilot is at `0029` after the approved 2026-12-14 one-time backup and upgrade. All 36 pre-existing application tables, 11 sequences, and 10 audit triggers matched before and after commit. The earlier `0028` rollout activated staff jobs and the scoped Analytics role. The existing Worker health configuration later passed local read-back. Recurring export activation remains subject to separate approval. See [the cutover evidence](PROGRESS.md#2026-12-14-approved-0029-schema-upgrade).

1. Record the candidate API and worker image IDs, the rollback image pair, the current revision and private schema, and the working bot and origin check. Verify the archive destination has access controls and space. Use the existing Supabase connection settings without printing the connection string. Keep the Analytics reader separate from the migration identity.
2. Export `balagh` with a compatible `pg_dump` using `--format=custom --schema=balagh`. Record the UTC recovery point, revision, SHA-256, size, and a data comparison from the same stable snapshot. Retain the archive and checksum in approved protected storage. Check archive contents and restore to disposable PostgreSQL with matching extension placement. Run the table, sequence, audit and migration checks there. A private-schema dump should be paired with a separately recorded role and grant inventory for disaster recovery. [Supabase backup coverage](https://supabase.com/docs/guides/platform/backups)
3. Rehearse the exact target on the fresh restored copy. For the approved `0029` cutover, use the verified candidate to run `alembic upgrade 0029` and `alembic check` inside a single transaction. Compare all existing application data, sequence positions, and audit triggers in that transaction before committing. Read back `balagh.alembic_version` and the new empty `worker_check_ins` table after commit. Run the local and tunnel health checks with the current stack.
4. After separate Worker health approval, select the verified candidate image pair, set `WORKER_HEALTH_ENABLED=true` for both services, and recreate the API and Worker. In Admin **Notifications**, check for a timely Worker check-in. Use a direct schema readback or the candidate's Alembic scripts while the running pilot image still has migrations through `0028`.
5. The dedicated Analytics login already uses `ANALYTICS_DATABASE_URL` and can read its scoped data after the migration. After candidate rollout, exercise Admin and Head answers, Employee denial, scoped results, and the open end-to-end timing target. Repeat the existing approved Jenin citation in the test chat.
6. If Worker health causes a failure after activation, first disable its flag on both services. Use the previous API and Worker pair while diagnosing the failure. The `0028` downgrade refuses to remove the constraint support once new job kinds exist. A live restore or other destructive recovery requires separate approval.

## Daily backup and recovery evidence

The pilot owner confirmed that Supabase is on the Free plan and **Database → Backups** shows no managed backup or restore point. Use the prepared private-schema export and off-workstation storage for the proposed recurring plan. [Supabase backup schedules and PITR](https://supabase.com/docs/guides/platform/backups)

Record the owner, UTC schedule, protected destination, retention period, and who receives a failed or missed backup alert. For each run, retain its start and finish time, verified latest restore point, revision, archive checksum where applicable, and outcome. Alert when the approved copy would become older than the 24-hour target. Keep archive files and credentials out of Git.

The local `.balagh-backups` directory holds one-time cutover archives. The recurring runner is implemented in [ops/backup_remote.py](../ops/backup_remote.py) with the [private GitHub Actions workflow template](../ops/backup-workflow.yml). It is ready for configuration and approval. The template is outside `.github/workflows`, and its job is gated by an explicit enable variable and a private repository check. No recurring scheduler or off-workstation copy has been activated on the live pilot.

| Setting | Proposed configuration | Decision before activation |
| --- | --- | --- |
| Owner | A primary operator and alternate with access to the recovery procedure, archive and decryption key | Name both and choose the protected location for key recovery |
| Runner | GitHub-hosted Linux in the approved dedicated private repository. The template runs at **02:17 and 14:17 UTC**, with manual dispatch and non-overlapping jobs. It uses a PostgreSQL 17 client container (the source is PostgreSQL 17), age and the standalone Python runner. | Approve the private repository and times. GitHub may delay or drop scheduled jobs. [GitHub Actions scheduling](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) |
| Database access | A dedicated read-only backup login with narrowly scoped access to the `balagh` schema and its sequences. It uses the Supabase Session pooler and TLS. Store connection settings privately in the runner's secret store. | Approve provisioning the backup login as part of live activation. [Supabase connection methods](https://supabase.com/docs/guides/database/connecting-to-postgres) |
| Storage | A private Cloudflare R2 Standard bucket owned by the project. The runner packages the dump and original manifest, encrypts with the recovery owner's age public recipient, and verifies the uploaded ciphertext by downloading it and comparing size and SHA-256. It publishes the completion marker only after this check and verifies the marker. | Approve the Cloudflare account, billing, location and a bucket-scoped read/write token. Use separate read-only recovery access. R2 offers a 10 GB-month Standard storage allowance. [Private bucket controls](https://developers.cloudflare.com/r2/buckets/public-buckets/), [R2 pricing](https://developers.cloudflare.com/r2/pricing/), [data location](https://developers.cloudflare.com/r2/reference/data-location/) |
| Retention | Keep **14 days** of copies, up to about 28 scheduled points, with time-based bucket protection and lifecycle expiration. Restrict policy changes to the owner. | Approve the retention duration and the operator allowed to manage expiration. [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/) |
| Alerts | Healthchecks.io receives a start signal, success only after encrypted remote verification and marker readback, and a failure signal on errors. Use a 12-hour period and 6-hour grace (alert at an 18-hour gap). The workflow also signals preparation failures. | Name the alert recipient and channel. An independent missing-run alert covers a scheduler failure. Verify the notification and rerun before the 24-hour target is exceeded. [Healthchecks.io cron monitoring](https://healthchecks.io/docs/monitoring_cron_jobs/) |

Use the same private schema, archive hash and restore inventory as the release drill. Track the last successful, restorable backup and record a skipped, failed, unverifiable, or late run where it occurs. Make the alert check independent of the backup runner so a stopped runner can be detected.

For scheduled exports, install PostgreSQL client tools compatible with the source on the approved runner. Configure its explicit target using `PGSERVICE` or `PGHOST`, `PGUSER`, and `PGDATABASE`. Supply credentials through the runner's secret store or a protected libpq password file. The backup command runs once and publishes a private-schema archive with a manifest after verifying its catalog and revision. Run the independent freshness command against the protected recovery copy and forward a nonzero exit to the approved recipient. Set runner time limits, retention, and access controls when activating the schedule.

```powershell
python -m balagh.backup_database export --directory $env:BALAGH_BACKUP_DIRECTORY
```

```powershell
python -m balagh.backup_database check --directory $env:BALAGH_BACKUP_DIRECTORY
```

### Configure the prepared runner after approval

1. Select the primary recovery owner and alternate, private repository, R2 account/location, retention and alert recipient. The proposed two daily UTC runs and 14-day retention protect the 24-hour RPO with time to rerun after a missed alert.
2. On an approved operator machine, generate an age X25519 recovery identity in protected storage using `age-keygen -o <private-identity-file>`. Use `age-keygen -y <private-identity-file>` to obtain the public recipient. Keep the private identity and its recoverable protected copy with the operators, independently of the backup runner and workstation. The runner receives the public recipient only. [age file encryption](https://github.com/FiloSottile/age)
3. Provision a dedicated backup database login after live approval. Use the existing Supabase Session pooler hostname, database and port 5432 with TLS. Set its password using the approved database administration client or secure password prompt. Never put the actual password into SQL documentation, Git or chat. The following grants were rehearsed on disposable PostgreSQL. Apply to the approved database/schema and recheck after any schema changes.

   ```sql
   CREATE ROLE balagh_backup_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
   GRANT CONNECT ON DATABASE postgres TO balagh_backup_reader;
   GRANT USAGE ON SCHEMA balagh TO balagh_backup_reader;
   GRANT SELECT ON ALL TABLES IN SCHEMA balagh TO balagh_backup_reader;
   GRANT SELECT ON ALL SEQUENCES IN SCHEMA balagh TO balagh_backup_reader;
   ```

   The database name above matches the usual Supabase `postgres` database. Use the configured target if different. Record the migration owner and grant the new tables/sequences after future migrations. Maintain the separate approved Analytics role/grant inventory for recovery because archives exclude database owners and ACLs. [Supabase connection methods](https://supabase.com/docs/guides/database/connecting-to-postgres)
4. Create the approved private R2 Standard bucket. Disable public access, configure the 14-day retention/lifecycle and protection policy, and create the bucket-scoped Object Read & Write runner credential and separate read-only recovery credential. The runner uses the R2 S3 endpoint and `auto` region. [R2 S3 API](https://developers.cloudflare.com/r2/api/s3/api/), [Bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/)
5. Create the Healthchecks check with 12-hour period, 6-hour grace and the approved alert integration. Keep the ping URL secret. [Healthchecks configuration](https://healthchecks.io/docs/configuring_checks/)
6. Copy the following source files into the approved **private** GitHub backup repository. Copy `ops/backup-workflow.yml` as `.github/workflows/backup.yml`. The runner uses the official PostgreSQL 17 image for the client tools and installs age and Boto3 on the hosted Linux runner. No web API or Worker deployment is needed for the backup job.

   - `backend/balagh/__init__.py`
   - `backend/balagh/backup_database.py`
   - `ops/backup_remote.py`
   - `ops/requirements-backup.txt`
   - `.github/workflows/backup.yml` (from the template)

7. In the backup repository **Settings → Secrets and variables → Actions**, configure the secrets below privately. The backup database connection must be the dedicated scoped login. Use the R2 S3 API credentials and public age recipient, never the recovery identity. Leave the repository variable `BALAGH_BACKUP_ENABLED` unset until live activation is approved. After approval, set it to `true`, run one authorized manual dispatch, confirm remote marker and heartbeat, and monitor the twice-daily runs.

   | GitHub secret name | Value supplied privately by the operator |
   | --- | --- |
   | `BALAGH_BACKUP_PGHOST` | Supabase Session pooler hostname |
   | `BALAGH_BACKUP_PGUSER` | Dedicated pooler username |
   | `BALAGH_BACKUP_PGDATABASE` | Source database name |
   | `BALAGH_BACKUP_PGPASSWORD` | Dedicated login password |
   | `BALAGH_BACKUP_R2_ENDPOINT` | R2 S3 HTTPS endpoint |
   | `BALAGH_BACKUP_R2_BUCKET` | Private Standard bucket name |
   | `BALAGH_BACKUP_AWS_ACCESS_KEY_ID` | Bucket-scoped R2 access key ID |
   | `BALAGH_BACKUP_AWS_SECRET_ACCESS_KEY` | Bucket-scoped R2 secret access key |
   | `BALAGH_BACKUP_AGE_RECIPIENT` | Public age recipient |
   | `BALAGH_BACKUP_HEALTHCHECK_URL` | Independent Healthchecks ping URL |

### Retrieve and verify a recovery point

The remote checker selects the latest `.verified.json` completion marker, downloads the encrypted object and checks its recorded SHA-256, size and 24-hour freshness. In the actual encrypted package the original dump manifest retains the source revision and plaintext archive hash. `recover` decrypts locally with the operator identity, extracts only the expected two files and verifies the original archive before publishing a new local restore directory. A failed upload without a marker cannot mask an earlier successful point. No command here restores data into the live database.

From an approved recovery workstation, install the backup dependencies and age. Set `BALAGH_BACKUP_R2_ENDPOINT`, `BALAGH_BACKUP_R2_BUCKET`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` privately for the recovery read-only token. The `--directory` must already exist and be protected, and `--identity` identifies the protected recovery identity file. Run from the repository root.

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location).Path 'backend')
& .\.venv\Scripts\python.exe -m pip install -r ops/requirements-backup.txt
& .\.venv\Scripts\python.exe -B ops/backup_remote.py check
```

```powershell
& .\.venv\Scripts\python.exe -B ops/backup_remote.py recover --directory '<protected-recovery-directory>' --identity '<protected-age-identity-file>'
```

Use `--name <backup-name>` to choose a previous completed point. If none meets the 24-hour target, `recover --allow-stale` still retrieves an older intact archive for emergency recovery. The freshness checker continues to fail the RPO in that case.

In the first approved off-workstation recovery drill, retrieve and decrypt the latest valid copy from the bucket using the recorded recovery access. Restore to disposable PostgreSQL with the required extensions, and check a report, its photo, audit history, app and Worker health, and staff scope. Track detection, key and archive retrieval, restore, and verification for the one-business-day target. Confirm that the alert reaches the operator and that actual successful recovery points stay within 24 hours. Keep approved role and grant recovery instructions with the runbook. Restore private media separately if it is moved outside PostgreSQL. [Supabase data and Storage objects](https://supabase.com/docs/guides/platform/backups)

### 2026-12-18 encrypted recovery rehearsal

Ran `tests/rehearse_scheduled_backup.py --api-image balagh:local --encrypted-remote` on isolated PostgreSQL 17/pgvector with the current `0029` schema. The added dedicated backup login exported with SELECT and no report writes or schema CREATE. The official age 1.3.2 binary was verified against its published SHA-256 and used with a disposable identity. Boto3 1.45.3 and Moto 5.2.7 supplied a synthetic S3 endpoint fixture, exercising the uploader, object checksum readback, completion marker and recovery path without real bucket credentials. The actual report, exact JPEG bytes, delivery history, table/sequence fingerprints and append-only audit guards survived recovery. A simulated 23-hour point passed, 25 hours failed, and modified ciphertext was rejected. Synthetic elapsed time from archive retrieval through disposable restore and verification was **2.047 seconds**. A separate synthetic test recovered intact older bytes with the explicit stale override while the freshness checker rejected the point. This extends the local recovery evidence but leaves actual off-workstation storage, scheduled execution, alert delivery and operational RPO/RTO pending activation and live rehearsal. To repeat the encrypted fixture, install age and Boto3/Moto in a disposable tools environment, put age on PATH, and include the project root and backend on `PYTHONPATH` when running the above command.
