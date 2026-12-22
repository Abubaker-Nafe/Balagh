"""One-shot private-schema export and independent restore-point check for a scheduler."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

ARCHIVE = "balagh.dump"
MANIFEST = "manifest.json"
TABLES = ("alembic_version", "reports", "report_photos", "report_events", "municipal_audit")
MAX_AGE = timedelta(hours=24)


class BackupError(Exception):
    pass


# Stream the file into a hash so large archives can be verified without reading them all into memory.
def checksum(path: Path) -> str:
    with path.open("rb") as archive:
        return hashlib.file_digest(archive, "sha256").hexdigest()


# Export the explicitly configured database and write the associated checksum manifest.
def export_backup(directory: Path, *, client_prefix: tuple[str, ...] = ()) -> Path:
    started = datetime.now(UTC)
    name = f"balagh-{started:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"
    directory = directory.resolve(strict=True)
    with TemporaryDirectory(prefix=".pending-", dir=directory) as staging:
        ready = Path(staging) / name
        ready.mkdir()
        archive = ready / ARCHIVE
        with archive.open("xb") as stream:
            result = subprocess.run(
                [*client_prefix, "pg_dump", "--no-password", "--format=custom", "--schema=balagh",
                 "--no-owner", "--no-acl"],
                stdout=stream, stderr=subprocess.DEVNULL, check=False,
            )
            if result.returncode:
                raise BackupError(f"pg_dump failed with exit code {result.returncode}.")
        with archive.open("rb") as stream:
            catalog = subprocess.run(
                [*client_prefix, "pg_restore", "--list"], stdin=stream, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, check=False,
            )
        if catalog.returncode or any(f"TABLE DATA balagh {table} ".encode() not in catalog.stdout for table in TABLES):
            raise BackupError("Archive verification failed. Required Balagh tables are missing or unreadable.")
        with archive.open("rb") as stream:
            version = subprocess.run(
                [*client_prefix, "pg_restore", "--data-only", "--schema=balagh", "--table=alembic_version", "--file=-"],
                stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
            )
        revision = re.search(rb"(?m)^COPY balagh\.alembic_version \(version_num\) FROM stdin;\n([0-9a-z_]+)\n\\\.$", version.stdout)
        if version.returncode or revision is None:
            raise BackupError("Archive verification failed. The schema revision is unreadable.")
        metadata = {
            "restore_point_utc": started.isoformat(),
            "completed_utc": datetime.now(UTC).isoformat(),
            "revision": revision[1].decode("ascii"),
            "size": archive.stat().st_size,
            "sha256": checksum(archive),
        }
        (ready / MANIFEST).write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        destination = directory / name
        ready.rename(destination)
        return destination


# Compare archive metadata and hash to detect an incomplete or changed file.
def verify_backup(backup: Path, *, now: datetime | None = None, require_fresh: bool = True) -> Path:
    archive = backup / ARCHIVE
    try:
        record = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
        restore_point = datetime.fromisoformat(record["restore_point_utc"])
        finished = datetime.fromisoformat(record["completed_utc"])
        now = now or datetime.now(UTC)
        if not restore_point <= finished <= now or not re.fullmatch(r"[0-9a-z_]+", record["revision"]):
            raise ValueError("Invalid backup record.")
        age = now - restore_point
        if not archive.stat().st_size == record["size"] or checksum(archive) != record["sha256"]:
            raise BackupError("The latest Balagh backup failed its integrity check.")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise BackupError("The latest Balagh backup has unreadable or invalid metadata.") from exc
    if require_fresh and age > MAX_AGE:
        raise BackupError("The latest Balagh restore point is older than 24 hours.")
    return backup


# Find the most recent usable archive and evaluate its age.
def current_backup(directory: Path, *, now: datetime | None = None) -> Path:
    # A failed or interrupted export leaves no published restore point.
    latest = max((path for path in directory.glob("balagh-*") if path.is_dir()), default=None)
    if latest is None:
        raise BackupError("No completed Balagh backup exists.")
    return verify_backup(latest, now=now)


# Require an explicit connection target before running backup commands.
def require_explicit_target() -> None:
    if not os.environ.get("PGSERVICE") and not all(os.environ.get(key) for key in ("PGHOST", "PGUSER", "PGDATABASE")):
        raise BackupError("Configure an explicit PostgreSQL target with PGSERVICE or PGHOST, PGUSER, and PGDATABASE.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "check"))
    parser.add_argument("--directory", type=Path, required=True, help="Preconfigured protected backup destination")
    options = parser.parse_args()
    try:
        if options.action == "export":
            require_explicit_target()
            result = export_backup(options.directory)
        else:
            result = current_backup(options.directory)
    except BackupError as exc:
        raise SystemExit(str(exc)) from None
    except OSError:
        raise SystemExit("Could not access the backup destination or PostgreSQL client tools.") from None
    print(result.name)


if __name__ == "__main__":
    main()
