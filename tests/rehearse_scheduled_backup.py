"""Export a disposable Balagh database and recover a report, its photo, and audit history."""

import argparse
import json
import subprocess
import time
from contextlib import ExitStack
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from balagh.backup_database import (
    ARCHIVE,
    MANIFEST,
    BackupError,
    current_backup,
    export_backup,
)
from rehearse_recovery import (
    DATABASE,
    SEED,
    SNAPSHOT,
    VERIFY_RESTORED,
    docker,
    migrate,
    postgres,
    require,
    sql,
)


def expect_failed_check(directory: Path, now: datetime, explanation: str) -> None:
    try:
        current_backup(directory, now=now)
    except BackupError as error:
        require(explanation in str(error), "The restore-point check gave an unexpected failure.")
    else:
        raise RuntimeError("The restore-point check unexpectedly succeeded.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-image", default="balagh:local", help="Local API image with the migration to rehearse")
    parser.add_argument("--encrypted-remote", action="store_true",
                        help="Exercise actual age encryption and the S3 uploader against a disposable Moto fixture")
    options = parser.parse_args()
    image = BytesIO()
    Image.new("RGB", (16, 16), "blue").save(image, format="JPEG")
    photo = image.getvalue()

    with TemporaryDirectory(prefix="balagh-backup-drill-") as work, ExitStack() as stack:
        directory = Path(work)
        remote = None
        if options.encrypted_remote:
            import boto3
            from moto import mock_aws

            from ops.backup_remote import check_remote, publish_backup, recover_backup

            stack.enter_context(mock_aws())
            remote = boto3.client("s3", region_name="us-east-1", aws_access_key_id="fixture-access",
                                  aws_secret_access_key="fixture-secret")
            bucket = "balagh-recovery-fixture"
            remote.create_bucket(Bucket=bucket)
            identity = directory / "synthetic.agekey"
            subprocess.run(["age-keygen", "-o", str(identity)], capture_output=True, check=True)
            recipient = subprocess.check_output(["age-keygen", "-y", str(identity)], text=True).strip()
        with postgres("scheduled-source") as (source, password):
            sql(source, "CREATE SCHEMA balagh;")
            migrate(options.api_image, source, password, "head")
            revision = sql(source, "SELECT version_num FROM alembic_version;")
            sql(source, SEED)
            sql(source, f"""
                INSERT INTO report_photos (report_id, position, jpeg_bytes, observation)
                    SELECT id, 1, decode('{photo.hex()}', 'hex'), 'Synthetic photo' FROM reports;
            """)
            expected = sql(source, SNAPSHOT)
            require("reports|1|" in expected and "report_photos|1|" in expected, "Missing synthetic report or photo.")
            # Rehearse the proposed scoped export identity on an isolated PostgreSQL instance.
            sql(source, f"""
                CREATE ROLE balagh_backup_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
                GRANT CONNECT ON DATABASE {DATABASE} TO balagh_backup_reader;
                GRANT USAGE ON SCHEMA balagh TO balagh_backup_reader;
                GRANT SELECT ON ALL TABLES IN SCHEMA balagh TO balagh_backup_reader;
                GRANT SELECT ON ALL SEQUENCES IN SCHEMA balagh TO balagh_backup_reader;
            """)
            grants = sql(source, """
                SELECT has_table_privilege('balagh_backup_reader', 'balagh.reports', 'SELECT'),
                       has_table_privilege('balagh_backup_reader', 'balagh.reports', 'INSERT,UPDATE,DELETE,TRUNCATE'),
                       has_schema_privilege('balagh_backup_reader', 'balagh', 'CREATE');
            """)
            require(grants == "t|f|f", "The backup role is not read-only and schema-scoped.")
            client_prefix = ("docker", "exec", "-i", "-e", "PGUSER=balagh_backup_reader",
                             "-e", f"PGDATABASE={DATABASE}", source)
            backup = export_backup(directory, client_prefix=client_prefix)
            require(current_backup(directory) == backup, "The fresh scheduled backup was not accepted.")
            record = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
            require(record["revision"] == revision, "The manifest did not record the archived schema revision.")
            point = datetime.fromisoformat(record["restore_point_utc"])
            simulated_incident = point + timedelta(hours=23)
            require(current_backup(directory, now=simulated_incident) == backup, "The 23-hour recovery point was rejected.")
            expect_failed_check(directory, point + timedelta(hours=25), "older than 24 hours")
            if remote is not None:
                published = publish_backup(remote, bucket, backup, recipient)
                require(check_remote(remote, bucket, now=simulated_incident) == published,
                        "The verified encrypted copy did not pass the 23-hour check.")
                try:
                    check_remote(remote, bucket, now=point + timedelta(hours=25))
                except BackupError as error:
                    require("older than 24 hours" in str(error), "Wrong remote stale-point failure.")
                else:
                    raise RuntimeError("Remote freshness check accepted a 25-hour copy.")
            sql(source, "INSERT INTO telegram_jobs (event_key, kind, payload) VALUES ('rehearsal:after-backup', 'message', '{}');")

        outage_started = time.monotonic()
        if remote is not None:
            recovery_directory = directory / "recovered"
            recovery_directory.mkdir()
            recovered = recover_backup(remote, bucket, recovery_directory, identity, now=simulated_incident)
            require((recovered / MANIFEST).read_bytes() == (backup / MANIFEST).read_bytes(),
                    "The recovered encrypted manifest does not match.")
            backup = recovered
        with postgres("scheduled-restore") as (target, _):
            archive = (backup / ARCHIVE).read_bytes()
            docker(
                "exec", "-i", target, "pg_restore", "-U", "balagh", "--no-owner", "--no-acl",
                "--exit-on-error", "--single-transaction", "--dbname", DATABASE, data=archive,
            )
            require(sql(target, SNAPSHOT) == expected, "Table or sequence contents differ from the backup snapshot.")
            sql(target, VERIFY_RESTORED.replace("'0027'", f"'{revision}'"))
            recovered_photo = bytes.fromhex(sql(target, "SELECT encode(jpeg_bytes, 'hex') FROM report_photos;"))
            require(sha256(recovered_photo).digest() == sha256(photo).digest(), "The photo bytes changed during recovery.")
        recovery_seconds = time.monotonic() - outage_started

        if remote is not None:
            cipher_body = remote.get_object(Bucket=bucket, Key=published.object_key)["Body"]
            try:
                cipher = cipher_body.read()
            finally:
                cipher_body.close()
            remote.put_object(Bucket=bucket, Key=published.object_key, Body=bytes((cipher[0] ^ 1,)) + cipher[1:],
                              Metadata={"sha256": published.sha256})
            try:
                check_remote(remote, bucket, now=simulated_incident)
            except BackupError as error:
                require("integrity check" in str(error), "Wrong remote corruption failure.")
            else:
                raise RuntimeError("Remote checker accepted a modified encrypted archive.")

        with (backup / ARCHIVE).open("r+b") as stream:
            first_byte = stream.read(1)
            stream.seek(0)
            stream.write(bytes((first_byte[0] ^ 0x01,)))
        expect_failed_check(backup.parent, simulated_incident, "integrity check")

    print(f"Scheduled {revision} export restored a report, its exact JPEG, and append-only audit history.")
    print(f"Simulated recovery-point age 23h, isolated recovery time {recovery_seconds:.3f}s.")
    print("The freshness check rejected an older restore point and a modified archive.")
    print("The disposable read-only backup login exported without INSERT/UPDATE/DELETE/TRUNCATE or schema CREATE.")
    if options.encrypted_remote:
        print("Actual age encryption and S3 fixture upload/readback/decryption passed; stale and corrupted remote copies were rejected.")


if __name__ == "__main__":
    main()
