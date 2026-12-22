"""Publish verified encrypted Balagh backups to a private R2 bucket and recover them.

The scheduled runner only needs an age public recipient. The recovery identity
belongs to the operator and must never be installed on the backup runner.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import urlopen

from balagh.backup_database import (
    ARCHIVE,
    MANIFEST,
    MAX_AGE,
    BackupError,
    checksum,
    export_backup,
    require_explicit_target,
    verify_backup,
)

PREFIX = "balagh/"
BACKUP_NAME = re.compile(r"balagh-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}")
MARKER_SUFFIX = ".verified.json"


def require_name(name: str) -> str:
    if not BACKUP_NAME.fullmatch(name):
        raise BackupError("Invalid Balagh backup name.")
    return name


@dataclass(frozen=True)
class RemotePoint:
    name: str
    sha256: str
    size: int
    restore_point: datetime

    @property
    def object_key(self) -> str:
        return f"{PREFIX}{self.name}.tar.age"

    @property
    def marker_key(self) -> str:
        return f"{PREFIX}{self.name}{MARKER_SUFFIX}"

    def marker(self) -> bytes:
        return json.dumps({
            "name": self.name,
            "sha256": self.sha256,
            "size": self.size,
            "restore_point_utc": self.restore_point.isoformat(),
        }, sort_keys=True).encode("ascii")

    @classmethod
    def from_marker(cls, content: bytes, name: str):
        try:
            record = json.loads(content)
            if set(record) != {"name", "sha256", "size", "restore_point_utc"}:
                raise ValueError("Unexpected marker fields.")
            point = cls(record["name"], record["sha256"], record["size"],
                        datetime.fromisoformat(record["restore_point_utc"]))
            if (point.name != require_name(name) or not re.fullmatch(r"[0-9a-f]{64}", point.sha256)
                    or type(point.size) is not int or point.size <= 0 or point.restore_point.tzinfo is None):
                raise ValueError("Invalid marker.")
        except (KeyError, TypeError, ValueError) as error:
            raise BackupError("Remote backup completion marker is invalid.") from error
        return point

    def check_age(self, now: datetime, *, require_fresh: bool = True) -> None:
        if self.restore_point > now:
            raise BackupError("Remote backup restore point is in the future.")
        if require_fresh and now - self.restore_point > MAX_AGE:
            raise BackupError("The latest remote restore point is older than 24 hours.")


def run_age(*args: str) -> None:
    # Neither the private identity nor the age command's diagnostics enter logs.
    try:
        result = subprocess.run(["age", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                check=False, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        raise BackupError("The age encryption tool could not complete.") from None
    if result.returncode:
        raise BackupError("The age encryption or decryption failed.")


# Encrypt the archive and its manifest using the configured age recipient.
def encrypt_backup(backup: Path, encrypted: Path, recipient: str) -> None:
    with TemporaryDirectory(prefix=".package-", dir=encrypted.parent) as work:
        bundle = Path(work) / "backup.tar"
        with tarfile.open(bundle, "w") as archive:
            for filename in (ARCHIVE, MANIFEST):
                archive.add(backup / filename, arcname=filename, recursive=False)
        run_age("--encrypt", "--recipient", recipient, "--output", str(encrypted), str(bundle))


# Validate package contents and extract only expected backup artifacts.
def extract_backup(bundle: Path, directory: Path) -> None:
    # Extract only the two expected regular files, never paths or links supplied by an archive.
    with tarfile.open(bundle, "r:") as archive:
        members = archive.getmembers()
        if (len(members) != 2 or {item.name for item in members} != {ARCHIVE, MANIFEST}
                or not all(item.isfile() for item in members)):
            raise BackupError("The decrypted backup package has unexpected files.")
        for member in members:
            source = archive.extractfile(member)
            if source is None:
                raise BackupError("The decrypted backup package is incomplete.")
            with source, (directory / member.name).open("xb") as target:
                shutil.copyfileobj(source, target)


def read_marker(client, bucket: str, name: str) -> RemotePoint:
    key = f"{PREFIX}{require_name(name)}{MARKER_SUFFIX}"
    body = client.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        content = body.read(4097)
    finally:
        body.close()
    if len(content) > 4096:
        raise BackupError("Remote backup completion marker is invalid.")
    return RemotePoint.from_marker(content, name)


# Download an encrypted object and compare its size and checksum before trusting it.
def download_verified(client, bucket: str, point: RemotePoint, destination: Path) -> None:
    header = client.head_object(Bucket=bucket, Key=point.object_key)
    if header["ContentLength"] != point.size or header.get("Metadata", {}).get("sha256") != point.sha256:
        raise BackupError("Remote backup object metadata does not match its checksum.")
    client.download_file(bucket, point.object_key, str(destination))
    if destination.stat().st_size != point.size or checksum(destination) != point.sha256:
        raise BackupError("Remote backup failed its downloaded-byte integrity check.")


# Upload and verify the ciphertext before writing the completion marker.
def publish_backup(client, bucket: str, backup: Path, recipient: str) -> RemotePoint:
    verify_backup(backup)
    record = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
    with TemporaryDirectory(prefix="balagh-encrypted-", dir=backup.parent) as work:
        encrypted = Path(work) / "backup.tar.age"
        encrypt_backup(backup, encrypted, recipient)
        point = RemotePoint(require_name(backup.name), checksum(encrypted), encrypted.stat().st_size,
                            datetime.fromisoformat(record["restore_point_utc"]))
        client.upload_file(str(encrypted), bucket, point.object_key,
                           ExtraArgs={"Metadata": {"sha256": point.sha256}})
        download_verified(client, bucket, point, Path(work) / "download.tar.age")
        point.check_age(datetime.now(UTC))
        # The marker is published only after the completed upload has been downloaded and checked.
        client.put_object(Bucket=bucket, Key=point.marker_key, Body=point.marker(),
                          ContentType="application/json")
        if read_marker(client, bucket, point.name) != point:
            raise BackupError("Remote backup completion marker failed its readback check.")
        return point


def select_point(client, bucket: str, name: str | None = None) -> RemotePoint:
    if name is not None:
        return read_marker(client, bucket, name)
    names = []
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX):
        for item in page.get("Contents", []):
            key = item["Key"]
            if key.startswith(PREFIX) and key.endswith(MARKER_SUFFIX):
                candidate = key[len(PREFIX):-len(MARKER_SUFFIX)]
                if BACKUP_NAME.fullmatch(candidate):
                    names.append(candidate)
    if not names:
        raise BackupError("No verified remote Balagh restore point exists.")
    return read_marker(client, bucket, max(names))


# Find the latest verified remote point and enforce its age/integrity requirements.
def check_remote(client, bucket: str, *, name: str | None = None, now: datetime | None = None) -> RemotePoint:
    point = select_point(client, bucket, name)
    point.check_age(now or datetime.now(UTC))
    with TemporaryDirectory(prefix="balagh-remote-check-") as work:
        download_verified(client, bucket, point, Path(work) / "check.tar.age")
    return point


# Download and decrypt a verified recovery point using operator-provided recovery credentials.
def recover_backup(
    client, bucket: str, directory: Path, identity: Path, *, name: str | None = None,
    now: datetime | None = None, allow_stale: bool = False,
) -> Path:
    now = now or datetime.now(UTC)
    point = select_point(client, bucket, name)
    point.check_age(now, require_fresh=not allow_stale)
    directory = directory.resolve(strict=True)
    destination = directory / point.name
    if destination.exists():
        raise BackupError("The restore-point destination already exists.")
    with TemporaryDirectory(prefix=".recover-", dir=directory) as work:
        encrypted, bundle = Path(work) / "backup.tar.age", Path(work) / "backup.tar"
        download_verified(client, bucket, point, encrypted)
        run_age("--decrypt", "--identity", str(identity), "--output", str(bundle), str(encrypted))
        ready = Path(work) / point.name
        ready.mkdir()
        extract_backup(bundle, ready)
        verify_backup(ready, now=now, require_fresh=not allow_stale)
        record = json.loads((ready / MANIFEST).read_text(encoding="utf-8"))
        if datetime.fromisoformat(record["restore_point_utc"]) != point.restore_point:
            raise BackupError("The decrypted manifest and remote restore point disagree.")
        ready.rename(destination)
    return destination


def https_url(value: str, setting: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise BackupError(f"{setting} must use an explicit HTTPS URL.")
    if parsed.query or parsed.fragment:
        raise BackupError(f"{setting} cannot include query parameters or a fragment.")
    return value.rstrip("/")


# Notify the configured monitor only through the approved success path.
def send_signal(url: str, status: str = "") -> bool:
    target = url + ("/" + status if status else "")
    for attempt in range(3):
        try:
            with urlopen(target, timeout=10) as response:
                if 200 <= response.status < 300:
                    return True
        except OSError:
            pass
        if attempt < 2:
            time.sleep(1)
    return False


# Coordinate one scheduled export, encrypted publication and successful completion signal.
def scheduled_backup(client, bucket: str, recipient: str, heartbeat: str,
                     *, client_prefix: tuple[str, ...] = ()) -> RemotePoint:
    send_signal(heartbeat, "start")
    try:
        with TemporaryDirectory(prefix="balagh-scheduled-") as work:
            backup = export_backup(Path(work), client_prefix=client_prefix)
            point = publish_backup(client, bucket, backup, recipient)
        if not send_signal(heartbeat):
            raise BackupError("Remote backup was verified, but the heartbeat could not be acknowledged.")
        return point
    except Exception:
        send_signal(heartbeat, "fail")
        raise


def required_setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise BackupError(f"Missing backup configuration: {name}.")
    return value


def remote_client():
    import boto3
    from botocore.config import Config

    endpoint = https_url(required_setting("BALAGH_BACKUP_R2_ENDPOINT"), "BALAGH_BACKUP_R2_ENDPOINT")
    return boto3.client(
        "s3", endpoint_url=endpoint, region_name="auto",
        aws_access_key_id=required_setting("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=required_setting("AWS_SECRET_ACCESS_KEY"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      request_checksum_calculation="when_required", response_checksum_validation="when_required",
                      connect_timeout=10, read_timeout=60, retries={"mode": "standard", "max_attempts": 3}),
    )


def postgres_client_prefix(image: str | None) -> tuple[str, ...]:
    require_explicit_target()
    if os.environ.get("PGSSLMODE") not in ("require", "verify-ca", "verify-full"):
        raise BackupError("Scheduled off-workstation exports require PGSSLMODE=require or stronger.")
    if not image:
        return ()
    for setting in ("PGHOST", "PGUSER", "PGDATABASE", "PGPASSWORD"):
        required_setting(setting)
    if os.environ.get("PGSERVICE"):
        raise BackupError("Containerized exports use the explicit PG environment rather than a service file.")
    variables = ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGPASSWORD", "PGSSLMODE")
    forwarded = tuple(part for variable in variables for part in ("--env", variable))
    return ("docker", "run", "--rm", "-i", "--pull", "never", *forwarded, image)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    run = actions.add_parser("run", help="Export, encrypt, upload, download-verify and send heartbeat")
    run.add_argument("--pg-image", help="Locally cached PostgreSQL client Docker image")
    check = actions.add_parser("check", help="Check the current verified remote restore point")
    check.add_argument("--name")
    recover = actions.add_parser("recover", help="Retrieve and decrypt a verified archive into a protected directory")
    recover.add_argument("--name")
    recover.add_argument("--directory", required=True, type=Path)
    recover.add_argument("--identity", required=True, type=Path)
    recover.add_argument("--allow-stale", action="store_true", help="Recover older intact data despite missed RPO")
    options = parser.parse_args()
    try:
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        raise SystemExit("Install the backup runner dependencies from ops/requirements-backup.txt.") from None
    try:
        client = remote_client()
        bucket = required_setting("BALAGH_BACKUP_R2_BUCKET")
        if options.action == "run":
            point = scheduled_backup(
                client, bucket, required_setting("BALAGH_BACKUP_AGE_RECIPIENT"),
                https_url(required_setting("BALAGH_BACKUP_HEALTHCHECK_URL"), "BALAGH_BACKUP_HEALTHCHECK_URL"),
                client_prefix=postgres_client_prefix(options.pg_image),
            )
            print(f"Verified remote restore point {point.name} ({point.size} encrypted bytes).")
        elif options.action == "check":
            point = check_remote(client, bucket, name=options.name)
            print(f"Remote restore point {point.name} passed freshness and integrity checks.")
        else:
            recovered = recover_backup(client, bucket, options.directory, options.identity,
                                       name=options.name, allow_stale=options.allow_stale)
            print(f"Verified decrypted restore archive: {recovered.name}.")
            if options.allow_stale:
                print("Recovery allowed an older point. Run the freshness check to determine RPO compliance.")
    except BackupError as error:
        raise SystemExit(str(error)) from None
    except (BotoCoreError, ClientError, OSError, subprocess.SubprocessError, tarfile.TarError, ValueError, KeyError) as error:
        # Provider and subprocess errors can embed connection settings, so retain only their type.
        raise SystemExit(f"Backup operation failed ({type(error).__name__}).") from None


if __name__ == "__main__":
    main()

