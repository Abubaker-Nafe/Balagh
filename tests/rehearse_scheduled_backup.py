"""Export a disposable Balagh database and recover a report, its photo, and audit history."""

import argparse
import json
import time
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
    options = parser.parse_args()
    image = BytesIO()
    Image.new("RGB", (16, 16), "blue").save(image, format="JPEG")
    photo = image.getvalue()

    with TemporaryDirectory(prefix="balagh-backup-drill-") as work:
        directory = Path(work)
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
            client_prefix = ("docker", "exec", "-i", "-e", "PGUSER=balagh", "-e", f"PGDATABASE={DATABASE}", source)
            backup = export_backup(directory, client_prefix=client_prefix)
            require(current_backup(directory) == backup, "The fresh scheduled backup was not accepted.")
            record = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
            require(record["revision"] == revision, "The manifest did not record the archived schema revision.")
            point = datetime.fromisoformat(record["restore_point_utc"])
            simulated_incident = point + timedelta(hours=23)
            require(current_backup(directory, now=simulated_incident) == backup, "The 23-hour recovery point was rejected.")
            expect_failed_check(directory, point + timedelta(hours=25), "older than 24 hours")
            sql(source, "INSERT INTO telegram_jobs (event_key, kind, payload) VALUES ('rehearsal:after-backup', 'message', '{}');")

        outage_started = time.monotonic()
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

        with (backup / ARCHIVE).open("r+b") as stream:
            first_byte = stream.read(1)
            stream.seek(0)
            stream.write(bytes((first_byte[0] ^ 0x01,)))
        expect_failed_check(directory, simulated_incident, "integrity check")

    print(f"Scheduled {revision} export restored a report, its exact JPEG, and append-only audit history.")
    print(f"Simulated recovery-point age 23h, isolated recovery time {recovery_seconds:.3f}s.")
    print("The freshness check rejected an older restore point and a modified archive.")


if __name__ == "__main__":
    main()
